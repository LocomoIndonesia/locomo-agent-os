import requests
import time

def test_phase_4():
    base_url = "http://localhost:8000"
    
    print("--- 1. Testing POST /notify/inbound (WhatsApp Privacy-First) ---")
    wa_payload = {
        "app_name": "WhatsApp Desktop Beta",
        "title": "Budi Santoso",
        "body": "Halo Ronald, ini pesan rahasia yang tidak boleh disimpan ke log permanen.",
        "timestamp": "2026-09-25T13:30:00Z"
    }
    r = requests.post(f"{base_url}/notify/inbound", json=wa_payload)
    print("WA Inbound status:", r.status_code, "Body:", r.json())
    assert r.status_code == 200
    wa_id = r.json().get("notification_id")
    
    print("\n--- 2. Testing POST /notify/inbound (System Notification) ---")
    sys_payload = {
        "app_name": "Visual Studio 2022",
        "title": "Build Succeeded",
        "body": "LocomoVoice.dll compiled with 0 errors.",
        "timestamp": "2026-09-25T13:31:00Z"
    }
    r = requests.post(f"{base_url}/notify/inbound", json=sys_payload)
    print("System Inbound status:", r.status_code, "Body:", r.json())
    assert r.status_code == 200
    sys_id = r.json().get("notification_id")
    
    print("\n--- 3. Testing GET /notify/recent (Verify Privacy Compliance in DB) ---")
    r = requests.get(f"{base_url}/notify/recent?limit=5")
    print("Recent status:", r.status_code)
    notifs = r.json().get("notifications", [])
    
    wa_logged = next((n for n in notifs if n["id"] == wa_id), None)
    assert wa_logged is not None
    # Pastikan isi pesan rahasia TIDAK ada di message_preview
    assert "pesan rahasia" not in wa_logged["message_preview"]
    print("Privacy Check PASSED: message_preview =", wa_logged["message_preview"])
    
    print("\n--- 4. Testing GET /notify/summary (Spoken Voice Summary) ---")
    r = requests.get(f"{base_url}/notify/summary")
    summary = r.json()
    print("Summary:", summary.get("spoken_summary"))
    assert summary.get("has_unread") == True
    assert "Budi Santoso" in summary.get("spoken_summary")
    
    print("\n--- 5. Testing Intent Extractor Voice Query for Notifications ---")
    import os, sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from intent_extractor import extract_intent_and_execute
    
    # Warmup
    extract_intent_and_execute("ada notifikasi apa saat ini", "locomo-factory")
    
    t0 = time.time()
    handled, spoken, ctx = extract_intent_and_execute("ada notifikasi apa saat ini", "locomo-factory")
    dt = (time.time() - t0) * 1000
    print(f"Voice Notification Query: handled={handled}, dt={dt:.2f}ms, response='{spoken}'")
    assert handled == True
    assert "Budi Santoso" in spoken
    assert dt < 50
    
    print("\n--- 6. Testing POST /notify/read (Mark as Read) ---")
    r = requests.post(f"{base_url}/notify/read", json={"notification_ids": [wa_id, sys_id]})
    print("Mark read status:", r.status_code)
    assert r.status_code == 200
    
    # Check summary again
    r = requests.get(f"{base_url}/notify/summary")
    print("After read summary:", r.json().get("spoken_summary"))
    
    print("\n>>> ALL PHASE 4 TESTS PASSED! <<<")

if __name__ == "__main__":
    test_phase_4()
