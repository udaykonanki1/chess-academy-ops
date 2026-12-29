# Prerequisites & Target Laptop Setup Checklist

> **Important:** Nothing needs to run on your current laptop. Push this repository to Git, clone it on your **target operations laptop** (or cloud VPS), and complete the prerequisites below before starting the stack.

---

## 1. Target Laptop Hardware & OS Requirements

| Component | Minimum | Recommended | Why |
| :--- | :--- | :--- | :--- |
| **OS** | Windows 10/11 (64-bit with WSL2), macOS 13+, or Ubuntu 22.04+ | Ubuntu 24.04 LTS or Windows 11 Pro + WSL2 | Required for Docker containers (`n8n`, `postgres`, `redis`, `scheduling-engine`) |
| **RAM** | 8 GB | 16 GB | Smoothly runs Docker Desktop + PostgreSQL 16 + Redis + n8n + FastAPI |
| **Disk Space** | 15 GB free SSD | 30+ GB SSD | Docker images, PostgreSQL WAL/audit logs, and n8n execution history |
| **Network** | Stable broadband | Always-on broadband + UPS/cloud VPS | Daily 7:00 AM reminders and live WhatsApp webhooks require the server to be online |

---

## 2. Software to Install on the Target Laptop

1. **Git**: [https://git-scm.com/downloads](https://git-scm.com/downloads)
2. **Docker Desktop** (includes Docker Compose v2): [https://www.docker.com/products/docker-desktop/](https://www.docker.com/products/docker-desktop/)
   - *Windows users:* Enable the **WSL 2 backend** during Docker Desktop installation.
3. **Python 3.11 or 3.12** *(optional outside Docker, useful for running `pytest` directly)*: [https://www.python.org/downloads/](https://www.python.org/downloads/)
4. **Public HTTPS Webhook Tunnel** *(required only if running on a laptop behind home/office Wi-Fi so Meta WhatsApp Cloud API can reach your local n8n webhook)*:
   - **Option A (Recommended, Free static domain):** **Cloudflare Tunnel (`cloudflared`)** — [https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/)
   - **Option B (Quick testing):** **ngrok** (comes with 1 free static domain) — [https://ngrok.com/download](https://ngrok.com/download)
   - *Note:* Once you move to production, hosting this exact `docker-compose.yml` on a $6–$12/mo Linux VPS (Hetzner / DigitalOcean / Google Cloud e2-medium) eliminates laptop sleep issues.

---

## 3. External Accounts, API Keys & Credentials Required

Gather these credentials before populating `.env` on your target laptop:

### A. Meta / WhatsApp Business Cloud API
- **Official Portal:** [https://developers.facebook.com/](https://developers.facebook.com/) & [https://business.whatsapp.com/](https://business.whatsapp.com/)
- **What you need:**
  1. A **Meta Business Portfolio** (Business Manager account).
  2. A **dedicated phone number** for the academy (cannot simultaneously run the consumer WhatsApp / WhatsApp Business mobile app unless using Meta Coexistence mode).
  3. Create a Meta App -> Add **WhatsApp** product -> Copy:
     - `WHATSAPP_PHONE_NUMBER_ID`
     - `WHATSAPP_BUSINESS_ACCOUNT_ID` (WABA ID)
     - **Permanent System User Access Token** (`WHATSAPP_ACCESS_TOKEN` — generated under *Business Settings -> Users -> System Users* with `whatsapp_business_messaging` and `whatsapp_business_management` permissions; do not rely on the 24-hour temporary test token).
     - Choose any random secret string for `WHATSAPP_VERIFY_TOKEN` (used when registering your webhook URL in Meta App Dashboard).
  4. Add a payment method in Meta Business Suite (Meta charges **per delivered template message** under Per-Message Pricing; incoming parent messages and up to 1,000 in-window service replies/month are free).
  5. Submit the pre-drafted **Utility Templates** (included in the Blueprint Section 10) for Meta approval (`daily_student_reminder_v1`, `daily_trainer_schedule_v1`, `schedule_change_options_v1`, `trainer_replacement_confirm_v1`, `class_update_notice_v1`).

### B. Google Cloud Project (Google Sheets API + Google Maps Routes API)
- **Official Console:** [https://console.cloud.google.com/](https://console.cloud.google.com/)
- **1. For Google Sheets Sync:**
  - Enable **Google Sheets API** and **Google Drive API**.
  - Go to *IAM & Admin -> Service Accounts* -> Create Service Account -> Download JSON key file -> save as `./secrets/google-service-account.json` (git-ignored).
  - Share your existing Chess Academy Google Sheet with the Service Account's client email (`...@....iam.gserviceaccount.com`) as **Editor**.
  - Copy the Spreadsheet ID from your Google Sheet URL (`https://docs.google.com/spreadsheets/d/<SPREADSHEET_ID>/edit`) into `GOOGLE_SHEETS_SPREADSHEET_ID`.
- **2. For Google Maps Travel & Route Matrix:**
  - **Prototyping (Zero Billing Card Required):** Mint a **Maps Demo Key** at [https://mapsplatform.google.com/maps-demo-key?utm_campaign=gmp_git_agentskills_v1](https://mapsplatform.google.com/maps-demo-key?utm_campaign=gmp_git_agentskills_v1) (supports Routes API, Geocoding API, and Places API with daily prototype limits).
  - **Production:** Enable **Routes API**, **Geocoding API**, and **Places API (New)** in Google Cloud Console -> Create an API Key (`GOOGLE_MAPS_API_KEY`) -> **Restrict the key** by IP address (your server/laptop IP) and restrict API scope strictly to *Routes API*, *Geocoding API*, and *Places API (New)*.

### C. Gemini API (WhatsApp Intent Parsing & AI Operations Assistant)
- **Official Portal:** [https://aistudio.google.com/apikey](https://aistudio.google.com/apikey)
- Generate an API key and set `GEMINI_API_KEY` in `.env`.
- Uses `gemini-3.5-flash-lite` (fast structured WhatsApp NLU), `gemini-decision-1` (`v1beta` calibrated confidence scoring to catch ambiguous parent messages), and `gemini-4-hydrogen` (natural-language AI Operations Assistant with read-only database/scheduler tools).

### D. Database (Local Docker PostgreSQL OR Supabase Managed PostgreSQL)
- **Default (Zero external signup):** `docker-compose.yml` spins up **PostgreSQL 16** locally with `btree_gist` double-booking exclusion constraints and **all 20 tables** pre-created automatically.
- **Cloud Option (Recommended when moving off laptop or connecting Looker Studio):** Create a project at [https://supabase.com/](https://supabase.com/), run `sql/001_schema.sql` in the Supabase SQL Editor, and paste the connection URI into `DATABASE_URL`. (Note: Supabase Free tier pauses after 7 days of inactivity; use Supabase Pro $25/mo or local Docker for active production).

---

## 4. Academy Business Policy Defaults to Confirm Before Go-Live

All business rules are configurable in `.env` and the `academy_policies` table (nothing is hardcoded):

| Parameter | Default in `.env.example` | Your Academy Rule |
| :--- | :--- | :--- |
| `MONTHLY_PLAN_CLASSES` | `8` | 8 classes per monthly billing cycle (typically 2/week, 60 mins each) |
| `MAX_STUDENT_COMPENSATIONS_PER_CYCLE` | `2` | Max **2** student-initiated compensation classes per 8-class plan (even if >2 or all 8 missed) |
| `MIN_CANCELLATION_NOTICE_HOURS` | `6` | Parent must inform at least `X` hours in advance (set between `4` and `24` to match your exact cutoff); later notice = class consumed |
| `COMPENSATION_EXPIRY_WEEKS` | `4` | Vacation & missed eligible classes must be completed within `X` weeks after return (plan cycle stays fixed) |
| `SOCIETY_GATE_BUFFER_MINS` | `10` | Extra minutes added on top of Google Maps travel duration for parking, security gate pass, and lift |
| `ONLINE_SETUP_BUFFER_MINS` | `5` | Buffer required before/after an online session when transitioning from another class |
| `SLOT_HOLD_TTL_MINS` | `30` | How long a proposed reschedule slot is softly held before expiring or escalating |
