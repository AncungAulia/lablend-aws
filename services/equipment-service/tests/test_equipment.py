import db


def test_create_defaults_to_available(client):
    res = client.post("/equipment", json={"name": "Kamera Canon EOS", "category": "Kamera"})
    assert res.status_code == 201
    body = res.get_json()
    assert body["status"] == "AVAILABLE"
    assert body["name"] == "Kamera Canon EOS"
    assert set(body) == {"equipmentId", "name", "category", "status", "createdAt", "updatedAt"}


def test_create_missing_fields_is_400(client):
    res = client.post("/equipment", json={"name": "Laptop"})
    assert res.status_code == 400
    assert "category" in res.get_json()["message"]


def test_create_invalid_json_is_400(client):
    res = client.post("/equipment", data="not json", content_type="application/json")
    assert res.status_code == 400


def test_create_invalid_status_is_400(client):
    res = client.post("/equipment", json={"name": "Laptop", "category": "Laptop", "status": "LOST"})
    assert res.status_code == 400


def test_list_and_filter_by_status(client, make_equipment):
    a = make_equipment("Laptop A", "Laptop")
    make_equipment("Laptop B", "Laptop")
    client.put(f"/equipment/{a['equipmentId']}", json={"status": "MAINTENANCE"})

    all_items = client.get("/equipment").get_json()
    assert all_items["count"] == 2

    avail = client.get("/equipment?status=AVAILABLE").get_json()
    assert avail["count"] == 1
    assert avail["items"][0]["name"] == "Laptop B"


def test_list_invalid_status_filter_is_400(client):
    assert client.get("/equipment?status=nope").status_code == 400


def test_get_one_and_404(client, make_equipment):
    item = make_equipment()
    assert client.get(f"/equipment/{item['equipmentId']}").status_code == 200
    assert client.get("/equipment/00000000-0000-0000-0000-000000000000").status_code == 404
    assert client.get("/equipment/not-a-uuid").status_code == 404


def test_update(client, make_equipment):
    item = make_equipment()
    res = client.put(f"/equipment/{item['equipmentId']}", json={"status": "BORROWED", "name": "Proyektor 2"})
    assert res.status_code == 200
    body = res.get_json()
    assert body["status"] == "BORROWED"
    assert body["name"] == "Proyektor 2"
    assert body["updatedAt"] >= item["updatedAt"]


def test_update_invalid_status_is_400(client, make_equipment):
    item = make_equipment()
    assert client.put(f"/equipment/{item['equipmentId']}", json={"status": "LOST"}).status_code == 400


def test_update_nothing_is_400(client, make_equipment):
    item = make_equipment()
    assert client.put(f"/equipment/{item['equipmentId']}", json={"foo": 1}).status_code == 400


def test_update_missing_is_404(client):
    res = client.put("/equipment/00000000-0000-0000-0000-000000000000", json={"status": "AVAILABLE"})
    assert res.status_code == 404


def test_delete(client, make_equipment):
    item = make_equipment()
    assert client.delete(f"/equipment/{item['equipmentId']}").status_code == 200
    assert client.get(f"/equipment/{item['equipmentId']}").status_code == 404
    assert client.delete(f"/equipment/{item['equipmentId']}").status_code == 404


def test_delete_borrowed_is_409(client, make_equipment):
    item = make_equipment()
    client.put(f"/equipment/{item['equipmentId']}", json={"status": "BORROWED"})
    assert client.delete(f"/equipment/{item['equipmentId']}").status_code == 409


def test_health_ok(client):
    res = client.get("/equipment/health")
    assert res.status_code == 200
    assert res.get_json() == {"status": "ok", "service": "equipment-service", "db": "ok"}


def test_liveness_does_not_touch_the_database(client, monkeypatch):
    def boom():
        raise db.DatabaseUnavailable("refused")

    monkeypatch.setattr(db, "get_conn", boom)
    res = client.get("/equipment/health/live")
    assert res.status_code == 200
    assert res.get_json() == {"status": "alive", "service": "equipment-service"}


def test_db_down_returns_503(client, monkeypatch):
    def boom():
        raise db.DatabaseUnavailable("connection refused")

    monkeypatch.setattr(db, "get_conn", boom)
    assert client.get("/equipment/health").status_code == 503
    res = client.get("/equipment")
    assert res.status_code == 503
    assert "message" in res.get_json()


def test_connection_dropped_mid_query_returns_503(client, monkeypatch):
    import psycopg

    class DroppedConn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, *a, **k):
            raise psycopg.OperationalError("server closed the connection unexpectedly")

    monkeypatch.setattr(db, "get_conn", lambda: DroppedConn())
    assert client.get("/equipment").status_code == 503


def test_served_by_header(client):
    assert client.get("/equipment").headers["X-Served-By"] == "test-instance"


def test_sql_injection_is_stored_literally(client):
    evil = "Laptop'); DROP TABLE equipment; --"
    res = client.post("/equipment", json={"name": evil, "category": "Laptop"})
    assert res.status_code == 201
    assert client.get("/equipment").get_json()["items"][0]["name"] == evil


def test_unknown_route_is_json_404(client):
    res = client.get("/nope")
    assert res.status_code == 404
    assert "message" in res.get_json()


def test_body_too_large_is_413(client):
    res = client.post("/equipment", json={"name": "x" * 20000, "category": "Laptop"})
    assert res.status_code == 413
