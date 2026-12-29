# AI-Powered Chess Academy Operations & Automation Management System — Master Blueprint

> [!IMPORTANT]
> **Companion Deliverables Included in This Repository:**
> - **Node-by-Node 18-Workflow Specification:** [docs/N8N_18_WORKFLOWS_REFERENCE.md](./N8N_18_WORKFLOWS_REFERENCE.md)
> - **Target Laptop Prerequisites & Setup:** [PREREQUISITES.md](../PREREQUISITES.md)
> - **20-Table PostgreSQL DDL:** [sql/001_schema.sql](../sql/001_schema.sql)
> - **FastAPI Centralized Scheduling, Policy & Travel Microservice:** [engine/main.py](../engine/main.py), [engine/scheduler.py](../engine/scheduler.py), [engine/policy.py](../engine/policy.py), [engine/maps_service.py](../engine/maps_service.py), [engine/ai_assistant.py](../engine/ai_assistant.py)
> - **Importable n8n Workflows & 21-Scenario Test Suite:** [n8n/](../n8n/) & [tests/test_21_scenarios.py](../tests/test_21_scenarios.py)

---

## 1. Executive Summary

Your chess academy operates a high-touch, multi-modal instructional model (**1-on-1 in-person, residential society group batches, 1-on-1 online, and group online**) where trainers travel dynamically between physical locations throughout the day. Currently, managing 8-class monthly plans, daily WhatsApp reminders, same-day/cross-day rescheduling, physical travel buffers, trainer replacements, compensation caps, vacations, free demos, and outbound school/society sales inside a weekly Google Sheet places the Operations Associate at the center of every single message and calendar check.

This blueprint establishes a **Hybrid AI + Deterministic Operations Architecture**:
1. **PostgreSQL 16 (Docker or Supabase)** acts as the ACID-compliant relational source of truth—preventing double-booking at the database kernel via `btree_gist` time-range exclusion constraints—while **two-way synchronizing a familiar Weekly Timetable tab in Google Sheets** so the operations team keeps its visual grid.
2. **A Single Centralized Scheduling & Travel Microservice (Python + FastAPI)** enforces all hard constraints (qualifications, working windows, student blackouts, bidirectional **Google Maps Routes API v2** travel duration + society gate buffers, and your exact **2-compensation-per-8-class-cycle** and **advance-notice** policies) before ranking feasible slots.
3. **n8n (Queue Mode with Redis)** orchestrates all **18 operational workflows**, Meta **WhatsApp Business Cloud API** interactive button confirmations, `wamid` delivery tracking, and cooldown-aware SLA escalations.
4. **Bounded Gemini AI (`google-genai` >= 3.5.0)** uses `gemini-decision-1` for calibrated ambiguity gating (`confidence >= 0.85`), `gemini-3.5-flash-lite` for structured WhatsApp intent extraction, and `gemini-4-hydrogen` for a live database-backed **AI Operations Assistant**—never guessing availability or bypassing human approvals.

---

## 2. Detailed Understanding of Current Operations

### Operational Reality & Domain Nuances
- **Instructional Formats (All 4 Supported):**
  1. `INDIVIDUAL_OFFLINE`: 1 trainer travels to 1 student's home/society. If the student cancels in time, the trainer's calendar slot opens up.
  2. `GROUP_SOCIETY_OFFLINE`: 1 trainer teaches multiple students in a residential society clubhouse/community room. **Critical nuance:** If 1 student out of 4 is unavailable, the batch class **still takes place** for the other 3 students; only the absent student's attendance and individual make-up eligibility are tracked.
  3. `INDIVIDUAL_ONLINE`: 1-on-1 virtual class (0 road travel, requires a 5-minute setup transition buffer if following an offline session).
  4. `GROUP_ONLINE`: Multi-student virtual batch.
