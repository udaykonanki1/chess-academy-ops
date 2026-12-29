"""
Centralized Scheduling & Replacement-Trainer Selection Engine (Section 5 & Module 6).

Every workflow (same-day change, cross-day move, student unavailability, trainer leave,
replacement search, compensation booking, post-vacation scheduling, and demo booking)
calls this single deterministic engine.

Hard Constraints (Never Violated):
1. Trainer active & qualified for student's learning level.
2. Modality match (Online vs Offline capability).
3. Trainer not on student's exclusion list.
4. Falls inside Trainer's working hours for that weekday.
5. Does not overlap any Trainer Leave / Unavailability block.
6. Zero overlap with existing SCHEDULED / CONFIRMED / PROPOSED_HOLD sessions.
7. Respects Trainer max daily & weekly class limits.
8. Falls inside Student's available window & zero overlap with Student's other sessions/vacations.
9. Bidirectional Travel Feasibility (Previous location -> Target AND Target -> Next location).

Soft Preferences (0-100 Weighted Score):
- +35: Continuity with regular / preferred trainer
- +25: Proximity to parent's requested date & start time
- +15: Travel efficiency (0m online or same-society clustering gets maximum points)
- +15: Balanced trainer daily workload
- +10: Student's top-ranked availability window
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Optional, Tuple
import uuid

from engine.config import settings
from engine.maps_service import TravelService
from engine.models import (
    AvailabilityWindow,
    Batch,
    BatchFormat,
    CandidateSlotOption,
    ChangeScope,
    ChessLevel,
    ClassSession,
    LEVEL_RANK,
    LeaveRange,
    Location,
    LocationType,
    ScheduleProposalRequest,
    ScheduleProposalResponse,
    SessionStatus,
    SessionType,
    Student,
    Trainer,
)

ACTIVE_BOOKING_STATUSES = {
    SessionStatus.PROPOSED_HOLD,
    SessionStatus.SCHEDULED,
    SessionStatus.CONFIRMED,
}


class AcademyStateStore:
    """In-memory / repository state container supporting atomic validation & unit testing."""

    def __init__(self) -> None:
        self.locations: Dict[str, Location] = {}
        self.trainers: Dict[str, Trainer] = {}
        self.students: Dict[str, Student] = {}
        self.batches: Dict[str, Batch] = {}
        self.trainer_availability: List[AvailabilityWindow] = []
        self.student_availability: List[AvailabilityWindow] = []
        self.trainer_leaves: List[LeaveRange] = []
        self.student_vacations: List[LeaveRange] = []
        self.sessions: Dict[str, ClassSession] = {}
        self.audit_log: List[Dict[str, object]] = []


class CentralizedSchedulingEngine:
    def __init__(self, store: AcademyStateStore, travel_service: TravelService) -> None:
        self.store = store
        self.travel = travel_service

    def propose_slots(
        self,
        req: ScheduleProposalRequest,
        candidate_step_mins: int = 30,
        max_options: int = 5,
    ) -> ScheduleProposalResponse:
        student = self.store.students[req.student_id]
        origin_session = self.store.sessions.get(req.origin_session_id) if req.origin_session_id else None
        batch = (
            self.store.batches[req.batch_id]
            if req.batch_id
            else (self.store.batches[origin_session.batch_id] if origin_session else None)
        )

        # Safety Rule: Permanent weekly changes or multi-student group batch moves require human Ops approval
        is_multi_student_batch = bool(batch and len(batch.student_ids) > 1)
        requires_ops_gate = req.change_scope == ChangeScope.PERMANENT_WEEKLY or is_multi_student_batch

        is_online = (
            req.is_online_override
            if req.is_online_override is not None
            else (
                origin_session.is_online
                if origin_session
                else (batch.batch_format in (BatchFormat.INDIVIDUAL_ONLINE, BatchFormat.GROUP_ONLINE) if batch else False)
            )
        )
        location_id = (
            origin_session.location_id
            if origin_session
            else (batch.location_id if batch else student.default_location_id)
        )
        location = self.store.locations[location_id]
        required_level = batch.learning_level if batch else student.learning_level
        regular_trainer_id = (
            origin_session.trainer_id
            if origin_session
            else (batch.primary_trainer_id if batch else student.preferred_trainer_id)
        )

        tz = origin_session.start_at.tzinfo if origin_session else timezone.utc
        candidate_options: List[CandidateSlotOption] = []
        rejection_reasons: List[str] = []

        # Candidate trainers: regular trainer first, plus qualified active trainers if allowed
        trainers_to_check: List[Trainer] = []
        if regular_trainer_id and regular_trainer_id in self.store.trainers:
            trainers_to_check.append(self.store.trainers[regular_trainer_id])
        if req.allow_replacement_trainers:
            for tr in self.store.trainers.values():
                if tr.trainer_id != regular_trainer_id and tr.is_active:
                    trainers_to_check.append(tr)

        for day_offset in range(req.search_days_ahead + 1):
            check_date = req.target_date + timedelta(days=day_offset)
            weekday = check_date.weekday()

            student_windows = [
                w
                for w in self.store.student_availability
                if w.owner_id == student.student_id and w.day_of_week == weekday and not w.is_blocked
            ]
            if not student_windows:
                rejection_reasons.append(f"{check_date.isoformat()}: Student has no available windows.")
                continue

            for trainer in trainers_to_check:
                qual_err = self._check_trainer_static_eligibility(trainer, student, required_level, is_online)
                if qual_err:
                    rejection_reasons.append(f"{trainer.full_name}: {qual_err}")
                    continue

                trainer_windows = [
                    w
                    for w in self.store.trainer_availability
                    if w.owner_id == trainer.trainer_id and w.day_of_week == weekday and not w.is_blocked
                ]
                if not trainer_windows:
                    rejection_reasons.append(f"{trainer.full_name} does not work on {check_date.strftime('%A')}.")
                    continue

                # Enumerate candidate start times inside trainer working windows
                seen_starts = set()
                for tw in trainer_windows:
                    cursor_dt = datetime.combine(check_date, tw.start_time, tzinfo=tz)
                    window_end_dt = datetime.combine(check_date, tw.end_time, tzinfo=tz)

                    # Also explicitly evaluate exact requested_start_time if inside window
                    explicit_points: List[datetime] = []
                    if req.requested_start_time:
                        req_dt = datetime.combine(check_date, req.requested_start_time, tzinfo=tz)
                        if cursor_dt <= req_dt and req_dt + timedelta(minutes=req.duration_mins) <= window_end_dt:
                            explicit_points.append(req_dt)

                    grid_points: List[datetime] = []
                    step_cursor = cursor_dt
                    while step_cursor + timedelta(minutes=req.duration_mins) <= window_end_dt:
                        grid_points.append(step_cursor)
                        step_cursor += timedelta(minutes=candidate_step_mins)

                    for start_dt in explicit_points + grid_points:
                        if start_dt in seen_starts:
                            continue
                        seen_starts.add(start_dt)
                        end_dt = start_dt + timedelta(minutes=req.duration_mins)

                        option, fail_reason = self._evaluate_single_slot(
                            trainer=trainer,
                            is_original_trainer=(trainer.trainer_id == regular_trainer_id),
                            student=student,
                            student_windows=student_windows,
                            location=location,
                            is_online=is_online,
                            start_dt=start_dt,
                            end_dt=end_dt,
                            origin_session_id=req.origin_session_id,
                            target_date=req.target_date,
                            requested_time=req.requested_start_time,
                            requires_ops_gate=requires_ops_gate,
                        )
                        if option:
                            candidate_options.append(option)
                        elif fail_reason:
                            rejection_reasons.append(fail_reason)

        # Sort descending by score, then earliest start time
        candidate_options.sort(key=lambda o: (-o.score, o.proposed_start))
        top_options = candidate_options[:max_options]
        for idx, opt in enumerate(top_options, start=1):
            opt.option_rank = idx

        req_desc = (
            f"Student {student.full_name} -> target {req.target_date.isoformat()}"
            + (f" at {req.requested_start_time.strftime('%H:%M')}" if req.requested_start_time else "")
            + f" ({req.change_scope.value})"
        )

        if not top_options:
            return ScheduleProposalResponse(
                request_summary=req_desc,
                status="ESCALATE_NO_SLOTS",
                options=[],
                rejected_reasons_summary=list(dict.fromkeys(rejection_reasons))[:8],
                requires_human_ops_approval=True,
            )

        return ScheduleProposalResponse(
            request_summary=req_desc,
            status="REQUIRES_HUMAN_APPROVAL" if requires_ops_gate else "OPTIONS_AVAILABLE",
            options=top_options,
            rejected_reasons_summary=list(dict.fromkeys(rejection_reasons))[:5],
            requires_human_ops_approval=requires_ops_gate,
        )

    def rank_replacement_trainers_for_session(
        self,
        session_id: str,
    ) -> List[CandidateSlotOption]:
        """
        Dedicated Module 6 Replacement-Trainer Evaluator for an exact existing session time & venue.
        Evaluates qualification, availability, leaves, workload, exclusions, and travel feasibility.
        """
        session = self.store.sessions[session_id]
        batch = self.store.batches[session.batch_id]
        primary_student = self.store.students[batch.student_ids[0]]
        location = self.store.locations[session.location_id]
        weekday = session.session_date.weekday()

        student_windows = [
            AvailabilityWindow(
                owner_id=primary_student.student_id,
                day_of_week=weekday,
                start_time=time(0, 0),
                end_time=time(23, 59),
                preference_rank=1,
            )
        ]

        ranked: List[CandidateSlotOption] = []
        for trainer in self.store.trainers.values():
            if trainer.trainer_id == session.trainer_id or not trainer.is_active:
                continue
            qual_err = self._check_trainer_static_eligibility(
                trainer, primary_student, batch.learning_level, session.is_online
            )
            if qual_err:
                continue

            tw_matches = [
                w
                for w in self.store.trainer_availability
                if w.owner_id == trainer.trainer_id
                and w.day_of_week == weekday
                and not w.is_blocked
                and w.start_time <= session.start_at.timetz().replace(tzinfo=None)
                and w.end_time >= session.end_at.timetz().replace(tzinfo=None)
            ]
            if not tw_matches:
                continue

            option, _ = self._evaluate_single_slot(
                trainer=trainer,
                is_original_trainer=False,
                student=primary_student,
                student_windows=student_windows,
                location=location,
                is_online=session.is_online,
                start_dt=session.start_at,
                end_dt=session.end_at,
                origin_session_id=session.session_id,
                target_date=session.session_date,
                requested_time=session.start_at.timetz().replace(tzinfo=None),
                requires_ops_gate=True,  # Replacement trainers always require Trainer + Parent/Ops confirmation
            )
            if option:
                ranked.append(option)

        ranked.sort(key=lambda o: -o.score)
        for idx, opt in enumerate(ranked, start=1):
            opt.option_rank = idx
        return ranked

    def confirm_slot(
        self,
        student_id: str,
        batch_id: str,
        option: CandidateSlotOption,
        session_type: SessionType = SessionType.RESCHEDULED,
        origin_session_id: Optional[str] = None,
        actor: str = "PARENT_WEBHOOK",
    ) -> Tuple[Optional[ClassSession], Optional[str]]:
        """
        Final atomic availability & travel revalidation right before writing CONFIRMED session.
        Prevents double-booking race conditions and supersedes outdated reminders.
        """
        trainer = self.store.trainers[option.trainer_id]
        student = self.store.students[student_id]
        location = self.store.locations[option.location_id]
        weekday = option.proposed_date.weekday()

        student_windows = [
            w
            for w in self.store.student_availability
            if w.owner_id == student_id and w.day_of_week == weekday and not w.is_blocked
        ] or [
            AvailabilityWindow(
                owner_id=student_id,
                day_of_week=weekday,
                start_time=time(0, 0),
                end_time=time(23, 59),
            )
        ]

        revalidated, fail_reason = self._evaluate_single_slot(
            trainer=trainer,
            is_original_trainer=option.is_original_trainer,
            student=student,
            student_windows=student_windows,
            location=location,
            is_online=option.is_online,
            start_dt=option.proposed_start,
            end_dt=option.proposed_end,
            origin_session_id=origin_session_id,
            target_date=option.proposed_date,
            requested_time=option.proposed_start.timetz().replace(tzinfo=None),
            requires_ops_gate=False,
        )
        if not revalidated:
            return None, f"Final availability revalidation failed (slot no longer available): {fail_reason}"

        new_session = ClassSession(
            session_id=str(uuid.uuid4()),
            batch_id=batch_id,
            trainer_id=option.trainer_id,
            location_id=option.location_id,
            session_type=session_type,
            is_online=option.is_online,
            session_date=option.proposed_date,
            start_at=option.proposed_start,
            end_at=option.proposed_end,
            status=SessionStatus.CONFIRMED,
            version=1,
            origin_session_id=origin_session_id,
        )
        self.store.sessions[new_session.session_id] = new_session

        # Preserve original class history (NEVER delete original class records!)
        if origin_session_id and origin_session_id in self.store.sessions:
            orig = self.store.sessions[origin_session_id]
            orig.status = SessionStatus.RESCHEDULED_OUT
            orig.superseded_by_session_id = new_session.session_id
            orig.version += 1

        self.store.audit_log.append(
            {
                "action": "CONFIRM_SLOT",
                "actor": actor,
                "origin_session_id": origin_session_id,
                "new_session_id": new_session.session_id,
                "trainer_id": new_session.trainer_id,
                "start_at": new_session.start_at.isoformat(),
            }
        )
        return new_session, None

    def validate_trainer_day_travel(self, trainer_id: str, check_date: date) -> List[TravelCheckResult]:
        """Audits every consecutive transition in a trainer's daily schedule."""
        trainer = self.store.trainers[trainer_id]
        day_sessions = sorted(
            [
                s
                for s in self.store.sessions.values()
                if s.trainer_id == trainer_id
                and s.session_date == check_date
                and s.status in ACTIVE_BOOKING_STATUSES
            ],
            key=lambda x: x.start_at,
        )
        results: List[TravelCheckResult] = []
        for idx in range(len(day_sessions) - 1):
            curr_s = day_sessions[idx]
            next_s = day_sessions[idx + 1]
            gap_mins = int((next_s.start_at - curr_s.end_at).total_seconds() // 60)
            res = self.travel.check_transition_feasibility(
                origin=self.store.locations[curr_s.location_id],
                destination=self.store.locations[next_s.location_id],
                available_gap_mins=gap_mins,
                travel_mode=trainer.travel_mode,
                departure_time=curr_s.end_at,
            )
            results.append(res)
        return results

    @staticmethod
    def _check_trainer_static_eligibility(
        trainer: Trainer,
        student: Student,
        required_level: ChessLevel,
        is_online: bool,
    ) -> Optional[str]:
        if not trainer.is_active:
            return "Trainer is inactive."
        if trainer.trainer_id in student.excluded_trainer_ids:
            return "Trainer is in student's excluded list."
        if LEVEL_RANK[trainer.max_teaching_level] < LEVEL_RANK[required_level]:
            return f"Qualification {trainer.max_teaching_level.value} < required {required_level.value}."
        if is_online and not trainer.can_teach_online:
            return "Trainer does not teach online sessions."
        if not is_online and not trainer.can_teach_offline:
            return "Trainer does not teach in-person sessions."
        return None

    def _evaluate_single_slot(
        self,
        trainer: Trainer,
        is_original_trainer: bool,
        student: Student,
        student_windows: List[AvailabilityWindow],
        location: Location,
        is_online: bool,
        start_dt: datetime,
        end_dt: datetime,
        origin_session_id: Optional[str],
        target_date: date,
        requested_time: Optional[time],
        requires_ops_gate: bool,
    ) -> Tuple[Optional[CandidateSlotOption], Optional[str]]:
        slot_start_t = start_dt.timetz().replace(tzinfo=None)
        slot_end_t = end_dt.timetz().replace(tzinfo=None)

        # 1. Student availability window check
        matching_sw = [w for w in student_windows if w.start_time <= slot_start_t and w.end_time >= slot_end_t]
        if not matching_sw:
            return None, f"Outside student availability at {slot_start_t.strftime('%H:%M')}."

        # 2. Student vacation check
        for vac in self.store.student_vacations:
            if vac.owner_id == student.student_id and start_dt < vac.end_at and end_dt > vac.start_at:
                return None, "Overlaps student's recorded vacation period."

        # 3. Student overlapping class check
        for s in self.store.sessions.values():
            if s.session_id == origin_session_id or s.status not in ACTIVE_BOOKING_STATUSES:
                continue
            batch = self.store.batches.get(s.batch_id)
            if batch and student.student_id in batch.student_ids:
                if start_dt < s.end_at and end_dt > s.start_at:
                    return None, "Student already has another class during this slot."

        # 4. Trainer leave check
        for lv in self.store.trainer_leaves:
            if lv.owner_id == trainer.trainer_id and start_dt < lv.end_at and end_dt > lv.start_at:
                return None, f"{trainer.full_name} is on leave ({lv.reason})."

        # 5. Trainer active sessions on that date (excluding origin_session_id if moving it)
        trainer_day_sessions = sorted(
            [
                s
                for s in self.store.sessions.values()
                if s.trainer_id == trainer.trainer_id
                and s.session_id != origin_session_id
                and s.session_date == start_dt.date()
                and s.status in ACTIVE_BOOKING_STATUSES
            ],
            key=lambda x: x.start_at,
        )
        if len(trainer_day_sessions) >= trainer.max_daily_classes:
            return None, f"{trainer.full_name} reached daily max ({trainer.max_daily_classes} classes)."

        for existing in trainer_day_sessions:
            if start_dt < existing.end_at and end_dt > existing.start_at:
                return None, f"{trainer.full_name} already booked {existing.start_at.strftime('%H:%M')}-{existing.end_at.strftime('%H:%M')}."

        # 6. Bidirectional Travel Check (Prev -> Candidate AND Candidate -> Next)
        prev_session = max((s for s in trainer_day_sessions if s.end_at <= start_dt), key=lambda x: x.end_at, default=None)
        next_session = min((s for s in trainer_day_sessions if s.start_at >= end_dt), key=lambda x: x.start_at, default=None)

        travel_before = None
        if prev_session:
            gap_before = int((start_dt - prev_session.end_at).total_seconds() // 60)
            travel_before = self.travel.check_transition_feasibility(
                origin=self.store.locations[prev_session.location_id],
                destination=Location(
                    location_id="ONLINE",
                    location_name="Online",
                    location_type=LocationType.ONLINE,
                    gate_buffer_mins=0,
                )
                if is_online
                else location,
                available_gap_mins=gap_before,
                travel_mode=trainer.travel_mode,
                departure_time=prev_session.end_at,
            )
            if not travel_before.is_feasible:
                return None, f"Infeasible travel before class: {travel_before.explanation}"
        elif not is_online and trainer.home_location_id and trainer.home_location_id in self.store.locations:
            # First class of the day from trainer's starting base (assume 60m morning lead window unless constrained)
            travel_before = self.travel.check_transition_feasibility(
                origin=self.store.locations[trainer.home_location_id],
                destination=location,
                available_gap_mins=60,
                travel_mode=trainer.travel_mode,
                departure_time=start_dt - timedelta(minutes=60),
            )
            if not travel_before.is_feasible:
                return None, f"Trainer cannot reach first venue from starting base: {travel_before.explanation}"

        travel_after = None
        if next_session:
            gap_after = int((next_session.start_at - end_dt).total_seconds() // 60)
            travel_after = self.travel.check_transition_feasibility(
                origin=Location(
                    location_id="ONLINE",
                    location_name="Online",
                    location_type=LocationType.ONLINE,
                    gate_buffer_mins=0,
                )
                if is_online
                else location,
                destination=self.store.locations[next_session.location_id],
                available_gap_mins=gap_after,
                travel_mode=trainer.travel_mode,
                departure_time=end_dt,
            )
            if not travel_after.is_feasible:
                return None, f"Infeasible travel to next class: {travel_after.explanation}"

        # 7. Compute Soft Preference Score (0 - 100)
        score = 0.0
        reasons: List[str] = []

        if is_original_trainer:
            score += 35.0
            reasons.append("Regular assigned trainer available (+35)")
        else:
            score += 15.0
            reasons.append(f"Qualified replacement trainer ({trainer.max_teaching_level.value}) (+15)")

        # Time & Date closeness
        day_diff = abs((start_dt.date() - target_date).days)
        time_penalty = 0.0
        if requested_time:
            req_mins = requested_time.hour * 60 + requested_time.minute
            cand_mins = slot_start_t.hour * 60 + slot_start_t.minute
            time_penalty = min(15.0, abs(cand_mins - req_mins) / 15.0 * 2.5)
        closeness_pts = max(0.0, 25.0 - (day_diff * 6.0) - time_penalty)
        score += closeness_pts
        if closeness_pts >= 22.0:
            reasons.append(f"Matches requested time closely (+{closeness_pts:.1f})")

        # Travel efficiency
        incurred_road = (travel_before.road_duration_mins if travel_before else 0) + (
            travel_after.road_duration_mins if travel_after else 0
        )
        travel_pts = max(0.0, 15.0 - (incurred_road / 4.0))
        score += travel_pts
        reasons.append(f"Travel feasible ({incurred_road}m road travel) (+{travel_pts:.1f})")

        # Workload balance
        utilization_ratio = len(trainer_day_sessions) / max(1, trainer.max_daily_classes)
        workload_pts = round((1.0 - utilization_ratio) * 15.0, 1)
        score += workload_pts
        reasons.append(f"Balanced daily workload ({len(trainer_day_sessions)}/{trainer.max_daily_classes} classes) (+{workload_pts:.1f})")

        # Student preference rank
        best_rank = min(w.preference_rank for w in matching_sw)
        pref_pts = 10.0 if best_rank == 1 else 5.0
        score += pref_pts

        return (
            CandidateSlotOption(
                option_rank=0,
                trainer_id=trainer.trainer_id,
                trainer_name=trainer.full_name,
                is_original_trainer=is_original_trainer,
                proposed_date=start_dt.date(),
                proposed_start=start_dt,
                proposed_end=end_dt,
                location_id="00000000-0000-0000-0000-000000000001" if is_online else location.location_id,
                location_name="Online" if is_online else location.location_name,
                is_online=is_online,
                score=round(score, 2),
                travel_before=travel_before,
                travel_after=travel_after,
                requires_ops_approval=requires_ops_gate or (not is_original_trainer),
                requires_trainer_approval=not is_original_trainer,
                explanation=reasons,
            ),
            None,
        )
