"""
Gemini AI Integration Layer (`google-genai` >= 3.5.0).
Strictly bounded AI responsibilities:
1. Calibrated ambiguity & confidence gating via `gemini-decision-1` (`v1beta` Decisions API).
2. Structured WhatsApp message entity extraction via `gemini-3.5-flash-lite` (`client.interactions.create`).
3. Natural-language AI Operations Assistant via `gemini-4-hydrogen` querying live state tools
   (NEVER guesses availability from chat memory; NEVER executes destructive/sensitive writes without creating a human Approval record).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
import re
from typing import Any, Dict, Optional
import uuid

from engine.config import settings
from engine.models import (
    AssistantQueryResponse,
    ChangeScope,
    CompensationStatus,
    WhatsAppParsedIntent,
)
from engine.scheduler import CentralizedSchedulingEngine


TIME_EXTRACT_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", re.IGNORECASE)
WEEKDAYS_MAP = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}


class AIOperationsService:
    def __init__(self, scheduler: CentralizedSchedulingEngine) -> None:
        self.scheduler = scheduler

    def parse_whatsapp_message(self, text: str, reference_date: date) -> WhatsAppParsedIntent:
        """
        Uses Gemini `gemini-decision-1` + `gemini-3.5-flash-lite` when `GEMINI_API_KEY` is configured,
        falling back to deterministic rule extraction for offline/CI testing.
        """
        if settings.gemini_api_key:
            return self._parse_with_gemini_sdk(text, reference_date)
        return self._parse_deterministic_fallback(text, reference_date)

    def _parse_with_gemini_sdk(self, text: str, reference_date: date) -> WhatsAppParsedIntent:
        from google import genai

        # Step 1: Calibrated Ambiguity Check using `gemini-decision-1` (v1beta)
        beta_client = genai.Client(api_key=settings.gemini_api_key, http_options={"api_version": "v1beta"})
        decision_res = beta_client.decisions.create(
            model=settings.gemini_decision_model,
            input=f"Reference date: {reference_date.isoformat()}\nWhatsApp message: {text}",
            questions={
                "is_clear_scheduling_intent": {
                    "type": "noul",
                    "instructions": (
                        "Does this message state a clear, unambiguous scheduling request, unavailability report, "
                        "option selection, or demo enquiry without contradictory or vague dates/times?"
                    ),
                }
            },
        )
        clarity_ans = decision_res.answers["is_clear_scheduling_intent"]
        clarity_prob = float(clarity_ans.noul)

        # Step 2: Structured JSON extraction via `client.interactions.create` (GA v1)
        client = genai.Client(api_key=settings.gemini_api_key)
        interaction = client.interactions.create(
            model=settings.gemini_nlu_model,
            system_instruction=(
                f"Today's date is {reference_date.isoformat()} ({reference_date.strftime('%A')}). "
                "Extract the chess academy WhatsApp request into the exact JSON schema. "
                "Distinguish ONE_TIME changes from PERMANENT_WEEKLY changes."
            ),
            input=text,
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": WhatsAppParsedIntent.model_json_schema(),
            },
        )
        parsed = WhatsAppParsedIntent.model_validate_json(interaction.output_text)
        parsed.confidence = round(min(parsed.confidence or clarity_prob, clarity_prob), 3)
        if parsed.confidence < settings.gemini_confidence_threshold or parsed.intent == "AMBIGUOUS":
            parsed.requires_human_review = True
        return parsed

    def _parse_deterministic_fallback(self, text: str, reference_date: date) -> WhatsAppParsedIntent:
        cleaned = (text or "").strip()
        lower = cleaned.lower()

        if re.fullmatch(r"option\s*([1-5])|([1-5])", lower):
            num = int(re.findall(r"[1-5]", lower)[0])
            return WhatsAppParsedIntent(
                intent="CONFIRM_OPTION",
                selected_option_number=num,
                confidence=0.99,
                requires_human_review=False,
                summary_for_ops=f"Selected Option {num}",
            )

        scope = (
            ChangeScope.PERMANENT_WEEKLY
            if any(w in lower for w in ("every week", "permanently", "from next month", "always"))
            else ChangeScope.ONE_TIME
        )

        # Ambiguity detection (e.g., "maybe sometime later idk" or "change class" with zero specifics)
        if any(w in lower for w in ("maybe", "not sure", "sometime", "let you know")) or len(cleaned) < 5:
            return WhatsAppParsedIntent(
                intent="AMBIGUOUS",
                confidence=0.35,
                requires_human_review=True,
                summary_for_ops=f"Ambiguous WhatsApp message requires human review: '{cleaned}'",
            )

        # Extract time if present
        extracted_time: Optional[str] = None
        tm = TIME_EXTRACT_RE.search(lower)
        if tm:
            hr = int(tm.group(1))
            mn = int(tm.group(2) or 0)
            mer = tm.group(3).lower()
            if mer == "pm" and hr != 12:
                hr += 12
            elif mer == "am" and hr == 12:
                hr = 0
            extracted_time = f"{hr:02d}:{mn:02d}"

        if "vacation" in lower or ("away from" in lower):
            return WhatsAppParsedIntent(
                intent="STUDENT_VACATION",
                confidence=0.92,
                requires_human_review=False,
                summary_for_ops="Parent reported student vacation period.",
            )

        if "demo" in lower or "new student" in lower or "join chess" in lower:
            return WhatsAppParsedIntent(
                intent="DEMO_ENQUIRY",
                confidence=0.94,
                requires_human_review=False,
                summary_for_ops="New student demo session enquiry.",
            )

        for day_name, target_wd in WEEKDAYS_MAP.items():
            if f"to {day_name}" in lower or f"on {day_name}" in lower:
                days_ahead = (target_wd - reference_date.weekday()) % 7
                target_dt = reference_date + timedelta(days=days_ahead or 7)
                return WhatsAppParsedIntent(
                    intent="CROSS_DAY_RESCHEDULE",
                    change_scope=scope,
                    requested_date_iso=target_dt.isoformat(),
                    requested_time_24h=extracted_time,
                    confidence=0.93,
                    requires_human_review=(scope == ChangeScope.PERMANENT_WEEKLY),
                    summary_for_ops=f"Move class to {target_dt.isoformat()} ({scope.value})",
                )

        if "today" in lower and extracted_time:
            return WhatsAppParsedIntent(
                intent="SAME_DAY_RESCHEDULE",
                change_scope=ChangeScope.ONE_TIME,
                requested_date_iso=reference_date.isoformat(),
                requested_time_24h=extracted_time,
                confidence=0.95,
                requires_human_review=False,
                summary_for_ops=f"Same-day timing change to {extracted_time}",
            )

        if any(phrase in lower for phrase in ("cannot attend", "unavailable", "won't make it", "sick")):
            return WhatsAppParsedIntent(
                intent="STUDENT_UNAVAILABLE",
                requested_date_iso=reference_date.isoformat(),
                confidence=0.91,
                requires_human_review=False,
                summary_for_ops="Student unavailable for scheduled session.",
            )

        return WhatsAppParsedIntent(
            intent="AMBIGUOUS",
            confidence=0.40,
            requires_human_review=True,
            summary_for_ops=f"Unclassified message routed to Ops inbox: '{cleaned}'",
        )

    def handle_ops_query(
        self,
        prompt: str,
        reference_date: date,
        obligations: Optional[list] = None,
    ) -> AssistantQueryResponse:
        """
        Natural-language Operations Assistant backed strictly by live store & scheduling engine state.
        Sensitive mutations generate a pending approval ticket rather than mutating state blindly.
        """
        obligations = obligations or []
        lower = prompt.lower()

        # Live operational data snapshot queried directly from state (zero stale context)
        todays_sessions = [
            {
                "session_id": s.session_id,
                "trainer": self.scheduler.store.trainers[s.trainer_id].full_name,
                "location": self.scheduler.store.locations[s.location_id].location_name,
                "start": s.start_at.strftime("%H:%M"),
                "end": s.end_at.strftime("%H:%M"),
                "status": s.status.value,
            }
            for s in sorted(self.scheduler.store.sessions.values(), key=lambda x: x.start_at)
            if s.session_date == reference_date
        ]

        travel_conflicts = []
        for tr_id, tr in self.scheduler.store.trainers.items():
            for check in self.scheduler.validate_trainer_day_travel(tr_id, reference_date):
                if not check.is_feasible:
                    travel_conflicts.append({"trainer": tr.full_name, "detail": check.explanation})

        pending_comps = [
            ob.model_dump(mode="json")
            for ob in obligations
            if ob.status not in (CompensationStatus.COMPLETED, CompensationStatus.NOT_ELIGIBLE)
        ]

        snapshot: Dict[str, Any] = {
            "reference_date": reference_date.isoformat(),
            "todays_sessions_count": len(todays_sessions),
            "todays_sessions": todays_sessions,
            "travel_conflicts": travel_conflicts,
            "pending_compensations_count": len(pending_comps),
            "pending_compensations": pending_comps,
        }

        # Guardrail: Any mutating instruction creates an approval ticket instead of auto-mutating
        pending_approval = None
        if any(verb in lower for verb in ("assign ", "override ", "force ", "cancel all", "waive ")):
            pending_approval = {
                "approval_id": str(uuid.uuid4()),
                "entity_type": "AI_ASSISTANT_ACTION",
                "status": "PENDING",
                "summary_prompt": f"Human approval required to execute assistant command: '{prompt}'",
            }

        if settings.gemini_api_key:
            from google import genai

            client = genai.Client(api_key=settings.gemini_api_key)
            interaction = client.interactions.create(
                model=settings.gemini_assistant_model,
                system_instruction=(
                    "You are the Chess Academy AI Operations Assistant. Answer ONLY using the live database "
                    "snapshot provided. Never invent trainer availability or student records. If a pending "
                    "approval was generated for a sensitive write action, ask the operator to approve it."
                ),
                input=f"Operator Query: {prompt}\n\nLive Database & Engine Snapshot:\n{snapshot}\n\nApproval Gate:\n{pending_approval}",
            )
            return AssistantQueryResponse(
                answer=interaction.output_text or "",
                data_snapshot=snapshot,
                pending_approval_created=pending_approval,
            )

        # Deterministic offline summary when GEMINI_API_KEY is not set
        summary_lines = [
            f"Date: {reference_date.isoformat()} | Classes today: {len(todays_sessions)} | "
            f"Travel conflicts: {len(travel_conflicts)} | Pending compensations: {len(pending_comps)}."
        ]
        if pending_approval:
            summary_lines.append(f"Action staged for human approval ({pending_approval['approval_id']}).")
        return AssistantQueryResponse(
            answer=" ".join(summary_lines),
            data_snapshot=snapshot,
            pending_approval_created=pending_approval,
        )
