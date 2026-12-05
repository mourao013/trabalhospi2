"""Configurações lidas de variáveis de ambiente (Docker Compose ou Render + Neon)."""
import os
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def _int(nome: str, padrao: int) -> int:
    try:
        return int(os.getenv(nome, padrao))
    except ValueError:
        return padrao


# Conexão em nuvem (Render -> Neon PostgreSQL via variável DATABASE_URL)
DATABASE_URL = (os.getenv("DATABASE_URL") or "").strip()
# Papel SOMENTE LEITURA do Neon (api_leitura), usado pela API quando definido.
# A DATABASE_URL (papel do projeto) fica para o ETL e a espera do banco na subida.
DATABASE_URL_LEITURA = (os.getenv("DATABASE_URL_LEITURA") or "").strip()
MODO_NUVEM = bool(DATABASE_URL or os.getenv("RENDER"))

# Fallback local para Docker Compose (contêiner db-server)
DB_HOST = os.getenv("DB_HOST", "db")
DB_PORT = _int("DB_PORT", 5432)
DB_NAME = os.getenv("DB_NAME", "servidores")

# Usuário SOMENTE LEITURA usado pela API no Docker local
API_DB_USER = os.getenv("API_DB_USER", "api_leitura")
API_DB_PASSWORD = os.getenv("API_DB_PASSWORD", "leitura123")

# Usuário administrador (usado apenas pelo ETL no Docker local)
ADMIN_DB_USER = os.getenv("POSTGRES_USER", "postgres")
ADMIN_DB_PASSWORD = os.getenv("POSTGRES_PASSWORD", "postgres")

# Tamanho do pool de conexões POR WORKER (menor em ambiente cloud serverless)
DB_POOL_MAX = _int("DB_POOL_MAX", 4 if MODO_NUVEM else 8)
# Tempo máximo esperando uma conexão livre no pool (s) — maior na nuvem para cold start do Neon
DB_POOL_TIMEOUT = _int("DB_POOL_TIMEOUT", 15 if MODO_NUVEM else 5)

# Tempo máximo de uma busca no banco (ms) -> acima disso retorna 504
BUSCA_TIMEOUT_MS = _int("BUSCA_TIMEOUT_MS", 8000 if MODO_NUVEM else 5000)

# Paginação
POR_PAGINA_PADRAO = _int("POR_PAGINA_PADRAO", 20)
POR_PAGINA_MAX = _int("POR_PAGINA_MAX", 100)
# Teto de registros contados/paginados numa busca ampla (evita COUNT(*) caro)
MAX_RESULTADOS = _int("MAX_RESULTADOS", 10000)
# Limite máximo da busca por similaridade
SIMILAR_LIMIT_MAX = _int("SIMILAR_LIMIT_MAX", 100)

# Proteção contra sobrecarga
RATE_LIMIT_REQUISICOES = _int("RATE_LIMIT_REQUISICOES", 120)   # por IP...
RATE_LIMIT_JANELA_S = _int("RATE_LIMIT_JANELA_S", 60)          # ...nesta janela
MAX_BUSCAS_SIMULTANEAS = _int("MAX_BUSCAS_SIMULTANEAS", 6)     # por worker (< threads, para o semáforo atuar)
ESPERA_VAGA_S = float(os.getenv("ESPERA_VAGA_S", "2"))          # espera por vaga


def normalizar_database_url(url: str, app_name: str = "api") -> str:
    """Normaliza DATABASE_URL (ex.: Neon) garantindo postgresql://, sslmode e connect_timeout."""
    limpa = url.strip()
    # Extrai diretamente a URI caso tenha sido colado "psql 'postgresql://...'" ou "DATABASE_URL=..." (ERR-020)
    achado = re.search(r"(postgres(?:ql)?://[^\s'\"]+)", limpa, flags=re.IGNORECASE)
    if achado:
        limpa = achado.group(1)
    else:
        if limpa.lower().startswith("psql "):
            limpa = limpa[5:].strip()
        limpa = limpa.strip('"').strip("'").strip()

    if limpa.startswith("postgres://"):
        limpa = "postgresql://" + limpa[len("postgres://"):]

    partes = urlsplit(limpa)
    params = dict(parse_qsl(partes.query, keep_blank_values=True))

    # Bancos gerenciados como Neon exigem TLS (sslmode=require)
    if "sslmode" not in params and partes.hostname not in ("localhost", "127.0.0.1", "db"):
        params["sslmode"] = "require"
    params.setdefault("connect_timeout", "15")
    params.setdefault("application_name", app_name)

    nova_query = urlencode(params)
    return urlunsplit((partes.scheme, partes.netloc, partes.path, nova_query, partes.fragment))


def usa_pooler_externo() -> bool:
    """Detecta se DATABASE_URL aponta para PgBouncer/Pooler (ex.: '-pooler' do Neon)."""
    return bool(DATABASE_URL)


def conninfo(admin: bool = False) -> str:
    app_name = "etl" if admin else "api"
    if not admin and DATABASE_URL_LEITURA:
        return normalizar_database_url(DATABASE_URL_LEITURA, app_name=app_name)
    if DATABASE_URL:
        return normalizar_database_url(DATABASE_URL, app_name=app_name)

    usuario = ADMIN_DB_USER if admin else API_DB_USER
    senha = ADMIN_DB_PASSWORD if admin else API_DB_PASSWORD
    return (
        f"host={DB_HOST} port={DB_PORT} dbname={DB_NAME} "
        f"user={usuario} password={senha} connect_timeout=5 "
        f"application_name={app_name}"
    )
