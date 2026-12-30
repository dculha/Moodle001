"""NFR-1: 95% of requests within 1 second with 50 simultaneous users.

    .venv/bin/python loadtest/run.py
    .venv/bin/python loadtest/run.py 10    # a trial of 10 seconds, not a real result

Takes about a minute and a half. Uses its own database, lms_load, and a
temporary folder for uploads, and removes both afterwards. The report
is saved as loadtest/results/report.html.
"""

import os
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import psycopg

BASE_DIR = Path(__file__).resolve().parent.parent
RESULTS = BASE_DIR / "loadtest" / "results"
ADDRESS = "127.0.0.1:8099"
DATABASE = "lms_load"
SECONDS = int(sys.argv[1]) if len(sys.argv) > 1 else 60


def drop_database(create=False):
    with psycopg.connect(
        dbname="postgres",
        user=os.environ.get("LMS_DB_USER", "lms"),
        password=os.environ.get("LMS_DB_PASSWORD", "lms"),
        host=os.environ.get("LMS_DB_HOST", "localhost"),
        port=os.environ.get("LMS_DB_PORT", "5432"),
        autocommit=True,
    ) as connection:
        connection.execute(f"drop database if exists {DATABASE}")
        if create:
            connection.execute(f"create database {DATABASE}")


def wait_until_ready(server):
    deadline = time.monotonic() + 20
    while True:
        try:
            return urllib.request.urlopen(f"http://{ADDRESS}/", timeout=5)
        except urllib.error.URLError:
            if server.poll() is not None or time.monotonic() > deadline:
                sys.exit("The site did not start.")
            time.sleep(0.1)


def main():
    RESULTS.mkdir(exist_ok=True)
    drop_database(create=True)
    with tempfile.TemporaryDirectory() as media:
        env = os.environ | {
            "LMS_DB_NAME": DATABASE,
            "LMS_MEDIA_ROOT": media,
            "LMS_DEBUG": "0",
            "LMS_SECRET_KEY": "load-test-only",
            "LMS_ALLOWED_HOSTS": "127.0.0.1",
            "LMS_SITE_URL": f"http://{ADDRESS}",
            "LMS_BIND": ADDRESS,
        }

        def run(*command):
            subprocess.run([sys.executable, *command], cwd=BASE_DIR, env=env, check=True)

        run("manage.py", "migrate", "--verbosity=0")
        run("manage.py", "collectstatic", "--noinput", "--verbosity=0")
        run("loadtest/create_data.py")
        server = subprocess.Popen(
            [sys.executable, "-m", "gunicorn", "config.wsgi", "--log-level=warning"],
            cwd=BASE_DIR,
            env=env,
            start_new_session=True,
        )
        try:
            wait_until_ready(server)
            result = subprocess.run(
                [
                    *(sys.executable, "-m", "locust"),
                    *("--locustfile", "loadtest/locustfile.py"),
                    *("--host", f"http://{ADDRESS}"),
                    *("--headless", "--only-summary"),
                    *("--users", "50", "--spawn-rate", "10"),
                    *("--run-time", f"{SECONDS}s"),
                    *("--html", str(RESULTS / "report.html")),
                    *("--csv", str(RESULTS / "report")),
                ],
                cwd=BASE_DIR,
            )
        finally:
            os.killpg(server.pid, signal.SIGTERM)
            server.wait()
            drop_database()
    sys.exit(result.returncode)


if __name__ == "__main__":
    main()
