"""
capabilities_router.py — Dynamic Agent Capabilities & Action Registry Router
Serves live, database-driven capabilities and execution parameters for WPF client and agents.
"""

from fastapi import APIRouter, HTTPException, Query
from typing import Dict, Any, List, Optional
import json
from core.database import get_db_connection

capabilities_router = APIRouter(prefix="/capabilities", tags=["Agent Capabilities Hub"])

@capabilities_router.get("")
def get_all_capabilities(category: Optional[str] = None) -> Dict[str, Any]:
    """
    Mengambil seluruh daftar kapabilitas aktif beserta parameternya dari PostgreSQL.
    """
    query = """
        SELECT 
            c.id, c.capability_key, c.category, c.display_name, c.description, 
            c.executor, c.is_enabled, c.requires_confirm, c.layout_format,
            COALESCE(
                json_object_agg(
                    p.param_key, 
                    json_build_object(
                        'value', p.param_value,
                        'type', p.param_type,
                        'description', p.description
                    )
                ) FILTER (WHERE p.param_key IS NOT NULL), 
                '{}'::json
            ) as params
        FROM agent_capabilities c
        LEFT JOIN capability_params p ON c.id = p.capability_id
        WHERE c.is_enabled = TRUE
    """
    params = []
    if category and isinstance(category, str):
        query += " AND c.category = %s"
        params.append(category)

    query += " GROUP BY c.id ORDER BY c.id ASC"

    capabilities = []
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, tuple(params))
                rows = cur.fetchall()
                for r in rows:
                    raw_params = r[9] if isinstance(r[9], dict) else json.loads(r[9]) if r[9] else {}
                    
                    parsed_params = {}
                    for k, v in raw_params.items():
                        val_str = v.get("value")
                        ptype = v.get("type", "string")
                        if ptype in ["json_array", "json_object"] and val_str:
                            try:
                                parsed_params[k] = json.loads(val_str)
                            except Exception:
                                parsed_params[k] = val_str
                        else:
                            parsed_params[k] = val_str

                    capabilities.append({
                        "id": r[0],
                        "capability_key": r[1],
                        "category": r[2],
                        "display_name": r[3],
                        "description": r[4],
                        "executor": r[5],
                        "is_enabled": r[6],
                        "requires_confirm": r[7],
                        "layout_format": r[8],
                        "params": parsed_params
                    })
    except Exception as e:
        print(f"[CapabilitiesHub] Error fetching capabilities: {e}", flush=True)
        raise HTTPException(status_code=500, detail=f"Gagal memuat kapabilitas: {e}")

    return {
        "status": "success",
        "count": len(capabilities),
        "capabilities": capabilities
    }

@capabilities_router.get("/{capability_key}")
def get_capability_by_key(capability_key: str) -> Dict[str, Any]:
    """Mengambil satu kapabilitas spesifik berdasarkan kuncinya."""
    all_caps = get_all_capabilities()
    for cap in all_caps.get("capabilities", []):
        if cap["capability_key"] == capability_key:
            return {"status": "success", "capability": cap}
    raise HTTPException(status_code=404, detail=f"Capability '{capability_key}' tidak ditemukan.")
