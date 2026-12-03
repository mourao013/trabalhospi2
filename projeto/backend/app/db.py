"""Pool de conexões com o PostgreSQL (um pool por worker do Gunicorn).

Compatível tanto com o contêiner PostgreSQL local (Docker Compose) quanto com o
PostgreSQL serverless do Neon via DATABASE_URL (incluindo endpoints -pooler/PgBouncer).
"""
import threading

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from . import config

_pool: ConnectionPool | None = None
_lock = threading.Lock()


def obter_pool() -> ConnectionPool:
    """Cria o pool de forma preguiçosa, já dentro do worker (após o fork)."""
    global _pool
    if _pool is None:
        with _lock:
            if _pool is None:
                kwargs_conn: dict = {"row_factory": dict_row, "autocommit": False}
                if config.usa_pooler_externo():
                    # Desativa prepared statements no servidor para compatibilidade total
                    # com o PgBouncer em modo transação (-pooler) do Neon (ERR-019).
                    kwargs_conn["prepare_threshold"] = None

                _pool = ConnectionPool(
                    conninfo=config.conninfo(admin=False),
                    min_size=0 if config.MODO_NUVEM else 1,
                    max_size=config.DB_POOL_MAX,
                    timeout=config.DB_POOL_TIMEOUT,
                    max_idle=300,  # libera conexões ociosas para permitir scale-to-zero no Neon
                    kwargs=kwargs_conn,
                    # testa a conexão antes de entregar (banco/Neon pode ter hibernado)
                    check=ConnectionPool.check_connection,
                    open=True,
                )
    return _pool
