# Chess Academy AI Operations & Automation System

End-to-end operations automation, deterministic centralized scheduling, Google Maps Routes API v2 travel feasibility engine, WhatsApp Business workflows (n8n), Google Sheets two-way bridge, CRM lead tracker, and Gemini-powered Operations Assistant.

## Repository Layout

```text
chess-academy-ops/
├── PREREQUISITES.md              # Complete checklist for your target laptop & API accounts
├── README.md                     # Quickstart & Git transfer guide
├── docs/
│   ├── MASTER_BLUEPRINT.md       # Complete 20-Section System Architecture Blueprint
│   └── N8N_18_WORKFLOWS_REFERENCE.md # Node-by-node spec for all 18 n8n workflows
├── .env.example                  # All environment variables & configurable academy policies
├── docker-compose.yml            # PostgreSQL 16 + Redis + FastAPI Scheduling Engine + n8n
├── Dockerfile                    # Container build for the FastAPI Scheduling Engine
├── requirements.txt              # Python 3.11+ dependencies
├── sql/
│   ├── 001_schema.sql            # 20+ relational tables, btree_gist anti-double-booking, audit triggers
│   └── 002_seed_sample_data.sql  # Sample trainers, societies, 1-on-1 & group batches, sessions, leads
├── engine/
│   ├── config.py                 # Typed environment & policy settings
│   ├── models.py                 # Pydantic schemas for scheduling, travel, compensation, NLU, CRM
│   ├── policy.py                 # 8-class cycle, 2-comp cap, notice-cutoff, batch vs 1-on-1, vacation logic
│   ├── maps_service.py           # Compliant Google Maps Routes API v2 (computeRoutes & computeRouteMatrix)
│   ├── scheduler.py              # Centralized Scheduling & Replacement Ranking Engine (Hard vs Soft rules)
│   ├── sheets_sync.py            # Google Sheets cell parser ("Comp 7 PM", "Online") & timetable view writer
│   ├── ai_assistant.py           # Gemini Interactions API + Decisions API confidence gate
│   └── main.py                   # FastAPI REST microservice consumed by n8n & Operations Dashboard
├── n8n/
│   ├── 01_daily_reminders_and_travel_audit.json
│   ├── 02_whatsapp_inbound_router_and_reschedule.json
│   ├── 03_trainer_unavailability_and_replacement.json
│   └── 04_pending_approvals_sla_escalator.json
└── tests/
    └── test_21_scenarios.py      # Automated test suite verifying all 21 real-world operational scenarios
```

## How to Move This Project to Your Other Laptop via Git

### On This Laptop (Push Only — Nothing Executed Locally)
```powershell
cd C:\Users\2430952\.gemini\antigravity\scratch\chess-academy-ops
git init
git add .
git commit -m "Initial Chess Academy AI Operations System & Blueprint"
git branch -M main
git remote add origin <YOUR_GITHUB_REPO_URL>
git push -u origin main
```

### On Your Target Laptop (Clone, Configure & Run)
1. Complete all items in [PREREQUISITES.md](./PREREQUISITES.md).
2. Clone and configure `.env`:
   ```bash
   git clone <YOUR_GITHUB_REPO_URL>
   cd chess-academy-ops
   cp .env.example .env
   # Edit .env with your API keys and policy hours
   ```
3. Run the 21-scenario verification test suite (works offline with deterministic mocks before connecting live keys):
   ```bash
   pip install -r requirements.txt
   pytest -v
   ```
4. Launch the full stack with Docker Compose:
   ```bash
   docker compose up -d --build
   ```
   - **FastAPI Scheduling Engine Swagger Docs:** `http://localhost:8000/docs`
   - **n8n Automation Studio:** `http://localhost:5678` (Import JSON files from `./n8n/`)
   - **PostgreSQL 16:** `localhost:5432`

## Google Maps Platform Compliance Notice
- Uses **Google Maps Routes API v2** (`computeRoutes` and `computeRouteMatrix`) and **Places API (New)** / **Geocoding API** — zero deprecated legacy Directions/DistanceMatrix SDKs.
- Stores canonical `google_place_id` permanently in `locations`, enforces a <=30-day refresh cycle on cached `latitude`/`longitude`, and never bulk-scrapes or permanently caches route durations per Google Maps Platform Terms of Service Section 3.2.3.
