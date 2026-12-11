# gunicorn reads this automatically from the working directory.
import multiprocessing
import os

# Only on localhost: nginx is the only thing allowed to talk to the app.
bind = os.environ.get("DEVROOM_BIND", "127.0.0.1:8000")
workers = int(os.environ.get("DEVROOM_WORKERS", multiprocessing.cpu_count() * 2 + 1))
timeout = 30
graceful_timeout = 20
accesslog = "-"  # stdout -> journald
errorlog = "-"
forwarded_allow_ips = "127.0.0.1"
