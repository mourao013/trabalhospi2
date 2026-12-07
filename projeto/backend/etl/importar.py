"""ETL: carrega os CSV de servidores (dados.gov.br) no PostgreSQL.

Uso (executado pelo entrypoint do contêiner):
    python -m etl.importar [pasta]      # padrão: /dados

Para cada arquivo:
  1. descobre a codificação (UTF-8 ou Windows-1252) e o separador (; , | tab)
  2. normaliza os cabeçalhos e mapeia as colunas por sinônimos
  3. limpa os valores (espaços, "Sem informação", datas, UF, situação)
  4. envia por COPY a uma tabela temporária e distribui em cargo, orgao e servidor
  5. grava o arquivo em controle_importacao para nunca importá-lo duas vezes
"""
import csv
import io
import os
import random
import re
import sys
import time
import unicodedata
import zipfile
from datetime import date, datetime
from functools import partial
from itertools import islice
from pathlib import Path

PASTA_PADRAO = os.getenv("PASTA_DADOS", "/dados")
PASTA_OFICIAL_EMBUTIDA = Path(__file__).resolve().parent.parent / "dados_oficiais"
FONTE_AMOSTRA = "AMOSTRA_FICTICIA"
TAMANHO_AMOSTRA_BYTES = 65536
LOTE = 50000

UFS = frozenset(
    "AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split()
)
VAZIOS = frozenset((
    "", "-", "--", "NULL", "NAN", "NONE", "SEM INFORMACAO", "NAO INFORMADO", "N/A", "NA",
    "INVALIDO", "SEM INFORMAÇÃO", "NÃO INFORMADO",
))
SEPARADORES = (";", ",", "|", "\t")
FORMATOS_DATA = ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%Y%m%d", "%d%m%Y")
TERMOS_APOSENTADO = ("APOSENT", "INATIV", "RESERVA", "REFORMA")
PALAVRAS_AUXILIARES = ("remuneracao", "observacoes", "afastamentos", "jetons", "verbas")

_RE_ESPACOS = re.compile(r"\s+")
_RE_NAO_ALFANUM = re.compile(r"[^a-z0-9]+")

# Cabeçalho normalizado -> campo interno (vale a primeira opção presente no arquivo)
SINONIMOS = {
    "nome": ["nome", "nome_servidor", "nome_aposentado", "no_servidor", "nome_do_servidor",
             "nome_pensionista", "nome_beneficiario"],
    "cpf": ["cpf", "cpf_servidor", "nr_cpf", "cpf_mascarado"],
    "matricula": ["matricula", "matricula_siape", "mat_servidor", "matricula_servidor"],
    "cargo": ["descricao_cargo", "cargo", "nome_cargo", "no_cargo", "ds_cargo", "cargo_emprego",
              "descricao_cargo_emprego", "denominacao_cargo", "nome_cargo_emprego", "carreira",
              "descricao_carreira"],
    "orgao": ["orgao_lotacao", "nome_orgao", "orgao", "org_lotacao", "orgao_exercicio", "no_orgao",
              "nome_orgao_lotacao", "orgao_origem", "orgsup_lotacao", "orgao_superior", "uorg_lotacao"],
    "uf": ["uf_exercicio", "uf", "sg_uf", "uf_lotacao", "uf_upag", "uf_residencia", "sigla_uf",
           "uf_orgao", "uf_da_upag", "sg_uf_upag"],
    "situacao": ["situacao_vinculo", "situacao", "tipo_vinculo", "situacao_servidor", "situacao_funcional"],
    "tipo_aposentadoria": ["tipo_aposentadoria", "descricao_tipo_aposentadoria", "no_tipo_aposentadoria",
                           "tipo_de_aposentadoria", "fundamentacao_inatividade"],
    "data_ingresso": ["data_diploma_ingresso_servicopublico", "data_ingresso_servicopublico",
                      "data_ingresso_servico_publico", "data_ingresso", "data_ingresso_orgao",
                      "data_ingresso_cargofuncao", "dt_ingresso", "data_de_ingresso"],
    "data_aposentadoria": ["data_aposentadoria", "dt_aposentadoria", "data_inicio_aposentadoria",
                           "data_de_aposentadoria", "data_inatividade"],
}


