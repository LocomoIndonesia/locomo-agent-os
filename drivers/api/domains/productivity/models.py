from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from datetime import datetime

class ProjectTaskCreate(BaseModel):
    project_code: Optional[str] = None
    title: str
    description: Optional[str] = None
    priority: Optional[str] = "NORMAL"  # LOW, NORMAL, HIGH, CRITICAL
    due_at: Optional[datetime] = None
    parent_task_id: Optional[str] = None
    source_agent: Optional[str] = "user"
    assigned_agent: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None

class ProjectTaskUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None  # TODO, IN_PROGRESS, BLOCKED, PENDING_APPROVAL, DONE, CANCELLED
    priority: Optional[str] = None
    due_at: Optional[datetime] = None
    assigned_agent: Optional[str] = None
    approval_status: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None

class ProjectReminderCreate(BaseModel):
    task_id: Optional[str] = None
    project_code: Optional[str] = None
    title: str
    body: Optional[str] = None
    remind_at: datetime
    channel: Optional[str] = "voice"  # voice, notification, whatsapp, email, all

class SystemAlarmCreate(BaseModel):
    title: str
    description: Optional[str] = None
    cron_expression: Optional[str] = None
    one_shot_at: Optional[datetime] = None
    action_type: str = "voice_announce"  # voice_announce, run_skill, notify_wpf, whatsapp_send, run_cmd
    action_payload: Optional[Dict[str, Any]] = None
    created_by: Optional[str] = "user"
