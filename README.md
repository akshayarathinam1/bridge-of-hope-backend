# Bridge of Hope Foundation — Backend API

Production-grade Django + DRF backend for [bh-foundations.vercel.app](https://bh-foundations.vercel.app/).

Handles **Razorpay payments**, **80G receipt generation**, **campaign management**, and **CMS content** for the NGO website.

---

## Tech Stack

| Layer           | Choice                                  |
| --------------- | --------------------------------------- |
| API Framework   | Django 5.1 + Django REST Framework      |
| Database        | PostgreSQL                              |
| Cache / Broker  | Redis                                   |
| Background Jobs | Celery + Celery Beat                    |
| Payments        | Razorpay (UPI, cards, netbanking, subs) |
| Receipt PDFs    | WeasyPrint                              |
| File Storage    | AWS S3 / Cloudflare R2                  |
| Email           | Resend (SMTP)                           |
| Auth            | JWT (SimpleJWT)                         |
| API Docs        | drf-spectacular (Swagger + ReDoc)       |
| Monitoring      | Sentry                                  |
| Deployment      | Render.com                              |

---

## Project Structure

```
bridge-of-hope-backend/
├── config/                  # Django project config
│   ├── settings/
│   │   ├── base.py          # Shared settings
│   │   ├── development.py   # Local dev overrides
│   │   └── production.py    # Render/production settings
│   ├── urls.py              # Main URL routing
│   ├── celery.py            # Celery app config
│   ├── wsgi.py              # WSGI entry point
│   └── exceptions.py        # Custom DRF error envelope
├── apps/
│   ├── campaigns/           # Causes / fundraising campaigns
│   ├── donors/              # Donor profiles (name, PAN, address)
│   ├── donations/           # Orders, payments, subscriptions
│   │   └── razorpay_client.py  # Razorpay API + signature verification
│   ├── receipts/            # 80G receipt numbering + PDF generation
│   │   └── pdf_generator.py    # WeasyPrint PDF builder
│   ├── webhooks/            # Razorpay webhook handler (source of truth)
│   ├── content/             # CMS: hero, about, programs, gallery, events, FAQs
│   ├── inquiries/           # Contact form + CSR partnership submissions
│   ├── accounts/            # JWT auth endpoints
│   └── celery_tasks/        # Background tasks (receipt email, admin alerts)
├── templates/
│   └── receipts/
│       └── 80g_receipt.html # Receipt PDF template
├── manage.py
├── requirements.txt
├── Procfile                 # Render.com deployment
├── .env.example             # Environment variables template
└── .gitignore
```

---

## Quick Start (Local Development)

### 1. Clone & install

```bash
git clone https://github.com/your-org/bridge-of-hope-backend.git
cd bridge-of-hope-backend
python -m venv venv
venv\Scripts\activate          # Windows
pip install -r requirements.txt
```

### 2. Set up environment variables

```bash
copy .env.example .env
# Edit .env with your Razorpay test keys, database credentials, etc.
```

### 3. Database setup

```bash
# Create PostgreSQL database (or use SQLite for quick testing)
python manage.py migrate
python manage.py createsuperuser
```

### 4. Load sample data (optional)

```bash
python manage.py shell
# >>> from apps.campaigns.models import Campaign
# >>> Campaign.objects.create(name="Education Fund", slug="education-fund", goal_paise=50000000)
```

### 5. Run the server

```bash
# Terminal 1: Django dev server
python manage.py runserver

# Terminal 2: Celery worker (for receipt generation)
celery -A config.celery worker --loglevel=info

# Terminal 3: Redis (must be running)
# Download Redis for Windows or use Docker:
# docker run -d -p 6379:6379 redis:alpine
```

### 6. Visit

- **API Docs**: http://localhost:8000/api/docs/
- **Admin Panel**: http://localhost:8000/bh-admin/
- **ReDoc**: http://localhost:8000/api/redoc/

---

## Payment Flow

```
┌─────────────┐     POST /create-order/      ┌───────────────┐
│   Frontend   │ ──────────────────────────── │  Django API   │
│  (Next.js)   │    ← razorpay_order_id       │               │
│              │                              │  Creates:     │
│  Opens       │                              │  - Donor row  │
│  Razorpay    │     POST /verify/            │  - Donation   │
│  Checkout    │ ──────────────────────────── │    (CREATED)  │
│              │    ← "verified"              │               │
└─────────────┘                              └───────────────┘
                                                    ▲
                   Webhook POST                     │
┌─────────────┐   payment.captured           ┌──────┴────────┐
│  Razorpay    │ ──────────────────────────── │  Webhook      │
│  Server      │                              │  Handler      │
└─────────────┘                              │               │
                                              │  1. Verify sig│
                                              │  2. Mark PAID │
                                              │  3. Update    │
                                              │     campaign  │
                                              │     total     │
                                              │  4. Queue     │
                                              │     receipt   │
                                              │     task      │
                                              └──────┬────────┘
                                                     │
                                              ┌──────▼────────┐
                                              │  Celery Task   │
                                              │               │
                                              │  1. Generate  │
                                              │     80G PDF   │
                                              │  2. Upload S3 │
                                              │  3. Email     │
                                              │     donor     │
                                              └───────────────┘
```

---

## API Endpoints

### Public (no auth)

| Method | Endpoint                        | Description                     |
| ------ | ------------------------------- | ------------------------------- |
| GET    | `/api/v1/campaigns/`            | List active campaigns           |
| GET    | `/api/v1/campaigns/<slug>/`     | Campaign detail + preset amounts|
| POST   | `/api/v1/donations/create-order/` | Create Razorpay order         |
| POST   | `/api/v1/donations/verify/`     | Verify payment signature        |
| POST   | `/api/v1/webhooks/razorpay/`    | Razorpay webhook (signature-verified) |
| POST   | `/api/v1/inquiries/`            | Contact / CSR form submission   |
| GET    | `/api/v1/content/hero/`         | Hero section                    |
| GET    | `/api/v1/content/impact-stats/` | Impact counters                 |
| GET    | `/api/v1/content/about/`        | About sections                  |
| GET    | `/api/v1/content/team/`         | Team members                    |
| GET    | `/api/v1/content/programs/`     | Programs list                   |
| GET    | `/api/v1/content/gallery/`      | Photo gallery                   |
| GET    | `/api/v1/content/events/`       | Events list                     |
| GET    | `/api/v1/content/faqs/`         | FAQs                            |

### Admin (JWT required)

| Method | Endpoint                                | Description           |
| ------ | --------------------------------------- | --------------------- |
| POST   | `/api/v1/auth/token/`                   | Get JWT tokens (Admin/SuperAdmin only) |
| POST   | `/api/v1/auth/token/refresh/`           | Refresh access token  |
| POST   | `/api/v1/auth/logout/`                  | Blacklist refresh token |
| GET    | `/api/v1/auth/me/`                      | Current user + role   |
| *      | `/api/v1/admin/...`                     | Dashboard, donations, subscriptions, donors, receipts, campaigns, inquiries, content, users — see `/api/docs/` |

Donors download receipts with the secret link from `GET /api/v1/donations/<donation_id>/status/`
(`/api/v1/receipts/download/<access_token>/`); receipt numbers are sequential and are never used as a download key.

---

## Security Measures

- **Razorpay HMAC signature verification** on all payments and webhooks
- **Idempotent webhook processing** — duplicate events silently ignored
- **Atomic campaign totals** — F() expressions prevent race conditions
- **Rate limiting** — 10 req/min on donate, 5 req/min on contact forms
- **PAN masking** — middle digits hidden in admin views
- **django-axes** — brute-force login protection
- **HTTPS-only** in production with HSTS, CSP, X-Frame-Options
- **No PII in Sentry** — `send_default_pii=False`
- **DPDP Act compliance** — consent timestamp, minimal data collection

---

## Deployment (Render.com)

1. Push to GitHub
2. Connect repo to Render
3. Create **Web Service** → `pip install -r requirements.txt && python manage.py migrate`
4. Create **Background Worker** → `celery -A config.celery worker --loglevel=info`
5. Add **Managed PostgreSQL** and **Redis** instances
6. Set environment variables from `.env.example`
7. Set `DJANGO_SETTINGS_MODULE=config.settings.production`

---

## License

Private — Bridge of Hope Foundation
