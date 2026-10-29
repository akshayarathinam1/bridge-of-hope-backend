# API Testing Tutorial — Bridge of Hope Foundation

> **Your server is running at:** http://localhost:8000  
> **Your superuser:** `testuser12`

---

## Method A — Test via Swagger UI (Browser)

Swagger UI is built-in. No extra tools needed.

---

### Tutorial 1 — Open Swagger UI

Open your browser and go to:

```
http://localhost:8000/api/docs/
```

You will see a list of all API endpoints grouped by category.

---

### Tutorial 2 — Get Your Bearer Token (Login)

**Step 1.** In Swagger UI, scroll to the **auth** section  
**Step 2.** Click on `POST /api/v1/auth/token/`  
**Step 3.** Click the **Try it out** button (top right of the endpoint)  
**Step 4.** Replace the body with:

```json
{
  "username": "testuser12",
  "password": "your_password_here"
}
```

**Step 5.** Click the blue **Execute** button  
**Step 6.** Scroll down to see the **Response body:**

```json
{
  "access": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "refresh": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
}
```

**Step 7.** Copy the entire `access` value (the long string)

---

### Tutorial 3 — Authorize Swagger UI

**Step 1.** Click the **Authorize 🔒** button at the top right of Swagger UI  
**Step 2.** In the popup, type exactly this (with the word Bearer):

```
Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...
```

*(paste your actual token after the word Bearer)*

**Step 3.** Click **Authorize** → then **Close**

The 🔒 icon is now **locked** — you are authenticated for all requests.

---

### Tutorial 4 — Test Campaign List (No Auth Needed)

**Step 1.** Scroll to the **campaigns** section  
**Step 2.** Click `GET /api/v1/campaigns/`  
**Step 3.** Click **Try it out** → **Execute**  
**Step 4.** Expected result:

```json
{
  "count": 0,
  "results": []
}
```

Empty is fine. Add a campaign in admin first: http://localhost:8000/bh-admin/

---

### Tutorial 5 — Test Contact Form (No Auth Needed)

**Step 1.** Scroll to the **inquiries** section  
**Step 2.** Click `POST /api/v1/inquiries/`  
**Step 3.** Click **Try it out**  
**Step 4.** Paste this body:

```json
{
  "full_name": "Test User",
  "email": "test@example.com",
  "phone": "9876543210",
  "inquiry_type": "general",
  "subject": "Test from Swagger",
  "message": "This is a test message sent from Swagger UI to verify the API is working correctly."
}
```

**Step 5.** Click **Execute**  
**Step 6.** Expected result (status 201):

```json
{
  "success": true,
  "message": "Thank you! We'll get back to you shortly."
}
```

---

## Method B — Test via Postman

---

### Tutorial 6 — Import the Collection

**Step 1.** Open Postman  
**Step 2.** Click **Import** (top left)  
**Step 3.** Select the file:

```
d:\Github\bridge-of-hope-backend\Bridge_of_Hope_API.postman_collection.json
```

**Step 4.** Click **Import**  
**Step 5.** You will see **"Bridge of Hope Foundation — Backend API"** in your collections

---

### Tutorial 7 — Set Your Base URL

**Step 1.** Click the collection name  
**Step 2.** Go to **Variables** tab  
**Step 3.** Confirm `base_url` is set to:

```
http://localhost:8000/api/v1
```

---

### Tutorial 8 — Login and Get Token in Postman

**Step 1.** Open **🔐 Auth → Get Tokens (Login)**  
**Step 2.** In the Body, update the credentials:

```json
{
  "username": "testuser12",
  "password": "your_password_here"
}
```

**Step 3.** Click **Send**  
**Step 4.** You will see the response:

```json
{
  "access": "eyJhbGci...",
  "refresh": "eyJhbGci..."
}
```

**Step 5.** The **test script runs automatically** and saves the token to `{{access_token}}`  
**Step 6.** Check it: click the collection → **Variables** → you will see `access_token` filled in

> ✅ All protected requests now automatically use `Bearer {{access_token}}`

---

### Tutorial 9 — Test All Endpoints in Order

Run these requests in the collection one by one:

| Step | Folder | Request | Expected Status |
|------|--------|---------|----------------|
| 1 | 🔐 Auth | Get Tokens (Login) | `200` |
| 2 | 🏕️ Campaigns | List Active Campaigns | `200` |
| 3 | 📄 Content | FAQs | `200` |
| 4 | 📬 Inquiries | General Inquiry ✅ | `201` |
| 5 | 📬 Inquiries | Validation Error ❌ | `400` |
| 6 | 💳 Donations | Step 1 — Create Order | `201` *(needs Razorpay keys)* |
| 7 | 💳 Donations | Step 2 — Verify Payment | `200` *(needs real payment ID)* |

---

### Tutorial 10 — Add Test Data via Admin Panel

Before testing content endpoints, add data:

**Step 1.** Go to http://localhost:8000/bh-admin/  
**Step 2.** Login: `testuser12` / your password  
**Step 3.** Add a **Campaign:**
- Name: `Education Fund`
- Slug: `education-fund`  
- Goal (paise): `5000000`
- Is Active: ✅

**Step 4.** Add a **FAQ:**
- Question: `Is my donation tax deductible?`
- Answer: `Yes, eligible for 80G deduction.`
- Is Active: ✅

**Step 5.** Now test again:
```
GET http://localhost:8000/api/v1/campaigns/     → returns Education Fund
GET http://localhost:8000/api/v1/content/faqs/  → returns your FAQ
```

---

## Error Cheat Sheet

| You see | What it means | Fix |
|---------|--------------|-----|
| `500 Internal Server Error` | Server crash | Check the `py manage.py runserver` terminal for traceback |
| `401 Unauthorized` | Token missing or expired | Run login request again → new token auto-saved |
| `400 Bad Request` | Validation failed | Read the `errors` field in response for details |
| `404 Not Found` | Wrong URL or slug | Check the slug in admin matches what you used |
| `429 Too Many Requests` | Rate limited | Wait 60 seconds |
| `No module named ...` | Import error | Check the terminal — likely a missing package |

---

## Quick Links

| URL | What it is |
|-----|-----------|
| http://localhost:8000/api/docs/ | Swagger UI — interactive docs |
| http://localhost:8000/api/redoc/ | ReDoc — read-only docs |
| http://localhost:8000/api/schema/ | Raw OpenAPI JSON/YAML schema |
| http://localhost:8000/bh-admin/ | Django admin panel |

---

## Tips

- **Swagger is read-only for webhooks** — use Razorpay Dashboard → Webhooks → Test for real webhook events
- **Token lasts 60 minutes** — when expired, use `POST /auth/token/refresh/` with your `refresh` token
- **Donations need Razorpay keys** — get free test keys from https://dashboard.razorpay.com/app/keys and add to `.env`
- **Check admin after each test** — admin panel shows exactly what was created in the database
