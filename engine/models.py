from __future__ import annotations

from datetime import date, datetime, time
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ChessLevel(str, Enum):
    BEGINNER = "BEGINNER"
    INTERMEDIATE = "INTERMEDIATE"
    ADVANCED = "ADVANCED"
    TOURNAMENT = "TOURNAMENT"


LEVEL_RANK: Dict[ChessLevel, int] = {
    ChessLevel.BEGINNER: 1,
    ChessLevel.INTERMEDIATE: 2,
    ChessLevel.ADVANCED: 3,
    ChessLevel.TOURNAMENT: 4,
}


class BatchFormat(str, Enum):
    INDIVIDUAL_OFFLINE = "INDIVIDUAL_OFFLINE"
    GROUP_SOCIETY_OFFLINE = "GROUP_SOCIETY_OFFLINE"
    INDIVIDUAL_ONLINE = "INDIVIDUAL_ONLINE"
    GROUP_ONLINE = "GROUP_ONLINE"


class LocationType(str, Enum):
    SOCIETY = "SOCIETY"
    HOME = "HOME"
    SCHOOL = "SCHOOL"
    ACADEMY_OFFICE = "ACADEMY_OFFICE"
    TRAINER_HOME = "TRAINER_HOME"
    ONLINE = "ONLINE"


class TravelMode(str, Enum):
    TWO_WHEELER = "TWO_WHEELER"
    DRIVE = "DRIVE"
    TRANSIT = "TRANSIT"
    WALK = "WALK"


class SessionType(str, Enum):
    REGULAR = "REGULAR"
    COMPENSATION = "COMPENSATION"
    RESCHEDULED = "RESCHEDULED"
    DEMO = "DEMO"


class SessionStatus(str, Enum):
    PROPOSED_HOLD = "PROPOSED_HOLD"
    SCHEDULED = "SCHEDULED"
    CONFIRMED = "CONFIRMED"
    RESCHEDULED_OUT = "RESCHEDULED_OUT"
    CANCELLED_STUDENT = "CANCELLED_STUDENT"
    CANCELLED_TRAINER = "CANCELLED_TRAINER"
    CANCELLED_HOLIDAY = "CANCELLED_HOLIDAY"
    COMPLETED = "COMPLETED"
    MISSED_UNEXCUSED = "MISSED_UNEXCUSED"


class CompensationStatus(str, Enum):
    PENDING_ASSESSMENT = "PENDING_ASSESSMENT"
    COMPENSATION_REQUIRED = "COMPENSATION_REQUIRED"
    SEARCHING_FOR_SLOT = "SEARCHING_FOR_SLOT"
    AWAITING_PARENT_CONFIRMATION = "AWAITING_PARENT_CONFIRMATION"
    AWAITING_TRAINER_CONFIRMATION = "AWAITING_TRAINER_CONFIRMATION"
    CONFIRMED = "CONFIRMED"
    COMPLETED = "COMPLETED"
    NOT_ELIGIBLE = "NOT_ELIGIBLE"
    ESCALATED = "ESCALATED"


class CausedBy(str, Enum):
    STUDENT_UNAVAILABLE = "STUDENT_UNAVAILABLE"
    STUDENT_VACATION = "STUDENT_VACATION"
    TRAINER_UNAVAILABLE = "TRAINER_UNAVAILABLE"
    SCHEDULING_CONFLICT = "SCHEDULING_CONFLICT"
    ACADEMY_HOLIDAY = "ACADEMY_HOLIDAY"


class ChangeScope(str, Enum):
    ONE_TIME = "ONE_TIME"
    PERMANENT_WEEKLY = "PERMANENT_WEEKLY"


class Location(BaseModel):
    location_id: str
    location_name: str
    location_type: LocationType
    google_place_id: Optional[str] = None
    google_maps_url: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    gate_buffer_mins: int = 10


class Trainer(BaseModel):
    trainer_id: str
    trainer_code: str
    full_name: str
    whatsapp_phone: str
    max_teaching_level: ChessLevel
    can_teach_online: bool = True
    can_teach_offline: bool = True
    travel_mode: TravelMode = TravelMode.TWO_WHEELER
    home_location_id: Optional[str] = None
    max_daily_classes: int = 6
    max_weekly_classes: int = 32
    is_active: bool = True


class Student(BaseModel):
    student_id: str
    student_code: str
    full_name: str
    parent_id: str
    parent_whatsapp: str
    default_location_id: str
    learning_level: ChessLevel
    monthly_class_target: int = 8
    preferred_trainer_id: Optional[str] = None
    excluded_trainer_ids: List[str] = Field(default_factory=list)
    is_active: bool = True


