-- ============================================================================
-- CHESS ACADEMY AI OPERATIONS & AUTOMATION MANAGEMENT SYSTEM
-- PostgreSQL 16 Production Schema (All 20 Core Entities + Batch & Policy Support)
-- Includes kernel-level btree_gist Exclusion Constraints to make trainer
-- double-booking mathematically impossible under concurrent requests.
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE SCHEMA IF NOT EXISTS n8n_internal;

-- ============================================================================
-- 0. CONFIGURABLE ACADEMY POLICIES (No Hardcoded Business Rules)
-- ============================================================================
CREATE TABLE academy_policies (
    policy_key              TEXT PRIMARY KEY,
    policy_value            JSONB NOT NULL,
    description             TEXT NOT NULL,
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by              TEXT NOT NULL DEFAULT 'system'
);

-- ============================================================================
-- 1. TRAINERS
-- ============================================================================
CREATE TABLE trainers (
    trainer_id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    trainer_code            TEXT UNIQUE NOT NULL,          -- e.g. TR-001 (maps cleanly to Sheet)
    full_name               TEXT NOT NULL,
    whatsapp_phone          TEXT UNIQUE NOT NULL,          -- E.164 format (+91...)
    email                   TEXT,
    fide_rating             INTEGER,
    max_teaching_level      TEXT NOT NULL CHECK (max_teaching_level IN ('BEGINNER', 'INTERMEDIATE', 'ADVANCED', 'TOURNAMENT')),
    can_teach_online        BOOLEAN NOT NULL DEFAULT TRUE,
    can_teach_offline       BOOLEAN NOT NULL DEFAULT TRUE,
    travel_mode             TEXT NOT NULL DEFAULT 'TWO_WHEELER' CHECK (travel_mode IN ('TWO_WHEELER', 'DRIVE', 'TRANSIT', 'WALK')),
    home_location_id        UUID,                          -- FK added after locations table
    max_daily_classes       INTEGER NOT NULL DEFAULT 6,
    max_weekly_classes      INTEGER NOT NULL DEFAULT 32,
    is_active               BOOLEAN NOT NULL DEFAULT TRUE,
    notes                   TEXT,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================================
-- 2. PARENTS & CONTACT INFORMATION
-- ============================================================================
CREATE TABLE parents (
    parent_id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    full_name               TEXT NOT NULL,
    primary_whatsapp        TEXT UNIQUE NOT NULL,          -- E.164 format; primary lookup for inbound webhooks
    secondary_phone         TEXT,
    email                   TEXT,
    whatsapp_opt_in         BOOLEAN NOT NULL DEFAULT TRUE,
    whatsapp_opt_in_at      TIMESTAMPTZ DEFAULT NOW(),
    preferred_language      TEXT NOT NULL DEFAULT 'en',
    communication_notes     TEXT,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================================
-- 3. LOCATIONS (Google Maps Platform ToS Section 3.2.3 Compliant)
-- ============================================================================
CREATE TABLE locations (
    location_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    location_name           TEXT NOT NULL,                 -- Society / Apartment / School / Office / "Online"
    location_type           TEXT NOT NULL CHECK (location_type IN ('SOCIETY', 'HOME', 'SCHOOL', 'ACADEMY_OFFICE', 'TRAINER_HOME', 'ONLINE')),
    address_line            TEXT,
    area_locality           TEXT,
    city                    TEXT,
    pincode                 TEXT,
    google_maps_url         TEXT,
    google_place_id         TEXT,                          -- Permitted for indefinite storage per Google Maps ToS
    latitude                DOUBLE PRECISION,              -- Must be refreshed <= every 30 days per ToS
    longitude               DOUBLE PRECISION,
    coords_refreshed_at     TIMESTAMPTZ,
    coords_expires_at       TIMESTAMPTZ GENERATED ALWAYS AS (coords_refreshed_at + INTERVAL '30 days') STORED,
    gate_buffer_mins        INTEGER NOT NULL DEFAULT 10,   -- Society security check + parking + elevator time
    is_validated            BOOLEAN NOT NULL DEFAULT FALSE,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE trainers
    ADD CONSTRAINT fk_trainers_home_location
    FOREIGN KEY (home_location_id) REFERENCES locations(location_id);

-- ============================================================================
-- 4. STUDENTS
-- ============================================================================
CREATE TABLE students (
    student_id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_code            TEXT UNIQUE NOT NULL,          -- e.g. STU-001
    full_name               TEXT NOT NULL,
    age                     INTEGER,
    parent_id               UUID NOT NULL REFERENCES parents(parent_id),
    default_location_id     UUID NOT NULL REFERENCES locations(location_id),
    learning_level          TEXT NOT NULL CHECK (learning_level IN ('BEGINNER', 'INTERMEDIATE', 'ADVANCED', 'TOURNAMENT')),
    syllabus_module         TEXT,                          -- Maps to "level syllabus" sheet tab
    monthly_class_target    INTEGER NOT NULL DEFAULT 8,
    billing_cycle_anchor_day INTEGER NOT NULL DEFAULT 1 CHECK (billing_cycle_anchor_day BETWEEN 1 AND 28),
    preferred_trainer_id    UUID REFERENCES trainers(trainer_id),
    excluded_trainer_ids    UUID[] NOT NULL DEFAULT '{}',
    enrollment_status       TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (enrollment_status IN ('ACTIVE', 'PAUSED', 'INACTIVE', 'DEMO_ONLY')),
    joined_date             DATE NOT NULL DEFAULT CURRENT_DATE,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Supporting 1-on-1 Offline, Group Society Offline, and 1-on-1 / Group Online Batches
CREATE TABLE batches (
    batch_id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    batch_code              TEXT UNIQUE NOT NULL,          -- Matches "Batch" column in Google Sheet
    batch_name              TEXT NOT NULL,
    batch_format            TEXT NOT NULL CHECK (batch_format IN (
                                'INDIVIDUAL_OFFLINE',
                                'GROUP_SOCIETY_OFFLINE',
                                'INDIVIDUAL_ONLINE',
                                'GROUP_ONLINE'
                            )),
    learning_level          TEXT NOT NULL CHECK (learning_level IN ('BEGINNER', 'INTERMEDIATE', 'ADVANCED', 'TOURNAMENT')),
    primary_trainer_id      UUID NOT NULL REFERENCES trainers(trainer_id),
    location_id             UUID NOT NULL REFERENCES locations(location_id),
    max_students            INTEGER NOT NULL DEFAULT 1,
    is_active               BOOLEAN NOT NULL DEFAULT TRUE, -- Maps to active vs "Inactive batches" tab
    sheet_row_ref           TEXT,                          -- Tracks source Google Sheet tab & row for two-way sync
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE batch_enrollments (
    batch_id                UUID NOT NULL REFERENCES batches(batch_id) ON DELETE CASCADE,
    student_id              UUID NOT NULL REFERENCES students(student_id) ON DELETE CASCADE,
    joined_at               DATE NOT NULL DEFAULT CURRENT_DATE,
    is_active               BOOLEAN NOT NULL DEFAULT TRUE,
    PRIMARY KEY (batch_id, student_id)
);

-- ============================================================================
-- 5. TRAINER AVAILABILITY (Weekly Recurring Working Windows)
-- ============================================================================
CREATE TABLE trainer_availability (
    availability_id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    trainer_id              UUID NOT NULL REFERENCES trainers(trainer_id) ON DELETE CASCADE,
    day_of_week             SMALLINT NOT NULL CHECK (day_of_week BETWEEN 0 AND 6), -- 0=Mon .. 6=Sun
    start_time              TIME NOT NULL,
    end_time                TIME NOT NULL,
    allowed_modality        TEXT NOT NULL DEFAULT 'BOTH' CHECK (allowed_modality IN ('OFFLINE_ONLY', 'ONLINE_ONLY', 'BOTH')),
    start_location_id       UUID REFERENCES locations(location_id),
    is_preferred_window     BOOLEAN NOT NULL DEFAULT TRUE,
    CHECK (end_time > start_time)
);
CREATE INDEX idx_trainer_avail_lookup ON trainer_availability(trainer_id, day_of_week);

-- ============================================================================
-- 6. STUDENT AVAILABILITY (Weekly Recurring Available / Preferred Windows)
-- ============================================================================
CREATE TABLE student_availability (
    availability_id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id              UUID NOT NULL REFERENCES students(student_id) ON DELETE CASCADE,
    day_of_week             SMALLINT NOT NULL CHECK (day_of_week BETWEEN 0 AND 6), -- 0=Mon .. 6=Sun
    start_time              TIME NOT NULL,
    end_time                TIME NOT NULL,
    preference_rank         SMALLINT NOT NULL DEFAULT 1,   -- 1 = top preference, 2 = acceptable fallback
    is_blocked              BOOLEAN NOT NULL DEFAULT FALSE,-- True = school/tuition blackout window
    notes                   TEXT,
    CHECK (end_time > start_time)
);
CREATE INDEX idx_student_avail_lookup ON student_availability(student_id, day_of_week);

-- ============================================================================
-- 7. RECURRING CLASS PLANS (Master Weekly Timetable — Never Mutated by 1-Off Changes)
-- ============================================================================
CREATE TABLE recurring_class_plans (
    plan_id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    batch_id                UUID NOT NULL REFERENCES batches(batch_id) ON DELETE CASCADE,
    trainer_id              UUID NOT NULL REFERENCES trainers(trainer_id),
    location_id             UUID NOT NULL REFERENCES locations(location_id),
    day_of_week             SMALLINT NOT NULL CHECK (day_of_week BETWEEN 0 AND 6), -- 0=Mon .. 6=Sun
    start_time              TIME NOT NULL,
    duration_mins           INTEGER NOT NULL DEFAULT 60,
    is_online               BOOLEAN NOT NULL DEFAULT FALSE,
    effective_from          DATE NOT NULL DEFAULT CURRENT_DATE,
    effective_until         DATE,
    is_active               BOOLEAN NOT NULL DEFAULT TRUE,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================================
-- 8. INDIVIDUAL CLASS SESSIONS (Dated Class Instances + Anti-Double-Booking Lock)
-- ============================================================================
CREATE TABLE class_sessions (
    session_id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    plan_id                 UUID REFERENCES recurring_class_plans(plan_id),
    batch_id                UUID REFERENCES batches(batch_id),
    trainer_id              UUID NOT NULL REFERENCES trainers(trainer_id),
    original_trainer_id     UUID REFERENCES trainers(trainer_id),
    location_id             UUID NOT NULL REFERENCES locations(location_id),
    session_type            TEXT NOT NULL DEFAULT 'REGULAR' CHECK (session_type IN (
                                'REGULAR', 'COMPENSATION', 'RESCHEDULED', 'DEMO'
                            )),
    is_online               BOOLEAN NOT NULL DEFAULT FALSE,
    session_date            DATE NOT NULL,
    start_at                TIMESTAMPTZ NOT NULL,
    end_at                  TIMESTAMPTZ NOT NULL,
    scheduled_range         TSTZRANGE GENERATED ALWAYS AS (tstzrange(start_at, end_at, '[)')) STORED,
    status                  TEXT NOT NULL DEFAULT 'SCHEDULED' CHECK (status IN (
                                'PROPOSED_HOLD',
                                'SCHEDULED',
                                'CONFIRMED',
                                'RESCHEDULED_OUT',
                                'CANCELLED_STUDENT',
                                'CANCELLED_TRAINER',
                                'CANCELLED_HOLIDAY',
                                'COMPLETED',
                                'MISSED_UNEXCUSED'
                            )),
    hold_expires_at         TIMESTAMPTZ,
    superseded_by_session_id UUID REFERENCES class_sessions(session_id),
    origin_session_id       UUID REFERENCES class_sessions(session_id),
    reminder_trainer_sent_version INTEGER,
    reminder_parent_sent_version  INTEGER,
    version                 INTEGER NOT NULL DEFAULT 1,    -- Increments on every update to prevent stale reminders
    notes                   TEXT,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (end_at > start_at),

    -- KERNEL-LEVEL DOUBLE-BOOKING PROTECTION:
    -- A trainer can NEVER have two overlapping active/held sessions at the same time.
    CONSTRAINT excl_no_trainer_double_booking
        EXCLUDE USING gist (
            trainer_id WITH =,
            scheduled_range WITH &&
        ) WHERE (status IN ('PROPOSED_HOLD', 'SCHEDULED', 'CONFIRMED'))
);
CREATE INDEX idx_sessions_date_status ON class_sessions(session_date, status);
CREATE INDEX idx_sessions_trainer_start ON class_sessions(trainer_id, start_at);

-- ============================================================================
-- 9. SCHEDULE CHANGE REQUESTS
-- ============================================================================
CREATE TABLE schedule_change_requests (
    request_id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    origin_session_id       UUID NOT NULL REFERENCES class_sessions(session_id),
    student_id              UUID REFERENCES students(student_id),
    requested_by_role       TEXT NOT NULL CHECK (requested_by_role IN ('PARENT', 'TRAINER', 'OPS')),
    requested_by_phone      TEXT,
    change_scope            TEXT NOT NULL DEFAULT 'ONE_TIME' CHECK (change_scope IN ('ONE_TIME', 'PERMANENT_WEEKLY')),
    request_category        TEXT NOT NULL CHECK (request_category IN (
                                'SAME_DAY_EARLIER',
                                'SAME_DAY_LATER',
                                'MOVE_TO_ANOTHER_DAY',
                                'CANCEL_ONLY'
                            )),
    raw_message_text        TEXT,
    requested_target_date   DATE,
    requested_target_time   TIME,
    ai_confidence           NUMERIC(4,3),
    proposed_options        JSONB NOT NULL DEFAULT '[]'::jsonb,
    selected_option_index   SMALLINT,
    resulting_session_id    UUID REFERENCES class_sessions(session_id),
    status                  TEXT NOT NULL DEFAULT 'RECEIVED' CHECK (status IN (
                                'RECEIVED',
                                'OPTIONS_SENT',
                                'AWAITING_TRAINER_APPROVAL',
                                'AWAITING_OPS_APPROVAL',
                                'CONFIRMED',
                                'REJECTED',
                                'EXPIRED',
                                'ESCALATED'
                            )),
    escalation_reason       TEXT,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================================
-- 10. TRAINER LEAVE & UNAVAILABILITY
-- ============================================================================
CREATE TABLE trainer_leaves (
    leave_id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    trainer_id              UUID NOT NULL REFERENCES trainers(trainer_id),
    leave_type              TEXT NOT NULL CHECK (leave_type IN ('PLANNED_LEAVE', 'EMERGENCY_LEAVE', 'PARTIAL_DAY_BLOCK')),
    unavailable_from        TIMESTAMPTZ NOT NULL,
    unavailable_until       TIMESTAMPTZ NOT NULL,
    unavailable_range       TSTZRANGE GENERATED ALWAYS AS (tstzrange(unavailable_from, unavailable_until, '[)')) STORED,
    reason                  TEXT,
    affected_sessions_count INTEGER NOT NULL DEFAULT 0,
    resolution_status       TEXT NOT NULL DEFAULT 'REPORTED' CHECK (resolution_status IN (
                                'REPORTED', 'IN_PROGRESS', 'RESOLVED', 'ESCALATED'
                            )),
    reported_via            TEXT NOT NULL DEFAULT 'WHATSAPP',
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (unavailable_until > unavailable_from)
);
CREATE INDEX idx_trainer_leaves_gist ON trainer_leaves USING gist (trainer_id, unavailable_range);

-- ============================================================================
-- 11. STUDENT VACATIONS (Fixed Billing Cycle -> Compensation Obligations)
-- ============================================================================
CREATE TABLE student_vacations (
    vacation_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id              UUID NOT NULL REFERENCES students(student_id),
    vacation_start          DATE NOT NULL,
    vacation_end            DATE NOT NULL,
    reason                  TEXT,
    affected_sessions_count INTEGER NOT NULL DEFAULT 0,
    eligible_comp_count     INTEGER NOT NULL DEFAULT 0,
    return_reschedule_due   DATE NOT NULL,                 -- vacation_end + COMPENSATION_EXPIRY_WEEKS
    status                  TEXT NOT NULL DEFAULT 'RECORDED' CHECK (status IN (
                                'RECORDED', 'TRAINER_NOTIFIED', 'RESCHEDULING_POST_RETURN', 'COMPLETED'
                            )),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (vacation_end >= vacation_start)
);

-- ============================================================================
-- 12. COMPENSATION OBLIGATIONS (9-State Tracker + Duplicate Prevention)
-- ============================================================================
CREATE TABLE compensation_obligations (
    obligation_id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    origin_session_id       UUID NOT NULL REFERENCES class_sessions(session_id),
    student_id              UUID NOT NULL REFERENCES students(student_id),
    assigned_trainer_id     UUID NOT NULL REFERENCES trainers(trainer_id),
    vacation_id             UUID REFERENCES student_vacations(vacation_id),
    billing_cycle_start     DATE NOT NULL,                 -- Tracks the 8-class monthly cycle window
    billing_cycle_end       DATE NOT NULL,
    caused_by               TEXT NOT NULL CHECK (caused_by IN (
                                'STUDENT_UNAVAILABLE',
                                'STUDENT_VACATION',
                                'TRAINER_UNAVAILABLE',
                                'SCHEDULING_CONFLICT',
                                'ACADEMY_HOLIDAY'
                            )),
    counts_toward_student_cap BOOLEAN NOT NULL DEFAULT TRUE, -- False when trainer/academy caused the miss
    notice_hours_given      NUMERIC(6,2),
    policy_decision_reason  TEXT NOT NULL,
    status                  TEXT NOT NULL DEFAULT 'PENDING_ASSESSMENT' CHECK (status IN (
                                'PENDING_ASSESSMENT',
                                'COMPENSATION_REQUIRED',
                                'SEARCHING_FOR_SLOT',
                                'AWAITING_PARENT_CONFIRMATION',
                                'AWAITING_TRAINER_CONFIRMATION',
                                'CONFIRMED',
                                'COMPLETED',
                                'NOT_ELIGIBLE',
                                'ESCALATED'
                            )),
    scheduled_comp_session_id UUID REFERENCES class_sessions(session_id),
    expires_on              DATE NOT NULL,
    completed_at            TIMESTAMPTZ,                   -- Set ONLY when attendance table marks PRESENT
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- Prevent duplicate compensation records for the same student & missed session
    CONSTRAINT uq_one_comp_per_missed_student_session UNIQUE (origin_session_id, student_id)
);
CREATE INDEX idx_comp_student_cycle ON compensation_obligations(student_id, billing_cycle_start, status);

-- ============================================================================
-- 13. REPLACEMENT ASSIGNMENTS
-- ============================================================================
CREATE TABLE replacement_assignments (
    replacement_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id              UUID NOT NULL REFERENCES class_sessions(session_id),
    leave_id                UUID REFERENCES trainer_leaves(leave_id),
    original_trainer_id     UUID NOT NULL REFERENCES trainers(trainer_id),
    candidate_trainer_id    UUID NOT NULL REFERENCES trainers(trainer_id),
    rank_order              SMALLINT NOT NULL,
    suitability_score       NUMERIC(5,2) NOT NULL,
    ranking_explanation     JSONB NOT NULL,                -- Qualification, travel mins, workload, preference breakdown
    ops_approval_status     TEXT NOT NULL DEFAULT 'PENDING' CHECK (ops_approval_status IN ('AUTO_APPROVED', 'PENDING', 'APPROVED', 'REJECTED')),
    trainer_confirm_status  TEXT NOT NULL DEFAULT 'PENDING' CHECK (trainer_confirm_status IN ('PENDING', 'ACCEPTED', 'DECLINED', 'EXPIRED')),
    parent_confirm_status   TEXT NOT NULL DEFAULT 'PENDING' CHECK (parent_confirm_status IN ('NOT_SENT', 'PENDING', 'ACCEPTED', 'PREFERS_RESCHEDULE', 'EXPIRED')),
    final_status            TEXT NOT NULL DEFAULT 'PROPOSED' CHECK (final_status IN ('PROPOSED', 'ACTIVE', 'CANCELLED')),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================================
-- 14. SALES LEADS (CRM Module 12)
-- ============================================================================
CREATE TABLE sales_leads (
    lead_id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    lead_code               TEXT UNIQUE NOT NULL,          -- e.g. LD-2026-0001
    contact_name            TEXT NOT NULL,
    student_name            TEXT,
    student_age             INTEGER,
    phone_whatsapp          TEXT NOT NULL,
    school_or_society       TEXT,
    location_id             UUID REFERENCES locations(location_id),
    lead_source             TEXT NOT NULL CHECK (lead_source IN (
                                'SCHOOL_OUTREACH',
                                'SOCIETY_CAMPAIGN',
                                'COLD_CALL',
                                'WHATSAPP_INBOUND',
                                'REFERRAL',
                                'WEBSITE_SOCIAL'
                            )),
    student_level           TEXT DEFAULT 'BEGINNER' CHECK (student_level IN ('BEGINNER', 'INTERMEDIATE', 'ADVANCED', 'TOURNAMENT')),
    preferred_modality      TEXT DEFAULT 'OFFLINE' CHECK (preferred_modality IN ('OFFLINE', 'ONLINE', 'EITHER')),
    preferred_days_notes    TEXT,
    contact_date            DATE NOT NULL DEFAULT CURRENT_DATE,
    call_status             TEXT NOT NULL DEFAULT 'NEW' CHECK (call_status IN (
                                'NEW', 'CALLED_CONNECTED', 'NO_ANSWER', 'BUSY_CALLBACK', 'INVALID_NUMBER'
                            )),
    interest_level          TEXT NOT NULL DEFAULT 'WARM' CHECK (interest_level IN ('HOT', 'WARM', 'COLD', 'NOT_INTERESTED')),
    follow_up_date          DATE,
    follow_up_notes         TEXT,
    ai_call_summary         TEXT,
    demo_status             TEXT NOT NULL DEFAULT 'NOT_BOOKED' CHECK (demo_status IN (
                                'NOT_BOOKED', 'OPTIONS_SENT', 'BOOKED', 'COMPLETED', 'NO_SHOW'
                            )),
    enrolment_status        TEXT NOT NULL DEFAULT 'PROSPECT' CHECK (enrolment_status IN (
                                'PROSPECT', 'DEMO_STAGE', 'PAYMENT_PENDING', 'ENROLLED', 'LOST'
                            )),
    converted_student_id    UUID REFERENCES students(student_id),
    next_action             TEXT,
    assigned_ops_owner      TEXT NOT NULL DEFAULT 'ops_associate',
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_leads_followup ON sales_leads(follow_up_date, enrolment_status);

-- ============================================================================
-- 15. DEMO SESSIONS (Module 11)
-- ============================================================================
CREATE TABLE demo_sessions (
    demo_id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    lead_id                 UUID NOT NULL REFERENCES sales_leads(lead_id),
    session_id              UUID UNIQUE REFERENCES class_sessions(session_id),
    trainer_id              UUID NOT NULL REFERENCES trainers(trainer_id),
    location_id             UUID NOT NULL REFERENCES locations(location_id),
    is_online               BOOLEAN NOT NULL DEFAULT FALSE,
    meeting_link            TEXT,
    scheduled_start         TIMESTAMPTZ NOT NULL,
    scheduled_end           TIMESTAMPTZ NOT NULL,
    status                  TEXT NOT NULL DEFAULT 'PROPOSED' CHECK (status IN (
                                'PROPOSED', 'CONFIRMED', 'COMPLETED', 'NO_SHOW', 'RESCHEDULED', 'CANCELLED'
                            )),
    trainer_feedback_level  TEXT CHECK (trainer_feedback_level IN ('BEGINNER', 'INTERMEDIATE', 'ADVANCED', 'TOURNAMENT')),
    trainer_feedback_notes  TEXT,
    followup_triggered_at   TIMESTAMPTZ,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================================
-- 16. WHATSAPP COMMUNICATION LOGS (Per-Message Pricing + Deduplication)
-- ============================================================================
CREATE TABLE whatsapp_logs (
    message_log_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    wamid                   TEXT UNIQUE,                   -- Meta WhatsApp Message ID
    direction               TEXT NOT NULL CHECK (direction IN ('OUTBOUND', 'INBOUND')),
    recipient_or_sender_phone TEXT NOT NULL,
    recipient_role          TEXT CHECK (recipient_role IN ('PARENT', 'TRAINER', 'LEAD', 'OPS')),
    related_session_id      UUID REFERENCES class_sessions(session_id),
    related_session_version INTEGER,
    dedup_key               TEXT UNIQUE,                   -- e.g. "REMINDER:PARENT:<session_id>:v<version>"
    message_category        TEXT CHECK (message_category IN ('UTILITY', 'SERVICE', 'MARKETING', 'AUTHENTICATION')),
    template_name           TEXT,
    message_body            TEXT NOT NULL,
    delivery_status         TEXT NOT NULL DEFAULT 'QUEUED' CHECK (delivery_status IN (
                                'QUEUED', 'SENT', 'DELIVERED', 'READ', 'FAILED', 'RECEIVED', 'SUPERSEDED'
                            )),
    billable                BOOLEAN,
    error_code              TEXT,
    error_detail            TEXT,
    sent_at                 TIMESTAMPTZ DEFAULT NOW(),
    delivered_at            TIMESTAMPTZ,
    read_at                 TIMESTAMPTZ
);
CREATE INDEX idx_wa_logs_session ON whatsapp_logs(related_session_id, delivery_status);

-- ============================================================================
-- 17. APPROVALS & PENDING CONFIRMATIONS (Modules 11, 13 & Human Safety Gate)
-- ============================================================================
CREATE TABLE approvals (
    approval_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    entity_type             TEXT NOT NULL CHECK (entity_type IN (
                                'RESCHEDULE_REQUEST',
                                'REPLACEMENT_TRAINER',
                                'COMPENSATION_SLOT',
                                'DEMO_INVITE',
                                'POLICY_EXCEPTION',
                                'AMBIGUOUS_MESSAGE',
                                'AI_ASSISTANT_ACTION'
                            )),
    entity_id               UUID NOT NULL,
    approver_role           TEXT NOT NULL CHECK (approver_role IN ('PARENT', 'TRAINER', 'OPS_HUMAN')),
    approver_contact        TEXT NOT NULL,
    summary_prompt          TEXT NOT NULL,
    payload_snapshot        JSONB NOT NULL DEFAULT '{}'::jsonb,
    status                  TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN (
                                'PENDING', 'APPROVED', 'REJECTED', 'TIMED_OUT', 'ESCALATED', 'CANCELLED'
                            )),
    nudge_count             SMALLINT NOT NULL DEFAULT 0,
    max_nudges              SMALLINT NOT NULL DEFAULT 2,
    last_nudged_at          TIMESTAMPTZ,
    due_at                  TIMESTAMPTZ NOT NULL,
    resolved_at             TIMESTAMPTZ,
    resolution_notes        TEXT,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_approvals_pending_due ON approvals(status, due_at) WHERE status = 'PENDING';

-- ============================================================================
-- 18. AUDIT HISTORY (Immutable Append-Only Ledger)
-- ============================================================================
CREATE TABLE audit_history (
    audit_id                BIGSERIAL PRIMARY KEY,
    table_name              TEXT NOT NULL,
    record_id               UUID NOT NULL,
    action                  TEXT NOT NULL CHECK (action IN ('INSERT', 'UPDATE', 'STATUS_TRANSITION', 'POLICY_OVERRIDE')),
    actor_type              TEXT NOT NULL CHECK (actor_type IN ('SYSTEM_CRON', 'SCHEDULING_ENGINE', 'N8N_WORKFLOW', 'AI_ASSISTANT', 'OPS_USER', 'PARENT_WEBHOOK', 'TRAINER_WEBHOOK')),
    actor_identifier        TEXT,
    previous_state          JSONB,
    new_state               JSONB,
    reason                  TEXT,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_audit_record ON audit_history(table_name, record_id, created_at DESC);

-- ============================================================================
-- 19. TRAVEL ESTIMATES (Ephemeral Verification Log — Google Maps ToS Compliant)
-- Note: Never used for permanent route scraping. Stores transient verification
-- outcomes for active scheduling checks; expired rows purged automatically.
-- ============================================================================
CREATE TABLE travel_estimates (
    estimate_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    trainer_id              UUID REFERENCES trainers(trainer_id),
    from_location_id        UUID NOT NULL REFERENCES locations(location_id),
    to_location_id          UUID NOT NULL REFERENCES locations(location_id),
    travel_mode             TEXT NOT NULL,
    departure_bucket        TIMESTAMPTZ NOT NULL,
    travel_duration_mins    INTEGER NOT NULL,
    gate_buffer_mins        INTEGER NOT NULL,
    total_required_mins     INTEGER NOT NULL,
    available_gap_mins      INTEGER,
    is_feasible             BOOLEAN NOT NULL,
    provider_source         TEXT NOT NULL CHECK (provider_source IN ('GOOGLE_ROUTES_API_LIVE', 'MANUAL_ADMIN_RULE', 'ONLINE_ZERO_TRAVEL')),
    checked_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at              TIMESTAMPTZ NOT NULL DEFAULT (NOW() + INTERVAL '15 minutes')
);
CREATE INDEX idx_travel_est_expiry ON travel_estimates(expires_at);

-- ============================================================================
-- 20. ATTENDANCE (Per-Student Session Completion & Compensation Closure)
-- ============================================================================
CREATE TABLE attendance (
    attendance_id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id              UUID NOT NULL REFERENCES class_sessions(session_id) ON DELETE CASCADE,
    student_id              UUID NOT NULL REFERENCES students(student_id),
    trainer_id              UUID NOT NULL REFERENCES trainers(trainer_id),
    attendance_status       TEXT NOT NULL CHECK (attendance_status IN (
                                'PRESENT',
                                'EXCUSED_ABSENT',
                                'UNEXCUSED_ABSENT',
                                'LATE_CANCELLED_CONSUMED'
                            )),
    syllabus_topic_covered  TEXT,
    homework_assigned       TEXT,
    marked_by               TEXT NOT NULL DEFAULT 'TRAINER',
    marked_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (session_id, student_id)
);

-- ============================================================================
-- AUTOMATIC OPTIMISTIC VERSION INCREMENT TRIGGER ON CLASS_SESSIONS
-- Ensures any modification bumps `version`, invalidating stale reminder dedup keys
-- ============================================================================
CREATE OR REPLACE FUNCTION bump_session_version()
RETURNS TRIGGER AS $$
BEGIN
    NEW.version := OLD.version + 1;
    NEW.updated_at := NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_bump_session_version
BEFORE UPDATE ON class_sessions
FOR EACH ROW
WHEN (
    OLD.start_at IS DISTINCT FROM NEW.start_at OR
    OLD.end_at IS DISTINCT FROM NEW.end_at OR
    OLD.trainer_id IS DISTINCT FROM NEW.trainer_id OR
    OLD.location_id IS DISTINCT FROM NEW.location_id OR
    OLD.status IS DISTINCT FROM NEW.status
)
EXECUTE FUNCTION bump_session_version();