# ----------------------------------------------------------------------------
# Tratamento de valores (funções puras, cobertas por tests/test_etl.py)
# ----------------------------------------------------------------------------
def sem_acento(texto: str) -> str:
    decomposto = unicodedata.normalize("NFKD", texto)
    return "".join(filter(lambda ch: not unicodedata.combining(ch), decomposto))


def normalizar(texto: str) -> str:
    """Mesma regra de app/validacao.py: maiúsculas, sem acento, espaços simples."""
    return _RE_ESPACOS.sub(" ", sem_acento(texto)).strip().upper()


def normalizar_cabecalho(coluna: str) -> str:
    base = sem_acento(coluna.replace("\ufeff", "")).strip().lower()
    return _RE_NAO_ALFANUM.sub("_", base).strip("_")


def mapear_colunas(cabecalho: list[str]) -> dict[str, int]:
    nomes = [normalizar_cabecalho(c) for c in cabecalho]
    mapa: dict[str, int] = {}
    for campo, candidatas in SINONIMOS.items():
        posicao = next((nomes.index(c) for c in candidatas if c in nomes), None)
        if posicao is not None:
            mapa[campo] = posicao
    return mapa


def limpar(valor: str | None) -> str | None:
    if valor is None:
        return None
    texto = _RE_ESPACOS.sub(" ", valor).strip().strip('"').strip()
    so_simbolos = set(texto) <= {"*", ".", "-", " "}
    return None if (normalizar(texto) in VAZIOS or so_simbolos) else texto


def tratar_data(valor: str | None) -> date | None:
    texto = limpar(valor)
    if not texto:
        return None
    texto = texto[:10]
    for formato in FORMATOS_DATA:
        try:
            convertida = datetime.strptime(texto, formato).date()
        except ValueError:
            continue
        # o primeiro formato que converte decide; ano fora do intervalo vira NULL
        return convertida if 1900 <= convertida.year <= 2100 else None
    return None


def tratar_uf(valor: str | None) -> str | None:
    texto = limpar(valor)
    if not texto:
        return None
    sigla = normalizar(texto)
    return sigla if sigla in UFS else None


def tratar_situacao(valor: str | None, nome_arquivo: str) -> str:
    texto = normalizar(valor or "")
    if any(termo in texto for termo in TERMOS_APOSENTADO):
        return "APOSENTADO"
    if "ATIV" in texto:
        return "ATIVO"
    # sem pista no valor: o nome do arquivo decide
    return "APOSENTADO" if "APOSENT" in normalizar(nome_arquivo) else "ATIVO"


def detectar_codificacao(amostra: bytes, truncada: bool = False) -> str:
    """truncada=True quando a amostra é só o início do arquivo, que pode terminar
    no meio de um caractere UTF-8 multibyte (ver ERR-011)."""
    if amostra[:3] == b"\xef\xbb\xbf":
        return "utf-8-sig"
    try:
        amostra.decode("utf-8")
    except UnicodeDecodeError as erro:
        cortado_no_fim = truncada and erro.start >= len(amostra) - 3
        return "utf-8" if cortado_no_fim else "cp1252"
    return "utf-8"


def detectar_separador(primeira_linha: str) -> str:
    return max(SEPARADORES, key=primeira_linha.count)


def transformar_linha(linha: list[str], mapa: dict[str, int], nome_arquivo: str) -> tuple | None:
    def pegar(campo: str) -> str | None:
        posicao = mapa.get(campo)
        if posicao is None or posicao >= len(linha):
            return None
        return linha[posicao]

    nome = limpar(pegar("nome"))
    if not nome or len(nome) < 2:
        return None

    cargo = limpar(pegar("cargo"))
    orgao = limpar(pegar("orgao"))
    cargo_cortado = cargo[:300] if cargo else None
    orgao_cortado = orgao[:300] if orgao else None

    return (
        nome[:200],
        normalizar(nome)[:200],
        limpar(pegar("cpf")),
        limpar(pegar("matricula")),
        tratar_situacao(pegar("situacao"), nome_arquivo),
        cargo_cortado,
        normalizar(cargo)[:300] if cargo else None,
        orgao_cortado,
        normalizar(orgao)[:300] if orgao else None,
        tratar_uf(pegar("uf")),
        limpar(pegar("tipo_aposentadoria")),
        tratar_data(pegar("data_ingresso")),
        tratar_data(pegar("data_aposentadoria")),
    )


