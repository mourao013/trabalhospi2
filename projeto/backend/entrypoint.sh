#!/bin/sh
# 1) espera o PostgreSQL  2) garante o schema  3) importa dados (ETL)  4) sobe o Gunicorn
set -e

echo "[backend] aguardando banco de dados..."
python -m etl.esperar_banco

echo "[backend] verificando tabelas e indices (schema)..."
python -m etl.garantir_schema

if [ "${PULAR_ETL:-0}" != "1" ]; then
    echo "[backend] executando ETL (importacao dos dados)..."
    python -m etl.importar
fi

echo "[backend] iniciando Gunicorn na porta ${PORT:-5000}..."
exec gunicorn -c gunicorn.conf.py "app:create_app()"
