import json
import os
import sys
import urllib.request

GATEWAY_OPENAPI_URL = os.getenv("GATEWAY_OPENAPI_URL", "http://localhost:8100/openapi.json")

def get_openapi_schema():
    # 1. Coba ambil dari live gateway
    try:
        req = urllib.request.Request(GATEWAY_OPENAPI_URL, headers={"User-Agent": "LocomoDocGenerator/1.0"})
        with urllib.request.urlopen(req, timeout=10) as response:
            if response.status == 200:
                print(f"📡 Fetched live schema from {GATEWAY_OPENAPI_URL}")
                return json.loads(response.read().decode("utf-8"))
    except Exception as e:
        print(f"⚠️ Could not fetch from live gateway ({e}), falling back to direct app import...")

    # 2. Fallback ke import langsung
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from main import app
    return app.openapi()

def generate_openapi_artifacts():
    print("Generating OpenAPI specification & API Reference Map...")
    schema = get_openapi_schema()
    
    api_dir = os.path.dirname(os.path.abspath(__file__))
    
    # 1. Simpan openapi.json
    json_path = os.path.join(api_dir, "openapi.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(schema, f, indent=2, ensure_ascii=False)
    print(f"✅ Saved OpenAPI JSON to: {json_path}")
    
    # 2. Susun API_MAP.md
    md_content = []
    title = schema.get('info', {}).get('title', 'Locomo Gateway API')
    version = schema.get('info', {}).get('version', '1.0.0')
    spec_ver = schema.get('openapi', '3.1.0')
    desc = schema.get('info', {}).get('description', 'Cognitive Operating System API')
    
    md_content.append(f"# {title} — Canonical API Reference Map\n")
    md_content.append(f"> **Version**: `{version}` | **OpenAPI Spec**: `{spec_ver}` | **Standard**: Locomo Agent OS v12.5 (Universal Control Plane)")
    md_content.append(f"> **Deskripsi**: {desc}\n")
    md_content.append("Dokumen ini dihasilkan secara otomatis sebagai **Single Source of Truth** peta API untuk seluruh agent AI (AntiGravity, Cursor, OpenClaw, dll) dan klien eksternal yang terhubung ke Locomo Gateway.\n")
    
    paths = schema.get("paths", {})
    
    # Kelompokkan endpoint berdasarkan tags
    tagged_endpoints = {}
    for path, methods in sorted(paths.items()):
        for method, details in methods.items():
            if method.lower() not in ["get", "post", "put", "delete", "patch", "websocket"]:
                continue
            tags = details.get("tags", ["General"])
            tag = tags[0] if tags else "General"
            if tag not in tagged_endpoints:
                tagged_endpoints[tag] = []
            tagged_endpoints[tag].append((method.upper(), path, details))
            
    md_content.append("## Daftar Domain & Tag Endpoint\n")
    for tag in sorted(tagged_endpoints.keys()):
        count = len(tagged_endpoints[tag])
        anchor = tag.lower().replace(" ", "-").replace("&", "").replace("/", "").replace("(", "").replace(")", "")
        md_content.append(f"- [{tag}](#{anchor}) ({count} endpoints)")
    md_content.append("\n---\n")

    for tag, endpoints in sorted(tagged_endpoints.items()):
        md_content.append(f"## {tag}\n")
        for method, path, details in endpoints:
            summary = details.get("summary", "")
            description = details.get("description", summary).strip()
            
            md_content.append(f"### `{method}` `{path}`")
            if description:
                md_content.append(f"\n{description}\n")
            else:
                md_content.append("")
                
            # Headers / Query / Path Params
            parameters = details.get("parameters", [])
            if parameters:
                md_content.append("**Parameters:**\n")
                md_content.append("| Parameter | In | Type | Required | Description |")
                md_content.append("|:---|:---:|:---:|:---:|:---|")
                for param in parameters:
                    p_name = param.get("name")
                    p_in = param.get("in")
                    p_req = "Yes" if param.get("required") else "No"
                    p_schema = param.get("schema", {})
                    p_type = p_schema.get("type", "any")
                    p_desc = param.get("description", "-")
                    md_content.append(f"| `{p_name}` | `{p_in}` | `{p_type}` | {p_req} | {p_desc} |")
                md_content.append("")
                
            # Request Body
            req_body = details.get("requestBody", {})
            if req_body:
                content = req_body.get("content", {})
                json_content = content.get("application/json", {})
                schema_ref = json_content.get("schema", {})
                md_content.append("**Request Body (`application/json`):**\n")
                if "$ref" in schema_ref:
                    model_name = schema_ref["$ref"].split("/")[-1]
                    md_content.append(f"- Payload Model: `{model_name}`")
                elif "properties" in schema_ref:
                    md_content.append(f"```json\n{json.dumps(schema_ref.get('properties', {}), indent=2)}\n```")
                md_content.append("")
                
            # Responses
            responses = details.get("responses", {})
            if responses:
                md_content.append("**Responses:**\n")
                for status_code, resp_details in sorted(responses.items()):
                    r_desc = resp_details.get("description", "Success")
                    md_content.append(f"- **`HTTP {status_code}`**: {r_desc}")
                md_content.append("")
                
            md_content.append("---\n")
            
    md_text = "\n".join(md_content)
    
    # Simpan API_MAP.md di drivers/api
    map_path = os.path.join(api_dir, "API_MAP.md")
    with open(map_path, "w", encoding="utf-8") as f:
        f.write(md_text)
    print(f"✅ Saved API Map Markdown to: {map_path}")

    # Simpan juga di docs/architecture/API_MAP.md (repo SSoT)
    repo_arch_dir = os.path.abspath(os.path.join(api_dir, "../../docs/architecture"))
    if os.path.exists(repo_arch_dir):
        arch_map_path = os.path.join(repo_arch_dir, "API_MAP.md")
        with open(arch_map_path, "w", encoding="utf-8") as f:
            f.write(md_text)
        print(f"✅ Synced API Map Markdown to: {arch_map_path}")

    # Simpan juga di .docs/v12/
    docs_dir = os.path.abspath(os.path.join(api_dir, "../../../.docs/v12"))
    if os.path.exists(docs_dir):
        doc_map_path = os.path.join(docs_dir, "API_MAP.md")
        with open(doc_map_path, "w", encoding="utf-8") as f:
            f.write(md_text)
        print(f"✅ Synced API Map Markdown to: {doc_map_path}")
        
    print(f"\n🎉 Total paths documented: {len(paths)}")
    print(f"🎉 Total endpoints documented: {sum(len(ep) for ep in tagged_endpoints.values())}")

if __name__ == "__main__":
    generate_openapi_artifacts()
