# Online Sailing Weather Dashboard

This is the hosted version of the sailing weather station dashboard. It is separate from the App Lab project.

The intended flow is:

```text
UNO Q / App Lab local station -> POST /api/upload -> hosted dashboard
```

## Local Run

```bash
cd online_dashboard
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
export SECRET_KEY="change-this"
export DASHBOARD_PASSWORD="sailing-demo"
export UPLOAD_API_KEY="change-this-upload-key"
python app.py
```

Open:

```text
http://localhost:5000
```

## Required Environment Variables

`SECRET_KEY`: Flask session secret.

`DASHBOARD_PASSWORD`: password for viewing the dashboard.

`UPLOAD_API_KEY`: secret used by the weather station when uploading readings.

Optional:

`DATABASE_PATH`: SQLite database location. Defaults to `weather.db`.

`HISTORY_LIMIT`: number of readings retained in the online database. Defaults to `21600`, about 12 hours if uploading every 2 seconds.

## Upload API

Send readings to:

```text
POST /api/upload
```

Headers:

```text
X-API-Key: your-upload-key
Content-Type: application/json
```

Body example:

```json
{
  "wind_mph_x100": 850,
  "wind_dir_raw": 740,
  "temp_c_x100": 2290,
  "humidity_x100": 5400,
  "rain_in_x100": 0,
  "rain_rate_in_hr_x100": 0
}
```

The dashboard will calculate display values and sailing status from the uploaded data.
