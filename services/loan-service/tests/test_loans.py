from datetime import date

import psycopg
import pytest

import db
import equipment_client


# ---------- create ----------

def test_create_marks_equipment_borrowed(client, equipment):
    eid = equipment.add("Kamera Canon EOS")
    res = client.post("/loans", json={
        "equipmentId": eid, "borrowerName": "Budi", "borrowerId": "535054", "dueDate": "2099-01-10",
    })
    assert res.status_code == 201
    loan = res.get_json()
    assert loan["equipmentName"] == "Kamera Canon EOS"
    assert loan["status"] == "BORROWED"
    assert loan["loanDate"] == date.today().isoformat()
    assert loan["dueDate"] == "2099-01-10"
    assert equipment.items[eid]["status"] == "BORROWED"
    assert set(loan) == {
        "loanId", "equipmentId", "equipmentName", "borrowerName", "borrowerId",
        "loanDate", "dueDate", "status", "notes", "createdAt", "updatedAt",
    }


def test_create_missing_fields_is_400(client):
    res = client.post("/loans", json={"borrowerName": "Budi"})
    assert res.status_code == 400
    assert "equipmentId" in res.get_json()["message"]


def test_create_invalid_json_is_400(client):
    assert client.post("/loans", data="{oops", content_type="application/json").status_code == 400


@pytest.mark.parametrize("due", ["31-12-2099", "2099-13-01", "tomorrow"])
def test_create_bad_date_is_400(client, equipment, due):
    res = client.post("/loans", json={
        "equipmentId": equipment.add(), "borrowerName": "Budi", "borrowerId": "1", "dueDate": due,
    })
    assert res.status_code == 400


def test_create_due_before_loan_date_is_400(client, equipment):
    res = client.post("/loans", json={
        "equipmentId": equipment.add(), "borrowerName": "Budi", "borrowerId": "1",
        "loanDate": "2099-05-10", "dueDate": "2099-05-01",
    })
    assert res.status_code == 400


def test_create_unknown_equipment_is_404(client):
    res = client.post("/loans", json={
        "equipmentId": "00000000-0000-0000-0000-000000000000",
        "borrowerName": "Budi", "borrowerId": "1", "dueDate": "2099-01-01",
    })
    assert res.status_code == 404


@pytest.mark.parametrize("status", ["BORROWED", "MAINTENANCE"])
def test_create_unavailable_equipment_is_409(client, equipment, status):
    eid = equipment.add(status=status)
    res = client.post("/loans", json={
        "equipmentId": eid, "borrowerName": "Budi", "borrowerId": "1", "dueDate": "2099-01-01",
    })
    assert res.status_code == 409


def test_same_equipment_twice_is_409(client, make_loan):
    loan = make_loan()
    res = client.post("/loans", json={
        "equipmentId": loan["equipmentId"], "borrowerName": "Ani", "borrowerId": "2", "dueDate": "2099-01-01",
    })
    assert res.status_code == 409


def test_create_when_equipment_service_down_is_503(client, equipment):
    eid = equipment.add()
    equipment.down = True
    res = client.post("/loans", json={
        "equipmentId": eid, "borrowerName": "Budi", "borrowerId": "1", "dueDate": "2099-01-01",
    })
    assert res.status_code == 503
    assert "equipment" in res.get_json()["message"].lower()


def test_create_rolls_back_equipment_when_insert_fails(client, equipment, monkeypatch):
    eid = equipment.add()
    real_get_conn = db.get_conn

    class FailingInsert:
        def __init__(self):
            self.conn = real_get_conn()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.conn.close()
            return False

        def execute(self, query, *a, **k):
            if query.lstrip().upper().startswith("INSERT"):
                raise psycopg.OperationalError("connection lost")
            return self.conn.execute(query, *a, **k)

    monkeypatch.setattr(db, "get_conn", lambda: FailingInsert())
    res = client.post("/loans", json={
        "equipmentId": eid, "borrowerName": "Budi", "borrowerId": "1", "dueDate": "2099-01-01",
    })
    assert res.status_code == 503
    assert equipment.items[eid]["status"] == "AVAILABLE"


# ---------- read ----------

def test_list_and_filter(client, make_loan):
    a = make_loan()
    make_loan()
    client.put(f"/loans/{a['loanId']}", json={"status": "RETURNED"})
    assert client.get("/loans").get_json()["count"] == 2
    borrowed = client.get("/loans?status=BORROWED").get_json()
    assert borrowed["count"] == 1
    assert client.get("/loans?status=nope").status_code == 400


