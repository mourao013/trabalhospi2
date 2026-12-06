# Sistema de Consulta de Servidores do Poder Executivo Federal — Deploy Render + Neon

Aplicação Full Stack para consulta otimizada de servidores **Ativos** e **Aposentados** do Poder Executivo Federal (`dados.gov.br`), publicada em nuvem no **Render** (`https://render.com`) integrada ao banco de dados **PostgreSQL no Neon** (`https://neon.com`) via variável de ambiente `DATABASE_URL`.

---

## Identificação do Aluno (Trabalho Individual — 4º Bimestre)

- **Aluno**: Pedro Santos
- **Matrícula**: `169618`
- **Repositório GitHub**: `https://github.com/mourao013/trabalhospi2`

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

## Deploy em Nuvem

**Objetivo:**
Individualmente o aluno deve compreender e praticar as etapas básicas de deploy de uma aplicação web,
publicando o projeto desenvolvido anteriormente na disciplina no Render (https://render.com) e
configurando sua integração com um banco de dados PostgreSQL hospedado no Neon (https://neon.com).
Ademais, não serão aceitas outras plataformas de deployment.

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
