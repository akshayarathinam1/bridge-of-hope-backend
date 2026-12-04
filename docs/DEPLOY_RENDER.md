# Deploying the backend on Render

This guide puts the Django API on Render's free plan, with the database on Supabase and
uploaded files (receipts, photos) on Cloudflare R2.

## What the repo already has

| File | What it does |
|------|--------------|
| `requirements.txt` | Includes `gunicorn` (web server), `whitenoise` (serves admin CSS/JS), `dj-database-url` (reads `DATABASE_URL`) and `psycopg[binary]` + `psycopg2-binary` (PostgreSQL drivers) |
| `build.sh` | Render's build step: installs packages, runs `collectstatic`, `migrate` and `createcachetable` |
| `render.yaml` | Blueprint that creates the web service with every environment variable listed, and a `/health/` check so a broken deploy never replaces a working one |
| `config/settings/production.py` | HTTPS, security headers, R2 storage, WhiteNoise, and the database cache when there is no Redis |

You don't need to change any code to deploy.

## Before you start

Have these ready:

1. **Code on GitHub**, with `build.sh` and `render.yaml` on the `main` branch.
2. **Supabase database**: the *Session pooler* connection string (*Connect → Session pooler*,
   port 5432). Turn off the Data API first (see *Database (Supabase)* in the README).
3. **Cloudflare R2 bucket**: bucket name, access key ID, secret key and the endpoint URL
   (`https://<account-id>.r2.cloudflarestorage.com`). Production won't start without these.
4. **Resend API key** for emails.
5. **Razorpay keys** (test keys are fine to start with).
6. The URLs of the public site and the admin dashboard on Vercel.

## Option A: Blueprint (recommended)

1. Sign in at [dashboard.render.com](https://dashboard.render.com) with GitHub.
2. Click **New → Blueprint** and pick the `bridge-of-hope-backend` repository.
3. Render reads `render.yaml` and shows one service, **bridge-of-hope-api**.
   It asks for every value marked `sync: false`. Fill them in (see the table below).
   `DJANGO_SECRET_KEY` is generated for you.
4. Click **Apply**. The first build takes about 3–5 minutes.
5. When the log shows `Your service is live`, open
   `https://bridge-of-hope-api.onrender.com/health/` (your name may differ).
   You should see `{"status": "ok"}`.

## Option B: Create the web service by hand

1. **New → Web Service** → connect the repository.
2. Fill in:

   | Field | Value |
   |-------|-------|
   | Language | Python 3 |
   | Branch | `main` |
   | Region | Singapore |
   | Build Command | `bash build.sh` |
   | Start Command | `gunicorn config.wsgi:application --bind 0.0.0.0:$PORT --workers 2 --timeout 60` |
   | Health Check Path (under *Advanced*) | `/health/` |
   | Instance Type | Free |

3. Under **Environment Variables**, add the values from the table below.
4. Click **Create Web Service**.

## Environment variables

| Key | Value |
|-----|-------|
| `PYTHON_VERSION` | `3.12.10` (matches local development) |
| `DJANGO_SETTINGS_MODULE` | `config.settings.production` |
| `DEBUG` | `False` |
| `DJANGO_SECRET_KEY` | 50 random characters. Generate one with the command below |
| `ALLOWED_HOSTS` | Your custom domain, e.g. `api.bhfoundations.com`. The `.onrender.com` address is allowed automatically |
| `DATABASE_URL` | Supabase session pooler string |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_STORAGE_BUCKET_NAME`, `AWS_S3_ENDPOINT_URL` | From Cloudflare R2 |
| `AWS_S3_REGION_NAME` | `auto` |
| `RESEND_API_KEY` | From Resend |
| `DEFAULT_FROM_EMAIL`, `ADMIN_EMAIL` | Sender and admin addresses |
| `FRONTEND_URL`, `PRODUCTION_FRONTEND_URL` | Public site URL, e.g. `https://bh-foundations.vercel.app` |
| `ADMIN_URL` | Admin dashboard URL, `https://admin.bhfoundations.com` (sign-in links in emails point here) |
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` | From Razorpay |
| `PUBLIC_SITE_REVALIDATE_URL`, `REVALIDATE_SECRET` | `https://<public-site>/api/revalidate` and the same secret as the public site |
| `SENTRY_DSN` | Optional |
| `NUM_PROXIES` | `1` |

Leave `REDIS_URL` **unset** on the free plan. Background jobs (receipt emails) then run inside
the web request, and the cache uses the `django_cache` table that `build.sh` creates.

Generate a secret key locally:

```powershell
.\venv\Scripts\python.exe -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

## After the first deploy

1. **Create the first admin user.** The free plan has no Shell tab, so run this on your own
   computer with `DATABASE_URL` in your local `.env` pointing at Supabase (and `DB_SSL_REQUIRE=True`):

   ```powershell
   .\venv\Scripts\python.exe manage.py createsuperuser
   ```

   Then set `DATABASE_URL` back to your local database.
2. **Point the frontends at the API.** Set the API URL in the public site and the admin
   dashboard on Vercel to `https://bridge-of-hope-api.onrender.com`, then redeploy them.
3. **Razorpay webhook.** In the Razorpay dashboard add the webhook URL
   `https://bridge-of-hope-api.onrender.com/api/v1/webhooks/razorpay/` with the same secret as
   `RAZORPAY_WEBHOOK_SECRET`.
4. **Custom domain (optional).** *Settings → Custom Domains → Add*, add the CNAME record
   Render shows at your DNS provider, then add the domain to `ALLOWED_HOSTS`.

## Every later deploy

Push to `main`. Render rebuilds automatically, and `build.sh` applies any new migrations.

## Free plan notes

- **Sleeps after 15 minutes idle.** The first request after that takes 30–60 seconds.
  To keep it awake, point an uptime monitor (e.g. UptimeRobot, every 5–10 minutes) at `/health/`.
  This also keeps a free Supabase project from pausing.
- **No background worker or shell.** Upgrade to a paid instance if you need them, add a Redis
  (Key Value) instance, set `REDIS_URL` on both services, and add a Background Worker with
  `celery -A config worker -B --loglevel=info --scheduler django_celery_beat.schedulers:DatabaseScheduler`.
- **Disk is wiped on each deploy.** That's why uploads go to R2, not `media/`.

## Troubleshooting

| Symptom in the Render log | Fix |
|---------------------------|-----|
| `ModuleNotFoundError: No module named 'app'` (log shows `Running 'gunicorn app:app'`) | The service was created with Render's default commands. In *Settings*, set Build Command to `bash build.sh` and Start Command to the gunicorn command in Option B, then redeploy |
| `DJANGO_SECRET_KEY is missing or too weak` | Set a 50-character random key |
| `UndefinedValueError: AWS_ACCESS_KEY_ID not found` | Add all four `AWS_*` variables |
| `DisallowedHost` / 400 Bad Request | Add the domain to `ALLOWED_HOSTS` |
| `could not translate host name` / connection timeout | Use the Supabase **session pooler** URL, not the direct host |
| Frontend shows CORS errors | Check `FRONTEND_URL`, `PRODUCTION_FRONTEND_URL` and `ADMIN_URL` have no trailing typo and use `https://` |
| `bash\r: No such file` | `build.sh` has Windows line endings. `.gitattributes` prevents this; re-save it with LF endings |
| Admin page has no styling | `collectstatic` failed in the build. Check the build log above it |
| Deploy stuck on *health check failed*, old version stays live | `/health/` returns 503 when the database can't be reached. Check `DATABASE_URL` (session pooler, correct password) |