# ----------------------------------------------------------------------------
# Leitura de arquivos (.csv soltos ou dentro de .zip)
# ----------------------------------------------------------------------------
def _arquivo_auxiliar_siape(nome: str) -> bool:
    """Descarta planilhas auxiliares dos pacotes SIAPE (não são cadastro)."""
    simplificado = normalizar_cabecalho(nome)
    return any(palavra in simplificado for palavra in PALAVRAS_AUXILIARES)


def listar_fontes(pasta: Path):
    """Gera pares (nome_logico, callable que devolve o arquivo aberto em bytes)."""
    for caminho in sorted(pasta.rglob("*")):
        extensao = caminho.suffix.lower()
        if extensao == ".csv":
            if not _arquivo_auxiliar_siape(caminho.name):
                yield caminho.name, partial(open, caminho, "rb")
        elif extensao == ".zip":
            with zipfile.ZipFile(caminho) as pacote:
                csvs = [m for m in pacote.namelist()
                        if m.lower().endswith(".csv") and not _arquivo_auxiliar_siape(m)]
            for membro in csvs:
                yield f"{caminho.name}:{membro}", partial(_abrir_membro_zip, caminho, membro)


class _MembroZip(io.RawIOBase):
    """CSV dentro de um .zip que, ao ser fechado, também fecha o ZipFile
    (do contrário o .zip fica preso e aberto - ver ERR-010)."""

    def __init__(self, caminho: Path, membro: str):
        super().__init__()
        self._pacote = zipfile.ZipFile(caminho)
        self._fluxo = self._pacote.open(membro)

    def readable(self):
        return True

    def readinto(self, destino):
        pedaco = self._fluxo.read(len(destino))
        destino[:len(pedaco)] = pedaco
        return len(pedaco)

    def close(self):
        if not self.closed:
            self._fluxo.close()
            self._pacote.close()
        super().close()


def _abrir_membro_zip(caminho: Path, membro: str):
    return io.BufferedReader(_MembroZip(caminho, membro), buffer_size=1 << 20)


def ler_csv(abrir):
    """Devolve (cabecalho, leitor_de_linhas, texto) já com codificação e separador detectados."""
    with abrir() as bruto:
        inicio = bruto.read(TAMANHO_AMOSTRA_BYTES)
    codificacao = detectar_codificacao(inicio, truncada=len(inicio) == TAMANHO_AMOSTRA_BYTES)
    linhas_iniciais = inicio.decode(codificacao, errors="replace").splitlines()
    separador = detectar_separador(linhas_iniciais[0] if linhas_iniciais else "")

    texto = io.TextIOWrapper(abrir(), encoding=codificacao, errors="replace", newline="")
    leitor = csv.reader(texto, delimiter=separador, quotechar='"')
    cabecalho = next(leitor, [])
    return cabecalho, leitor, texto


# ----------------------------------------------------------------------------
# Banco de dados
# ----------------------------------------------------------------------------
SQL_STAGING = """
CREATE TEMP TABLE IF NOT EXISTS stg (
    nome TEXT, nome_busca TEXT, cpf TEXT, matricula TEXT, situacao TEXT,
    cargo TEXT, cargo_busca TEXT, orgao TEXT, orgao_busca TEXT, uf TEXT,
    tipo_aposentadoria TEXT, data_ingresso DATE, data_aposentadoria DATE
) ON COMMIT DROP
"""

SQL_COPY_STG = (
    "COPY stg (nome, nome_busca, cpf, matricula, situacao, cargo, cargo_busca, orgao, orgao_busca,"
    " uf, tipo_aposentadoria, data_ingresso, data_aposentadoria) FROM STDIN"
)

SQL_CARGOS = """
INSERT INTO cargo (nome, nome_busca)
SELECT DISTINCT ON (cargo) cargo, cargo_busca FROM stg WHERE cargo IS NOT NULL
ON CONFLICT (nome) DO NOTHING
"""

SQL_ORGAOS = """
INSERT INTO orgao (nome, nome_busca)
SELECT DISTINCT ON (orgao) orgao, orgao_busca FROM stg WHERE orgao IS NOT NULL
ON CONFLICT (nome) DO NOTHING
"""

