#!/bin/bash
cd /vagrant
if [ -f .env ]; then
    set -a
    source .env
    set +a
fi
exec /home/vagrant/venv/bin/gunicorn wsgi:app --bind 0.0.0.0:8000 --workers 3
