"""Database tools for the digital twin: schema export, backup with rotation, small sample.

Usage:
    python db_tools.py schema           write database_schema.sql
    python db_tools.py backup [--keep N]  consistent copy of the live database (keeps the newest N, default 5)
    python db_tools.py backup-loop      run a backup every BACKUP_EVERY_S seconds (default 600)
    python db_tools.py sample [ROWS]    small sample database and CSV files with the newest ROWS rows (default 300)

Environment variables: DB_PATH (the database), BACKUP_DIR (where the files are written).
"""
import csv
import glob
import os
import sqlite3
import sys
import time
from contextlib import closing
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("DB_PATH", os.path.join(HERE, "data", "twin.db"))
BACKUP_DIR = os.environ.get("BACKUP_DIR", os.path.join(HERE, "..", "backups"))
TABLES = ("readings", "ai_outputs")


def require_db():
    """Stop with a clear message instead of silently creating an empty database."""
    if not os.path.exists(DB_PATH):
        raise SystemExit(f"Database not found: {DB_PATH}")


def export_schema():
    require_db()
    os.makedirs(BACKUP_DIR, exist_ok=True)
    with closing(sqlite3.connect(DB_PATH)) as conn:
        statements = [row[0] + ";" for row in conn.execute(
            "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' "
            "ORDER BY CASE type WHEN 'table' THEN 0 ELSE 1 END, name")]
    path = os.path.join(BACKUP_DIR, "database_schema.sql")
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"-- Schema of the digital twin database (exported {stamp})\n\n")
        f.write("\n\n".join(statements) + "\n")
    print(f"Schema written: {path}")
    return path


def backup(keep=5):
    """Copy the live database with SQLite's backup API (safe while the processor is writing)."""
    require_db()
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    target = os.path.join(BACKUP_DIR, f"twin_backup_{stamp}.db")
    with closing(sqlite3.connect(DB_PATH)) as source, closing(sqlite3.connect(target)) as copy:
        source.backup(copy)
        check = copy.execute("PRAGMA integrity_check").fetchone()[0]
        rows = copy.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
    if check != "ok":
        raise SystemExit(f"Backup failed the integrity check: {check}")
    for old in sorted(glob.glob(os.path.join(BACKUP_DIR, "twin_backup_*.db")))[:-keep]:
        os.remove(old)            # keep only the newest `keep` backups
    print(f"Backup written: {target} ({rows} readings, integrity ok)")
    return target


def backup_loop():
    every = int(os.environ.get("BACKUP_EVERY_S", "600"))
    print(f"Backing up {DB_PATH} every {every} s into {os.path.abspath(BACKUP_DIR)}", flush=True)
    while True:
        try:
            backup()
        except (SystemExit, sqlite3.Error) as err:
            print(f"Backup skipped: {err}", flush=True)
        time.sleep(every)


def sample(rows=300):
    """A small database with the same tables and the newest `rows` rows, plus CSV copies."""
    require_db()
    os.makedirs(BACKUP_DIR, exist_ok=True)
    path = os.path.join(BACKUP_DIR, "sample_twin.db")
    if os.path.exists(path):
        os.remove(path)
    with closing(sqlite3.connect(DB_PATH)) as source, closing(sqlite3.connect(path)) as small:
        for (sql,) in source.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL "
                                     "AND name NOT LIKE 'sqlite_%' ORDER BY type DESC"):
            small.execute(sql)
        for table in TABLES:
            columns = [c[1] for c in source.execute(f"PRAGMA table_info({table})")]
            data = source.execute(f"SELECT * FROM (SELECT * FROM {table} ORDER BY id DESC LIMIT ?) "
                                  f"ORDER BY id", (rows,)).fetchall()
            small.executemany(f"INSERT INTO {table} ({', '.join(columns)}) "
                              f"VALUES ({', '.join('?' * len(columns))})", data)
            small.commit()
            with open(os.path.join(BACKUP_DIR, f"sample_{table}.csv"), "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(columns)
                writer.writerows(data)
    print(f"Sample written: {path} (newest {rows} rows of each table) and sample_*.csv")
    return path


def main(argv):
    command = argv[1] if len(argv) > 1 else ""
    if command == "schema":
        export_schema()
    elif command == "backup":
        keep = int(argv[argv.index("--keep") + 1]) if "--keep" in argv else 5
        backup(keep)
    elif command == "backup-loop":
        backup_loop()
    elif command == "sample":
        sample(int(argv[2]) if len(argv) > 2 else 300)
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