SQL_SERVIDORES = """
INSERT INTO servidor (nome, nome_busca, cpf_mascarado, matricula, situacao, cargo_id, orgao_id,
                      uf, tipo_aposentadoria, data_ingresso, data_aposentadoria, fonte)
SELECT t.nome, t.nome_busca, t.cpf, t.matricula, t.situacao, c.id, o.id,
       t.uf, t.tipo_aposentadoria, t.data_ingresso, t.data_aposentadoria, %s
  FROM stg t
  LEFT JOIN cargo c ON c.nome = t.cargo
  LEFT JOIN orgao o ON o.nome = t.orgao
"""

SQL_REGISTRAR = "INSERT INTO controle_importacao (arquivo, linhas) VALUES (%s, %s)"


def _gravar_lote(cur, lote: list[tuple], fonte: str) -> int:
    with cur.copy(SQL_COPY_STG) as copia:
        for registro in lote:
            copia.write_row(registro)
    cur.execute(SQL_CARGOS)
    cur.execute(SQL_ORGAOS)
    cur.execute(SQL_SERVIDORES, (fonte,))
    cur.execute("TRUNCATE stg")
    return len(lote)


def importar_arquivo(conn, nome_logico: str, abrir) -> int:
    cabecalho, leitor, texto = ler_csv(abrir)
    mapa = mapear_colunas(cabecalho)
    try:
        if "nome" not in mapa:
            if "cargo" in mapa:
                return importar_somente_cargos(conn, leitor, mapa, nome_logico)
            print(f"  ! {nome_logico}: sem colunas reconhecidas, ignorado. Cabeçalho: {cabecalho[:8]}")
            return 0

        print(f"  > {nome_logico}: colunas mapeadas {sorted(mapa)}")
        descartadas = 0

        def registros_validos():
            nonlocal descartadas
            for linha in leitor:
                registro = transformar_linha(linha, mapa, nome_logico)
                if registro is None:
                    descartadas += 1
                else:
                    yield registro

        total = 0
        fluxo = registros_validos()
        with conn.cursor() as cur:
            cur.execute(SQL_STAGING)
            while True:
                lote = list(islice(fluxo, LOTE))
                if not lote:
                    break
                total += _gravar_lote(cur, lote, nome_logico)
                if len(lote) == LOTE:
                    print(f"    ... {total} linhas")
            cur.execute(SQL_REGISTRAR, (nome_logico, total))
        conn.commit()
        print(f"  OK {nome_logico}: {total} importadas, {descartadas} descartadas (sem nome)")
        return total
    finally:
        texto.close()


def importar_somente_cargos(conn, leitor, mapa, nome_logico: str) -> int:
    pos = mapa["cargo"]
    candidatos = (limpar(linha[pos]) if pos < len(linha) else None for linha in leitor)
    nomes = {c[:300] for c in candidatos if c}
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO cargo (nome, nome_busca) VALUES (%s, %s) ON CONFLICT (nome) DO NOTHING",
            [(n, normalizar(n)) for n in nomes],
        )
        cur.execute(SQL_REGISTRAR, (nome_logico, len(nomes)))
    conn.commit()
    print(f"  OK {nome_logico}: {len(nomes)} cargos (tabela de carreiras/cargos)")
    return len(nomes)


# ----------------------------------------------------------------------------
# Amostra fictícia (só quando não existe nenhum CSV real)
# ----------------------------------------------------------------------------
PRENOMES = ["ANA", "MARIA", "JOSE", "JOAO", "ANTONIO", "FRANCISCO", "CARLOS", "PAULO", "PEDRO",
            "LUCAS", "LUIZ", "MARCOS", "LUIS", "GABRIEL", "RAFAEL", "DANIEL", "MARCELO", "BRUNO",
            "FERNANDA", "JULIANA", "PATRICIA", "ALINE", "SANDRA", "CAMILA", "AMANDA", "BRUNA",
            "JESSICA", "LETICIA", "JULIA", "LUCIANA", "VANESSA", "MARIANA", "GABRIELA", "VERA",
            "RAIMUNDO", "SEBASTIAO", "TEREZA", "RITA", "CLAUDIA", "ROBERTO"]
SOBRENOMES = ["SILVA", "SANTOS", "OLIVEIRA", "SOUZA", "RODRIGUES", "FERREIRA", "ALVES", "PEREIRA",
              "LIMA", "GOMES", "COSTA", "RIBEIRO", "MARTINS", "CARVALHO", "ALMEIDA", "LOPES",
              "SOARES", "FERNANDES", "VIEIRA", "BARBOSA", "ROCHA", "DIAS", "NASCIMENTO", "ANDRADE",
              "MOREIRA", "NUNES", "MARQUES", "MACHADO", "MENDES", "FREITAS", "CARDOSO", "RAMOS"]
