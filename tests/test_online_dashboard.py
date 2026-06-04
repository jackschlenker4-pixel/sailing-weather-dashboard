import json
import os
import tempfile
import unittest

os.environ["SECRET_KEY"] = "test-secret"
os.environ["DASHBOARD_PASSWORD"] = "test-password"
os.environ["UPLOAD_API_KEY"] = "test-upload-key"
database_file = tempfile.NamedTemporaryFile(delete=False)
database_file.close()
os.environ["DATABASE_PATH"] = database_file.name

from app import app


class OnlineDashboardTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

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


if __name__ == "__main__":
    unittest.main()
