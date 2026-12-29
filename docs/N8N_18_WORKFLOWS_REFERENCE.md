# Complete 18-Workflow Specification & n8n Node-Level Implementation Guide

Starter JSON exports ready to import into n8n (`Settings -> Import from File`) are located in [`../n8n/`](../n8n/).

---

## Global n8n Conventions
- **Database Node:** Official `Postgres` node (`n8n-nodes-base.postgres` v2.5) with parameterized queries (`$1, $2...`).
- **Centralized Scheduling Calls:** Official `HTTP Request` node (`n8n-nodes-base.httpRequest` v4.2) calling `{{$env.ENGINE_BASE_URL}}/api/v1/...`.
- **WhatsApp Messaging & Human Gates:** Official `WhatsApp Business Cloud` node (`n8n-nodes-base.whatsApp`) using `Send Template` and `Send and Wait for Response`.

---

## WF-01: Daily Class Scheduling and Reminders
- **Trigger:** `Schedule Trigger` (`0 7 * * *` daily at 07:00).
- **Conditions:** `status IN ('SCHEDULED','CONFIRMED')`, active batch & student, not on vacation/leave, `whatsapp_opt_in = TRUE`.
- **Steps:** `Schedule Trigger` -> `Postgres (Fetch Today's Sessions)` -> `[Branch A]` `HTTP Request (/travel/validate-day)` -> `IF (conflicts_count > 0)` -> `WhatsApp (Alert Ops)` | `[Branch B]` `Code (Trainer Digest & Parent Dedup Keys)` -> `WhatsApp (Send Templates)` -> `Postgres (Insert whatsapp_logs ON CONFLICT DO NOTHING)`.
- **Success Criteria:** Zero duplicate reminders; 100% active sessions notified; travel conflicts flagged at 07:00 AM.

## WF-02: Same-Day Class Timing Changes (Earlier or Later)
- **Trigger:** `WhatsApp Trigger` (`SAME_DAY_RESCHEDULE`).
- **Steps:** `WhatsApp Trigger` -> `HTTP Request (/nlu/parse-whatsapp)` -> `IF (requires_human_review)` -> `Postgres (Insert approvals)` | `Else` -> `HTTP Request (/schedule/propose, search_days_ahead=0)` -> `WhatsApp (Send and Wait: Options)` -> `HTTP Request (/schedule/confirm)` -> `WhatsApp (Notify Trainer & Parent)` -> `Google Sheets (Batch Update)`.
- **Success Criteria:** Prior & next class travel verified; original session preserved as `RESCHEDULED_OUT`.

## WF-03: Changing Classes From One Day to Another
- **Trigger:** `WhatsApp Trigger` (`CROSS_DAY_RESCHEDULE`).
- **Logic:** `ONE_TIME` updates only that dated `class_sessions` row; `PERMANENT_WEEKLY` gates on Human Ops approval before updating `recurring_class_plans`.
- **Success Criteria:** Moving one Friday class never mutates future Fridays accidentally.

## WF-04: Student Unavailability
- **Trigger:** `WhatsApp Trigger` (`STUDENT_UNAVAILABLE`).
- **Logic ([engine/policy.py](../engine/policy.py)):** In multi-student society batches, keeps batch running for peers while marking absent student; in 1-on-1, frees trainer slot (`CANCELLED_STUDENT`). Checks `>= MIN_CANCELLATION_NOTICE_HOURS` and `< 2` student compensations in the 8-class cycle.
- **Steps:** `WhatsApp Trigger` -> `Postgres` -> `HTTP Request (Evaluate Policy)` -> `WhatsApp (Notify Trainer)` -> `IF (COMPENSATION_REQUIRED)` -> `Execute WF-07`.

## WF-05: Trainer Unavailability
- **Trigger:** Trainer WhatsApp / Leave Webhook ([03_trainer_unavailability_and_replacement.json](../n8n/03_trainer_unavailability_and_replacement.json)).
- **Steps:** `Webhook` -> `Postgres (Insert trainer_leaves & Find Affected Sessions)` -> `Alert Ops` -> `Execute WF-06 (Rank Replacements)` -> `Ops Gate` -> `Trainer Confirm` -> `Parent Comfort Confirm` (if rejected -> `WF-07` non-cap compensation with regular trainer).

## WF-06: Replacement Trainer Selection
- **Trigger:** Sub-workflow of `WF-05` / `WF-09`.
- **Logic:** Calls `GET /api/v1/replacements/{session_id}/rank` (checks level qualification, availability, exclusions, workload, and Google Maps `computeRouteMatrix` travel + gate buffers). Cascades sequentially from Rank #1 to Rank #2 on decline/timeout.

