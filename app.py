import json
import os
import sqlite3
import time
from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from flask import Flask, jsonify, redirect, render_template, request, session, url_for


DATABASE_PATH = Path(os.getenv("DATABASE_PATH", "weather.db"))
HISTORY_LIMIT = int(os.getenv("HISTORY_LIMIT", "21600"))
PLANNING_CACHE_SECONDS = 30 * 60

FORECAST_LOCATION_NAME = os.getenv("FORECAST_LOCATION_NAME", "Bay Head, NJ")
FORECAST_LATITUDE = float(os.getenv("FORECAST_LATITUDE", "40.0718"))
FORECAST_LONGITUDE = float(os.getenv("FORECAST_LONGITUDE", "-74.0479"))
TIDE_LOCATION_NAME = os.getenv("TIDE_LOCATION_NAME", "Sandy Hook, NJ")
NOAA_TIDE_STATION = os.getenv("NOAA_TIDE_STATION", "8531680")
TIMEZONE_NAME = os.getenv("TIMEZONE_NAME", "America/New_York")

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
planning_cache = {"updated_at": None, "payload": None}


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


def planning_payload():
    now = time.time()

    if (
        planning_cache["payload"] is not None
        and planning_cache["updated_at"] is not None
        and now - planning_cache["updated_at"] < PLANNING_CACHE_SECONDS
    ):
        return planning_cache["payload"]

    payload = {
        "source": "external",
        "label": "Forecast and planning info",
        "note": "This section uses outside planning data. It is separate from live uploaded station readings.",
        "location": FORECAST_LOCATION_NAME,
        "tide_location": TIDE_LOCATION_NAME,
        "updated_at": now,
        "forecast": {},
        "sun": {},
        "tides": [],
        "error": None,
    }

    errors = []

    try:
        payload["forecast"] = fetch_forecast()
    except Exception as exc:
        errors.append("Forecast data: " + str(exc))

    try:
        payload["sun"] = fetch_sun_times()
    except Exception as exc:
        errors.append("Sun data: " + str(exc))

    try:
        payload["tides"] = fetch_tide_times()
    except Exception as exc:
        errors.append("Tide data: " + str(exc))

    if errors:
        payload["error"] = "; ".join(errors)

    planning_cache["updated_at"] = now
    planning_cache["payload"] = payload

    return payload


def fetch_forecast():
    params = urlencode(
        {
            "latitude": FORECAST_LATITUDE,
            "longitude": FORECAST_LONGITUDE,
            "daily": "temperature_2m_max,precipitation_probability_max",
            "temperature_unit": "fahrenheit",
            "timezone": TIMEZONE_NAME,
            "forecast_days": 1,
        }
    )

    data = fetch_json("https://api.open-meteo.com/v1/forecast?" + params)
    daily = data.get("daily", {})

    return {
        "source": "Open-Meteo forecast",
        "daily_high_f": round_number(first_item(daily.get("temperature_2m_max"))),
        "rain_chance_percent": round_number(
            first_item(daily.get("precipitation_probability_max"))
        ),
    }


def fetch_sun_times():
    params = urlencode(
        {
            "latitude": FORECAST_LATITUDE,
            "longitude": FORECAST_LONGITUDE,
            "daily": "sunrise,sunset",
            "timezone": TIMEZONE_NAME,
            "forecast_days": 1,
        }
    )

    data = fetch_json("https://api.open-meteo.com/v1/forecast?" + params)
    daily = data.get("daily", {})
    sunrise = first_item(daily.get("sunrise"))
    sunset = first_item(daily.get("sunset"))

    return {
        "sunrise": format_open_meteo_time(sunrise),
        "sunset": format_open_meteo_time(sunset),
        "civil_twilight_end": estimate_civil_twilight_end(sunset),
        "day_length_seconds": day_length_seconds(sunrise, sunset),
    }


def fetch_tide_times():
    today = datetime.now()
    tomorrow = today + timedelta(days=1)

    params = urlencode(
        {
            "begin_date": today.strftime("%Y%m%d"),
            "end_date": tomorrow.strftime("%Y%m%d"),
            "station": NOAA_TIDE_STATION,
            "product": "predictions",
            "datum": "MLLW",
            "time_zone": "lst_ldt",
            "interval": "hilo",
            "units": "english",
            "application": "SailingWeatherStation",
            "format": "json",
        }
    )

    data = fetch_json(
        "https://api.tidesandcurrents.noaa.gov/api/prod/datagetter?" + params
    )

    if data.get("error"):
        raise ValueError(data["error"].get("message", "NOAA returned an error"))

    tides = []
    for item in data.get("predictions", [])[:8]:
        tides.append(
            {
                "time": format_noaa_local_time(item.get("t")),
                "type": "High" if item.get("type") == "H" else "Low",
                "height_ft": item.get("v"),
            }
        )

    return tides


def fetch_json(url):
    api_request = Request(url, headers={"User-Agent": "SailingWeatherStation/1.0"})

    with urlopen(api_request, timeout=8) as response:
        return json.loads(response.read().decode("utf-8"))


def first_item(values):
    if not values:
        return None
    return values[0]


def round_number(value):
    if value is None:
        return None
    return round(float(value))


def format_open_meteo_time(value):
    if not value:
        return None

    dt = datetime.fromisoformat(value)
    return dt.strftime("%I:%M %p").lstrip("0")


def estimate_civil_twilight_end(sunset_value):
    if not sunset_value:
        return None

    twilight = datetime.fromisoformat(sunset_value) + timedelta(minutes=30)
    return "About " + twilight.strftime("%I:%M %p").lstrip("0")


def day_length_seconds(sunrise_value, sunset_value):
    if not sunrise_value or not sunset_value:
        return None

    sunrise = datetime.fromisoformat(sunrise_value)
    sunset = datetime.fromisoformat(sunset_value)
    return int((sunset - sunrise).total_seconds())


def format_noaa_local_time(value):
    if not value:
        return None

    dt = datetime.strptime(value, "%Y-%m-%d %H:%M")
    return dt.strftime("%b %d, %I:%M %p").replace(" 0", " ")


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


@app.get("/api/planning")
@require_login
def planning():
    return jsonify(planning_payload())


init_db()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=True)