CARGOS = ["PROFESSOR DO MAGISTERIO SUPERIOR", "TECNICO EM ASSUNTOS EDUCACIONAIS", "ANALISTA TRIBUTARIO",
          "AUDITOR FISCAL DA RECEITA FEDERAL", "AGENTE ADMINISTRATIVO", "MEDICO", "ENFERMEIRO",
          "ASSISTENTE EM ADMINISTRACAO", "ENGENHEIRO", "AGENTE DE POLICIA FEDERAL",
          "PESQUISADOR", "ANALISTA DE INFRAESTRUTURA", "TECNICO DO SEGURO SOCIAL",
          "ANALISTA DO SEGURO SOCIAL", "AUXILIAR DE ENFERMAGEM", "PROFESSOR ENS BASICO TECN TECNOLOGICO",
          "ADMINISTRADOR", "CONTADOR", "BIBLIOTECARIO-DOCUMENTALISTA", "ECONOMISTA"]
ORGAOS = ["MINISTERIO DA SAUDE", "MINISTERIO DA EDUCACAO", "INSTITUTO NACIONAL DO SEGURO SOCIAL",
          "UNIVERSIDADE FEDERAL DE MINAS GERAIS", "UNIVERSIDADE DE BRASILIA", "MINISTERIO DA FAZENDA",
          "DEPARTAMENTO DE POLICIA FEDERAL", "UNIVERSIDADE FEDERAL DO RIO DE JANEIRO",
          "INSTITUTO FEDERAL DE SAO PAULO", "FUNDACAO OSWALDO CRUZ", "MINISTERIO DA ECONOMIA",
          "UNIVERSIDADE FEDERAL DO PARANA", "INSTITUTO BRASILEIRO DE GEOGRAFIA E ESTATISTICA",
          "UNIVERSIDADE FEDERAL DA BAHIA", "MINISTERIO DA AGRICULTURA E PECUARIA"]
TIPOS_APOSENTADORIA = ["VOLUNTARIA", "COMPULSORIA", "INVALIDEZ PERMANENTE", "ESPECIAL"]


def gerar_amostra(quantidade: int = 20000):
    sorteio = random.Random(42)  # semente fixa: a amostra sai sempre igual
    siglas = sorted(UFS)
    for i in range(quantidade):
        nome = " ".join((
            sorteio.choice(PRENOMES), sorteio.choice(SOBRENOMES), sorteio.choice(SOBRENOMES),
        ))
        aposentado = sorteio.random() < 0.45
        ingresso = date(sorteio.randint(1975, 2018), sorteio.randint(1, 12), sorteio.randint(1, 28))
        data_apos = None
        if aposentado:
            ano = min(ingresso.year + sorteio.randint(25, 38), 2025)
            data_apos = date(ano, sorteio.randint(1, 12), sorteio.randint(1, 28))
        cargo = sorteio.choice(CARGOS)
        orgao = sorteio.choice(ORGAOS)
        cpf = f"***.{sorteio.randint(100, 999)}.{sorteio.randint(100, 999)}-**"
        uf = sorteio.choice(siglas)
        tipo = sorteio.choice(TIPOS_APOSENTADORIA) if aposentado else None
        yield (
            nome, nome, cpf, f"{1000000 + i}",
            "APOSENTADO" if aposentado else "ATIVO",
            cargo, cargo, orgao, orgao, uf,
            tipo, ingresso, data_apos,
        )


def importar_amostra(conn) -> None:
    print(f"  > Nenhum CSV encontrado: gerando amostra FICTÍCIA ({FONTE_AMOSTRA}).")
    with conn.cursor() as cur:
        cur.execute(SQL_STAGING)
        total = _gravar_lote(cur, list(gerar_amostra()), FONTE_AMOSTRA)
        cur.execute(SQL_REGISTRAR, (FONTE_AMOSTRA, total))
    conn.commit()
    print(f"  OK amostra fictícia: {total} registros")


def listar_dumps_sql(pasta: Path) -> list[Path]:
    """Arquivos .sql da pasta de dados (dumps prontos para restaurar)."""
    if not pasta.exists():
        return []
    return sorted(arq for arq in pasta.rglob("*.sql") if arq.is_file())