class Batch(BaseModel):
    batch_id: str
    batch_code: str
    batch_name: str
    batch_format: BatchFormat
    learning_level: ChessLevel
    primary_trainer_id: str
    location_id: str
    student_ids: List[str]
    is_active: bool = True


class AvailabilityWindow(BaseModel):
    owner_id: str
    day_of_week: int  # 0=Monday .. 6=Sunday
    start_time: time
    end_time: time
    preference_rank: int = 1
    is_blocked: bool = False


class LeaveRange(BaseModel):
    leave_id: str
    owner_id: str  # trainer_id or student_id
    start_at: datetime
    end_at: datetime
    reason: str = ""


class ClassSession(BaseModel):
    session_id: str
    plan_id: Optional[str] = None
    batch_id: str
    trainer_id: str
    location_id: str
    session_type: SessionType = SessionType.REGULAR
    is_online: bool = False
    session_date: date
    start_at: datetime
    end_at: datetime
    status: SessionStatus = SessionStatus.CONFIRMED
    version: int = 1
    origin_session_id: Optional[str] = None
    superseded_by_session_id: Optional[str] = None
    reminder_parent_sent_version: Optional[int] = None
    reminder_trainer_sent_version: Optional[int] = None


class TravelCheckResult(BaseModel):
    from_location_id: str
    to_location_id: str
    road_duration_mins: int
    gate_buffer_mins: int
    total_required_mins: int
    available_gap_mins: int
    is_feasible: bool
    provider_source: str
    explanation: str


class CandidateSlotOption(BaseModel):
    option_rank: int
    trainer_id: str
    trainer_name: str
    is_original_trainer: bool
    proposed_date: date
    proposed_start: datetime
    proposed_end: datetime
    location_id: str
    location_name: str
    is_online: bool
    score: float
    travel_before: Optional[TravelCheckResult] = None
    travel_after: Optional[TravelCheckResult] = None
    requires_ops_approval: bool = False
    requires_trainer_approval: bool = False
    explanation: List[str]


class ScheduleProposalRequest(BaseModel):
    origin_session_id: Optional[str] = None
    student_id: str
    batch_id: Optional[str] = None
    target_date: date
    requested_start_time: Optional[time] = None
    search_days_ahead: int = 3
    duration_mins: int = 60
    allow_replacement_trainers: bool = True
    change_scope: ChangeScope = ChangeScope.ONE_TIME
    session_type: SessionType = SessionType.RESCHEDULED
    is_online_override: Optional[bool] = None


class ScheduleProposalResponse(BaseModel):
    request_summary: str
    status: str  # OPTIONS_AVAILABLE | ESCALATE_NO_SLOTS | REQUIRES_HUMAN_APPROVAL
    options: List[CandidateSlotOption]
    rejected_reasons_summary: List[str] = Field(default_factory=list)
    requires_human_ops_approval: bool = False


class CompensationObligationRecord(BaseModel):
    obligation_id: str
    origin_session_id: str
    student_id: str
    assigned_trainer_id: str
    billing_cycle_start: date
    billing_cycle_end: date
    caused_by: CausedBy
    counts_toward_student_cap: bool
    notice_hours_given: Optional[float] = None
    policy_decision_reason: str
    status: CompensationStatus
    expires_on: date
    scheduled_comp_session_id: Optional[str] = None
    completed_at: Optional[datetime] = None


class WhatsAppParsedIntent(BaseModel):
    intent: str = Field(
        description="One of: SAME_DAY_RESCHEDULE, CROSS_DAY_RESCHEDULE, STUDENT_UNAVAILABLE, STUDENT_VACATION, TRAINER_UNAVAILABLE, DEMO_ENQUIRY, CONFIRM_OPTION, REJECT_OPTION, AMBIGUOUS"
    )
    change_scope: ChangeScope = ChangeScope.ONE_TIME
    requested_date_iso: Optional[str] = None
    requested_time_24h: Optional[str] = None
    vacation_end_date_iso: Optional[str] = None
    selected_option_number: Optional[int] = None
    confidence: float = 0.0
    requires_human_review: bool = False
    summary_for_ops: str = ""


class AssistantQueryRequest(BaseModel):
    prompt: str
    actor_id: str = "ops_associate"


class AssistantQueryResponse(BaseModel):
    answer: str
    data_snapshot: Dict[str, Any] = Field(default_factory=dict)
    pending_approval_created: Optional[Dict[str, Any]] = None
