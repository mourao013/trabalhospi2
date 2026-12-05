# Sistema de Consulta de Servidores do Poder Executivo Federal — Deploy Render + Neon

Aplicação Full Stack para consulta otimizada de servidores **Ativos** e **Aposentados** do Poder Executivo Federal (`dados.gov.br`), publicada em nuvem no **Render** (`https://render.com`) integrada ao banco de dados **PostgreSQL no Neon** (`https://neon.com`) via variável de ambiente `DATABASE_URL`.

---

## Identificação do Aluno (Trabalho Individual — 4º Bimestre)

- **Aluno**: João Vitor Pereira
- **Matrícula**: `171077`
- **Repositório GitHub (branch de deploy)**: `https://github.com/mourao013/trabalhospi2/tree/deploy-joao`
- **Aplicação no Render**: `https://servidores-federais.onrender.com`

> Esta branch contém apenas o que é específico do deploy individual de João Vitor. O código-base e as correções de bugs ficam na `main` do repositório do grupo.

---

## Estrutura do Projeto

```text
projeto/
├── docker-compose.yml          # Orquestração local dos 3 contêineres (db-server, backend, frontend)
├── .env.example                # Modelo das variáveis de ambiente (sem credenciais reais)
├── db/                         # Contêiner db-server + Scripts SQL
│   ├── Dockerfile
│   ├── neon_schema.sql         # Script SQL idempotente pronto para o SQL Editor do Neon
│   ├── init/
│   │   ├── 01_schema.sql       # Tabelas normalizadas + Índices B-Tree e GIN (trigramas)
│   │   └── 02_usuario_api.sh   # Role somente-leitura (api_leitura) no Docker local
│   └── dados/                  # Pasta para arquivos .csv, .zip ou .sql do banco
├── backend/                    # Contêiner publicado no Render (Python 3.12 + Flask + Gunicorn)
│   ├── Dockerfile              # Usado tanto no Docker Compose quanto no deploy do Render
│   ├── entrypoint.sh           # Espera banco -> verifica schema -> roda ETL -> inicia Gunicorn
│   ├── gunicorn.conf.py        # Escuta em 0.0.0.0:${PORT:-5000} (multi-thread gthread)
│   ├── requirements.txt
│   ├── site/                   # Interface Web servida pelo backend no deploy unificado (Render)
│   ├── app/                    # API REST (/api/servidores, DATABASE_URL Neon SSL, proteção)
│   ├── etl/                    # Importador automático CSV/ZIP/SQL -> PostgreSQL (COPY)
│   ├── scripts/
│   │   └── teste_sobrecarga.py # Teste de estresse paralelo na API
│   └── tests/                  # Suíte de testes unitários (validação, ETL, API e deploy cloud)
├── frontend/                   # Contêiner Nginx para execução em 3 contêineres (Docker Compose)
└── desktop/                    # Aplicação Desktop nativa sem Docker (Python/Tkinter)
```

---

## Deploy em Nuvem — Render + Neon PostgreSQL

1. **Banco de Dados no Neon (`https://neon.com`)**:
   - Crie um projeto PostgreSQL no Neon, abra o **SQL Editor** e execute o conteúdo de [`projeto/db/neon_schema.sql`](projeto/db/neon_schema.sql) para inicializar a extensão `pg_trgm`, as tabelas (`uf`, `cargo`, `orgao`, `servidor`, `controle_importacao`), os índices e a view `vw_servidor`.
   - Copie a string de conexão (`postgresql://...?sslmode=require`) no botão **Connect** do Neon.
2. **Aplicação Web + API no Render (`https://render.com`)**:
   - Crie um novo **Web Service** conectado a este repositório GitHub:
     - **Language / Runtime**: `Docker`
     - **Root Directory**: `projeto/backend`
     - **Dockerfile Path**: `Dockerfile`
   - Em **Environment Variables**, adicione a variável **`DATABASE_URL`** com a string de conexão do Neon *(mantendo a credencial exclusivamente no painel do Render, fora do repositório)*.
   - Ao iniciar, o `entrypoint.sh` valida o schema no Neon, popula automaticamente a base inicial caso esteja vazia e sobe o Gunicorn na porta `$PORT` servindo a Interface Web em `/` e a API JSON em `/api/...`.

