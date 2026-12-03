"""Saved Searches REST API (CRUD) for the AI Jobs project."""

import json
import os
import re
import sqlite3

import requests
from flask import Blueprint, Flask, jsonify, request

app = Flask(__name__)
api_v1 = Blueprint("api_v1", __name__, url_prefix="/api/v1")

DB_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "saved_searches.db")
PUBLIC_JOBS_URL = "https://artificialintelligencejobs.co/api/jobs"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
FREQUENCIES = {"daily", "weekly"}
FILTER_KEYS = {
    "q",
    "category",
    "city",
    "region",
    "company",
    "level",
    "remote",
    "salary_min",
}


def init_db():
    with sqlite3.connect(DB_FILE) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS saved_searches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL,
                frequency TEXT NOT NULL,
                filters TEXT NOT NULL DEFAULT '{}',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """)


def row_to_dict(row):
    return {
        "id": row[0],
        "name": row[1],
        "email": row[2],
        "frequency": row[3],
        "filters": json.loads(row[4]),
        "created_at": row[5],
        "updated_at": row[6],
    }


def validate(data):
    """Return a dict of field -> error message. Empty dict means valid."""
    errors = {}
    if not isinstance(data, dict):
        return {"body": "Request body must be a JSON object."}
    name = data.get("name")
    if not isinstance(name, str) or not 3 <= len(name.strip()) <= 60:
        errors["name"] = "name is required and must be 3 to 60 characters."
    email = data.get("email")
    if not isinstance(email, str) or not EMAIL_RE.match(email.strip()):
        errors["email"] = "email is required and must be a valid address."
    if data.get("frequency") not in FREQUENCIES:
        errors["frequency"] = "frequency must be 'daily' or 'weekly'."
    if "filters" in data:
        filters = data["filters"]
        if not isinstance(filters, dict) or not set(filters) <= FILTER_KEYS:
            errors["filters"] = (
                f"filters must be an object using only: {sorted(FILTER_KEYS)}."
            )
        elif filters.get("salary_min") is not None and not (
            isinstance(filters["salary_min"], int)
            and 0 <= filters["salary_min"] <= 1000
        ):
            errors["filters"] = "salary_min must be a whole number from 0 to 1000."
    return errors


# CREATE
@api_v1.route("/saved-searches", methods=["POST"])
def create_saved_search():
    data = request.get_json(silent=True)
    errors = validate(data)
    if errors:
        return jsonify({"errors": errors}), 400
    try:
        with sqlite3.connect(DB_FILE) as conn:
            cur = conn.execute(
                "INSERT INTO saved_searches (name, email, frequency, filters) VALUES (?, ?, ?, ?)",
                (
                    data["name"].strip(),
                    data["email"].strip().lower(),
                    data["frequency"],
                    json.dumps(data.get("filters", {})),
                ),
            )
            row = conn.execute(
                "SELECT * FROM saved_searches WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
        return jsonify(row_to_dict(row)), 201
    except Exception as e:
        return jsonify({"error": f"Database error: {e}"}), 500


# READ (list)
@api_v1.route("/saved-searches", methods=["GET"])
def list_saved_searches():
    try:
        with sqlite3.connect(DB_FILE) as conn:
            rows = conn.execute("SELECT * FROM saved_searches ORDER BY id").fetchall()
        return jsonify([row_to_dict(r) for r in rows]), 200
    except Exception as e:
        return jsonify({"error": f"Database error: {e}"}), 500


# READ (one)
@api_v1.route("/saved-searches/<int:search_id>", methods=["GET"])
def get_saved_search(search_id):
    try:
        with sqlite3.connect(DB_FILE) as conn:
            row = conn.execute(
                "SELECT * FROM saved_searches WHERE id = ?", (search_id,)
            ).fetchone()
        if not row:
            return jsonify({"error": f"Saved search {search_id} not found."}), 404
        return jsonify(row_to_dict(row)), 200
    except Exception as e:
        return jsonify({"error": f"Database error: {e}"}), 500


# UPDATE
@api_v1.route("/saved-searches/<int:search_id>", methods=["PUT"])
def update_saved_search(search_id):
    data = request.get_json(silent=True)
    errors = validate(data)
    if errors:
        return jsonify({"errors": errors}), 400
    try:
        with sqlite3.connect(DB_FILE) as conn:
            if not conn.execute(
                "SELECT id FROM saved_searches WHERE id = ?", (search_id,)
            ).fetchone():
                return jsonify({"error": f"Saved search {search_id} not found."}), 404
            conn.execute(
                "UPDATE saved_searches SET name=?, email=?, frequency=?, filters=?, "
                "updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (
                    data["name"].strip(),
                    data["email"].strip().lower(),
                    data["frequency"],
                    json.dumps(data.get("filters", {})),
                    search_id,
                ),
            )
            row = conn.execute(
                "SELECT * FROM saved_searches WHERE id = ?", (search_id,)
            ).fetchone()
        return jsonify(row_to_dict(row)), 200
    except Exception as e:
        return jsonify({"error": f"Database error: {e}"}), 500


# DELETE
@api_v1.route("/saved-searches/<int:search_id>", methods=["DELETE"])
def delete_saved_search(search_id):
    try:
        with sqlite3.connect(DB_FILE) as conn:
            row = conn.execute(
                "SELECT name FROM saved_searches WHERE id = ?", (search_id,)
            ).fetchone()
            if not row:
                return jsonify({"error": f"Saved search {search_id} not found."}), 404
            conn.execute("DELETE FROM saved_searches WHERE id = ?", (search_id,))
        return jsonify({"message": f"Saved search {search_id} deleted: {row[0]}"}), 200
    except Exception as e:
        return jsonify({"error": f"Database error: {e}"}), 500


# READ: pass-through to the public AI Jobs API
@api_v1.route("/jobs", methods=["GET"])
def proxy_jobs():
    try:
        resp = requests.get(
            PUBLIC_JOBS_URL,
            params=request.args,
            headers={"Accept": "application/json"},
            timeout=10,
        )
        return (resp.content, resp.status_code, {"Content-Type": "application/json"})
    except requests.RequestException as e:
        return jsonify({"error": f"Could not reach the public jobs API: {e}"}), 502


@app.errorhandler(404)
def not_found(error):
    return (
        jsonify(
            {"error": "Endpoint not found. All routes require the /api/v1 prefix."}
        ),
        404,
    )


app.register_blueprint(api_v1)
init_db()

if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=8070)
