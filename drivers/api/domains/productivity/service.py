import logging
logger = logging.getLogger(__name__)
from datetime import datetime, date
from typing import List, Dict, Any, Optional
import json
from psycopg2.extras import Json, RealDictCursor
from core.database import get_db_connection

def list_tasks(project_code: Optional[str] = None, status: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    query = "SELECT * FROM project_tasks WHERE 1=1"
    params = []
    if project_code:
        query += " AND project_code = %s"
        params.append(project_code)
    if status:
        query += " AND status = %s"
        params.append(status)
    query += " ORDER BY created_at DESC LIMIT %s"
    params.append(limit)
    
    cur.execute(query, params)
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]

def create_task(data: Dict[str, Any]) -> Dict[str, Any]:
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("""
        INSERT INTO project_tasks
            (project_code, title, description, priority, due_at, parent_task_id, source_agent, assigned_agent, metadata)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING *;
    """, (
        data.get("project_code"),
        data.get("title"),
        data.get("description"),
        data.get("priority", "NORMAL"),
        data.get("due_at"),
        data.get("parent_task_id"),
        data.get("source_agent", "user"),
        data.get("assigned_agent"),
        Json(data.get("metadata") or {})
    ))
    row = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()
    task_res = dict(row)
    
    # Emit event to Live Stream Context
    try:
        from domains.events.service import emit_event
        emit_event(
            project_code=data.get("project_code") or "locomo-factory",
            event_type="TASK_STATE",
            action="TASK_CREATED",
            payload={"task_id": str(task_res.get("id")), "title": task_res.get("title"), "priority": task_res.get("priority")},
            task_id=str(task_res.get("id")),
            source_agent=data.get("source_agent", "user")
        )
    except Exception as _exc:
        logger.debug("ignored %s", _exc)

    return task_res

def get_task_by_id(task_id: str) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("SELECT * FROM project_tasks WHERE id = %s", (task_id,))
    row = cur.fetchone()
    if not row:
        cur.close()
        conn.close()
        return None
    
    # Ambil sub-tasks
    cur.execute("SELECT * FROM project_tasks WHERE parent_task_id = %s ORDER BY created_at ASC", (task_id,))
    subtasks = cur.fetchall()
    
    # Ambil reminders
    cur.execute("SELECT * FROM project_reminders WHERE task_id = %s ORDER BY remind_at ASC", (task_id,))
    reminders = cur.fetchall()
    
    cur.close()
    conn.close()
    
    task_dict = dict(row)
    task_dict["subtasks"] = [dict(s) for s in subtasks]
    task_dict["reminders"] = [dict(r) for r in reminders]
    return task_dict