## WF-07: Compensation Class Management
- **Trigger:** `compensation_obligations.status = 'COMPENSATION_REQUIRED'`.
- **Lifecycle:** `PENDING_ASSESSMENT` -> `COMPENSATION_REQUIRED` -> `SEARCHING_FOR_SLOT` -> `AWAITING_PARENT_CONFIRMATION` -> `AWAITING_TRAINER_CONFIRMATION` -> `CONFIRMED` -> `COMPLETED` (strictly upon `PRESENT` attendance in `WF-15`).

## WF-08: Student Vacation Management
- **Trigger:** `WhatsApp Trigger` (`STUDENT_VACATION`).
- **Logic:** Keeps billing cycle fixed; preserves original session records; notifies trainer; generates eligible compensation obligations expiring `COMPENSATION_EXPIRY_WEEKS` (`4` weeks) after `vacation_end`; suppresses reminders during vacation and resumes automatically on return.

## WF-09: Trainer Leave & Availability Management
- **Trigger:** Planned leave / working-window update webhook.
- **Steps:** Upserts `trainer_availability` / `trainer_leaves`, scans upcoming sessions for conflicts, triggers `WF-05` proactively, and syncs `Trainer_available` sheet tab.

## WF-10: Google Maps Travel Checking
- **Trigger:** Synchronous inside `/schedule/propose` + daily `06:45 AM` route audit.
- **Steps:** Validates Maps links (`/maps/validate-link`), checks consecutive offline transitions via Routes API v2 `computeRoutes` + society `gate_buffer_mins`, alerts Ops on any deficit.

## WF-11: New Student Demo Scheduling
- **Trigger:** Inbound WhatsApp (`DEMO_ENQUIRY`) or Lead Form.
- **Steps:** Upserts `sales_leads`, captures student level & location/online preference, calls `/schedule/propose` (`DEMO`), confirms via WhatsApp buttons, creates `demo_sessions`, and triggers `WF-12` post-demo sales follow-up.

## WF-12: Sales & Lead Management CRM
- **Trigger:** `09:00 AM` daily Cron + `demo_sessions` completion.
- **Steps:** Queries due `sales_leads` (schools, societies, parent inquiries), drafts context-aware WhatsApp follow-ups via `gemini-3.5-flash-lite`, and delivers daily sales call queue to Ops.

## WF-13: Pending Confirmations & SLA Escalator
- **Trigger:** Every `15` minutes Cron ([04_pending_approvals_sla_escalator.json](../n8n/04_pending_approvals_sla_escalator.json)).
- **Logic:** Sends max `2` polite nudges spaced `>= 2` hours apart during daytime hours; escalates overdue items and `FAILED` WhatsApp deliveries to the Ops Dashboard.

## WF-14: Automatic Schedule Change Notifications
- **Trigger:** Schedule mutation webhook.
- **Steps:** Diffs `audit_history`, increments `class_sessions.version` via DB trigger, marks old reminders `SUPERSEDED`, re-verifies trainer day travel, sends `class_update_notice_v1`, and updates Google Sheets.

## WF-15: Attendance Tracking
- **Trigger:** Every `15` minutes post-class prompt.
- **Steps:** Sends 1-tap attendance prompt to trainer (`[All Present | Mark Absence]`), writes per-student `attendance`, and transitions linked `compensation_obligations` to `COMPLETED` only when `PRESENT`.

## WF-16: Monthly Class Completion Tracking
- **Trigger:** Sunday `20:00` Cron & Cycle-End Cron.
- **Steps:** Reconciles each student's 8-class monthly target (`Completed + Upcoming + Eligible Comp`), flagging shortfalls 7 days before cycle renewal.

## WF-17: AI Operations Assistant
- **Trigger:** Internal Ops chat / dedicated Ops WhatsApp webhook.
- **Steps:** Calls `POST /api/v1/assistant/query` (`gemini-4-hydrogen`), returning live DB/engine answers and staging any write/override request into `approvals` for human click-confirmation.

## WF-18: Global Error Handling & Escalation
- **Trigger:** n8n `Error Trigger` attached across `WF-01`..`WF-17`.
- **Steps:** Logs stack trace to `audit_history`, applies exponential backoff on transient `HTTP 429`/`503` errors, and sends immediate P1 WhatsApp alert to Ops on hard failures.
