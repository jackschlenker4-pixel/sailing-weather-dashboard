import json
import os
import sqlite3
import time
from functools import wraps
from pathlib import Path

from flask import Flask, jsonify, redirect, render_template, request, session, url_for


DATABASE_PATH = Path(os.getenv("DATABASE_PATH", "weather.db"))
HISTORY_LIMIT = int(os.getenv("HISTORY_LIMIT", "21600"))
READING_FIELDS = (
    "wind_mph_x100",
    "wind_dir_raw",
    "wind_direction",
    "temp_f_x100",
    "temp_c_x100",
    "humidity_x100",
    "rain_in_x100",
    "rain_rate_in_hr_x100",
)


app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "dev-only-change-me")


def get_connection():
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    with get_connection() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at REAL NOT NULL,
                payload TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_readings_created_at ON readings(created_at)"
        )


def require_login(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("authenticated"):
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def normalize_reading(reading):
    normalized = {field: reading.get(field) for field in READING_FIELDS}
    normalized["source"] = reading.get("source", "remote-upload")

    if reading.get("error"):
        normalized["error"] = reading["error"]

    normalized["wind_direction"] = normalized["wind_direction"] or direction_from_raw(
        normalized.get("wind_dir_raw")
    )
    return normalized


def save_reading(reading):
    normalized = normalize_reading(reading)
    now = time.time()
    normalized["updated_at"] = now

    with get_connection() as connection:
        connection.execute(
            "INSERT INTO readings (created_at, payload) VALUES (?, ?)",
            (now, json.dumps(normalized)),
        )
        connection.execute(
            """
            DELETE FROM readings
            WHERE id NOT IN (
                SELECT id FROM readings
                ORDER BY created_at DESC
                LIMIT ?
            )
            """,
            (HISTORY_LIMIT,),
        )
    return normalized


def latest_reading():
    with get_connection() as connection:
        row = connection.execute(
            "SELECT payload FROM readings ORDER BY created_at DESC LIMIT 1"
        ).fetchone()

    if row is None:
        return {
            "source": "none",
            "updated_at": None,
            "error": "Waiting for uploaded station data",
        }
    return json.loads(row["payload"])


def history_readings(limit=HISTORY_LIMIT):
    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT payload FROM readings
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    return [json.loads(row["payload"]) for row in reversed(rows)]


def display_reading(reading):
    result = dict(reading)
    result["wind_mph"] = scaled(reading.get("wind_mph_x100"))

    temp_f = scaled(reading.get("temp_f_x100"))
    temp_c = scaled(reading.get("temp_c_x100"))

    if temp_f is None and temp_c is not None:
        temp_f = round((temp_c * 9 / 5) + 32, 2)

    result["temp_f"] = temp_f
    result["temp_c"] = temp_c
    result["humidity"] = scaled(reading.get("humidity_x100"))
    result["rain_in"] = scaled(reading.get("rain_in_x100"))
    result["rain_rate_in_hr"] = scaled(reading.get("rain_rate_in_hr_x100"))
    return result


def scaled(value):
    if value is None:
        return None
    try:
        return round(float(value) / 100, 2)
    except (TypeError, ValueError):
        return None


def direction_from_raw(raw):
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None

    calibration = [
        (90, "E"),
        (125, "SE"),
        (195, "S"),
        (310, "NE"),
        (512, "SW"),
        (740, "N"),
        (890, "NW"),
        (975, "W"),
    ]
    return min(calibration, key=lambda item: abs(item[0] - value))[1]


def decide_sailing(reading):
    wind_mph = scaled(reading.get("wind_mph_x100"))

    temp_f = scaled(reading.get("temp_f_x100"))
    temp_c = scaled(reading.get("temp_c_x100"))

    if temp_f is None and temp_c is not None:
        temp_f = round((temp_c * 9 / 5) + 32, 2)

    humidity = scaled(reading.get("humidity_x100"))
    rain_rate = scaled(reading.get("rain_rate_in_hr_x100"))

    reasons = []
    level = "good"
    status = "Good to sail"

    if wind_mph is None:
        return {
            "status": "Waiting for data",
            "level": "unknown",
            "reasons": ["Waiting for uploaded wind speed data."],
        }

    if wind_mph < 3:
        status = "Not ideal"
        level = "caution"
        reasons.append("Wind is very light, so sailing may be slow.")
    elif wind_mph <= 15:
        reasons.append("Wind speed is in a comfortable sailing range.")
    elif wind_mph <= 22:
        status = "Use caution"
        level = "caution"
        reasons.append("Wind is strong enough that newer sailors should be careful.")
    else:
        status = "Do not sail"
        level = "bad"
        reasons.append("Wind speed is above the safe limit for this project.")

    if temp_f is not None and temp_f < 50:
        level = max_level(level, "caution")
        if status == "Good to sail":
            status = "Use caution"
        reasons.append("Air temperature is cold.")

    if humidity is not None and humidity > 90:
        reasons.append("High humidity may indicate rain or uncomfortable conditions.")

    if rain_rate is not None and rain_rate > 0:
        level = max_level(level, "caution")
        if status == "Good to sail":
            status = "Use caution"
        reasons.append("Rain is being detected by the station.")

    return {"status": status, "level": level, "reasons": reasons}


def max_level(current, candidate):
    order = {"unknown": 0, "good": 1, "caution": 2, "bad": 3}
    return candidate if order[candidate] > order[current] else current


def missing_fields(reading):
    fields = {
        "wind": "wind_mph_x100",
        "wind_direction": "wind_dir_raw",
        "temperature": "temp_c_x100",
        "humidity": "humidity_x100",
        "rain": "rain_in_x100",
    }
    return [name for name, field in fields.items() if reading.get(field) is None]


def age_seconds(reading):
    updated_at = reading.get("updated_at")
    if updated_at is None:
        return None
    return round(time.time() - updated_at, 1)


def valid_upload_key():
    expected = os.getenv("UPLOAD_API_KEY")
    provided = request.headers.get("X-API-Key")
    return bool(expected) and provided == expected


@app.get("/")
@require_login
def dashboard():
    return render_template("dashboard.html")


@app.get("/health")
def health():
    return jsonify({"ok": True})


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        if request.form.get("password") == os.getenv("DASHBOARD_PASSWORD"):
            session["authenticated"] = True
            return redirect(request.args.get("next") or url_for("dashboard"))
        error = "Incorrect password."
    return render_template("login.html", error=error)


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.post("/api/upload")
def upload():
    if not valid_upload_key():
        return jsonify({"error": "Unauthorized"}), 401

    reading = request.get_json(silent=True)
    if not isinstance(reading, dict):
        return jsonify({"error": "Expected JSON object"}), 400

    saved = save_reading(reading)
    return jsonify({"ok": True, "reading": display_reading(saved)})


@app.get("/api/weather")
@require_login
def weather():
    return jsonify(display_reading(latest_reading()))


@app.get("/api/history")
@require_login
def history():
    return jsonify([display_reading(item) for item in history_readings()])


@app.get("/api/sailing")
@require_login
def sailing():
    return jsonify(decide_sailing(latest_reading()))


@app.get("/api/status")
@require_login
def status():
    reading = latest_reading()
    return jsonify(
        {
            "has_data": bool(reading.get("updated_at")),
            "source": reading.get("source", "none"),
            "updated_at": reading.get("updated_at"),
            "age_seconds": age_seconds(reading),
            "missing": missing_fields(reading),
            "error": reading.get("error"),
        }
    )


init_db()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=True)
