from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    timezone: str = "Asia/Kolkata"
    ops_admin_api_key: str = "dev-ops-key"
    ops_alert_whatsapp_number: str = "+919000000000"
    database_url: str = "postgresql://chess_ops:change-me-db-password@localhost:5432/chess_academy"

    # Configurable Academy Operational Policies
    monthly_plan_classes: int = 8
    standard_class_duration_mins: int = 60
    max_student_compensations_per_cycle: int = 2
    min_cancellation_notice_hours: float = 6.0
    compensation_expiry_weeks: int = 4
    society_gate_buffer_mins: int = 10
    online_setup_buffer_mins: int = 5
    slot_hold_ttl_mins: int = 30
    parent_confirmation_sla_hours: int = 4
    trainer_confirmation_sla_hours: int = 2
    message_cooldown_minutes: int = 120

    # Google Maps Platform (Routes API v2)
    google_maps_api_key: str = ""
    google_maps_mock_mode: bool = True
    default_travel_mode: str = "TWO_WHEELER"

    # Google Sheets v4
    google_sheets_spreadsheet_id: str = ""
    google_application_credentials: str = ""
    google_sheets_master_tab: str = "NEW SCHEDULE"

    # WhatsApp Business Cloud API
    whatsapp_access_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_business_account_id: str = ""
    whatsapp_verify_token: str = "chess-academy-webhook-verify-token"
    whatsapp_api_version: str = "v22.0"

    # Gemini API (google-genai >= 3.5.0)
    gemini_api_key: str = ""
    gemini_nlu_model: str = "gemini-3.5-flash-lite"
    gemini_assistant_model: str = "gemini-4-hydrogen"
    gemini_decision_model: str = "gemini-decision-1"
    gemini_confidence_threshold: float = 0.85


settings = Settings()
