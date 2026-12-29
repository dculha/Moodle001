"""Runs the site outside development: .venv/bin/gunicorn config.wsgi"""

import os

bind = os.environ.get("LMS_BIND", "127.0.0.1:8000")
workers = int(os.environ.get("LMS_WORKERS", "4"))
threads = 4  # each thread uses one database connection
timeout = 60