def update_task(task_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    fields = []
    values = []
    for k, v in updates.items():
        if v is not None:
            if k == "metadata":
                fields.append(f"{k} = %s")
                values.append(Json(v))
            else:
                fields.append(f"{k} = %s")
                values.append(v)
    if not fields:
        cur.close()
        conn.close()
        return get_task_by_id(task_id)
        
    fields.append("updated_at = NOW()")
    if updates.get("status") == "DONE":
        fields.append("completed_at = NOW()")
        
    query = f"UPDATE project_tasks SET {', '.join(fields)} WHERE id = %s RETURNING *;"
    values.append(task_id)
    
    cur.execute(query, values)
    row = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()
    if not row:
        return None
    task_res = dict(row)

    # Emit event & Trigger Compaction on DONE
    try:
        from domains.events.service import emit_event, async_compact_task_events
        emit_event(
            project_code=task_res.get("project_code") or "locomo-factory",
            event_type="TASK_STATE",
            action=f"TASK_STATUS_{task_res.get('status')}",
            payload={"task_id": str(task_res.get("id")), "status": task_res.get("status"), "title": task_res.get("title")},
            task_id=str(task_res.get("id")),
            source_agent="system"
        )
        if task_res.get("status") == "DONE":
            # Auto-compact episodic memory for completed task
            import asyncio
            try:
                loop = asyncio.get_running_loop()
                loop.run_in_executor(None, async_compact_task_events, task_res.get("project_code"), str(task_res.get("id")), 50)
            except RuntimeError as _exc:
                logger.debug("ignored %s", _exc)
    except Exception as _exc:
        logger.debug("ignored %s", _exc)

    return task_res

def delete_task(task_id: str) -> bool:
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM project_tasks WHERE id = %s", (task_id,))
    deleted = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return deleted

def get_today_agenda(project_code: Optional[str] = None) -> Dict[str, Any]:
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    
    # 1. Task jatuh tempo hari ini atau overdue
    today_query = """
        SELECT * FROM project_tasks 
        WHERE status NOT IN ('DONE', 'CANCELLED')
          AND (
            due_at::date <= CURRENT_DATE
            OR priority = 'CRITICAL'
          )
    """
    params = []
    if project_code:
        today_query += " AND project_code = %s"
        params.append(project_code)
    today_query += " ORDER BY priority DESC, due_at ASC NULLS LAST LIMIT 30;"
    
    cur.execute(today_query, params)
    due_tasks = cur.fetchall()
    
    # 2. Reminders pending hari ini
    rem_query = """
        SELECT r.*, t.title as task_title, t.priority as task_priority
        FROM project_reminders r
        LEFT JOIN project_tasks t ON t.id = r.task_id
        WHERE r.status = 'PENDING'
          AND r.remind_at::date = CURRENT_DATE
        ORDER BY r.remind_at ASC LIMIT 30;
    """
    cur.execute(rem_query)
    reminders = cur.fetchall()
    
    # 3. Alarms aktif
    cur.execute("SELECT * FROM system_alarms WHERE is_active = TRUE ORDER BY created_at DESC;")
    alarms = cur.fetchall()
    
    cur.close()
    conn.close()
    
    return {
        "date": date.today().isoformat(),
        "tasks_due_count": len(due_tasks),
        "due_tasks": [dict(t) for t in due_tasks],
        "reminders_count": len(reminders),
        "reminders": [dict(r) for r in reminders],
        "active_alarms": [dict(a) for a in alarms]
    }

def create_reminder(data: Dict[str, Any]) -> Dict[str, Any]:
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("""
        INSERT INTO project_reminders (task_id, project_code, title, body, remind_at, channel, status)
        VALUES (%s, %s, %s, %s, %s, %s, 'PENDING')
        RETURNING *;
    """, (
        data.get("task_id"),
        data.get("project_code"),
        data.get("title"),
        data.get("body"),
        data.get("remind_at"),
        data.get("channel", "voice")
    ))
    row = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()
    return dict(row)

def list_pending_reminders() -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("SELECT * FROM project_reminders WHERE status = 'PENDING' ORDER BY remind_at ASC LIMIT 50;")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]

def dismiss_reminder(reminder_id: str) -> bool:
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("UPDATE project_reminders SET status = 'DISMISSED', sent_at = NOW() WHERE id = %s", (reminder_id,))
    updated = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return updated

def create_alarm(data: Dict[str, Any]) -> Dict[str, Any]:
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("""
        INSERT INTO system_alarms (title, description, cron_expression, one_shot_at, action_type, action_payload, created_by)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING *;
    """, (
        data.get("title"),
        data.get("description"),
        data.get("cron_expression"),
        data.get("one_shot_at"),
        data.get("action_type", "voice_announce"),
        Json(data.get("action_payload") or {}),
        data.get("created_by", "user")
    ))
    row = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()
    return dict(row)

def list_alarms() -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("SELECT * FROM system_alarms ORDER BY created_at DESC;")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]

def toggle_alarm(alarm_id: str) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("""
        UPDATE system_alarms 
        SET is_active = NOT is_active, updated_at = NOW() 
        WHERE id = %s 
        RETURNING *;
    """, (alarm_id,))
    row = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()
    return dict(row) if row else None

def delete_alarm(alarm_id: str) -> bool:
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM system_alarms WHERE id = %s", (alarm_id,))
    deleted = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return deleted
