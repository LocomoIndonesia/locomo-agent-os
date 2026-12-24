from fastapi import APIRouter, HTTPException, Query, Request
from typing import Optional, List, Dict, Any

from domains.integrations.models import (
    IntegrationRegister, IntegrationCredentialSet, IntegrationEventCreate, WebhookInboundPayload
)
from domains.integrations.service import (
    list_integrations, register_integration, get_integration_by_id,
    set_integration_credentials, record_integration_event, list_integration_events
)

router = APIRouter(prefix="/integrations", tags=["Third-Party Integrations Hub"])

@router.get("")
def api_list_integrations(project_code: Optional[str] = Query(default=None)):
    """Mengambil daftar integrasi layanan eksternal yang terdaftar."""
    items = list_integrations(project_code=project_code)
    return {"status": "success", "count": len(items), "integrations": items}

@router.post("/register")
def api_register_integration(data: IntegrationRegister):
    """Mendaftarkan integrasi layanan pihak ketiga baru (Google Calendar, Outlook, WhatsApp, dll)."""
    registered = register_integration(data.dict())
    return {"status": "success", "integration": registered}

@router.get("/{integration_id}")
def api_get_integration(integration_id: str):
    """Mendapatkan detail profil dan konfigurasi integrasi tertentu."""
    item = get_integration_by_id(integration_id)
    if not item:
        raise HTTPException(status_code=404, detail="Integrasi tidak ditemukan.")
    return {"status": "success", "integration": item}

@router.post("/{integration_id}/credentials")
def api_set_credentials(integration_id: str, data: IntegrationCredentialSet):
    """Menyimpan atau memperbarui kredensial/token otentikasi terenkripsi."""
    item = get_integration_by_id(integration_id)
    if not item:
        raise HTTPException(status_code=404, detail="Integrasi tidak ditemukan.")
    creds = set_integration_credentials(integration_id, data.dict())
    return {"status": "success", "message": "Kredensial berhasil disimpan.", "credential_id": creds.get("id")}

@router.get("/{integration_id}/events")
def api_list_events(integration_id: str, limit: int = Query(default=50, ge=1, le=200)):
    """Mengambil riwayat event/sinkronisasi dari integrasi layanan tertentu."""
    events = list_integration_events(integration_id, limit=limit)
    return {"status": "success", "count": len(events), "events": events}

@router.post("/{integration_id}/events")
def api_record_event(integration_id: str, data: IntegrationEventCreate):
    """Mencatat event sinkronisasi data yang berhasil diambil dari provider eksternal."""
    item = get_integration_by_id(integration_id)
    if not item:
        raise HTTPException(status_code=404, detail="Integrasi tidak ditemukan.")
    recorded = record_integration_event(integration_id, data.dict())
    return {"status": "success", "event": recorded}

@router.post("/webhook/{service_name}")
async def api_inbound_webhook(service_name: str, payload: WebhookInboundPayload, request: Request):
    """
    Titik masuk (Webhook Receiver) untuk event push dari pihak ketiga (GitHub, WhatsApp, Calendar push).
    """
    return {
        "status": "received",
        "service": service_name,
        "event": payload.event,
        "action": "dispatched_to_event_router"
    }
