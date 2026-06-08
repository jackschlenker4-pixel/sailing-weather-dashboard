import json
import os
import tempfile
import unittest
from unittest.mock import patch

os.environ["SECRET_KEY"] = "test-secret"
os.environ["DASHBOARD_PASSWORD"] = "test-password"
os.environ["UPLOAD_API_KEY"] = "test-upload-key"
database_file = tempfile.NamedTemporaryFile(delete=False)
database_file.close()
os.environ["DATABASE_PATH"] = database_file.name

import app as dashboard_app
from app import app


class OnlineDashboardTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        dashboard_app.planning_cache = {"updated_at": None, "payload": None}

    def test_dashboard_requires_login(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_upload_requires_api_key(self):
        response = self.client.post("/api/upload", json={"wind_mph_x100": 900})

        self.assertEqual(response.status_code, 401)

    def test_health_does_not_require_login(self):
        response = self.client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.data)["ok"], True)

    def test_upload_and_read_after_login(self):
        upload_response = self.client.post(
            "/api/upload",
            headers={"X-API-Key": "test-upload-key"},
            json={"wind_mph_x100": 900, "temp_c_x100": 2200},
        )
        self.assertEqual(upload_response.status_code, 200)

        self.client.post("/login", data={"password": "test-password"})
        weather_response = self.client.get("/api/weather")
        weather = json.loads(weather_response.data)

        self.assertEqual(weather["wind_mph"], 9)
        self.assertEqual(weather["temp_f"], 71.6)

    def test_planning_requires_login(self):
        response = self.client.get("/api/planning")

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_planning_returns_forecast_sun_and_tides_after_login(self):
        self.client.post("/login", data={"password": "test-password"})

        with (
            patch.object(
                dashboard_app,
                "fetch_forecast",
                return_value={
                    "source": "Open-Meteo forecast",
                    "daily_high_f": 76,
                    "rain_chance_percent": 30,
                },
            ),
            patch.object(
                dashboard_app,
                "fetch_sun_times",
                return_value={
                    "sunrise": "5:27 AM",
                    "sunset": "8:21 PM",
                    "civil_twilight_end": "About 8:51 PM",
                },
            ),
            patch.object(
                dashboard_app,
                "fetch_tide_times",
                return_value=[
                    {"time": "Jun 08, 8:15 AM", "type": "High", "height_ft": "4.10"}
                ],
            ),
        ):
            response = self.client.get("/api/planning")

        planning = json.loads(response.data)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(planning["location"], "Bay Head, NJ")
        self.assertEqual(planning["tide_location"], "Sandy Hook, NJ")
        self.assertEqual(planning["forecast"]["daily_high_f"], 76)
        self.assertEqual(planning["sun"]["sunset"], "8:21 PM")
        self.assertEqual(planning["tides"][0]["type"], "High")


if __name__ == "__main__":
    unittest.main()
