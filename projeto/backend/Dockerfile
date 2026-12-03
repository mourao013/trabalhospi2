FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Cria diretório /dados gravável (evita erro de permissão em bind mounts ou docker cp)
# e remove finais de linha CRLF caso o repositório tenha sido clonado no Windows (ERR-004).
RUN mkdir -p /dados \
    && sed -i 's/\r$//' /app/entrypoint.sh \
    && chmod +x /app/entrypoint.sh \
    && useradd --create-home --uid 1000 appuser \
    && chown -R appuser:appuser /app /dados

USER appuser

EXPOSE 5000

ENTRYPOINT ["/app/entrypoint.sh"]
