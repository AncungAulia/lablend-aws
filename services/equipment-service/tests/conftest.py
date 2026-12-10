import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TEST_DB = os.environ.get("TEST_DATABASE_URL")
if not TEST_DB:
    pytest.skip("TEST_DATABASE_URL not set", allow_module_level=True)

os.environ["DATABASE_URL"] = TEST_DB
os.environ.setdefault("INSTANCE_ID", "test-instance")

import db  # noqa: E402
from app import create_app  # noqa: E402


@pytest.fixture()
def client():
    db.init_schema()
    with db.get_conn() as conn:
        conn.execute("TRUNCATE equipment")
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


@pytest.fixture()
def make_equipment(client):
    def _make(name="Proyektor Epson EB-X51", category="Proyektor"):
        res = client.post("/equipment", json={"name": name, "category": category})
        assert res.status_code == 201, res.get_json()
        return res.get_json()

    return _make
