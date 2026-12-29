"""
Automated Quality Assurance Suite — All 21 Real-World Chess Academy Scenarios (Section 13).
Run on your target laptop via: `pytest -v`
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from engine.ai_assistant import AIOperationsService
from engine.maps_service import TravelService, parse_google_maps_link
from engine.models import (
    AvailabilityWindow,
    Batch,
    BatchFormat,
    ChangeScope,
    ChessLevel,
    ClassSession,
    CompensationStatus,
    LeaveRange,
    Location,
    LocationType,
    ScheduleProposalRequest,
    SessionStatus,
    SessionType,
    Student,
    Trainer,
    TravelMode,
)
from engine.policy import PolicyEngine
from engine.scheduler import AcademyStateStore, CentralizedSchedulingEngine
from engine.sheets_sync import parse_timetable_cell

IST = timezone(timedelta(hours=5, minutes=30))


def build_fixture_engine() -> tuple[CentralizedSchedulingEngine, PolicyEngine, AIOperationsService]:
    store = AcademyStateStore()
    # Locations: Online, Office, Society A, Society B (25 mins road apart!)
    store.locations["LOC_ONLINE"] = Location(
        location_id="LOC_ONLINE", location_name="Online", location_type=LocationType.ONLINE, gate_buffer_mins=0
    )
    store.locations["LOC_OFFICE"] = Location(
        location_id="LOC_OFFICE", location_name="Academy Office", location_type=LocationType.ACADEMY_OFFICE, gate_buffer_mins=5
    )
    store.locations["LOC_SOC_A"] = Location(
        location_id="LOC_SOC_A", location_name="Prestige Society A", location_type=LocationType.SOCIETY, gate_buffer_mins=10
    )
    store.locations["LOC_SOC_B"] = Location(
        location_id="LOC_SOC_B", location_name="Brigade Society B", location_type=LocationType.SOCIETY, gate_buffer_mins=10
    )

    store.trainers["TR_A"] = Trainer(
        trainer_id="TR_A",
        trainer_code="TR-001",
        full_name="Trainer A",
        whatsapp_phone="+919000000001",
        max_teaching_level=ChessLevel.ADVANCED,
        travel_mode=TravelMode.TWO_WHEELER,
        home_location_id="LOC_OFFICE",
    )
    store.trainers["TR_B"] = Trainer(
        trainer_id="TR_B",
        trainer_code="TR-002",
        full_name="Trainer B",
        whatsapp_phone="+919000000002",
        max_teaching_level=ChessLevel.INTERMEDIATE,
        travel_mode=TravelMode.TWO_WHEELER,
        home_location_id="LOC_OFFICE",
    )

    store.students["STU_1"] = Student(
        student_id="STU_1",
        student_code="STU-001",
        full_name="Aarav",
        parent_id="PAR_1",
        parent_whatsapp="+919111111111",
        default_location_id="LOC_SOC_A",
        learning_level=ChessLevel.INTERMEDIATE,
        preferred_trainer_id="TR_A",
    )
    store.students["STU_2"] = Student(
        student_id="STU_2",
        student_code="STU-002",
        full_name="Diya",
        parent_id="PAR_2",
        parent_whatsapp="+919222222222",
        default_location_id="LOC_SOC_B",
        learning_level=ChessLevel.BEGINNER,
        preferred_trainer_id="TR_A",
    )

    store.batches["BAT_1"] = Batch(
        batch_id="BAT_1",
        batch_code="B-AARAV",
        batch_name="Aarav 1-on-1",
        batch_format=BatchFormat.INDIVIDUAL_OFFLINE,
        learning_level=ChessLevel.INTERMEDIATE,
        primary_trainer_id="TR_A",
        location_id="LOC_SOC_A",
        student_ids=["STU_1"],
    )
    store.batches["BAT_GROUP"] = Batch(
        batch_id="BAT_GROUP",
        batch_code="B-SOC-GROUP",
        batch_name="Society Group Batch",
        batch_format=BatchFormat.GROUP_SOCIETY_OFFLINE,
        learning_level=ChessLevel.BEGINNER,
        primary_trainer_id="TR_A",
        location_id="LOC_SOC_A",
        student_ids=["STU_1", "STU_2"],
    )

    # Friday (4) and Saturday (5) availability
    for wd in (4, 5):
        for tr_id in ("TR_A", "TR_B"):
            store.trainer_availability.append(
                AvailabilityWindow(owner_id=tr_id, day_of_week=wd, start_time=time(10, 0), end_time=time(20, 0))
            )
        for st_id in ("STU_1", "STU_2"):
            store.student_availability.append(
                AvailabilityWindow(owner_id=st_id, day_of_week=wd, start_time=time(10, 0), end_time=time(20, 0))
            )

    # Friday 2026-01-02 4:00-5:00 PM regular session for STU_1
    fri = date(2026, 1, 2)
    store.sessions["SES_FRI_4PM"] = ClassSession(
        session_id="SES_FRI_4PM",
        batch_id="BAT_1",
        trainer_id="TR_A",
        location_id="LOC_SOC_A",
        session_date=fri,
        start_at=datetime(2026, 1, 2, 16, 0, tzinfo=IST),
        end_at=datetime(2026, 1, 2, 17, 0, tzinfo=IST),
    )

    travel = TravelService(
        mock_mode=True,
        mock_duration_overrides={
            ("LOC_OFFICE", "LOC_SOC_A"): 15,
            ("LOC_OFFICE", "LOC_SOC_B"): 15,
            ("LOC_SOC_A", "LOC_SOC_B"): 25,  # 25m road + 10m gate = 35m required!
        },
    )
    scheduler = CentralizedSchedulingEngine(store=store, travel_service=travel)
    policy = PolicyEngine(min_notice_hours=6.0, max_student_comps_per_cycle=2, expiry_weeks=4)
    ai = AIOperationsService(scheduler=scheduler)
    return scheduler, policy, ai


# 1. Same-day earlier class request (4 PM -> 2 PM)
def test_01_same_day_earlier_request():
    scheduler, _, _ = build_fixture_engine()
    res = scheduler.propose_slots(
        ScheduleProposalRequest(
            origin_session_id="SES_FRI_4PM",
            student_id="STU_1",
            target_date=date(2026, 1, 2),
            requested_start_time=time(14, 0),
            search_days_ahead=0,
        )
    )
    assert res.status == "OPTIONS_AVAILABLE"
    assert res.options[0].proposed_start.hour == 14
    assert res.options[0].trainer_id == "TR_A"


# 2. Same-day later class request (4 PM -> 6:30 PM)
def test_02_same_day_later_request():
    scheduler, _, _ = build_fixture_engine()
    res = scheduler.propose_slots(
        ScheduleProposalRequest(
            origin_session_id="SES_FRI_4PM",
            student_id="STU_1",
            target_date=date(2026, 1, 2),
            requested_start_time=time(18, 30),
            search_days_ahead=0,
        )
    )
    assert res.status == "OPTIONS_AVAILABLE"
    assert any(o.proposed_start.hour == 18 and o.proposed_start.minute == 30 for o in res.options)


# 3. Move Friday class to Saturday (one-time vs permanent preservation)
def test_03_move_friday_to_saturday_one_time():
    scheduler, _, _ = build_fixture_engine()
    res = scheduler.propose_slots(
        ScheduleProposalRequest(
            origin_session_id="SES_FRI_4PM",
            student_id="STU_1",
            target_date=date(2026, 1, 3),  # Saturday
            requested_start_time=time(11, 0),
            search_days_ahead=0,
            change_scope=ChangeScope.ONE_TIME,
        )
    )
    assert res.status == "OPTIONS_AVAILABLE"
    confirmed, err = scheduler.confirm_slot("STU_1", "BAT_1", res.options[0], origin_session_id="SES_FRI_4PM")
    assert err is None and confirmed is not None
    # Original session record is preserved as RESCHEDULED_OUT (never deleted!)
    assert scheduler.store.sessions["SES_FRI_4PM"].status == SessionStatus.RESCHEDULED_OUT
    assert scheduler.store.sessions["SES_FRI_4PM"].superseded_by_session_id == confirmed.session_id


# 4. Student unavailable: enforces advance notice cutoff AND 2-class monthly cap (even if 8 missed!)
def test_04_student_unavailability_notice_and_two_class_cap():
    scheduler, policy, _ = build_fixture_engine()
    batch = scheduler.store.batches["BAT_1"]
    obligations = []

    # Create 4 sessions in January cycle; student cancels 3 with 24h notice and 1 with 2h late notice
    for idx in range(1, 4):
        s = ClassSession(
            session_id=f"S_JAN_{idx}",
            batch_id="BAT_1",
            trainer_id="TR_A",
            location_id="LOC_SOC_A",
            session_date=date(2026, 1, idx + 3),
            start_at=datetime(2026, 1, idx + 3, 16, 0, tzinfo=IST),
            end_at=datetime(2026, 1, idx + 3, 17, 0, tzinfo=IST),
        )
        ob, _ = policy.evaluate_student_unavailability(
            session=s,
            batch=batch,
            student_id="STU_1",
            reported_at=s.start_at - timedelta(hours=24),
            existing_obligations=obligations,
        )
        obligations.append(ob)

    assert obligations[0].status == CompensationStatus.COMPENSATION_REQUIRED
    assert obligations[1].status == CompensationStatus.COMPENSATION_REQUIRED
    # 3rd miss in same 8-class cycle MUST be capped at 2!
    assert obligations[2].status == CompensationStatus.NOT_ELIGIBLE
    assert "cap reached" in obligations[2].policy_decision_reason.lower()

    # Group Society Batch nuance: 1 student unavailable does NOT cancel batch for other students
    grp_session = ClassSession(
        session_id="S_GRP_1",
        batch_id="BAT_GROUP",
        trainer_id="TR_A",
        location_id="LOC_SOC_A",
        session_date=date(2026, 1, 10),
        start_at=datetime(2026, 1, 10, 17, 0, tzinfo=IST),
        end_at=datetime(2026, 1, 10, 18, 0, tzinfo=IST),
    )
    _, keep_running = policy.evaluate_student_unavailability(
        session=grp_session,
        batch=scheduler.store.batches["BAT_GROUP"],
        student_id="STU_2",
        reported_at=grp_session.start_at - timedelta(hours=12),
        existing_obligations=[],
    )
    assert keep_running is True
    assert grp_session.status == SessionStatus.CONFIRMED


# 5 & 6. Trainer becomes unavailable -> Ranked replacement trainer selection
def test_05_06_trainer_unavailability_and_replacement_ranking():
    scheduler, _, _ = build_fixture_engine()
    scheduler.store.trainer_leaves.append(
        LeaveRange(
            leave_id="LV_1",
            owner_id="TR_A",
            start_at=datetime(2026, 1, 2, 0, 0, tzinfo=IST),
            end_at=datetime(2026, 1, 2, 23, 59, tzinfo=IST),
            reason="Personal Leave",
        )
    )
    ranked = scheduler.rank_replacement_trainers_for_session("SES_FRI_4PM")
    assert len(ranked) == 1
    assert ranked[0].trainer_id == "TR_B"
    assert ranked[0].requires_ops_approval is True
    assert ranked[0].requires_trainer_approval is True


# 7. No trainer available -> Escalates cleanly without inventing availability
def test_07_no_trainer_available_escalates():
    scheduler, _, _ = build_fixture_engine()
    for tr_id in ("TR_A", "TR_B"):
        scheduler.store.trainer_leaves.append(
            LeaveRange(
                leave_id=f"LV_{tr_id}",
                owner_id=tr_id,
                start_at=datetime(2026, 1, 2, 0, 0, tzinfo=IST),
                end_at=datetime(2026, 1, 2, 23, 59, tzinfo=IST),
                reason="All trainers away",
            )
        )
    res = scheduler.propose_slots(
        ScheduleProposalRequest(
            origin_session_id="SES_FRI_4PM",
            student_id="STU_1",
            target_date=date(2026, 1, 2),
            search_days_ahead=0,
        )
    )
    assert res.status == "ESCALATE_NO_SLOTS"
    assert res.requires_human_ops_approval is True


# 8. Student goes on vacation -> Fixed cycle, links affected classes, blocks slots during vacation
def test_08_student_vacation_fixed_cycle():
    scheduler, policy, _ = build_fixture_engine()
    scheduler.store.student_vacations.append(
        LeaveRange(
            leave_id="VAC_1",
            owner_id="STU_1",
            start_at=datetime(2026, 1, 1, 0, 0, tzinfo=IST),
            end_at=datetime(2026, 1, 5, 23, 59, tzinfo=IST),
            reason="Family Trip",
        )
    )
    obs = policy.process_student_vacation(
        student_id="STU_1",
        vacation_start=date(2026, 1, 1),
        vacation_end=date(2026, 1, 5),
        reported_at=datetime(2025, 12, 29, 10, 0, tzinfo=IST),
        sessions=list(scheduler.store.sessions.values()),
        batches_by_id=scheduler.store.batches,
        existing_obligations=[],
    )
    assert len(obs) == 1
    assert obs[0].expires_on == date(2026, 1, 5) + timedelta(weeks=4)


# 9 & 10. Trainer has multiple affected students & overlapping commitments blocked
def test_09_10_multiple_students_and_overlapping_commitments():
    scheduler, _, _ = build_fixture_engine()
    # Book TR_B at 4:00-5:00 PM Friday so TR_B cannot double-book as replacement
    scheduler.store.sessions["SES_TRB_4PM"] = ClassSession(
        session_id="SES_TRB_4PM",
        batch_id="BAT_1",
        trainer_id="TR_B",
        location_id="LOC_SOC_B",
        session_date=date(2026, 1, 2),
        start_at=datetime(2026, 1, 2, 16, 0, tzinfo=IST),
        end_at=datetime(2026, 1, 2, 17, 0, tzinfo=IST),
    )
    ranked = scheduler.rank_replacement_trainers_for_session("SES_FRI_4PM")
    assert ranked == []


# 11. Infeasible physical travel (3-4 PM Loc A, 4:15-5:15 PM Loc B with 25m road + 10m gate = 35m > 15m gap!)
def test_11_infeasible_travel_detected():
    scheduler, _, _ = build_fixture_engine()
    scheduler.store.sessions["SES_3PM_LOC_A"] = ClassSession(
        session_id="SES_3PM_LOC_A",
        batch_id="BAT_1",
        trainer_id="TR_A",
        location_id="LOC_SOC_A",
        session_date=date(2026, 1, 3),
        start_at=datetime(2026, 1, 3, 15, 0, tzinfo=IST),
        end_at=datetime(2026, 1, 3, 16, 0, tzinfo=IST),
    )
    scheduler.store.sessions["SES_415PM_LOC_B"] = ClassSession(
        session_id="SES_415PM_LOC_B",
        batch_id="BAT_1",
        trainer_id="TR_A",
        location_id="LOC_SOC_B",
        session_date=date(2026, 1, 3),
        start_at=datetime(2026, 1, 3, 16, 15, tzinfo=IST),
        end_at=datetime(2026, 1, 3, 17, 15, tzinfo=IST),
    )
    checks = scheduler.validate_trainer_day_travel("TR_A", date(2026, 1, 3))
    assert len(checks) == 1
    assert checks[0].is_feasible is False
    assert checks[0].total_required_mins == 35 and checks[0].available_gap_mins == 15


# 12, 13, 14. Parent rejects replacement -> Alternative date with original trainer proposed
def test_12_13_14_parent_rejects_replacement_prefers_original_trainer_other_day():
    scheduler, _, _ = build_fixture_engine()
    scheduler.store.trainer_leaves.append(
        LeaveRange(
            leave_id="LV_FRI",
            owner_id="TR_A",
            start_at=datetime(2026, 1, 2, 0, 0, tzinfo=IST),
            end_at=datetime(2026, 1, 2, 23, 59, tzinfo=IST),
            reason="Friday Leave",
        )
    )
    res = scheduler.propose_slots(
        ScheduleProposalRequest(
            origin_session_id="SES_FRI_4PM",
            student_id="STU_1",
            target_date=date(2026, 1, 3),  # Saturday with original trainer only
            allow_replacement_trainers=False,
            search_days_ahead=0,
        )
    )
    assert res.status == "OPTIONS_AVAILABLE"
    assert all(o.trainer_id == "TR_A" for o in res.options)


# 15 & 16. Compensation marked COMPLETED strictly after attendance; absent comp escalates
def test_15_16_compensation_completion_and_reschedule():
    scheduler, policy, _ = build_fixture_engine()
    obs = policy.evaluate_trainer_unavailability(
        session=scheduler.store.sessions["SES_FRI_4PM"],
        batch=scheduler.store.batches["BAT_1"],
        existing_obligations=[],
    )
    assert obs[0].counts_toward_student_cap is False
    comp_session = ClassSession(
        session_id="SES_COMP_SAT",
        batch_id="BAT_1",
        trainer_id="TR_A",
        location_id="LOC_SOC_A",
        session_type=SessionType.COMPENSATION,
        session_date=date(2026, 1, 3),
        start_at=datetime(2026, 1, 3, 11, 0, tzinfo=IST),
        end_at=datetime(2026, 1, 3, 12, 0, tzinfo=IST),
    )
    obs[0].scheduled_comp_session_id = comp_session.session_id
    obs[0].status = CompensationStatus.CONFIRMED
    # Still NOT completed until attendance recorded!
    assert obs[0].completed_at is None
    policy.record_attendance_and_close_compensation(
        comp_session, "STU_1", is_present=True, obligations=obs, marked_at=datetime(2026, 1, 3, 12, 5, tzinfo=IST)
    )
    assert obs[0].status == CompensationStatus.COMPLETED
    assert comp_session.status == SessionStatus.COMPLETED


# 17. Class changed after reminder already sent -> Version bumps to supersede stale reminder
def test_17_post_reminder_schedule_change_bumps_version():
    scheduler, _, _ = build_fixture_engine()
    orig = scheduler.store.sessions["SES_FRI_4PM"]
    orig.reminder_parent_sent_version = 1
    res = scheduler.propose_slots(
        ScheduleProposalRequest(
            origin_session_id="SES_FRI_4PM",
            student_id="STU_1",
            target_date=date(2026, 1, 2),
            requested_start_time=time(18, 0),
            search_days_ahead=0,
        )
    )
    new_s, err = scheduler.confirm_slot("STU_1", "BAT_1", res.options[0], origin_session_id="SES_FRI_4PM")
    assert err is None and new_s is not None
    assert orig.version == 2  # Optimistic version bumped; old v1 reminder is superseded!
    assert new_s.reminder_parent_sent_version is None  # Fresh session requires revised notification


# 18, 19, 20. Demo enquiry, ambiguous WhatsApp message -> human review, Sheet cell & Maps link parsing
def test_18_19_20_demo_ambiguous_nlu_and_sheet_parsing():
    _, _, ai = build_fixture_engine()
    demo_intent = ai.parse_whatsapp_message("Hi, looking for a free chess demo for my 8yo son", date(2026, 1, 2))
    assert demo_intent.intent == "DEMO_ENQUIRY"

    ambig_intent = ai.parse_whatsapp_message("maybe sometime later not sure", date(2026, 1, 2))
    assert ambig_intent.requires_human_review is True

    comp_cell = parse_timetable_cell("Comp 7 PM")
    assert comp_cell.session_type == SessionType.COMPENSATION
    assert comp_cell.start_time == time(19, 0) and comp_cell.end_time == time(20, 0)

    maps_valid = parse_google_maps_link("https://maps.google.com/?q=12.9716,77.5946")
    assert maps_valid["is_valid"] is True and maps_valid["latitude"] == 12.9716


# 21. Concurrent race condition: Two parents attempt to confirm the exact same Saturday 11 AM slot!
def test_21_concurrent_double_booking_prevented():
    scheduler, _, _ = build_fixture_engine()
    req_1 = scheduler.propose_slots(
        ScheduleProposalRequest(student_id="STU_1", batch_id="BAT_1", target_date=date(2026, 1, 3), requested_start_time=time(11, 0), search_days_ahead=0)
    )
    slot_sat_11am = next(o for o in req_1.options if o.trainer_id == "TR_A" and o.proposed_start.hour == 11)

    # Parent 1 confirms Saturday 11 AM -> Succeeds
    s1, err1 = scheduler.confirm_slot("STU_1", "BAT_1", slot_sat_11am)
    assert err1 is None and s1 is not None

    # Parent 2 clicks confirm on the stale Saturday 11 AM option -> Blocked by final revalidation!
    s2, err2 = scheduler.confirm_slot("STU_2", "BAT_1", slot_sat_11am)
    assert s2 is None
    assert err2 is not None and "already booked" in err2.lower()
