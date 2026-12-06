#!/usr/bin/env bash
# Render build script: install packages, collect static files, update the database.
# Render runs this on every deploy (Build Command: bash build.sh).
set -o errexit

pip install --upgrade pip
pip install -r requirements.txt

# Admin CSS/JS, served by WhiteNoise from gunicorn
python manage.py collectstatic --noinput

# Render's free plan has no pre-deploy step, so the database is updated here
python manage.py migrate --noinput
python manage.py createcachetable
python manage.py seed_campaigns

# Free plan has no Shell tab: create the dashboard owner from ADMIN_BOOTSTRAP_EMAIL (no-op if unset)
python manage.py ensure_dashboard_admin
