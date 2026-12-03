"""Fábrica da aplicação Flask (chamada pelo Gunicorn: "app:create_app()").

Suporta dois modos de operação:
  1) Docker Compose (3 contêineres): Nginx serve o front-end e encaminha /api ao Gunicorn.
  2) Deploy Cloud no Render (contêiner único via backend/Dockerfile): o próprio Gunicorn/Flask
     serve a interface web integrada em '/' (/css, /js) e os endpoints JSON em '/api/...'.
"""
import logging
from pathlib import Path

import psycopg
from flask import Flask, jsonify, request, send_from_directory
from psycopg_pool import PoolTimeout
from werkzeug.exceptions import HTTPException

from .rotas import api
from .validacao import ErroValidacao

log = logging.getLogger("api")

# Procura os arquivos estáticos da interface web em backend/site (Render) ou ../frontend/site (local)
_BASE_BACKEND = Path(__file__).resolve().parent.parent
_CANDIDATOS_SITE = [
    _BASE_BACKEND / "site",
    _BASE_BACKEND.parent / "frontend" / "site",
]
PASTA_SITE = next((p for p in _CANDIDATOS_SITE if (p / "index.html").is_file()), None)


def _erro(codigo: str, mensagem: str, status: int, **extra):
    corpo = {"sucesso": False, "erro": {"codigo": codigo, "mensagem": mensagem, "status": status, **extra}}
    return jsonify(corpo), status


def _info_api():
    return jsonify({
        "api": "Servidores do Poder Executivo Federal",
        "status": "online",
        "endpoints": [
            "GET /api/servidores?nome=&similar=&limit=&cargo=&uf=&orgao=&situacao=&pagina=&por_pagina=",
            "GET /api/servidores/<id>",
            "GET /api/cargos?q=",
            "GET /api/orgaos?q=",
            "GET /api/ufs",
            "GET /api/saude",
        ],
    })


def create_app() -> Flask:
    app = Flask(__name__)
    app.json.ensure_ascii = False   # acentos legíveis no JSON
    app.json.sort_keys = False
    app.register_blueprint(api)

    @app.get("/api")
    def indice_api():
        return _info_api()

    @app.get("/")
    @app.get("/index.html")
    def raiz():
        # Se a pasta da interface web estiver presente (ex.: deploy no Render), entrega o front-end;
        # caso o cliente peça explicitamente apenas application/json, entrega o catálogo JSON.
        aceita = request.headers.get("Accept", "")
        somente_json = "application/json" in aceita and "text/html" not in aceita and "*/*" not in aceita
        if PASTA_SITE is not None and not somente_json:
            return send_from_directory(PASTA_SITE, "index.html")
        return _info_api()

    @app.get("/css/<path:arquivo>")
    def servir_css(arquivo: str):
        if PASTA_SITE is None:
            return _erro("ROTA_INEXISTENTE", f"A rota '{request.path}' não existe.", 404)
        return send_from_directory(PASTA_SITE / "css", arquivo)

    @app.get("/js/<path:arquivo>")
    def servir_js(arquivo: str):
        if PASTA_SITE is None:
            return _erro("ROTA_INEXISTENTE", f"A rota '{request.path}' não existe.", 404)
        return send_from_directory(PASTA_SITE / "js", arquivo)

    @app.after_request
    def cabecalhos(resp):
        # CORS liberado para leitura (app desktop / testes no navegador)
        resp.headers["Access-Control-Allow-Origin"] = "*"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    @app.errorhandler(ErroValidacao)
    def erro_validacao(e: ErroValidacao):
        extra = {"campo": e.campo} if e.campo else {}
        resp, status = _erro(e.codigo, e.mensagem, e.status, **extra)
        if getattr(e, "retry_after", None):
            resp.headers["Retry-After"] = str(e.retry_after)
        return resp, status

    @app.errorhandler(psycopg.errors.QueryCanceled)
    def erro_timeout(_e):
        return _erro("TEMPO_EXCEDIDO",
                     "A busca excedeu o tempo limite. Use filtros mais específicos.", 504)

    @app.errorhandler(PoolTimeout)
    def erro_pool(_e):
        return _erro("SERVIDOR_OCUPADO", "Todas as conexões com o banco estão ocupadas. Tente novamente.", 503)

    @app.errorhandler(psycopg.OperationalError)
    def erro_banco(e):
        log.error("Banco indisponível: %s", e)
        return _erro("BANCO_INDISPONIVEL", "Banco de dados indisponível no momento.", 503)

    @app.errorhandler(HTTPException)
    def erro_http(e: HTTPException):
        mensagens = {
            404: ("ROTA_INEXISTENTE", f"A rota '{request.path}' não existe."),
            405: ("METODO_NAO_PERMITIDO", f"Método {request.method} não permitido. Use GET."),
            414: ("URL_MUITO_LONGA", "URL muito longa."),
        }
        codigo, msg = mensagens.get(e.code, ("ERRO_HTTP", e.description or "Erro HTTP."))
        return _erro(codigo, msg, e.code or 500)

    @app.errorhandler(Exception)
    def erro_generico(e: Exception):
        log.exception("Erro inesperado: %s", e)
        return _erro("ERRO_INTERNO", "Erro interno no servidor.", 500)

    return app
