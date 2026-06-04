import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


LOCAL_STATION_URL = os.getenv("LOCAL_STATION_URL", "http://127.0.0.1:7000/weather")
ONLINE_UPLOAD_URL = os.getenv("ONLINE_UPLOAD_URL")
UPLOAD_API_KEY = os.getenv("UPLOAD_API_KEY")
UPLOAD_INTERVAL_SECONDS = float(os.getenv("UPLOAD_INTERVAL_SECONDS", "10"))


def fetch_local_reading():
    with urlopen(LOCAL_STATION_URL, timeout=8) as response:
        return json.loads(response.read().decode("utf-8"))


def upload_reading(reading):
    body = json.dumps(reading).encode("utf-8")
    request = Request(
        ONLINE_UPLOAD_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-API-Key": UPLOAD_API_KEY,
        },
        method="POST",
    )

    with urlopen(request, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def validate_config():
    missing = []

    if not ONLINE_UPLOAD_URL:
        missing.append("ONLINE_UPLOAD_URL")

    if not UPLOAD_API_KEY:
        missing.append("UPLOAD_API_KEY")

    if missing:
        names = ", ".join(missing)
        raise SystemExit(f"Missing required environment variable(s): {names}")


def main():
    validate_config()
    print("Starting station uploader")
    print(f"Local station: {LOCAL_STATION_URL}")
    print(f"Online upload: {ONLINE_UPLOAD_URL}")

    while True:
        try:
            reading = fetch_local_reading()
            result = upload_reading(reading)
            print(
                "Uploaded reading:",
                result.get("reading", {}).get("updated_at", "ok"),
                flush=True,
            )
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
            print(f"Upload failed: {exc}", flush=True)

        time.sleep(UPLOAD_INTERVAL_SECONDS)


if __name__ == "__main__":
    main()
