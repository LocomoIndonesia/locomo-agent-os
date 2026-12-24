from pydantic import BaseModel
from typing import Optional, Dict, Any, List
from datetime import datetime

class IntegrationRegister(BaseModel):
    project_code: Optional[str] = None
    service_name: str  # e.g., 'google_calendar', 'outlook', 'github', 'whatsapp'
    service_type: str  # 'calendar', 'email', 'notification', 'task_manager', 'storage', 'webhook'
    adapter_class: Optional[str] = None
    config: Optional[Dict[str, Any]] = None

class IntegrationCredentialSet(BaseModel):
    auth_type: str = "OAUTH2"  # OAUTH2, API_KEY, TOKEN, BASIC
    encrypted_payload: str  # Encrypted ciphertext token or raw token during dev
    expires_at: Optional[datetime] = None

class IntegrationEventCreate(BaseModel):
    external_id: Optional[str] = None
    event_type: str
    payload: Dict[str, Any]

class WebhookInboundPayload(BaseModel):
    source_service: str
    event: str
    data: Dict[str, Any]
