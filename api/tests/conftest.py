"""Tüm testlerden önce: ayrı test veritabanı ve geçici veri klasörü."""

import os
import tempfile

os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://sefo:sefo@localhost:5432/sefo_test")
os.environ["COOKIE_SECURE"] = "false"
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="sefo-test-data-")
