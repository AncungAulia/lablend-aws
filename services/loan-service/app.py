"""
loan-service: LabLend equipment loans (Flask + PostgreSQL).

Talks to equipment-service over HTTP to check availability and to keep the
equipment status in step with the loan.

Routes
    GET    /loans/health/live     -> liveness (no DB), used by the load balancer
    GET    /loans/health        -> health check (DB; equipment-service reported, not required)
    POST   /loans               -> create a loan (equipment must be AVAILABLE)
    GET    /loans[?status=]     -> list loans
    GET    /loans/<loanId>      -> get one loan
    PUT    /loans/<loanId>      -> update dueDate / status / notes / borrowerName
    DELETE /loans/<loanId>      -> delete a loan (frees the equipment if still borrowed)
"""

import logging
import os
import uuid
from datetime import date, datetime, timezone

import psycopg
from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

import db
import equipment_client

SERVICE = "loan-service"
REQUIRED_FIELDS = ["equipmentId", "borrowerName", "borrowerId", "dueDate"]
UPDATABLE_FIELDS = ["dueDate", "status", "notes", "borrowerName"]
VALID_STATUS = {"BORROWED", "RETURNED", "OVERDUE"}
ACTIVE_STATUS = {"BORROWED", "OVERDUE"}
MAX_TEXT = 200

log = logging.getLogger(SERVICE)


class BadRequest(ValueError):
    pass


def now():
    return datetime.now(timezone.utc)


def parse_uuid(value):
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def require_date(value, field):
    try:
        if isinstance(value, str) and len(value) == 10:
            return date.fromisoformat(value)
    except ValueError:
        pass
    raise BadRequest(f"{field} must be a date in YYYY-MM-DD format")


def require_text(data, field, required=True, max_len=MAX_TEXT):
    value = data.get(field)
    if value is None and not required:
        return None
    if not isinstance(value, str) or (required and not value.strip()) or len(value) > max_len:
        raise BadRequest(f"{field} must be a non-empty string of at most {max_len} characters")
    return value.strip()


def to_json(row):
    item = dict(row)
    for key in ("loanId", "equipmentId"):
        item[key] = str(item[key])
    for key in ("loanDate", "dueDate"):
        item[key] = item[key].isoformat()
    for key in ("createdAt", "updatedAt"):
        item[key] = item[key].isoformat(timespec="seconds")
    return item