def test_get_one_and_404(client, make_loan):
    loan = make_loan()
    assert client.get(f"/loans/{loan['loanId']}").get_json()["loanId"] == loan["loanId"]
    assert client.get("/loans/00000000-0000-0000-0000-000000000000").status_code == 404
    assert client.get("/loans/not-a-uuid").status_code == 404


# ---------- update ----------

def test_return_makes_equipment_available(client, equipment, make_loan):
    loan = make_loan()
    res = client.put(f"/loans/{loan['loanId']}", json={"status": "RETURNED", "notes": "Kondisi baik"})
    assert res.status_code == 200
    assert res.get_json()["status"] == "RETURNED"
    assert res.get_json()["notes"] == "Kondisi baik"
    assert equipment.items[loan["equipmentId"]]["status"] == "AVAILABLE"


def test_return_when_equipment_service_down_is_503_and_unchanged(client, equipment, make_loan):
    loan = make_loan()
    equipment.down = True
    assert client.put(f"/loans/{loan['loanId']}", json={"status": "RETURNED"}).status_code == 503
    equipment.down = False
    assert client.get(f"/loans/{loan['loanId']}").get_json()["status"] == "BORROWED"


def test_reopen_returned_loan_is_409(client, make_loan):
    loan = make_loan()
    client.put(f"/loans/{loan['loanId']}", json={"status": "RETURNED"})
    assert client.put(f"/loans/{loan['loanId']}", json={"status": "BORROWED"}).status_code == 409


def test_update_due_date_and_overdue(client, make_loan):
    loan = make_loan()
    res = client.put(f"/loans/{loan['loanId']}", json={"dueDate": "2099-02-02", "status": "OVERDUE"})
    assert res.status_code == 200
    assert res.get_json()["dueDate"] == "2099-02-02"
    assert res.get_json()["status"] == "OVERDUE"


def test_update_invalid(client, make_loan):
    loan = make_loan()
    assert client.put(f"/loans/{loan['loanId']}", json={"status": "LOST"}).status_code == 400
    assert client.put(f"/loans/{loan['loanId']}", json={"dueDate": "xx"}).status_code == 400
    assert client.put(f"/loans/{loan['loanId']}", json={"foo": 1}).status_code == 400
    assert client.put("/loans/00000000-0000-0000-0000-000000000000", json={"notes": "x"}).status_code == 404


# ---------- delete ----------

def test_delete_active_loan_frees_equipment(client, equipment, make_loan):
    loan = make_loan()
    assert client.delete(f"/loans/{loan['loanId']}").status_code == 200
    assert equipment.items[loan["equipmentId"]]["status"] == "AVAILABLE"
    assert client.get(f"/loans/{loan['loanId']}").status_code == 404
    assert client.delete(f"/loans/{loan['loanId']}").status_code == 404


# ---------- health / cross-cutting ----------

def test_health(client):
    res = client.get("/loans/health")
    assert res.status_code == 200
    body = res.get_json()
    assert body["status"] == "ok"
    assert body["db"] == "ok"
    assert body["equipmentService"] == "ok"


def test_health_reports_equipment_down_but_stays_200(client, equipment, monkeypatch):
    monkeypatch.setattr(equipment_client, "ping", lambda: False)
    res = client.get("/loans/health")
    assert res.status_code == 200
    assert res.get_json()["equipmentService"] == "unavailable"


def test_liveness_does_not_touch_the_database(client, monkeypatch):
    def boom():
        raise db.DatabaseUnavailable("refused")

    monkeypatch.setattr(db, "get_conn", boom)
    res = client.get("/loans/health/live")
    assert res.status_code == 200
    assert res.get_json() == {"status": "alive", "service": "loan-service"}


def test_db_down_returns_503(client, monkeypatch):
    def boom():
        raise db.DatabaseUnavailable("refused")

    monkeypatch.setattr(db, "get_conn", boom)
    assert client.get("/loans").status_code == 503
    assert client.get("/loans/health").status_code == 503


def test_served_by_header(client):
    assert client.get("/loans").headers["X-Served-By"] == "test-instance"


def test_sql_injection_is_stored_literally(client, make_loan):
    evil = "Robert'); DROP TABLE loans; --"
    loan = make_loan(borrowerName=evil)
    assert client.get(f"/loans/{loan['loanId']}").get_json()["borrowerName"] == evil
