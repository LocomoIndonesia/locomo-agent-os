import hashlib
import hmac
import json
import os
import re
from fastapi import APIRouter, HTTPException, Query, Request
from typing import Optional, List, Dict, Any

from core.audit_chain import record_audit_event
from core.config import settings
from core.dlp import scrub_mcp_args_for_log
from domains.events.service import emit_event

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

_SAFE_WEBHOOK_SERVICE_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{0,63}$")


def _resolve_webhook_secret(service_name: str) -> str:
    env_specific = f"LOCOMO_WEBHOOK_SECRET_{service_name.upper().replace('-', '_')}"
    return (os.getenv(env_specific) or os.getenv("LOCOMO_WEBHOOK_SECRET") or "").strip()


def _verify_hmac_signature(raw_body: bytes, secret: str, header_sig: str) -> bool:
    if not header_sig:
        return False
    provided = header_sig.strip()
    if provided.lower().startswith("sha256="):
        provided = provided[7:].strip()
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(provided.lower(), expected.lower())


@router.post("/webhook/{service_name}")
async def api_inbound_webhook(service_name: str, request: Request):
    """
    Hardened Inbound Webhook Receiver (v12.5.0 / AD-018).
    - Verifies HMAC-SHA256 (`X-Hub-Signature-256` or `X-Locomo-Signature-256`) when
      `LOCOMO_WEBHOOK_SECRET_<SERVICE>` or `LOCOMO_WEBHOOK_SECRET` is configured (fail-closed 401).
    - Scrubs payload with recursive DLP before emitting to Event Bus (which triggers `event_rule` jobs).
    """
    svc = (service_name or "").strip().lower()
    if not _SAFE_WEBHOOK_SERVICE_RE.match(svc):
        raise HTTPException(status_code=400, detail="Invalid webhook service_name.")

    raw_body = await request.body()
    if len(raw_body) > 1_048_576:
        raise HTTPException(status_code=413, detail="Webhook payload exceeds 1 MiB limit.")

    secret = _resolve_webhook_secret(svc)
    sig_header = request.headers.get("X-Hub-Signature-256") or request.headers.get("X-Locomo-Signature-256") or ""
    verified = False
    require_hmac = (settings.LOCOMO_ENV == "production") or (os.getenv("LOCOMO_WEBHOOK_REQUIRE_HMAC", "").strip() == "1")
    if require_hmac and not secret:
        record_audit_event(
            action="integrations.webhook",
            decision="deny",
            actor_harness=f"webhook:{svc}",
            target_ref=svc,
            metadata={"reason": "webhook_secret_not_configured"},
        )
        raise HTTPException(
            status_code=503,
            detail="Webhook rejected (fail-closed): LOCOMO_WEBHOOK_SECRET is not configured.",
        )
    if secret:
        if not _verify_hmac_signature(raw_body, secret, sig_header):
            record_audit_event(
                action="integrations.webhook",
                decision="deny",
                actor_harness=f"webhook:{svc}",
                target_ref=svc,
                metadata={"reason": "invalid_or_missing_hmac"},
            )
            raise HTTPException(status_code=401, detail="Invalid or missing HMAC-SHA256 webhook signature.")
        verified = True

    try:
        parsed = json.loads(raw_body.decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON webhook body.") from exc

    if not isinstance(parsed, dict):
        raise HTTPException(status_code=400, detail="Webhook JSON body must be an object.")

    event_name = str(parsed.get("event") or request.headers.get("X-GitHub-Event") or "push").strip()[:100]
    project_code = str(parsed.get("project_code") or "_global").strip()[:64]
    raw_data = parsed.get("data") if isinstance(parsed.get("data"), dict) else parsed
    safe_data = scrub_mcp_args_for_log(raw_data)

    emitted = emit_event(
        project_code=project_code,
        event_type="WEBHOOK",
        action=f"{svc}.{event_name}",
        payload={"service": svc, "hmac_verified": verified, "data": safe_data},
        source_agent=f"webhook:{svc}",
    )
    record_audit_event(
        action="integrations.webhook",
        decision="allow",
        actor_harness=f"webhook:{svc}",
        project_code=project_code,
        target_ref=f"{svc}.{event_name}",
        metadata={"hmac_verified": verified, "event_id": emitted.get("id")},
    )
    return {
        "status": "dispatched",
        "service": svc,
        "event": event_name,
        "project_code": project_code,
        "hmac_verified": verified,
        "event_id": emitted.get("id"),
    }
