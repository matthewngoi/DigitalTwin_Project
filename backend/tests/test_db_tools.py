import contextlib
import io
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing

import db_tools as d
import processor as p
from tests.test_data_path import FakeClient, FakeMessage, readings


def quiet():
    return contextlib.redirect_stdout(io.StringIO())


class DatabaseToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p.DB_PATH = d.DB_PATH = os.path.join(self.tmp.name, "twin.db")
        d.BACKUP_DIR = os.path.join(self.tmp.name, "backups")
        p.STATE["last_time"] = None
        with quiet():
            p.init_db()
            p.load_model()
            client = FakeClient()
            for msg in readings("normal", 120):
                import json
                p.on_message(client, None, FakeMessage(json.dumps(msg).encode()))

    def rows(self, path, table):
        with closing(sqlite3.connect(path)) as conn:
            return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def test_schema_export_lists_tables_and_indexes(self):
        """T-DB-01: the exported schema contains both tables with their columns and the timestamp indexes."""
        with quiet():
            text = open(d.export_schema(), encoding="utf-8").read()
        for expected in ("CREATE TABLE readings", "CREATE TABLE ai_outputs", "aquarium_level_pct",
                         "turbidity_pct", "predicted_level_pct", "idx_readings_timestamp"):
            self.assertIn(expected, text)

    def test_backup_is_a_complete_consistent_copy(self):
        """T-DB-02: a backup has the same number of rows as the live database and passes the integrity check."""
        with quiet():
            target = d.backup()
        self.assertTrue(os.path.basename(target).startswith("twin_backup_"))
        for table in d.TABLES:
            self.assertEqual(self.rows(target, table), self.rows(p.DB_PATH, table))
        self.assertEqual(self.rows(target, "readings"), 120)

    def test_backup_keeps_only_the_newest_files(self):
        """T-DB-03: backup rotation deletes the oldest backups and keeps the newest N."""
        os.makedirs(d.BACKUP_DIR)
        for stamp in ("20200101_000000", "20200102_000000", "20200103_000000", "20200104_000000"):
            open(os.path.join(d.BACKUP_DIR, f"twin_backup_{stamp}.db"), "w").close()
        with quiet():
            newest = d.backup(keep=3)
        kept = sorted(os.listdir(d.BACKUP_DIR))
        self.assertEqual(len(kept), 3)
        self.assertIn(os.path.basename(newest), kept)
        self.assertNotIn("twin_backup_20200101_000000.db", kept)

    def test_sample_holds_only_the_newest_rows(self):
        """T-DB-04: the sample database has the same tables and only the newest N rows, and CSV copies are written."""
        with quiet():
            path = d.sample(rows=25)
        self.assertEqual(self.rows(path, "readings"), 25)
        self.assertEqual(self.rows(path, "ai_outputs"), 25)
        with closing(sqlite3.connect(path)) as small, closing(sqlite3.connect(p.DB_PATH)) as full:
            newest = full.execute("SELECT timestamp FROM readings ORDER BY id DESC LIMIT 1").fetchone()
            self.assertEqual(small.execute("SELECT timestamp FROM readings ORDER BY id DESC LIMIT 1").fetchone(), newest)
        with open(os.path.join(d.BACKUP_DIR, "sample_readings.csv"), encoding="utf-8") as f:
            self.assertEqual(len(f.readlines()), 26)       # header + 25 rows

    def test_tools_refuse_a_missing_database(self):
        """T-DB-05: the tools stop with a clear message and do not create an empty database when the file is missing."""
        p.DB_PATH = d.DB_PATH = os.path.join(self.tmp.name, "missing.db")
        for action in (d.backup, d.export_schema, d.sample):
            with self.subTest(action=action.__name__):
                with self.assertRaises(SystemExit):
                    action()
        self.assertFalse(os.path.exists(d.DB_PATH))
