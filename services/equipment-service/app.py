"""
equipment-service: LabLend equipment catalog (Flask + PostgreSQL).

Routes
    GET    /equipment/health/live     -> liveness (no DB), used by the load balancer
    GET    /equipment/health          -> health check (includes DB)
    POST   /equipment                 -> add equipment
    GET    /equipment[?status=]       -> list equipment
    GET    /equipment/<equipmentId>   -> get one
    PUT    /equipment/<equipmentId>   -> update name / category / status
    DELETE /equipment/<equipmentId>   -> delete (409 while BORROWED)
"""

import logging
import os
import uuid
from datetime import datetime, timezone

import psycopg
from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

import db

SERVICE = "equipment-service"
REQUIRED_FIELDS = ["name", "category"]
UPDATABLE_FIELDS = ["name", "category", "status"]
VALID_STATUS = {"AVAILABLE", "BORROWED", "MAINTENANCE"}
MAX_TEXT = 200

log = logging.getLogger(SERVICE)


def now():
    return datetime.now(timezone.utc)


def to_json(row):
    item = dict(row)
    item["equipmentId"] = str(item["equipmentId"])
    for key in ("createdAt", "updatedAt"):
        item[key] = item[key].isoformat(timespec="seconds")
    return item


def parse_uuid(value):
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def error(message, status):
    return jsonify(message=message), status


def validate_text_fields(data, fields):
    for f in fields:
        if f in data and (not isinstance(data[f], str) or not data[f].strip() or len(data[f]) > MAX_TEXT):
            return f"{f} must be a non-empty string of at most {MAX_TEXT} characters"
    return None


def create_app():
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024
    app.json.sort_keys = False
    instance_id = os.environ.get("INSTANCE_ID", "local")
    state = {"schema_ready": False}

    def ensure_schema():
        if not state["schema_ready"]:
            db.init_schema()
            state["schema_ready"] = True

    @app.before_request
    def _schema():
        if not request.path.startswith("/equipment/health"):
            ensure_schema()

    @app.after_request
    def _served_by(response):
        response.headers["X-Served-By"] = instance_id
        return response

    @app.errorhandler(db.DatabaseUnavailable)
    @app.errorhandler(psycopg.OperationalError)
    def _db_down(exc):
        log.warning("database unavailable: %s", exc)
        return error("Database is temporarily unavailable, please retry", 503)

    @app.errorhandler(HTTPException)
    def _http_error(exc):
        return error(exc.description, exc.code)

    def find(equipment_id):
        uid = parse_uuid(equipment_id)
        if uid is None:
            return None
        with db.get_conn() as conn:
            row = conn.execute('SELECT * FROM equipment WHERE "equipmentId" = %s', (uid,)).fetchone()
        return to_json(row) if row else None

    @app.get("/equipment/health/live")
    def liveness():
        # Used by the ALB target group and therefore by Auto Scaling: it only proves the
        # process answers. A database outage must not make Auto Scaling replace healthy instances.
        return jsonify(status="alive", service=SERVICE)

    @app.get("/equipment/health")
    def health():
        try:
            ensure_schema()
            with db.get_conn() as conn:
                conn.execute("SELECT 1")
        except (db.DatabaseUnavailable, psycopg.OperationalError):
            return jsonify(status="degraded", service=SERVICE, db="unavailable"), 503
        return jsonify(status="ok", service=SERVICE, db="ok")

    @app.post("/equipment")
    def create():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return error("Body must be a JSON object", 400)
        missing = [f for f in REQUIRED_FIELDS if not data.get(f)]
        if missing:
            return error(f"Missing fields: {', '.join(missing)}", 400)
        problem = validate_text_fields(data, REQUIRED_FIELDS)
        if problem:
            return error(problem, 400)
        status = data.get("status", "AVAILABLE")
        if status not in VALID_STATUS:
            return error(f"status must be one of {sorted(VALID_STATUS)}", 400)

        ts = now()
        with db.get_conn() as conn:
            row = conn.execute(
                'INSERT INTO equipment ("equipmentId", "name", "category", "status", "createdAt", "updatedAt") '
                "VALUES (%s, %s, %s, %s, %s, %s) RETURNING *",
                (uuid.uuid4(), data["name"].strip(), data["category"].strip(), status, ts, ts),
            ).fetchone()
        return jsonify(to_json(row)), 201

    @app.get("/equipment")
    def list_all():
        status = request.args.get("status")
        if status and status not in VALID_STATUS:
            return error(f"status must be one of {sorted(VALID_STATUS)}", 400)
        query = "SELECT * FROM equipment"
        params = ()
        if status:
            query += ' WHERE "status" = %s'
            params = (status,)
        query += ' ORDER BY "createdAt"'
        with db.get_conn() as conn:
            items = [to_json(r) for r in conn.execute(query, params).fetchall()]
        return jsonify(count=len(items), items=items)

    @app.get("/equipment/<equipment_id>")
    def get_one(equipment_id):
        item = find(equipment_id)
        if not item:
            return error(f"Equipment {equipment_id} not found", 404)
        return jsonify(item)

    @app.put("/equipment/<equipment_id>")
    def update(equipment_id):
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return error("Body must be a JSON object", 400)
        updates = {k: v for k, v in data.items() if k in UPDATABLE_FIELDS}
        if not updates:
            return error(f"Nothing to update. Allowed: {', '.join(UPDATABLE_FIELDS)}", 400)
        problem = validate_text_fields(updates, ["name", "category"])
        if problem:
            return error(problem, 400)
        if "status" in updates and updates["status"] not in VALID_STATUS:
            return error(f"status must be one of {sorted(VALID_STATUS)}", 400)
        uid = parse_uuid(equipment_id)
        if uid is None:
            return error(f"Equipment {equipment_id} not found", 404)

        updates["updatedAt"] = now()
        assignments = ", ".join(f'"{k}" = %s' for k in updates)  # keys come from the allow-list above
        with db.get_conn() as conn:
            row = conn.execute(
                f'UPDATE equipment SET {assignments} WHERE "equipmentId" = %s RETURNING *',
                (*updates.values(), uid),
            ).fetchone()
        if not row:
            return error(f"Equipment {equipment_id} not found", 404)
        return jsonify(to_json(row))

    @app.delete("/equipment/<equipment_id>")
    def delete(equipment_id):
        item = find(equipment_id)
        if not item:
            return error(f"Equipment {equipment_id} not found", 404)
        if item["status"] == "BORROWED":
            return error("Equipment is currently borrowed; return it before deleting", 409)
        with db.get_conn() as conn:
            conn.execute('DELETE FROM equipment WHERE "equipmentId" = %s', (uuid.UUID(item["equipmentId"]),))
        return jsonify(message=f"Equipment {equipment_id} deleted")

    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
app = create_app()
