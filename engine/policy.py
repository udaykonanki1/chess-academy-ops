"""
Deterministic Academy Policy Engine.
Implements exact academy rules without LLM guesswork:
1. Monthly plan = 8 classes (typically 2/week, 1 hour each).
2. Student-initiated cancellations:
   - Require >= MIN_CANCELLATION_NOTICE_HOURS advance notice; late notice = consumed class.
   - Capped at MAX_STUDENT_COMPENSATIONS_PER_CYCLE (2) per 8-class billing cycle
     (even if a student misses 3, 5, or all 8 sessions, max 2 are compensated).
   - Group Society Batch nuance: if 1 student out of a multi-student batch is unavailable,
     the batch session STILL runs for the remaining students; only that student's attendance
     and individual compensation eligibility are recorded.
3. Trainer-initiated cancellations:
   - 100% eligible for replacement or compensation; NEVER consumes the student's 2-class cap.
4. Student vacations:
   - Plan billing cycle stays FIXED (does not pause).
   - Eligible missed classes convert to compensation obligations due within
     COMPENSATION_EXPIRY_WEEKS after the student's return date.
5. Completion closure:
   - A compensation obligation transitions to COMPLETED strictly when actual attendance is PRESENT.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple
import uuid

from engine.config import settings
from engine.models import (
    Batch,
    BatchFormat,
    CausedBy,
    ClassSession,
    CompensationObligationRecord,
    CompensationStatus,
    SessionStatus,
)


def compute_billing_cycle_bounds(reference_date: date, anchor_day: int = 1) -> Tuple[date, date]:
    day = min(max(anchor_day, 1), 28)
    if reference_date.day >= day:
        start = date(reference_date.year, reference_date.month, day)
    else:
        prev_month_last = reference_date.replace(day=1) - timedelta(days=1)
        start = date(prev_month_last.year, prev_month_last.month, day)

    if start.month == 12:
        next_start = date(start.year + 1, 1, day)
    else:
        next_start = date(start.year, start.month + 1, day)
    return start, next_start - timedelta(days=1)


class PolicyEngine:
    def __init__(
        self,
        min_notice_hours: Optional[float] = None,
        max_student_comps_per_cycle: Optional[int] = None,
        expiry_weeks: Optional[int] = None,
    ) -> None:
        self.min_notice_hours = (
            min_notice_hours if min_notice_hours is not None else settings.min_cancellation_notice_hours
        )
        self.max_student_comps_per_cycle = (
            max_student_comps_per_cycle
            if max_student_comps_per_cycle is not None
            else settings.max_student_compensations_per_cycle
        )
        self.expiry_weeks = expiry_weeks if expiry_weeks is not None else settings.compensation_expiry_weeks

    def count_student_comps_in_cycle(
        self,
        student_id: str,
        cycle_start: date,
        existing_obligations: List[CompensationObligationRecord],
    ) -> int:
        return sum(
            1
            for ob in existing_obligations
            if ob.student_id == student_id
            and ob.billing_cycle_start == cycle_start
            and ob.counts_toward_student_cap
            and ob.status != CompensationStatus.NOT_ELIGIBLE
        )

    def evaluate_student_unavailability(
        self,
        session: ClassSession,
        batch: Batch,
        student_id: str,
        reported_at: datetime,
        existing_obligations: List[CompensationObligationRecord],
        caused_by: CausedBy = CausedBy.STUDENT_UNAVAILABLE,
        expiry_anchor_date: Optional[date] = None,
    ) -> Tuple[CompensationObligationRecord, bool]:
        """
        Returns (CompensationObligationRecord, keep_batch_session_running).
        Prevents duplicate compensation records for (origin_session_id, student_id).
        """
        for existing in existing_obligations:
            if existing.origin_session_id == session.session_id and existing.student_id == student_id:
                keep_running = self._should_keep_batch_running(batch, student_id)
                return existing, keep_running

        keep_running = self._should_keep_batch_running(batch, student_id)
        if not keep_running:
            session.status = SessionStatus.CANCELLED_STUDENT
            session.version += 1

        notice_hours = round((session.start_at - reported_at).total_seconds() / 3600.0, 2)
        cycle_start, cycle_end = compute_billing_cycle_bounds(session.session_date)
        used_in_cycle = self.count_student_comps_in_cycle(student_id, cycle_start, existing_obligations)
        anchor = expiry_anchor_date or session.session_date
        expires_on = anchor + timedelta(weeks=self.expiry_weeks)

        if notice_hours < self.min_notice_hours:
            status = CompensationStatus.NOT_ELIGIBLE
            reason = (
                f"Late cancellation ({notice_hours:.1f}h notice < required {self.min_notice_hours:.1f}h cutoff). "
                "Session counts as a consumed class per academy policy."
            )
        elif used_in_cycle >= self.max_student_comps_per_cycle:
            status = CompensationStatus.NOT_ELIGIBLE
            reason = (
                f"Student compensation cap reached ({used_in_cycle}/{self.max_student_comps_per_cycle} "
                "student-initiated compensations already granted in this 8-class cycle)."
            )
        else:
            status = CompensationStatus.COMPENSATION_REQUIRED
            reason = (
                f"Eligible: {notice_hours:.1f}h advance notice provided; "
                f"uses compensation {used_in_cycle + 1} of {self.max_student_comps_per_cycle} for cycle."
            )

        obligation = CompensationObligationRecord(
            obligation_id=str(uuid.uuid4()),
            origin_session_id=session.session_id,
            student_id=student_id,
            assigned_trainer_id=session.trainer_id,
            billing_cycle_start=cycle_start,
            billing_cycle_end=cycle_end,
            caused_by=caused_by,
            counts_toward_student_cap=True,
            notice_hours_given=notice_hours,
            policy_decision_reason=reason,
            status=status,
            expires_on=expires_on,
        )
        return obligation, keep_running

    def evaluate_trainer_unavailability(
        self,
        session: ClassSession,
        batch: Batch,
        existing_obligations: List[CompensationObligationRecord],
    ) -> List[CompensationObligationRecord]:
        """
        When a trainer cancels and no same-slot replacement is accepted, every enrolled student
        receives a non-cap-consuming compensation obligation.
        """
        session.status = SessionStatus.CANCELLED_TRAINER
        session.version += 1
        cycle_start, cycle_end = compute_billing_cycle_bounds(session.session_date)
        expires_on = session.session_date + timedelta(weeks=self.expiry_weeks)
        created: List[CompensationObligationRecord] = []

        for student_id in batch.student_ids:
            already = next(
                (
                    o
                    for o in existing_obligations
                    if o.origin_session_id == session.session_id and o.student_id == student_id
                ),
                None,
            )
            if already:
                created.append(already)
                continue

            created.append(
                CompensationObligationRecord(
                    obligation_id=str(uuid.uuid4()),
                    origin_session_id=session.session_id,
                    student_id=student_id,
                    assigned_trainer_id=session.trainer_id,
                    billing_cycle_start=cycle_start,
                    billing_cycle_end=cycle_end,
                    caused_by=CausedBy.TRAINER_UNAVAILABLE,
                    counts_toward_student_cap=False,
                    notice_hours_given=None,
                    policy_decision_reason=(
                        "Trainer unavailable; 100% academy-owed compensation (does not count toward student's 2-class cap)."
                    ),
                    status=CompensationStatus.COMPENSATION_REQUIRED,
                    expires_on=expires_on,
                )
            )
        return created

    def process_student_vacation(
        self,
        student_id: str,
        vacation_start: date,
        vacation_end: date,
        reported_at: datetime,
        sessions: List[ClassSession],
        batches_by_id: Dict[str, Batch],
        existing_obligations: List[CompensationObligationRecord],
    ) -> List[CompensationObligationRecord]:
        """
        Plan billing cycle stays fixed. Affected sessions during [vacation_start, vacation_end]
        are evaluated sequentially against notice & cycle cap rules, with expiry anchored to
        vacation_end + COMPENSATION_EXPIRY_WEEKS.
        """
        results: List[CompensationObligationRecord] = []
        working_obligations = list(existing_obligations)

        affected = sorted(
            [
                s
                for s in sessions
                if vacation_start <= s.session_date <= vacation_end
                and s.status in (SessionStatus.SCHEDULED, SessionStatus.CONFIRMED)
                and student_id in batches_by_id[s.batch_id].student_ids
            ],
            key=lambda x: x.start_at,
        )

        for session in affected:
            batch = batches_by_id[session.batch_id]
            ob, _ = self.evaluate_student_unavailability(
                session=session,
                batch=batch,
                student_id=student_id,
                reported_at=reported_at,
                existing_obligations=working_obligations,
                caused_by=CausedBy.STUDENT_VACATION,
                expiry_anchor_date=vacation_end,
            )
            working_obligations.append(ob)
            results.append(ob)

        return results

    @staticmethod
    def record_attendance_and_close_compensation(
        session: ClassSession,
        student_id: str,
        is_present: bool,
        obligations: List[CompensationObligationRecord],
        marked_at: datetime,
    ) -> Optional[CompensationObligationRecord]:
        """
        Marks a compensation obligation COMPLETED strictly after actual attendance is recorded PRESENT.
        """
        linked = next(
            (
                ob
                for ob in obligations
                if ob.scheduled_comp_session_id == session.session_id and ob.student_id == student_id
            ),
            None,
        )
        if not linked:
            return None

        if is_present:
            session.status = SessionStatus.COMPLETED
            linked.status = CompensationStatus.COMPLETED
            linked.completed_at = marked_at
        else:
            # Student missed the scheduled compensation class itself -> escalate to Ops
            linked.status = CompensationStatus.ESCALATED
            linked.policy_decision_reason += " | Student absent for scheduled compensation session; escalated."
        return linked

    @staticmethod
    def _should_keep_batch_running(batch: Batch, unavailable_student_id: str) -> bool:
        if batch.batch_format in (BatchFormat.GROUP_SOCIETY_OFFLINE, BatchFormat.GROUP_ONLINE):
            other_students = [sid for sid in batch.student_ids if sid != unavailable_student_id]
            return len(other_students) >= 1
        return False
