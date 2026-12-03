"""Configuração do Gunicorn (servidor WSGI).

Modelo: workers (processos) x threads (gthread) -> várias requisições em paralelo.
Compatível com Docker Compose local (porta 5000) e Render Cloud (variável $PORT).
"""
import multiprocessing
import os

# Render injeta automaticamente a variável PORT (ex.: 10000); localmente usa 5000.
porta = os.getenv("PORT", "5000")
bind = f"0.0.0.0:{porta}"

# gthread = cada worker atende várias requisições em threads (multi-threading)
worker_class = "gthread"
em_nuvem = bool(os.getenv("RENDER") or os.getenv("DATABASE_URL"))
padrao_workers = 2 if em_nuvem else min(multiprocessing.cpu_count() * 2 + 1, 4)
workers = int(os.getenv("GUNICORN_WORKERS", padrao_workers))
threads = int(os.getenv("GUNICORN_THREADS", 8))

# Fila de conexões aguardando aceite no socket. Acima disso o SO recusa.
backlog = int(os.getenv("GUNICORN_BACKLOG", 256))

# Worker travado por mais de 30 s é morto e recriado pelo master.
timeout = int(os.getenv("GUNICORN_TIMEOUT", 30))
graceful_timeout = 10
keepalive = 5

# Recicla workers periodicamente (evita vazamento de memória a longo prazo).
max_requests = 2000
max_requests_jitter = 200

# Rejeita requisições com URL gigante (strings inválidas / ataques).
limit_request_line = 2048
limit_request_fields = 50

# NÃO usar preload_app: o pool de conexões deve ser criado depois do fork,
# em cada worker (ver REGISTRO_DE_ERROS.md, ERR-007).
preload_app = False

accesslog = "-"
errorlog = "-"
loglevel = os.getenv("GUNICORN_LOGLEVEL", "info")