def importar_dump_sql(conn, caminho: Path) -> int:
    """Roda um script .sql de carga e registra o arquivo em controle_importacao."""
    conteudo = caminho.read_bytes()
    codificacao = detectar_codificacao(
        conteudo[:TAMANHO_AMOSTRA_BYTES], truncada=len(conteudo) > TAMANHO_AMOSTRA_BYTES
    )
    with conn.cursor() as cur:
        cur.execute(conteudo.decode(codificacao, errors="replace"))
        cur.execute(
            "INSERT INTO controle_importacao (arquivo, linhas) VALUES (%s, %s) "
            "ON CONFLICT (arquivo) DO NOTHING",
            (caminho.name, 1),
        )
    conn.commit()
    print(f"  OK dump SQL importado: {caminho.name}")
    return 1


# ----------------------------------------------------------------------------
def _descartar_amostra(conn) -> None:
    print("  > Arquivos oficiais encontrados: substituindo amostra fictícia pelos dados reais.")
    conn.execute("DELETE FROM servidor WHERE fonte = %s", (FONTE_AMOSTRA,))
    conn.execute("DELETE FROM controle_importacao WHERE arquivo = %s", (FONTE_AMOSTRA,))
    conn.execute("DELETE FROM cargo c WHERE NOT EXISTS (SELECT 1 FROM servidor s WHERE s.cargo_id = c.id)")
    conn.execute("DELETE FROM orgao o WHERE NOT EXISTS (SELECT 1 FROM servidor s WHERE s.orgao_id = o.id)")
    conn.commit()


def main(pasta: str = PASTA_PADRAO) -> None:
    import psycopg  # importação tardia: as funções puras rodam nos testes sem psycopg

    from app import config

    t0 = time.time()
    raiz = Path(pasta)
    fontes = list(listar_fontes(raiz)) if raiz.exists() else []
    dumps = listar_dumps_sql(raiz)

    # Sem CSV/SQL externo em /dados, usa o pacote oficial do Portal da Transparência que
    # acompanha o backend (dados_oficiais/), garantindo dados reais no Render + Neon
    if not fontes and not dumps and PASTA_OFICIAL_EMBUTIDA.exists():
        fontes = list(listar_fontes(PASTA_OFICIAL_EMBUTIDA))
        if fontes:
            print(f"[ETL] usando base oficial do governo em {PASTA_OFICIAL_EMBUTIDA}: {len(fontes)} CSV(s).")
    else:
        print(f"[ETL] pasta {raiz}: {len(fontes)} CSV(s) e {len(dumps)} SQL(s) encontrado(s).")

    opcoes = dict(prepare_threshold=None) if config.usa_pooler_externo() else dict()
    with psycopg.connect(config.conninfo(admin=True), **opcoes) as conn:
        feitos = {linha[0] for linha in conn.execute("SELECT arquivo FROM controle_importacao")}
        conn.commit()

        if (fontes or dumps) and FONTE_AMOSTRA in feitos:
            _descartar_amostra(conn)

        novos = 0
        for sql_path in dumps:
            if sql_path.name in feitos:
                print(f"  = {sql_path.name}: já importado, pulando.")
                continue
            try:
                novos += importar_dump_sql(conn, sql_path)
            except Exception as erro:
                conn.rollback()
                print(f"  ! ERRO no dump {sql_path.name}: {type(erro).__name__}: {erro}")

        for nome_logico, abrir in fontes:
            if nome_logico in feitos:
                print(f"  = {nome_logico}: já importado, pulando.")
                continue
            try:
                novos += importar_arquivo(conn, nome_logico, abrir)
            except Exception as erro:  # um arquivo defeituoso não interrompe os demais
                conn.rollback()
                print(f"  ! ERRO em {nome_logico}: {type(erro).__name__}: {erro}")

        ha_dados = conn.execute("SELECT EXISTS(SELECT 1 FROM servidor LIMIT 1)").fetchone()[0]
        conn.commit()

        if not (fontes or dumps or ha_dados) and FONTE_AMOSTRA not in feitos:
            importar_amostra(conn)
            novos += 1

        if novos:
            print("  > ANALYZE (atualiza estatísticas do planejador)...")
            conn.autocommit = True
            conn.execute("ANALYZE")

    print(f"[ETL] concluído em {time.time() - t0:.1f}s.")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else PASTA_PADRAO)
