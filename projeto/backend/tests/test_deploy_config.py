"""Testes das configurações de deploy em nuvem (Render + Neon PostgreSQL)."""
import unittest
from unittest import mock

from app import config, create_app


class TestDeployRenderNeon(unittest.TestCase):
    def test_normalizar_database_url_converte_postgres_e_adiciona_ssl(self):
        url_bruta = "postgres://usuario:senha@ep-exemplo-pooler.us-east-2.aws.neon.tech/neondb"
        normalizada = config.normalizar_database_url(url_bruta, app_name="api")
        self.assertTrue(normalizada.startswith("postgresql://usuario:senha@"))
        self.assertIn("sslmode=require", normalizada)
        self.assertIn("connect_timeout=15", normalizada)
        self.assertIn("application_name=api", normalizada)

    def test_normalizar_database_url_remove_prefixo_psql_e_aspas(self):
        colada_do_neon = "psql 'postgresql://u:s@ep-x-pooler.us-east-2.aws.neon.tech/neondb?sslmode=require'"
        normalizada = config.normalizar_database_url(colada_do_neon)
        self.assertTrue(normalizada.startswith("postgresql://u:s@ep-x-pooler"))
        self.assertNotIn("psql", normalizada)

    def test_conninfo_prioriza_database_url_quando_definida(self):
        exemplo_neon = "postgresql://u:s@ep-teste.us-east-2.aws.neon.tech/neondb?sslmode=require"
        with mock.patch.object(config, "DATABASE_URL", exemplo_neon):
            info = config.conninfo(admin=False)
            self.assertIn("ep-teste.us-east-2.aws.neon.tech", info)
            self.assertIn("sslmode=require", info)

    def test_indice_api_json_e_interface_web_integrada(self):
        cliente = create_app().test_client()
        r_api = cliente.get("/api")
        self.assertEqual(r_api.status_code, 200)
        self.assertIn("endpoints", r_api.json)

        with cliente.get("/", headers={"Accept": "text/html"}) as r_html:
            self.assertEqual(r_html.status_code, 200)
            self.assertIn("<!DOCTYPE html>", r_html.get_data(as_text=True))


class TestPapelSomenteLeitura(unittest.TestCase):
    def test_api_usa_database_url_leitura_e_etl_usa_database_url(self):
        admin = "postgresql://dono:s1@ep-teste.neon.tech/neondb?sslmode=require"
        leitura = "postgresql://api_leitura:s2@ep-teste.neon.tech/neondb?sslmode=require"
        with mock.patch.object(config, "DATABASE_URL", admin), \
                mock.patch.object(config, "DATABASE_URL_LEITURA", leitura):
            self.assertIn("api_leitura", config.conninfo(admin=False))
            self.assertIn("dono", config.conninfo(admin=True))

    def test_sem_database_url_leitura_a_api_usa_database_url(self):
        admin = "postgresql://dono:s1@ep-teste.neon.tech/neondb?sslmode=require"
        with mock.patch.object(config, "DATABASE_URL", admin), \
                mock.patch.object(config, "DATABASE_URL_LEITURA", ""):
            self.assertIn("dono", config.conninfo(admin=False))

    def test_semaforo_padrao_menor_que_as_threads(self):
        self.assertLess(config.MAX_BUSCAS_SIMULTANEAS, 8)


if __name__ == "__main__":
    unittest.main()
