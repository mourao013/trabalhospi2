"""Bloqueia até o PostgreSQL aceitar conexões (serve para Docker Compose e para o Neon)."""
import sys
import time

import psycopg

from app import config

TENTATIVAS = 30
INTERVALO_S = 2


def _opcoes_conexao() -> dict:
    # o pooler externo (PgBouncer) não aceita prepared statements
    return dict(prepare_threshold=None) if config.usa_pooler_externo() else dict()


def aguardar() -> bool:
    opcoes = _opcoes_conexao()
    for n in range(1, TENTATIVAS + 1):
        try:
            with psycopg.connect(config.conninfo(admin=True), **opcoes) as conn:
                conn.execute("SELECT 1")
        except psycopg.OperationalError as erro:
            motivo = str(erro).strip()[:140]
            print(f"[esperar_banco] tentativa {n}/{TENTATIVAS}: {motivo}")
            time.sleep(INTERVALO_S)
        else:
            print(f"[esperar_banco] banco pronto (tentativa {n}).")
            return True
    return False


if __name__ == "__main__":
    if aguardar():
        sys.exit(0)
    print("[esperar_banco] banco não respondeu dentro do tempo limite.")
    sys.exit(1)
