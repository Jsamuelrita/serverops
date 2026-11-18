import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import psutil

CONFIG_PATH = Path(__file__).parent / "config.json"


def collect_metrics():
    return {
        "cpu_percent": psutil.cpu_percent(interval=1),
        "memory_percent": psutil.virtual_memory().percent,
        "disk_percent": psutil.disk_usage("/").percent,
        "uptime_seconds": int(time.time() - psutil.boot_time()),
        "cpu_count": psutil.cpu_count(),
    }


def load_config():
    try:
        with open(CONFIG_PATH) as f:
            config = json.load(f)
    except FileNotFoundError:
        sys.exit(f"Missing {CONFIG_PATH}. Copy config.example.json to config.json.")
    except json.JSONDecodeError as error:
        sys.exit(f"config.json is not valid JSON: {error}")
    for key in ("backend_url", "server_name", "token", "interval_seconds"):
        if key not in config:
            sys.exit(f"config.json is missing '{key}'")
    return config


def send_reading(config, metrics):
    payload = {"server_name": config["server_name"], **metrics}
    request = urllib.request.Request(
        config["backend_url"].rstrip("/") + "/readings",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-API-Key": config["token"]},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        return response.status


def main():
    config = load_config()
    print(f"Sending readings for {config['server_name']} to {config['backend_url']}")
    while True:
        metrics = collect_metrics()
        now = time.strftime("%H:%M:%S")
        try:
            status = send_reading(config, metrics)
            print(f"{now} sent, backend replied {status}")
        except urllib.error.HTTPError as error:
            print(f"{now} backend rejected the reading: {error.code}")
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            print(f"{now} could not reach backend: {error}")
        time.sleep(config["interval_seconds"])


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Stopped.")