---

## Deploy individual de João Vitor (Render + Neon)

- **Aplicação**: https://servidores-federais.onrender.com (estado: `/api/saude`, com `"dados_ficticios": false`)
- **Banco**: projeto `servidores` no Neon (PostgreSQL 18, plano gratuito); schema criado pelo SQL Editor.
- **Render**: Web Service Docker, `Dockerfile Path = projeto/backend/Dockerfile`, `Docker Build Context Directory = projeto/backend`, health check `/api/saude`, plano Free.

Variáveis de ambiente no Render (valores sensíveis omitidos):

| Variável | Valor | Para quê |
| :--- | :--- | :--- |
| `DATABASE_URL` | *(string do Neon)* | ETL e espera do banco na subida (papel do projeto) |
| `DATABASE_URL_LEITURA` | *(string do papel `api_leitura`)* | Conexão **somente leitura** usada pela API |
| `PULAR_ETL` | `1` | Não importar dados a cada deploy (a carga já foi feita) |
| `GUNICORN_WORKERS` | `2` | Cabe nos 512 MB do plano gratuito |
| `MAX_BUSCAS_SIMULTANEAS` | `6` | Menor que as 8 threads, para o semáforo atuar |

### Dados reais

A carga foi feita uma única vez, do computador local, apontando o ETL para o Neon, com os arquivos SIAPE de setembro/2026 (servidores ativos e aposentados), limitados a 300.000 registros de cada pela variável `LIMITE_LINHAS` (plano gratuito). O banco guarda apenas o CPF mascarado.

```powershell
$env:DATABASE_URL  = "<string do Neon>"
$env:PASTA_DADOS   = "C:\caminho\dados_etl"   # somente os 2 CSVs
$env:LIMITE_LINHAS = "300000"
py -m etl.importar
```

### Papel somente leitura

```sql
CREATE ROLE api_leitura LOGIN PASSWORD '<senha forte>';
GRANT USAGE ON SCHEMA public TO api_leitura;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO api_leitura;
ALTER ROLE api_leitura SET statement_timeout = '5s';
```

Verificação no SQL Editor: `has_table_privilege('api_leitura','servidor', ...)` retornou `true` para SELECT e `false` para DELETE e UPDATE; e `pg_stat_activity` mostrou as conexões da aplicação (`application_name = api`) feitas pelo usuário `api_leitura`.

### O que esta branch acrescenta à `main`

- `app/config.py`: `DATABASE_URL_LEITURA` (API somente leitura) e `MAX_BUSCAS_SIMULTANEAS` padrão 6.
- `app/protecao.py`: o limitador lê o IP real em `X-Forwarded-For` (atrás do proxy do Render todos chegavam com o mesmo IP).
- `etl/importar.py`: variável opcional `LIMITE_LINHAS`.
- `tests/test_deploy_config.py`: testes do papel somente leitura e do semáforo.

### Limitações

- Aposentados não têm UF na origem, e parte dos ativos também não informa; o filtro por UF só encontra registros com esse campo.
- No plano Free do Render o serviço hiberna após 15 minutos sem acesso; o primeiro acesso depois disso leva cerca de 1 minuto.

---

## Como Executar Localmente (Docker Compose)

> **Importante**: Evite clonar ou rodar o Docker de dentro de unidades virtuais sincronizadas (como `G:\Meu Drive` ou OneDrive), pois o Docker Desktop pode bloquear o *bind mount* da pasta de dados. Prefira uma pasta local como `C:\projetos\trabalhospi2`.

```bash
cd projeto
docker compose up --build
```

### Como Importar um Arquivo `.csv`, `.zip` ou `.sql` no Docker

```bash
# Opção A — Antes de subir (ou zerando volume antigo):
docker compose down -v
docker compose up --build

# Opção B — Com os contêineres já em execução (sem depender de pasta compartilhada do SO):
docker cp caminho/do/arquivo.csv backend:/dados/
docker exec backend python -m etl.importar
```

---

## Como Executar os Testes Automatizados

```bash
cd projeto/backend
python -m unittest discover -s tests -v
```
