"""Aguarda o PostgreSQL aceitar conexões (compatível com Docker Compose e Neon Cloud)."""
import sys
import time

import psycopg

from app import config

kwargs_conn = {"prepare_threshold": None} if config.usa_pooler_externo() else {}

for tentativa in range(1, 31):
    try:
        with psycopg.connect(config.conninfo(admin=True), **kwargs_conn) as conn:
            conn.execute("SELECT 1")
        print(f"[esperar_banco] banco pronto (tentativa {tentativa}).")
        sys.exit(0)
    except psycopg.OperationalError as exc:
        print(f"[esperar_banco] tentativa {tentativa}/30: {str(exc).strip()[:140]}")
        time.sleep(2)

print("[esperar_banco] banco não respondeu dentro do tempo limite.")
sys.exit(1)