def error(message, status):
    return jsonify(message=message), status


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
        if not request.path.startswith("/loans/health"):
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

    @app.errorhandler(equipment_client.EquipmentUnavailable)
    def _equipment_down(exc):
        log.warning("equipment-service unavailable: %s", exc)
        return error("equipment-service is unavailable, please retry", 503)

    @app.errorhandler(BadRequest)
    def _bad_request(exc):
        return error(str(exc), 400)

    @app.errorhandler(HTTPException)
    def _http_error(exc):
        return error(exc.description, exc.code)

    def json_body():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise BadRequest("Body must be a JSON object")
        return data

    def find(loan_id):
        uid = parse_uuid(loan_id)
        if uid is None:
            return None
        with db.get_conn() as conn:
            row = conn.execute('SELECT * FROM loans WHERE "loanId" = %s', (uid,)).fetchone()
        return row

    @app.get("/loans/health/live")
    def liveness():
        # Used by the ALB target group and therefore by Auto Scaling: it only proves the
        # process answers. A database outage must not make Auto Scaling replace healthy instances.
        return jsonify(status="alive", service=SERVICE)

    @app.get("/loans/health")
    def health():
        try:
            ensure_schema()
            with db.get_conn() as conn:
                conn.execute("SELECT 1")
        except (db.DatabaseUnavailable, psycopg.OperationalError):
            return jsonify(status="degraded", service=SERVICE, db="unavailable"), 503
        # equipment-service is reported but does not fail this check: the ALB should
        # keep routing reads to loan-service even while equipment-service is down.
        return jsonify(
            status="ok",
            service=SERVICE,
            db="ok",
            equipmentService="ok" if equipment_client.ping() else "unavailable",
        )

    @app.post("/loans")
    def create():
        data = json_body()
        missing = [f for f in REQUIRED_FIELDS if not data.get(f)]
        if missing:
            raise BadRequest(f"Missing fields: {', '.join(missing)}")
        equipment_id = parse_uuid(data["equipmentId"])
        borrower_name = require_text(data, "borrowerName")
        borrower_id = require_text({"borrowerId": str(data["borrowerId"])}, "borrowerId", max_len=50)
        notes = require_text(data, "notes", required=False, max_len=500) or ""
        loan_date = require_date(data["loanDate"], "loanDate") if data.get("loanDate") else date.today()
        due_date = require_date(data["dueDate"], "dueDate")
        if due_date < loan_date:
            raise BadRequest("dueDate cannot be before loanDate")

        equipment = equipment_client.get_equipment(str(equipment_id)) if equipment_id else None
        if not equipment:
            return error(f"Equipment {data['equipmentId']} not found", 404)
        if equipment["status"] != "AVAILABLE":
            return error(f"Equipment '{equipment['name']}' is {equipment['status']}, not AVAILABLE", 409)

        equipment_client.set_status(str(equipment_id), "BORROWED")
        ts = now()
        try:
            with db.get_conn() as conn:
                row = conn.execute(
                    'INSERT INTO loans ("loanId", "equipmentId", "equipmentName", "borrowerName", "borrowerId", '
                    '"loanDate", "dueDate", "status", "notes", "createdAt", "updatedAt") '
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, 'BORROWED', %s, %s, %s) RETURNING *",
                    (uuid.uuid4(), equipment_id, equipment["name"], borrower_name, borrower_id,
                     loan_date, due_date, notes, ts, ts),
                ).fetchone()
        except Exception:
            # Compensate: the loan was not saved, so the equipment must not stay BORROWED.
            try:
                equipment_client.set_status(str(equipment_id), "AVAILABLE")
            except equipment_client.EquipmentUnavailable:
                log.error("could not roll back equipment %s to AVAILABLE", equipment_id)
            raise
        return jsonify(to_json(row)), 201

    @app.get("/loans")
    def list_all():
        status = request.args.get("status")
        if status and status not in VALID_STATUS:
            raise BadRequest(f"status must be one of {sorted(VALID_STATUS)}")
        query = "SELECT * FROM loans"
        params = ()
        if status:
            query += ' WHERE "status" = %s'
            params = (status,)
        query += ' ORDER BY "createdAt" DESC'
        with db.get_conn() as conn:
            items = [to_json(r) for r in conn.execute(query, params).fetchall()]
        return jsonify(count=len(items), items=items)

    @app.get("/loans/<loan_id>")
    def get_one(loan_id):
        row = find(loan_id)
        if not row:
            return error(f"Loan {loan_id} not found", 404)
        return jsonify(to_json(row))

    @app.put("/loans/<loan_id>")
    def update(loan_id):
        data = json_body()
        updates = {k: v for k, v in data.items() if k in UPDATABLE_FIELDS}
        if not updates:
            raise BadRequest(f"Nothing to update. Allowed: {', '.join(UPDATABLE_FIELDS)}")
        if "status" in updates and updates["status"] not in VALID_STATUS:
            raise BadRequest(f"status must be one of {sorted(VALID_STATUS)}")
        if "dueDate" in updates:
            updates["dueDate"] = require_date(updates["dueDate"], "dueDate")
        if "borrowerName" in updates:
            updates["borrowerName"] = require_text(updates, "borrowerName")
        if "notes" in updates:
            updates["notes"] = require_text(updates, "notes", required=False, max_len=500) or ""

        row = find(loan_id)
        if not row:
            return error(f"Loan {loan_id} not found", 404)
        if "dueDate" in updates and updates["dueDate"] < row["loanDate"]:
            raise BadRequest("dueDate cannot be before loanDate")

        new_status = updates.get("status", row["status"])
        if row["status"] == "RETURNED" and new_status != "RETURNED":
            return error("Loan is already RETURNED and cannot be reopened; create a new loan", 409)
        if row["status"] in ACTIVE_STATUS and new_status == "RETURNED":
            # Free the equipment first: if equipment-service is down we answer 503 and change nothing.
            equipment_client.set_status(str(row["equipmentId"]), "AVAILABLE")

        updates["updatedAt"] = now()
        assignments = ", ".join(f'"{k}" = %s' for k in updates)  # keys come from the allow-list above
        with db.get_conn() as conn:
            updated = conn.execute(
                f'UPDATE loans SET {assignments} WHERE "loanId" = %s RETURNING *',
                (*updates.values(), row["loanId"]),
            ).fetchone()
        return jsonify(to_json(updated))

    @app.delete("/loans/<loan_id>")
    def delete(loan_id):
        row = find(loan_id)
        if not row:
            return error(f"Loan {loan_id} not found", 404)
        if row["status"] in ACTIVE_STATUS:
            equipment_client.set_status(str(row["equipmentId"]), "AVAILABLE")
        with db.get_conn() as conn:
            conn.execute('DELETE FROM loans WHERE "loanId" = %s', (row["loanId"],))
        return jsonify(message=f"Loan {loan_id} deleted")

    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
app = create_app()
