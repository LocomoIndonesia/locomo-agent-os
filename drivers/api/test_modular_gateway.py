import os
import requests
import json
import sys

BASE_URL = os.getenv("TEST_BASE_URL", "http://localhost:8000" if os.path.exists("/app") else "http://localhost:8100")

def test_endpoint(name, method, url, **kwargs):
    try:
        if method == "GET":
            res = requests.get(f"{BASE_URL}{url}", **kwargs, timeout=45)
        elif method == "POST":
            res = requests.post(f"{BASE_URL}{url}", **kwargs, timeout=45)
        elif method == "PUT":
            res = requests.put(f"{BASE_URL}{url}", **kwargs, timeout=45)
        elif method == "DELETE":
            res = requests.delete(f"{BASE_URL}{url}", **kwargs, timeout=45)
        
        status_ok = (res.status_code == 200)
        status_symbol = "✅" if status_ok else "❌"
        print(f"{status_symbol} [{res.status_code}] {name} ({method} {url})")
        if not status_ok:
            print(f"   Response: {res.text[:200]}")
        return status_ok, res.json() if status_ok else None
    except Exception as e:
        print(f"❌ [EXCEPTION] {name} ({method} {url}): {e}")
        return False, None

def main():
    print("==================================================")
    print("Testing Modular Locomo Gateway v12 Endpoints")
    print("==================================================")
    
    all_ok = True
    
    # 1. Health
    ok, data = test_endpoint("Health Check", "GET", "/health")
    all_ok = all_ok and ok
    if data:
        print(f"   Architecture: {data.get('architecture')}, Env: {data.get('env')}")
        
    # 2. Cortex Memory
    ok, data = test_endpoint("Cortex State", "GET", "/memory/cortex?project_code=locomo-factory")
    all_ok = all_ok and ok
    if data:
        print(f"   Project: {data.get('project_code')}, Phase: {data.get('cortex', {}).get('current_phase')}")

    # 3. Projects List
    ok, data = test_endpoint("List Projects", "GET", "/projects")
    all_ok = all_ok and ok
    if data:
        print(f"   Registered Projects Count: {data.get('count', len(data.get('projects', [])))}")

    # 4. WikiSkills Search
    ok, data = test_endpoint("WikiSkills Search", "GET", "/skills/search?q=whatsapp+automation&limit=2")
    all_ok = all_ok and ok
    if data:
        print(f"   Skills Found: {len(data.get('skills', []))}")

    # 5. Tools Registry
    ok, data = test_endpoint("Tools Registry List", "GET", "/tools")
    all_ok = all_ok and ok
    if data:
        print(f"   Tools Count: {data.get('count')}")

    # 6. MCP Manifest
    ok, data = test_endpoint("MCP Manifest", "GET", "/mcp/manifest")
    all_ok = all_ok and ok
    if data:
        print(f"   MCP Tools: {len(data.get('tools', []))}, Resources: {len(data.get('resources', []))}")

    # 7. Model Engine List
    ok, data = test_endpoint("Model Engine Providers", "GET", "/models")
    all_ok = all_ok and ok
    if data:
        print(f"   Providers: {data.get('providers')}")

    # 8. Tasks List
    ok, data = test_endpoint("Task Registry List", "GET", "/tasks")
    all_ok = all_ok and ok
    if data:
        print(f"   Tasks Count: {data.get('count')}")

    # 9. Active File Locks & Lock Cycle
    ok, data = test_endpoint("Lock Acquire Test", "POST", "/locks/acquire", json={"files": ["test_refactor.py"], "agent_id": "refactor-tester", "project_code": "locomo-factory"})
    all_ok = all_ok and ok
    if data:
        print(f"   Acquire Status: {data.get('status')}")

    ok, data = test_endpoint("Active File Locks", "GET", "/locks/active")
    all_ok = all_ok and ok
    if data:
        print(f"   Active Locks Count: {data.get('count')}")

    ok, data = test_endpoint("Lock Release Test", "POST", "/locks/release", json={"agent_id": "refactor-tester"})
    all_ok = all_ok and ok
    if data:
        print(f"   Release Status: {data.get('status')}")

    # 10. Worker Agents
    ok, data = test_endpoint("Worker Agents List", "GET", "/agents")
    all_ok = all_ok and ok
    if data:
        print(f"   Worker Agents Count: {data.get('count')}")

    # 11. Fase 5: Productivity Task Create & Agenda
    ok, data = test_endpoint("Create Productivity Task", "POST", "/productivity/tasks", json={
        "project_code": "locomo-factory",
        "title": "Uji Integrasi Fase 5 Produktivitas",
        "priority": "HIGH",
        "description": "Pengujian otomatis end-to-end task management v12"
    })
    all_ok = all_ok and ok
    task_id = data.get("task", {}).get("id") if data else None
    if task_id:
        print(f"   Task Created ID: {task_id}")

    ok, data = test_endpoint("Get Today Agenda", "GET", "/productivity/tasks/today")
    all_ok = all_ok and ok
    if data:
        print(f"   Agenda Date: {data.get('agenda', {}).get('date')}, Tasks Due: {data.get('agenda', {}).get('tasks_due_count')}")

    # 12. Fase 5: Reminders & Alarms
    if task_id:
        ok, data = test_endpoint("Create Task Reminder", "POST", "/productivity/reminders", json={
            "task_id": task_id,
            "project_code": "locomo-factory",
            "title": "Review Task Fase 5",
            "remind_at": "2026-09-27T10:00:00Z",
            "channel": "voice"
        })
        all_ok = all_ok and ok
        if data:
            print(f"   Reminder Created Status: {data.get('status')}")

    ok, data = test_endpoint("Create System Alarm", "POST", "/productivity/alarms", json={
        "title": "Daily Standup 09:00",
        "cron_expression": "0 9 * * 1-5",
        "action_type": "voice_announce"
    })
    all_ok = all_ok and ok
    alarm_id = data.get("alarm", {}).get("id") if data else None

    if alarm_id:
        ok, data = test_endpoint("Toggle System Alarm", "PUT", f"/productivity/alarms/{alarm_id}/toggle")
        all_ok = all_ok and ok
        if data:
            print(f"   Alarm Is Active: {data.get('alarm', {}).get('is_active')}")

    # 13. Fase 5: Third-Party Integrations Hub
    ok, data = test_endpoint("List Integrations", "GET", "/integrations")
    all_ok = all_ok and ok
    if data:
        print(f"   Integrations Count: {data.get('count')}")

    ok, data = test_endpoint("Register Integration", "POST", "/integrations/register", json={
        "project_code": "locomo-factory",
        "service_name": "google_calendar",
        "service_type": "calendar",
        "adapter_class": "GoogleCalendarAdapter",
        "config": {"sync_interval": 15}
    })
    all_ok = all_ok and ok
    if data:
        print(f"   Registered Service: {data.get('integration', {}).get('service_name')}")

    print("==================================================")
    if all_ok:
        print("🎉 ALL ENDPOINT TESTS PASSED! ZERO BREAKAGES DETECTED.")
        sys.exit(0)
    else:
        print("⚠️ SOME TESTS FAILED!")
        sys.exit(1)

if __name__ == "__main__":
    main()
