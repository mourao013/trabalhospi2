# Deploy da aplicação no Render com PostgreSQL no Neon
 
Trabalho prático de Deploy — 4º bimestre · Aluno: **Pedro Santos** · Matrícula: **169618**
 
| Dados da entrega | |
| :--- | :--- |
| Link público da aplicação (Render) | https://trabalhospi2-uw0a.onrender.com |
| Repositório GitHub (acesso para o professor) | `https://github.com/mourao013/trabalhospi2/tree/deploy-pedro` |
| Banco de dados | PostgreSQL no Neon (credenciais omitidas neste documento) |
| Prazo / sistema online até | 07/12/2026 / 11/12/2026 |
 
---
 
## 1. Visão geral
 
A aplicação (API Flask + interface Web para consulta de servidores do Poder Executivo Federal) é executada em um **Web Service Docker no Render**, construído a partir do `Dockerfile` do backend. Os dados ficam em um **PostgreSQL no Neon**. A ligação entre os dois é feita pela variável de ambiente `DATABASE_URL`, definida apenas no painel do Render, de forma que nenhuma credencial fica no repositório.
 
```text
Navegador --HTTPS--> Render (Docker: Flask + Gunicorn, serve API e interface)
                          |  DATABASE_URL (TLS, sslmode=require)
                          v
                     Neon PostgreSQL (endpoint -pooler / PgBouncer)
```
 
## 2. Passo a passo
 
### Passo 1 — Preparar o repositório no GitHub
- Reaproveitar o repositório do projeto da disciplina, já com as correções de erros anteriores registradas em `REGISTRO_DE_ERROS.md`.
- Confirmar que o `.gitignore` bloqueia `.env` e `.env.*` (somente `.env.example`, com placeholders, é versionado).
- Enviar o código (`git add . && git commit && git push`).
- Dar acesso ao professor: *Settings → Collaborators → Add people*.
 
### Passo 2 — Criar o banco PostgreSQL no Neon
- Acessar `console.neon.tech`, entrar com a conta e clicar em *New Project*.
- Informar o nome do projeto, escolher a versão do PostgreSQL (16) e uma região; criar o projeto. O Neon já cria um banco e uma role padrão.
 
### Passo 3 — Inicializar as tabelas
- No projeto do Neon, abrir *SQL Editor*.
- Colar todo o conteúdo do arquivo `projeto/db/neon_schema.sql` e clicar em *Run*.
- O script habilita a extensão `pg_trgm`; cria as tabelas `uf`, `cargo`, `orgao`, `servidor` e `controle_importacao`; cria os índices B-Tree e GIN e a view `vw_servidor`; e carrega as 27 UFs.
- A última consulta do script lista as tabelas e a view criadas (conferência). O script é idempotente e pode ser executado novamente.
 
### Passo 4 — Copiar a string de conexão (sem expô-la)
- No painel do Neon, clicar em *Connect* e copiar **somente a URI** de conexão (com endpoint `-pooler`).
- Formato esperado (valores fictícios):
 
```text
postgresql://USUARIO:SENHA@ENDPOINT-pooler.REGIAO.aws.neon.tech/BANCO?sslmode=require
```
 
### Passo 5 — Criar o Web Service no Render
- Em `render.com`: *New → Web Service* e conectar o repositório do GitHub.
- Configurar: **Runtime** = Docker · **Root Directory** = `projeto/backend` · **Dockerfile Path** = `./Dockerfile` · **Instance Type** = Free · **Health Check Path** = `/api/saude`.
 
### Passo 6 — Configurar a variável DATABASE_URL (integração com o Neon)
- Na aba *Environment* do serviço, criar a variável `DATABASE_URL` e colar a URI copiada no passo 4.
- Opcionais para o plano gratuito: `GUNICORN_WORKERS=2`, `GUNICORN_THREADS=8`, `DB_POOL_MAX=4`.
- O valor é digitado apenas no painel do Render e nunca aparece no repositório.
 
### Passo 7 — Publicar e acompanhar o primeiro boot
- Clicar em *Create Web Service* (ou *Manual Deploy → Deploy latest commit*) e acompanhar a aba *Logs*.
- O `entrypoint.sh` executa em sequência: (1) `etl.esperar_banco` aguarda o Neon responder; (2) `etl.garantir_schema` confere tabelas e índices; (3) `etl.importar` carrega o pacote oficial embutido em `backend/dados_oficiais/` (cerca de 80.000 servidores); (4) o Gunicorn inicia em `0.0.0.0:$PORT`.
- A tabela `controle_importacao` impede reimportar os mesmos arquivos nos boots seguintes.
 
### Passo 8 — Verificar a integração
- Abrir `https://<servico>.onrender.com/api/saude`: deve retornar `"status":"ok"` e a contagem estimada de servidores.
- Abrir a raiz do site (interface Web) e fazer uma busca; testar também `/api/servidores?uf=DF`.
- No Neon, em *Tables*, conferir que `servidor`, `cargo` e `orgao` possuem linhas.
 
## 3. Como o código realiza a integração
 
| Arquivo | Função |
| :--- | :--- |
| `backend/app/config.py` | Lê `DATABASE_URL`; troca `postgres://` por `postgresql://`, remove prefixo `psql`/aspas e garante `sslmode=require` e `connect_timeout=15`. |
| `backend/app/db.py` | Pool de conexões criado após o fork do Gunicorn; `prepare_threshold=None` (compatível com o PgBouncer do endpoint -pooler) e `min_size=0` (permite o scale-to-zero do Neon). |
| `backend/etl/*` | Espera o banco (cold start), garante o schema e importa os dados com COPY. |
| `backend/gunicorn.conf.py` | `bind = 0.0.0.0:$PORT`, porta injetada pelo Render. |
| `backend/Dockerfile` | Instala dependências, normaliza o entrypoint (remove CRLF) e executa como usuário não-root. |
 
## 4. Segurança das credenciais
 
- A senha do banco existe somente nos painéis do Neon e do Render (variável `DATABASE_URL`).
- `.env` está no `.gitignore`; `.env.example` contém apenas placeholders.
- Este documento e o README não contêm usuário, senha nem host reais.
- Em caso de vazamento: *Reset password* da role no Neon e atualização de `DATABASE_URL` no Render.
 
## 5. Problemas encontrados e soluções
 
| Sintoma | Causa | Solução |
| :--- | :--- | :--- |
| `prepared statement "_pg3_0" already exists` | PgBouncer em modo transação (-pooler) | `prepare_threshold=None` (ERR-019) |
| Porta não detectada no Render | Porta fixa no Gunicorn | Usar `$PORT` (ERR-018) |
| `exec /app/entrypoint.sh: no such file` | Final de linha CRLF (Windows) | `sed` no Dockerfile + `.gitattributes` (ERR-004) |
| Timeout na primeira chamada | Cold start do Render/Neon | Aguardar e recarregar |
 
## 6. Manutenção até 11/12/2026
 
- No plano gratuito o Render hiberna o serviço após cerca de 15 minutos sem acessos; a primeira requisição depois disso pode levar cerca de 1 minuto.
- O Neon também suspende o banco por inatividade; o pool reconecta automaticamente.
- Não apagar nem suspender o Web Service nem o projeto do Neon até a data indicada.
 
