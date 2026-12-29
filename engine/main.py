"""
FastAPI Microservice exposing the Centralized Scheduling Engine, Google Maps Travel Validator,
Academy Policy Evaluator, Google Sheets Cell Parser, and Gemini AI Operations Assistant.
Called via HTTP Request nodes from n8n workflows and the Operations Dashboard.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Dict, List
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from engine.ai_assistant import AIOperationsService
from engine.maps_service import TravelService, parse_google_maps_link
from engine.models import (
    AssistantQueryRequest,
    AssistantQueryResponse,
    CandidateSlotOption,
    CompensationObligationRecord,
    ScheduleProposalRequest,
    ScheduleProposalResponse,
    SessionType,
    WhatsAppParsedIntent,
)
from engine.policy import PolicyEngine
from engine.scheduler import AcademyStateStore, CentralizedSchedulingEngine
from engine.sheets_sync import parse_timetable_cell

app = FastAPI(
    title="Chess Academy Centralized Operations & Scheduling Engine",
    version="1.0.0",
    description="Deterministic scheduling, travel feasibility, compensation policy, and bounded Gemini AI endpoints.",
)

state_store = AcademyStateStore()
travel_service = TravelService()
policy_engine = PolicyEngine()
scheduling_engine = CentralizedSchedulingEngine(store=state_store, travel_service=travel_service)
ai_service = AIOperationsService(scheduler=scheduling_engine)
compensation_ledger: List[CompensationObligationRecord] = []


class ConfirmSlotBody(BaseModel):
    student_id: str
    batch_id: str
    option: CandidateSlotOption
    session_type: SessionType = SessionType.RESCHEDULED
    origin_session_id: str | None = None
    actor: str = "N8N_WORKFLOW"


class InboundWhatsAppParseBody(BaseModel):
    message_text: str
    reference_date: date


class ValidateMapsUrlBody(BaseModel):
    google_maps_url: str


@app.get("/health")
def health_check() -> Dict[str, str]:
    return {"status": "healthy", "service": "chess-academy-scheduling-engine"}


@app.post("/api/v1/schedule/propose", response_model=ScheduleProposalResponse)
def propose_schedule_options(req: ScheduleProposalRequest) -> ScheduleProposalResponse:
    if req.student_id not in state_store.students:
        raise HTTPException(status_code=404, detail=f"Student {req.student_id} not found")
    return scheduling_engine.propose_slots(req)


@app.post("/api/v1/schedule/confirm")
def confirm_schedule_option(body: ConfirmSlotBody) -> Dict[str, object]:
    new_session, err = scheduling_engine.confirm_slot(
        student_id=body.student_id,
        batch_id=body.batch_id,
        option=body.option,
        session_type=body.session_type,
        origin_session_id=body.origin_session_id,
        actor=body.actor,
    )
    if err or not new_session:
        raise HTTPException(status_code=409, detail=err or "Slot confirmation failed")
    return {"status": "CONFIRMED", "session": new_session.model_dump(mode="json")}


@app.get("/api/v1/replacements/{session_id}/rank", response_model=List[CandidateSlotOption])
def rank_replacement_trainers(session_id: str) -> List[CandidateSlotOption]:
    if session_id not in state_store.sessions:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    return scheduling_engine.rank_replacement_trainers_for_session(session_id)


@app.get("/api/v1/travel/validate-day/{trainer_id}")
def validate_trainer_day_routes(trainer_id: str, check_date: date) -> Dict[str, object]:
    if trainer_id not in state_store.trainers:
        raise HTTPException(status_code=404, detail=f"Trainer {trainer_id} not found")
    checks = scheduling_engine.validate_trainer_day_travel(trainer_id, check_date)
    conflicts = [c for c in checks if not c.is_feasible]
    return {
        "trainer_id": trainer_id,
        "date": check_date.isoformat(),
        "total_transitions": len(checks),
        "conflicts_count": len(conflicts),
        "transitions": [c.model_dump(mode="json") for c in checks],
    }


@app.post("/api/v1/maps/validate-link")
def validate_maps_link(body: ValidateMapsUrlBody) -> Dict[str, object]:
    return parse_google_maps_link(body.google_maps_url)


@app.post("/api/v1/nlu/parse-whatsapp", response_model=WhatsAppParsedIntent)
def parse_whatsapp_inbound(body: InboundWhatsAppParseBody) -> WhatsAppParsedIntent:
    return ai_service.parse_whatsapp_message(body.message_text, body.reference_date)


@app.post("/api/v1/assistant/query", response_model=AssistantQueryResponse)
def query_ops_assistant(req: AssistantQueryRequest) -> AssistantQueryResponse:
    return ai_service.handle_ops_query(
        prompt=req.prompt,
        reference_date=datetime.now().date(),
        obligations=compensation_ledger,
    )


@app.get("/api/v1/sheets/parse-cell")
def preview_sheet_cell_parse(cell: str) -> Dict[str, object]:
    parsed = parse_timetable_cell(cell)
    return {
        "raw_value": parsed.raw_value,
        "is_empty": parsed.is_empty,
        "is_holiday": parsed.is_holiday,
        "is_online": parsed.is_online,
        "session_type": parsed.session_type.value,
        "start_time": parsed.start_time.isoformat() if parsed.start_time else None,
        "end_time": parsed.end_time.isoformat() if parsed.end_time else None,
        "parse_warning": parsed.parse_warning,
    }
