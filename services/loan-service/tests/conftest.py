import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TEST_DB = os.environ.get("TEST_DATABASE_URL")
if not TEST_DB:
    pytest.skip("TEST_DATABASE_URL not set", allow_module_level=True)

os.environ["DATABASE_URL"] = TEST_DB
os.environ.setdefault("INSTANCE_ID", "test-instance")

import db  # noqa: E402
import equipment_client  # noqa: E402
from app import create_app  # noqa: E402


class FakeEquipment:
    """In-memory stand-in for equipment-service."""

    def __init__(self):
        self.items = {}
        self.down = False

    def add(self, name="Proyektor Epson EB-X51", status="AVAILABLE"):
        eid = str(uuid.uuid4())
        self.items[eid] = {"equipmentId": eid, "name": name, "category": "Proyektor", "status": status}
        return eid

    def get_equipment(self, equipment_id):
        if self.down:
            raise equipment_client.EquipmentUnavailable("connection refused")
        item = self.items.get(equipment_id)
        return dict(item) if item else None

    def set_status(self, equipment_id, status):
        if self.down:
            raise equipment_client.EquipmentUnavailable("connection refused")
        if equipment_id not in self.items:
            return False
        self.items[equipment_id]["status"] = status
        return True


@pytest.fixture()
def equipment(monkeypatch):
    fake = FakeEquipment()
    monkeypatch.setattr(equipment_client, "get_equipment", fake.get_equipment)
    monkeypatch.setattr(equipment_client, "set_status", fake.set_status)
    monkeypatch.setattr(equipment_client, "ping", lambda: not fake.down)
    return fake


@pytest.fixture()
def client(equipment):
    db.init_schema()
    with db.get_conn() as conn:
        conn.execute("TRUNCATE loans")
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


@pytest.fixture()
def make_loan(client, equipment):
    def _make(**overrides):
        eid = overrides.pop("equipmentId", None) or equipment.add()
        body = {
            "equipmentId": eid,
            "borrowerName": "Mahasiswa Uji",
            "borrowerId": "123456",
            "dueDate": "2099-12-31",
            **overrides,
        }
        res = client.post("/loans", json=body)
        assert res.status_code == 201, res.get_json()
        return res.get_json()

    return _make
