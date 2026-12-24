from datetime import datetime
from typing import List, Dict, Any, Optional
from psycopg2.extras import Json, RealDictCursor
from core.database import get_db_connection

def list_integrations(project_code: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    query = "SELECT * FROM integrations WHERE 1=1"
    params = []
    if project_code:
        query += " AND (project_code = %s OR project_code IS NULL)"
        params.append(project_code)
    query += " ORDER BY service_name ASC;"
    
    cur.execute(query, params)
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]

def register_integration(data: Dict[str, Any]) -> Dict[str, Any]:
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("""
        INSERT INTO integrations (project_code, service_name, service_type, adapter_class, config)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (project_code, service_name) 
        DO UPDATE SET 
            service_type = EXCLUDED.service_type,
            adapter_class = EXCLUDED.adapter_class,
            config = EXCLUDED.config
        RETURNING *;
    """, (
        data.get("project_code"),
        data.get("service_name"),
        data.get("service_type"),
        data.get("adapter_class"),
        Json(data.get("config") or {})
    ))
    row = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()
    return dict(row)

def get_integration_by_id(integration_id: str) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("SELECT * FROM integrations WHERE id = %s;", (integration_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return dict(row) if row else None

def set_integration_credentials(integration_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("""
        INSERT INTO integration_credentials (integration_id, auth_type, encrypted_payload, expires_at)
        VALUES (%s, %s, %s, %s)
        RETURNING *;
    """, (
        integration_id,
        data.get("auth_type", "OAUTH2"),
        data.get("encrypted_payload"),
        data.get("expires_at")
    ))
    row = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()
    return dict(row)

def record_integration_event(integration_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("""
        INSERT INTO integration_events (integration_id, external_id, event_type, payload, status)
        VALUES (%s, %s, %s, %s, 'PROCESSED')
        RETURNING *;
    """, (
        integration_id,
        data.get("external_id"),
        data.get("event_type"),
        Json(data.get("payload") or {})
    ))
    row = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()
    return dict(row)

def list_integration_events(integration_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("SELECT * FROM integration_events WHERE integration_id = %s ORDER BY synced_at DESC LIMIT %s;", (integration_id, limit))
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]