- **Confirmed Academy Policies (Parameterized in `academy_policies` & `.env`):**
  - **Standard Plan:** 8 classes per monthly billing cycle, 60 minutes per session (typically 2 sessions/week).
  - **Student-Initiated Cancellation & Compensation Cap:**
    - Eligible **only** if parent notifies at least `MIN_CANCELLATION_NOTICE_HOURS` (configurable 4–24 hours; default `6h`) before class start. Late notice counts as a **consumed class**.
    - Capped strictly at **maximum 2 compensation classes per 8-class monthly cycle** (`MAX_STUDENT_COMPENSATIONS_PER_CYCLE = 2`)—even if the student misses 3, 5, or all 8 sessions.
  - **Trainer-Initiated Unavailability:** 100% eligible for either a qualified, parent-approved replacement trainer or an academy-owed compensation session that **never consumes** the student's 2-class cap.
  - **Vacation Policy:** Monthly billing cycle stays **fixed** (does not pause). Eligible sessions missed during a reported vacation become compensation obligations that must be completed within `COMPENSATION_EXPIRY_WEEKS` (default `4` weeks) after return.

---

## 3. Complete Business Process Mapping

```mermaid
flowchart TD
    subgraph Acquisition["Lead Generation & Onboarding"]
        L1["School / Society / Cold Call / Inbound Lead"] --> L2["CRM Lead Record & Follow-Up Cadence"]
        L2 --> L3["Centralized Engine Finds Qualified Demo Slot"]
        L3 --> L4["Demo Completed -> Trainer Level Assessment -> 8-Class Plan Enrolment"]
    end

    subgraph DailyOps["Daily Execution Loop"]
        D1["Recurring Weekly Plans Materialize Dated Class Sessions"] --> D2["7:00 AM Daily Route Audit + Trainer Digest + Parent Reminders"]
        D2 --> D3["Session Conducted -> Trainer Marks Attendance"]
        D3 --> D4["8-Class Cycle Progress & Compensation Closure Updated"]
    end

    subgraph Exceptions["Dynamic Exception Handling"]
        E1["Inbound WhatsApp from Parent or Trainer"] --> E2["Gemini Decision-1 Ambiguity Gate"]
        E2 -- "Confidence < 0.85" --> E3["Ops Human Approval Inbox"]
        E2 -- "Clear Intent" --> E4["Centralized Scheduling + Maps Routes API v2 + Policy Engine"]
        E4 --> E5["Interactive WhatsApp Options Sent (One-Time vs Permanent)"]
        E5 --> E6["Final Atomic Revalidation -> Version Bump -> Supersede Reminders"]
    end

    L4 --> D1
    D2 -. "Change / Leave / Vacation" .-> E1
    E6 --> D3
```

---

## 4. Existing Google Sheets Assessment

### Audit of Existing Tabs
| Tab Name | Current Purpose | Structural Limitations for Direct Automation |
| :--- | :--- | :--- |
| `NEW SCHEDULE` / `C2_Trainer_schedule` | Weekly grid (`Trainer Name`, `Batch`, `Society / Location`, `Mon`–`Sun`, `Last Update`) | Mixes master recurring schedule with one-off exceptions (`Comp 7 PM`, `Holiday`) in free-text cells. Overwriting Friday for one week overwrites future Fridays unless manually reverted. |
| `Trainer_available` | Working windows & off-days | Lacks date-bounded leave ranges, travel modes, home starting locations, and structured FIDE/level qualifications. |
| `office timing` | Operations & office hours | Static text; needs structured operational hours & SLA escalation windows. |
| `Inactive batches` | Paused/churned students | Moving rows manually loses relational history of pending compensations or prior attendance. |
| `level syllabus` | Curriculum progression | Not linked per-session to attendance records (`syllabus_topic_covered`). |

### Missing Data Identified (Must Be Collected During Phase 1 Onboarding)
1. **Locations:** Verified Google Maps URLs -> resolved once to canonical `google_place_id` + per-society `gate_buffer_mins` (security pass + parking + lift).
2. **Contacts:** Parent WhatsApp numbers in strict E.164 format (`+91...`) + opt-in status; Trainer WhatsApp numbers + starting/home location + travel mode (`TWO_WHEELER` vs `DRIVE`).
3. **Students & Batches:** Mapping every `Batch` code to 1 or N individual `student_id`s, each student's `learning_level`, `billing_cycle_anchor_day`, and regular weekly `student_availability` windows.

