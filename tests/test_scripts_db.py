import os
import secrets
import unittest
from unittest.mock import patch

from psycopg.rows import dict_row, tuple_row

from scripts import db


class ScriptConnectionTests(unittest.TestCase):
    def test_connection_settings_and_row_factory(self):
        settings = {
            "POSTGRES_HOST": "test-postgres", "POSTGRES_PORT": "25432",
            "POSTGRES_DB": "techservice_test", "POSTGRES_USER": "test_admin",
            "POSTGRES_PASSWORD": secrets.token_urlsafe(24),
        }
        for factory in (tuple_row, dict_row):
            with (
                self.subTest(factory=factory),
                patch.dict(os.environ, settings, clear=True),
                patch.object(db, "load_dotenv"),
                patch.object(db.psycopg, "connect") as connect,
            ):
                conn = db.admin_connection(row_factory=factory)
                self.assertIs(conn, connect.return_value)
                connect.assert_called_once_with(
                    host="test-postgres", port=25432, dbname="techservice_test",
                    user="test_admin", password=settings["POSTGRES_PASSWORD"],
                    connect_timeout=5, row_factory=factory,
                )

    def test_missing_configuration_does_not_connect(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(db, "load_dotenv"),
            patch.object(db.psycopg, "connect") as connect,
        ):
            with self.assertRaises(KeyError):
                db.admin_connection()
            connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
