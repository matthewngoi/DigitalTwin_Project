"""Runs every test in backend/tests and saves the result to docs/test_log.txt.

Usage (from the project folder):   python backend\run_tests.py
"""
import io
import os
import sys
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

if __name__ == "__main__":
    suite = unittest.defaultTestLoader.discover(os.path.join(HERE, "tests"), top_level_dir=HERE)
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    header = (f"Test run {datetime.now(timezone.utc):%Y-%m-%d %H:%M:%SZ}   Python {sys.version.split()[0]}\n"
              f"{'=' * 70}\n")
    text = header + stream.getvalue()
    print(text)
    log_path = os.path.join(HERE, "..", "docs", "test_log.txt")
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    with open(log_path, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"Saved to {os.path.abspath(log_path)}")
    sys.exit(0 if result.wasSuccessful() else 1)
