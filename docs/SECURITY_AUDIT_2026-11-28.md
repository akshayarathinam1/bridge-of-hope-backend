# Security check-up — Bridge of Hope (28 Nov 2026)

Covers all three projects: the **backend** (Django API), the **public website** and the **admin dashboard**.

## The short version

Your site was already in better shape than most "vibe coded" projects. Sign-in, payments and
role checks were built carefully. I found **no leaked keys and no way for a stranger to read
donor data**. I closed the gaps that were left, updated libraries with known bugs, and tested
that everything still works.

**Overall: good.** Three things need you (see "What you need to do").

---

## What I fixed

| # | Problem (in plain words) | What I did |
|---|---|---|
| 1 | The Django admin page at `/bh-admin/` was live in production. It signs in with **just a password**, skipping the emailed-code sign-in your dashboard uses: a back door. | It's now **off in production**. Turn it on only if you need it with `DJANGO_ADMIN_ENABLED=True`, and move it with `DJANGO_ADMIN_PATH`. |
| 2 | The API docs (`/api/docs/`, `/api/schema/`) were public and listed every endpoint, which is a map for attackers. | **Off in production** (turn back on with `API_DOCS_ENABLED=True`). |
| 3 | Neither website sent security headers, so browsers had no rules against injected scripts or being framed by fake sites. | Added a Content-Security-Policy (only your site, your API and Razorpay may run code), HSTS, anti-framing, no-sniff, Referrer and Permissions policies to **both** websites. Also added extra headers on the API. |
| 4 | If the admin dashboard was ever deployed without `NEXT_PUBLIC_USE_MOCKS=false`, it fell back to **demo mode**, where anyone signs in with the code `000000`. | Demo mode now only happens in local development, never in a production build unless you ask for it. |
| 5 | Two backend libraries had known security bugs: Django REST Framework 3.15.2 (5 issues) and SimpleJWT 5.3.1 (1 issue). | Upgraded to **3.18.2** and **5.5.1**. All 60 backend tests pass. |
| 6 | The admin dashboard had 4 moderate library warnings. | Fixed. Both websites now report **0 known vulnerabilities**, and their libraries are updated to the latest safe minor versions. |
| 7 | The background worker (Celery) used **development** settings by default (debug on, any website allowed to call the API) if the environment variable was missing. | It now uses production settings by default, the same as the web server. |
| 8 | The contact and volunteer forms accepted messages of any size, so someone could stuff the database. | Limited to 5,000 characters on both the website and the server. |
| 9 | Production could start with a placeholder secret key or `ALLOWED_HOSTS=*`. | Production now **refuses to start** in either case, so the mistake gets noticed. |
| 10 | Small cleanups | Removed an unused debug task. Cookies are HTTP-only in production. Added the Referrer and Cross-Origin-Opener policies. Removed a header setting that no longer does anything. |

## What was already good (no change needed)

- **API keys / env files**: `.env` and `.env.local` were **never committed** in any of the 3 repos (I checked the full git history). `.gitignore` files are correct. Only the public Razorpay *key id* is shown to browsers, which is how Razorpay is meant to work.
- **Passwords**: the dashboard doesn't use passwords at all. Sign-in is a 6-digit emailed code, stored only as a hash, 5 tries max, expires in 10 minutes. Django's own passwords use its standard secure hashing (PBKDF2), with a 12-character minimum.
- **Who can see what**: every admin endpoint checks the user's role on the server. Staff can't see donor names, PAN or exports; only Super Admins can. Deactivated users are locked out at once.
- **Rate limits**: sign-in (10/min), donations (10/min), contact form (5/min), plus 60/min for everyone else. Lockout after 5 failed logins.
- **CORS**: only your own websites may call the API in production.
- **Database**: all queries go through Django's ORM (no raw SQL), so no SQL injection. Production forces an encrypted (SSL) connection.
- **XSS**: React and Django escape all text automatically; emails escape user input; CSV exports block "Excel formula" tricks.
- **Payments**: Razorpay payments and webhooks are signature-checked before anything is marked paid.
- **Debug mode**: always off in production.
- **Exposed files**: nothing sensitive in either `public/` folder.

## What you need to do

1. **Your C: drive is full (0 MB free).** This broke tools during the check and will break your
   computer soon. Free some space (Disk Cleanup, empty Downloads/Recycle Bin).
2. **A local git stash holds a database dump** (`sqlite_dump.json` with 6 user accounts and their
   password hashes, inside `stash@{0}` in the backend repo, made by GitHub Desktop). It was **never
   pushed**, so it's not public. But don't push or apply it carelessly. Once you've checked that the
   stash has nothing else you need, delete it (GitHub Desktop → Stashed changes → Discard).
3. **On Render (backend hosting), check these environment variables:**
   - `DJANGO_SECRET_KEY`: at least 32 random characters (50 is best), or the app won't start now.
   - `DJANGO_SETTINGS_MODULE=config.settings.production`: so `migrate` and the worker use production settings too.
   - Only if you still use the Django admin page: `DJANGO_ADMIN_ENABLED=True` (and pick a secret `DJANGO_ADMIN_PATH`).
4. **On Vercel (admin dashboard)**: make sure `NEXT_PUBLIC_USE_MOCKS=false` and
   `NEXT_PUBLIC_MOCK_AUTH=false` are set. They're now safe by default anyway.

## Smaller things to know (not urgent)

- The admin dashboard keeps its sign-in "refresh" token in the browser's local storage. That's
  only risky if someone manages to inject a script, which the new Content-Security-Policy now
  blocks. Moving it to a secure cookie would be stronger but needs a bigger rewrite.
- Your backend's local Python (3.14) is gone from this computer, so `venv` no longer runs. Recreate it with
  `py -3.12 -m venv venv` (or reinstall Python 3.14) and `pip install -r requirements.txt`.
- Your local Postgres password is short. That's fine because it only runs on your own machine.
- Big version jumps (TypeScript 7, ESLint 10, framer-motion 14) weren't applied. They're not
  security fixes and could break things. Do them separately when you have time.

## How I checked it still works

- Backend: `manage.py check` clean, **60/60 tests pass** with the new library versions.
- In production mode: `/bh-admin/` and `/api/docs/` return 404, admin APIs return 401 without
  sign-in, and all security headers are present.
- Both websites: production builds succeed.
- Public website: loaded the donate page, **opened the Razorpay checkout and confirmed the new
  security policy blocks nothing** it needs.
- Not tested: a full real payment end-to-end, and the admin dashboard against a running backend.
  Try one test donation and one dashboard sign-in after you deploy.

## Files changed

- Backend: `config/settings/base.py`, `config/settings/production.py`, `config/urls.py`,
  `config/celery.py`, `config/security.py` (new), `apps/inquiries/serializers.py`,
  `requirements.txt`, `.env.example`, `README.md`
- Public website: `next.config.ts`, `src/app/contact/page.tsx`, `src/app/get-involved/page.tsx`,
  `package-lock.json`
- Admin dashboard: `next.config.ts`, `src/lib/config.ts`, `README.md`, `package-lock.json`

Nothing has been committed yet.
