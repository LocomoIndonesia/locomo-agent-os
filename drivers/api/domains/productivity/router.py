from fastapi import APIRouter, HTTPException, Query
from typing import Optional, List, Dict, Any

from domains.productivity.models import (
    ProjectTaskCreate, ProjectTaskUpdate, ProjectReminderCreate, SystemAlarmCreate
)
from domains.productivity.service import (
    list_tasks, create_task, get_task_by_id, update_task, delete_task,
    get_today_agenda, create_reminder, list_pending_reminders, dismiss_reminder,
    create_alarm, list_alarms, toggle_alarm, delete_alarm
)

router = APIRouter(prefix="/productivity", tags=["Productivity & Task Management"])

# ── Tasks ─────────────────────────────────────────────────────────────────────
@router.get("/tasks")
def api_list_tasks(
    project_code: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200)
):
    """Mengambil daftar task/sub-task developer dengan filter opsional."""
    tasks = list_tasks(project_code=project_code, status=status, limit=limit)
    return {"status": "success", "count": len(tasks), "tasks": tasks}

@router.post("/tasks")
def api_create_task(data: ProjectTaskCreate):
    """Membuat task baru atau sub-task untuk proyek tertentu."""
    created = create_task(data.dict())
    return {"status": "success", "task": created}

@router.get("/tasks/today")
def api_get_today_agenda(project_code: Optional[str] = Query(default=None)):
    """Mengambil agenda kerja hari ini (task overdue/due today, reminders pending, alarms aktif)."""
    agenda = get_today_agenda(project_code=project_code)
    return {"status": "success", "agenda": agenda}

@router.get("/tasks/{task_id}")
def api_get_task(task_id: str):
    """Mengambil detail lengkap task beserta sub-task dan daftar pengingatnya."""
    task = get_task_by_id(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task tidak ditemukan.")
    return {"status": "success", "task": task}

@router.put("/tasks/{task_id}")
def api_update_task(task_id: str, data: ProjectTaskUpdate):
    """Memperbarui status, prioritas, atau detail task."""
    updated = update_task(task_id, data.dict(exclude_unset=True))
    if not updated:
        raise HTTPException(status_code=404, detail="Task tidak ditemukan atau gagal diperbarui.")
    return {"status": "success", "task": updated}

@router.delete("/tasks/{task_id}")
def api_delete_task(task_id: str):
    """Menghapus task beserta sub-task turunannya."""
    deleted = delete_task(task_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Task tidak ditemukan.")
    return {"status": "success", "message": f"Task {task_id} berhasil dihapus."}

# ── Reminders ─────────────────────────────────────────────────────────────────
@router.post("/reminders")
def api_create_reminder(data: ProjectReminderCreate):
    """Mendaftarkan jadwal reminder baru untuk task atau event tertentu."""
    created = create_reminder(data.dict())
    return {"status": "success", "reminder": created}

@router.get("/reminders/pending")
def api_list_pending_reminders():
    """Melihat seluruh antrean reminder yang menunggu waktu picu."""
    pending = list_pending_reminders()
    return {"status": "success", "count": len(pending), "reminders": pending}

@router.post("/reminders/{reminder_id}/dismiss")
def api_dismiss_reminder(reminder_id: str):
    """Menandai reminder telah terkirim atau di-dismiss oleh pengguna."""
    dismissed = dismiss_reminder(reminder_id)
    if not dismissed:
        raise HTTPException(status_code=404, detail="Reminder tidak ditemukan.")
    return {"status": "success", "message": f"Reminder {reminder_id} telah di-dismiss."}

# ── Alarms ────────────────────────────────────────────────────────────────────
@router.get("/alarms")
def api_list_alarms():
    """Mengambil daftar seluruh alarm sistem yang terkonfigurasi."""
    alarms = list_alarms()
    return {"status": "success", "count": len(alarms), "alarms": alarms}

@router.post("/alarms")
def api_create_alarm(data: SystemAlarmCreate):
    """Membuat alarm baru (cron berulang atau one-shot)."""
    created = create_alarm(data.dict())
    return {"status": "success", "alarm": created}

@router.put("/alarms/{alarm_id}/toggle")
def api_toggle_alarm(alarm_id: str):
    """Mengaktifkan atau menonaktifkan status alarm."""
    toggled = toggle_alarm(alarm_id)
    if not toggled:
        raise HTTPException(status_code=404, detail="Alarm tidak ditemukan.")
    return {"status": "success", "alarm": toggled}

@router.delete("/alarms/{alarm_id}")
def api_delete_alarm(alarm_id: str):
    """Menghapus alarm sistem."""
    deleted = delete_alarm(alarm_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Alarm tidak ditemukan.")
    return {"status": "success", "message": f"Alarm {alarm_id} berhasil dihapus."}