### Bridge Strategy (Keep Familiar Sheet Without Spreadsheet Fragility)
- **Phase 1 Parser ([engine/sheets_sync.py](../engine/sheets_sync.py)):** Parses `"4:00–5:00 PM"`, `"2:30 PM"`, `"Comp 7 PM"`, `"Holiday"`, and `"Online"` into normalized PostgreSQL tables, flagging unrecognized strings for a 15-minute human cleanup.
- **Ongoing Two-Way Harmony:** PostgreSQL is the transactional source of truth. Whenever a schedule changes, an n8n background job batches updates (`spreadsheets.values.batchUpdate`, counting as 1 quota unit against Google Sheets API's 60 writes/min/user limit) to render a live, color-coded **Read-Only Weekly Timetable View** in your existing Google Sheet.

---

## 5. Recommended Technology Architecture

### Component Responsibility Matrix
| Capability | Layer | Classification | Why |
| :--- | :--- | :--- | :--- |
| Timetable Grid Viewing & Ad-Hoc Filtering | Google Sheets + Dashboard | **No-Code** | Zero retraining for Operations Associate |
| Webhook Routing, Retries, Cron, Approvals, WhatsApp Sending | **n8n** (Self-Hosted Docker Queue Mode) | **Low-Code** | Native WhatsApp Business Cloud `Send and Wait` node, visual debugging, unlimited self-hosted executions |
| Centralized Constraint Checking, Travel Buffers, 2-Comp Policy | **Python 3.12 + FastAPI** ([engine/](../engine/)) | **Custom Deterministic Code** | Scheduling math, race-condition locking, and policy caps must **never** be duplicated across n8n branches or left to LLM hallucination |
| Transactional Storage & Concurrency Locking | **PostgreSQL 16** (Docker -> Supabase Pro) | **Database** | Native `tstzrange` + `btree_gist` exclusion constraints physically block double-bookings |
| Road Travel & Multi-Trainer Distance Matrix | **Google Maps Routes API v2** | **External API** | Supports `TRAFFIC_AWARE` and `TWO_WHEELER` / `DRIVE` modes |
| WhatsApp Intent Parsing, Ambiguity Gate, Ops Assistant | **Gemini API** (`google-genai` >= 3.5.0) | **Bounded AI** | `gemini-decision-1` calibrated confidence + `gemini-3.5-flash-lite` JSON schema + `gemini-4-hydrogen` tool calling |
| Analytical Funnel & Monthly Completion Charts | **Looker Studio** | **No-Code BI** | Free native PostgreSQL / Google Sheets connectors |

### Verified Tool Comparison & Official Links
| Category | Recommended Tool | Alternatives Evaluated | Verdict for Startup Chess Academy | Official Links |
| :--- | :--- | :--- | :--- | :--- |
| **Workflow Automation** | **n8n** (Self-hosted Community or Cloud Starter) | Make, Zapier | Zapier becomes prohibitively expensive on multi-step loops; n8n self-hosted is **$0 license** with native `Send and Wait` human approvals. | [n8n.io](https://n8n.io/) · [Docs](https://docs.n8n.io/) |
| **Database** | **PostgreSQL 16** (Local Docker -> **Supabase**) | Google Sheets only, Airtable | Sheets lacks row locks and corrupts on concurrent edits; Airtable caps records/automations; Postgres gives ACID transactions + `btree_gist`. | [postgresql.org](https://www.postgresql.org/docs/) · [supabase.com](https://supabase.com/docs) |
| **Spreadsheet Sync** | **Google Sheets API v4** | CSV manual export | Retains team familiarity; `batchUpdate` easily stays under 60 req/min/user quota. | [Google Sheets](https://sheets.google.com/) · [Sheets API Docs](https://developers.google.com/workspace/sheets/api) |
| **WhatsApp Messaging** | **Meta WhatsApp Business Cloud API** (Direct) | Wati, Interakt, Twilio | Direct Meta Cloud API avoids 15–35% BSP per-message markups and $40–$99/mo platform fees; first 1,000 service replies/mo are free. | [WhatsApp Business](https://business.whatsapp.com/) · [Developer Hub](https://developers.facebook.com/docs/whatsapp/cloud-api) |
| **Routing & Travel** | **Google Maps Routes API v2** | Legacy Directions API (Disabled), OSRM | Legacy Directions/DistanceMatrix are disabled for new projects; Routes API v2 supports `TRAFFIC_AWARE` & `TWO_WHEELER`. | [Routes API Docs](https://developers.google.com/maps/documentation/routes?utm_campaign=gmp_git_agentskills_v1) · [Route Matrix](https://developers.google.com/maps/documentation/routes/compute_route_matrix?utm_campaign=gmp_git_agentskills_v1) |
| **Optimization** | **Deterministic Interval Engine** (+ **OR-Tools CP-SAT** Phase 12) | Pure OR-Tools from Day 1 | Single-student reschedules need fast deterministic filtering + weighted scoring (<50 ms); reserve OR-Tools CP-SAT for term-wide batch reshuffling. | [Google OR-Tools](https://developers.google.com/optimization) |
| **AI Layer** | **Google Gemini API** (`google-genai`) | OpenAI, Local LLMs | `gemini-decision-1` provides calibrated 0-output-token confidence scores; `gemini-3.5-flash-lite` & `gemini-4-hydrogen` deliver fast structured NLU & tool calling. | [Google AI Studio Docs](https://aistudio.google.com/docs/interactions-overview.md) |
| **BI & Reporting** | **Looker Studio** + **Appsmith/Retool** (Action UI) | Custom React from scratch | Looker Studio is free for KPI reporting, paired with a lightweight Appsmith/Supabase action queue for 1-click Ops approvals. | [Looker Studio](https://lookerstudio.google.com/) · [Appsmith](https://www.appsmith.com/) |

---

## 6. Database Design and Table Relationships

Full DDL is ready in [sql/001_schema.sql](../sql/001_schema.sql).

### Entity-Relationship Diagram (Core Operational Tables)
```mermaid
erDiagram
    PARENTS ||--o{ STUDENTS : "has"
    LOCATIONS ||--o{ STUDENTS : "default_venue"
    LOCATIONS ||--o{ TRAINERS : "home_base"
    TRAINERS ||--o{ BATCHES : "teaches"
    LOCATIONS ||--o{ BATCHES : "hosted_at"
    BATCHES ||--o{ BATCH_ENROLLMENTS : "contains"
    STUDENTS ||--o{ BATCH_ENROLLMENTS : "enrolled_in"
    BATCHES ||--o{ RECURRING_CLASS_PLANS : "generates"
    RECURRING_CLASS_PLANS ||--o{ CLASS_SESSIONS : "materializes"
    TRAINERS ||--o{ CLASS_SESSIONS : "assigned_to"
    CLASS_SESSIONS ||--o{ ATTENDANCE : "records"
    CLASS_SESSIONS ||--o{ SCHEDULE_CHANGE_REQUESTS : "triggers"
    CLASS_SESSIONS ||--o{ COMPENSATION_OBLIGATIONS : "originates"
    CLASS_SESSIONS ||--o{ REPLACEMENT_ASSIGNMENTS : "covered_by"
    STUDENTS ||--o{ STUDENT_VACATIONS : "takes"
    STUDENT_VACATIONS ||--o{ COMPENSATION_OBLIGATIONS : "groups"
    TRAINERS ||--o{ TRAINER_LEAVES : "reports"
    SALES_LEADS ||--o{ DEMO_SESSIONS : "books"
    CLASS_SESSIONS ||--o{ WHATSAPP_LOGS : "notifies"
```

### Complete 20-Table Catalog & Data Flow
| # | Table Name | Primary Key | Key Foreign Keys & Constraints | Operational Purpose |
| :--- | :--- | :--- | :--- | :--- |
| 1 | `trainers` | `trainer_id` (UUID) | `home_location_id -> locations` | Qualifications (`BEGINNER`..`TOURNAMENT`), FIDE rating, `travel_mode`, daily/weekly max caps. |
| 2 | `students` | `student_id` (UUID) | `parent_id`, `default_location_id`, `preferred_trainer_id` | Student level, 8-class target, billing cycle anchor day, excluded trainers list. |
| 3 | `parents` | `parent_id` (UUID) | `UNIQUE(primary_whatsapp)` | E.164 WhatsApp identity, opt-in timestamp, language preference. |
| 4 | `locations` | `location_id` (UUID) | — | Validated Maps URL, permanent `google_place_id`, 30-day TTL lat/lng, society `gate_buffer_mins`. |
| 5 | `trainer_availability` | `availability_id` | `trainer_id -> trainers` | Weekly working hours per weekday (`0=Mon..6=Sun`) and allowed modality. |
| 6 | `student_availability` | `availability_id` | `student_id -> students` | Weekly available & school-blackout windows with `preference_rank`. |
| 7 | `recurring_class_plans` | `plan_id` (UUID) | `batch_id`, `trainer_id`, `location_id` | Master weekly template (corresponds to Google Sheet rows); untouched by one-time reschedules. |
| 8 | `class_sessions` | `session_id` (UUID) | `plan_id`, `batch_id`, `trainer_id`, `EXCLUDE USING gist` | Individual dated sessions with `version` optimistic lock & kernel anti-double-booking constraint. |
| 9 | `schedule_change_requests` | `request_id` (UUID) | `origin_session_id`, `student_id`, `resulting_session_id` | Tracks same-day/cross-day requests, `ONE_TIME` vs `PERMANENT_WEEKLY`, AI confidence, offered options. |
| 10 | `trainer_leaves` | `leave_id` (UUID) | `trainer_id -> trainers` | Planned/emergency `tstzrange` leave windows; triggers replacement workflow. |
| 11 | `student_vacations` | `vacation_id` (UUID) | `student_id -> students` | Date range, affected session count, post-return completion deadline (`vacation_end + 4 weeks`). |
| 12 | `compensation_obligations` | `obligation_id` | `UNIQUE(origin_session_id, student_id)` | 9-status state machine enforcing notice hours, 2-comp student cap, and attendance-gated completion. |
| 13 | `replacement_assignments` | `replacement_id` | `session_id`, `original_trainer_id`, `candidate_trainer_id` | Stores ranked candidates, suitability score JSON, and Ops -> Trainer -> Parent confirmation states. |
| 14 | `demo_sessions` | `demo_id` (UUID) | `lead_id -> sales_leads`, `session_id` | Online/offline demo tracking, trainer level evaluation, post-demo sales trigger. |
| 15 | `sales_leads` | `lead_id` (UUID) | `location_id`, `converted_student_id` | CRM pipeline for schools, societies, and parent calls with follow-up dates & AI summaries. |
| 16 | `whatsapp_logs` | `message_log_id` | `UNIQUE(wamid)`, `UNIQUE(dedup_key)` | Tracks `SENT`/`DELIVERED`/`READ`/`FAILED`/`SUPERSEDED` and Meta PMP `billable` flags. |
| 17 | `approvals` | `approval_id` | Indexed `(status, due_at)` | Unified human-in-the-loop & pending-confirmation queue with cooldown `nudge_count`. |
| 18 | `audit_history` | `audit_id` (BIGSERIAL) | `(table_name, record_id)` | Immutable append-only before/after JSONB ledger for every schedule or policy mutation. |
| 19 | `travel_estimates` | `estimate_id` | `from_location_id`, `to_location_id` | Short-lived (`15 min` TTL) verification records adhering strictly to Google Maps ToS. |
| 20 | `attendance` | `attendance_id` | `UNIQUE(session_id, student_id)` | Per-student attendance (`PRESENT`, `EXCUSED_ABSENT`, `LATE_CANCELLED_CONSUMED`) + syllabus topic. |

---

## 7. Centralized Scheduling Engine Design

Implemented in [engine/scheduler.py](../engine/scheduler.py). Every workflow calls `POST /api/v1/schedule/propose` and `POST /api/v1/schedule/confirm`.

### Hard Constraints (Binary Pass/Fail — Never Violated)
1. **Active & Qualified:** `trainer.is_active == True` and `LEVEL_RANK[trainer.max_teaching_level] >= LEVEL_RANK[required_level]`.
2. **Modality Capability:** `can_teach_online` / `can_teach_offline` matches target session.
3. **Exclusion Guard:** `trainer_id NOT IN student.excluded_trainer_ids`.
4. **Trainer Working Hours:** Candidate `[start_at, end_at)` lies inside `trainer_availability` for that weekday.
5. **Leave & Vacation Free:** Zero overlap with `trainer_leaves` or `student_vacations`.
6. **Zero Calendar Conflict:** Zero overlap with any `PROPOSED_HOLD`, `SCHEDULED`, or `CONFIRMED` session for either the trainer or the student.
7. **Workload Ceiling:** Trainer's active sessions on that date `< trainer.max_daily_classes`.
8. **Bidirectional Travel Feasibility:**
   - `Gap(prev -> cand) >= RoadDuration(prev, cand) + GateBuffer(cand)`
   - `Gap(cand -> next) >= RoadDuration(cand, next) + GateBuffer(next)`

### Soft Preferences (0–100 Weighted Ranking)
- `+35`: Continuity with regular/preferred trainer (`+15` for qualified replacement)
- `+25`: Closeness to parent's requested date and start time
- `+15`: Minimal road travel (`0m` online or same-society clustering gets maximum points)
- `+15`: Balanced daily trainer workload
- `+10`: Student's top-ranked availability window

---

## 8. Google Maps Travel Management

Implemented in [engine/maps_service.py](../engine/maps_service.py).
- Uses **Google Maps Routes API v2** (`computeRoutes` and `computeRouteMatrix`) with explicit `X-Goog-FieldMask` headers, `TRAFFIC_AWARE` routing, and `TWO_WHEELER` / `DRIVE` travel modes.
- **Same Society Optimization:** Two back-to-back students in the same society require `0m` road travel and `2m` tower walk (skipping duplicate security gate entry).
- **Online Transition:** Requires `0m` road travel and `5m` setup buffer when adjacent to an offline class.
- **Google Maps ToS Section 3.2.3 Compliance:** Stores `google_place_id` permanently, refreshes coordinates within 30 days, and never permanently scrapes/caches route durations.

---

## 9. Master Index of All 18 Automation Workflows

Full 13-point node-by-node specifications are in [docs/N8N_18_WORKFLOWS_REFERENCE.md](./N8N_18_WORKFLOWS_REFERENCE.md).

| WF # | Workflow Name | Primary Trigger | Importable Template / Endpoint |
| :--- | :--- | :--- | :--- |
| **WF-01** | Daily Class Scheduling & Reminders | Cron `07:00` daily | [n8n/01_daily_reminders_and_travel_audit.json](../n8n/01_daily_reminders_and_travel_audit.json) |
| **WF-02** | Same-Day Earlier/Later Timing Changes | WhatsApp Inbound | [n8n/02_whatsapp_inbound_router_and_reschedule.json](../n8n/02_whatsapp_inbound_router_and_reschedule.json) |
| **WF-03** | Moving Classes to Another Day | WhatsApp Inbound | [n8n/02_whatsapp_inbound_router_and_reschedule.json](../n8n/02_whatsapp_inbound_router_and_reschedule.json) |
| **WF-04** | Student Unavailability | WhatsApp Inbound | `/api/v1/schedule/propose` + `policy.py` |
| **WF-05** | Trainer Unavailability | WhatsApp / Webhook | [n8n/03_trainer_unavailability_and_replacement.json](../n8n/03_trainer_unavailability_and_replacement.json) |
| **WF-06** | Replacement Trainer Selection | Sub-workflow of WF-05/09 | `/api/v1/replacements/{id}/rank` |
| **WF-07** | Compensation Class Management | `COMPENSATION_REQUIRED` | `policy.py` + `/api/v1/schedule/propose` |
| **WF-08** | Student Vacation Management | WhatsApp Inbound | `policy.process_student_vacation` |
| **WF-09** | Trainer Leave & Availability Mgmt | Trainer Form / WhatsApp | [n8n/03_trainer_unavailability_and_replacement.json](../n8n/03_trainer_unavailability_and_replacement.json) |
| **WF-10** | Google Maps Travel Checking | Schedule Mutation + `06:45` Cron | `/api/v1/travel/validate-day/{trainer_id}` |
| **WF-11** | New Student Demo Scheduling | Lead Form / WhatsApp | `/api/v1/schedule/propose` (`DEMO`) |
| **WF-12** | Sales & Lead Management CRM | `09:00` Cron + Demo Complete | `sales_leads` + Gemini Drafts |
| **WF-13** | Pending Confirmations & SLA Escalator | Every 15 mins Cron | [n8n/04_pending_approvals_sla_escalator.json](../n8n/04_pending_approvals_sla_escalator.json) |
| **WF-14** | Automatic Schedule Change Notifications | Confirm Webhook / DB Trigger | `bump_session_version()` + WhatsApp |
| **WF-15** | Attendance Tracking | 15 mins Post-Class Prompt | Closes `attendance` & `compensation_obligations` |
| **WF-16** | Monthly Class Completion Tracking | Weekly & Month-End Cron | Dashboard + Ops Digest |
| **WF-17** | AI Operations Assistant | Ops Chat / WhatsApp | `/api/v1/assistant/query` |
| **WF-18** | Global Error Handling & Dead-Letter | n8n `Error Trigger` | Global n8n Error Workflow |

---

## 10. WhatsApp Communication Architecture

- **Per-Message Pricing (PMP):** Customer-sent messages are free; up to 1,000 service replies/mo inside the 24h customer window are free; proactive morning reminders use Meta-approved `UTILITY` templates (`daily_student_reminder_v1`, `daily_trainer_schedule_v1`, `trainer_replacement_confirm_v1`, `class_update_notice_v1`).
- **Deduplication & Stale-Reminder Guard:** Keyed by `REMINDER:PARENT:<session_id>:<student_id>:v<version>`. Any schedule update increments `version`, marks prior logs `SUPERSEDED`, and sends a fresh update notice.

---

## 11. AI Integration and AI Operations Assistant Design

Implemented in [engine/ai_assistant.py](../engine/ai_assistant.py) with `google-genai >= 3.5.0`:
- **`gemini-decision-1` (`v1beta`):** Calibrated yes/no confidence check on inbound WhatsApp messages (`< 0.85` routes to `approvals` human inbox).
- **`gemini-3.5-flash-lite`:** Extracts structured JSON `{intent, change_scope, requested_date_iso, requested_time_24h}`.
- **`gemini-4-hydrogen`:** Powers the natural-language Operations Assistant over live read-only state snapshots, staging any mutating command as a human approval ticket.

---

## 12. Operations Dashboard Design

5-tab operational interface (Appsmith/Retool + Looker Studio):
1. **Daily Operations Command Center** (live classes, pending approvals, travel conflicts, failed WhatsApp messages)
2. **Compensation & 8-Class Cycle Tracker** (9-status pipeline, `0/2` student cap usage, expiry dates)
3. **Trainer Utilization & Travel Timeline** (daily schedule, road + gate buffers, replacement load)
4. **Student & Batch Directory** (1-on-1 vs Society Group batches, attendance, vacations)
5. **Sales & Demo CRM** (school/society outreach, follow-up queue, demo conversion rate)

---

## 13. n8n Queue-Mode Architecture

Configured in [docker-compose.yml](../docker-compose.yml) with `n8n` + `n8n-worker` + `redis` + `postgres` so multi-hour `Send and Wait for Response` human confirmation steps persist reliably across restarts.

---

## 14. Realistic End-to-End Implementation Examples

- **Same-Day 4 PM -> 2 PM Move:** Validated against 12:30–1:30 PM prior class (`18m road + 10m gate <= 30m gap`) and 5:15 PM next class; atomically confirmed on parent button tap; original row preserved as `RESCHEDULED_OUT`.
- **Infeasible Travel (`3–4 PM Loc A`, `4:15–5:15 PM Loc B`):** `25m road + 10m gate = 35m > 15m gap` flagged automatically (`INFEASIBLE`), recommending `4:45 PM` or Trainer B.

---

## 15. Testing and Quality Assurance (21 Real-World Scenarios)

All 21 scenarios from your specification are automated in [tests/test_21_scenarios.py](../tests/test_21_scenarios.py). Run `pytest -v` on your target laptop to verify every policy, travel check, ambiguity gate, version bump, and concurrent double-booking lock.

---

## 16. Security, Data Protection & Human Approval Controls

- **Hard Invariants:** Never double-books trainers (`btree_gist`), never deletes original class rows, never auto-confirms `< 0.85` confidence messages, never bypasses replacement confirmations, and never creates duplicate compensation records (`UNIQUE(origin_session_id, student_id)`).
- **Secrets & Privacy:** `.env` and `secrets/` are git-ignored; parent WhatsApp opt-in timestamps are logged; group reminders never leak peer phone numbers.

---

## 17. Phased Implementation Roadmap (12 Phases)

- **Recommended MVP (Weeks 1–3):** **Phases 1 -> 2 -> 3 -> 4 -> 6** (Sheets hygiene -> Postgres sync -> Automated 7 AM WhatsApp Reminders -> Availability tracking -> Google Maps Travel Audit).
- **Dynamic Automation (Weeks 4–6):** **Phases 5 -> 7 -> 8** (Interactive Rescheduling -> Ranked Replacement Engine -> 2-Cap Compensation & Vacation Automation).
- **Growth & Intelligence (Weeks 7–9):** **Phases 9 -> 10 -> 11 -> 12** (Demo & Sales CRM -> Dashboard -> AI Assistant -> Cloud VPS production cutover).

---

## 18. Complexity & Monthly Cost Summary

- **Bootstrap Self-Hosted Stack (Docker on $8–$12/mo Linux VPS):** **~$15–$45/month total** (primarily Meta WhatsApp Utility message deliveries + ~$3–$8/mo Gemini API; n8n Community, Postgres, Looker Studio, and Maps free tier = **$0**).
- **Managed Cloud Stack (Supabase Pro + n8n Cloud + VPS):** **~$85–$135/month**.

---

## 19. Risks, Limitations & Mitigations

- **Laptop Sleep Risk:** Use your second laptop for initial setup/testing, then deploy the exact same `docker-compose.yml` to an always-on cloud VPS so 7 AM reminders and webhooks never miss.
- **Spreadsheet Drift:** Protect the synced Google Sheet timetable tab as read-only view; route manual overrides through the Dashboard/Form webhook.
- **Society Gate Delays:** Per-location `gate_buffer_mins` (`10–15m`) prevents tight back-to-back late arrivals.

---

## 20. Final Recommended Architecture

**PostgreSQL 16** (System of Record + `btree_gist` Locks) + **Google Sheets** (Live Visual Timetable) + **FastAPI Python Engine** (Centralized Scheduling, Maps Routes API v2 & 2-Comp Policy) + **n8n Queue Mode** (18 WhatsApp & Approval Workflows) + **Gemini API** (`gemini-decision-1`, `gemini-3.5-flash-lite`, `gemini-4-hydrogen`).
