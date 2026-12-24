import requests
import time
import sys

def test_phase_1_and_2():
    base_url = "http://localhost:8000"
    
    print("--- 1. Testing GET /configs ---")
    r = requests.get(f"{base_url}/configs")
    print("Status:", r.status_code)
    configs = r.json().get("configs", {})
    print("Configs count:", len(configs))
    assert r.status_code == 200
    
    print("\n--- 2. Testing Invalid PUT /configs/voice_response_mode ---")
    r = requests.put(f"{base_url}/configs/voice_response_mode", json={"config_value": "invalid_mode"})
    print("Status:", r.status_code, "Body:", r.text)
    assert r.status_code == 400
    
    print("\n--- 3. Testing Valid PUT /configs/voice_response_mode ---")
    r = requests.put(f"{base_url}/configs/voice_response_mode", json={"config_value": "notification"})
    print("Status:", r.status_code, "Body:", r.text)
    assert r.status_code == 200
    
    # Restore to full_readout
    requests.put(f"{base_url}/configs/voice_response_mode", json={"config_value": "full_readout"})
    
    print("\n--- 4. Testing GET /personas/active ---")
    r = requests.get(f"{base_url}/personas/active")
    print("Status:", r.status_code)
    persona = r.json().get("persona", {})
    print("Active Persona:", persona.get("agent_name"), "| Salutation:", persona.get("user_salutation"))
    assert r.status_code == 200
    assert persona.get("agent_name") == "iBot"
    
    print("\n--- 5. Testing Intent Extractor Regex-First Latency & Execution ---")
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from intent_extractor import extract_intent_and_execute
    
    # Test fast mutator
    t0 = time.time()
    handled, tts, ctx = extract_intent_and_execute("ubah ke mode notifikasi ya", "locomo-factory")
    dt = (time.time() - t0) * 1000
    print(f"Fast Regex Mutator: handled={handled}, dt={dt:.2f}ms, tts='{tts}'")
    assert handled == True
    assert dt < 50 # Must be sub-50ms (typically < 5ms)
    
    # Test query state
    t0 = time.time()
    handled, tts, ctx = extract_intent_and_execute("project apa yang sedang saya kerjakan", "locomo-factory")
    dt = (time.time() - t0) * 1000
    print(f"Fast Query State: handled={handled}, dt={dt:.2f}ms, ctx_snippet='{ctx[:60]}...'")
    assert handled == False
    assert "[SYSTEM INJECTED STATE]" in ctx
    assert dt < 50
    
    # Test normal pass-through
    t0 = time.time()
    handled, tts, ctx = extract_intent_and_execute("buatkan fungsi kalkulator di python", "locomo-factory")
    dt = (time.time() - t0) * 1000
    print(f"Fast Normal Pass-through: handled={handled}, dt={dt:.2f}ms, ctx='{ctx}'")
    assert handled == False
    assert ctx == ""
    assert dt < 5 # Instant!
    
    print("\n>>> ALL PHASE 1 & PHASE 2 TESTS PASSED! <<<")

if __name__ == "__main__":
    test_phase_1_and_2()
