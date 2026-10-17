# AI Landing Engine Scaffold
import os
import json
import jsonschema

# Task 3.2: Strict JSON Schema for LLM output
SCHEMA = {
    "type": "object",
    "properties": {
        "domain": {"type": "string"},
        "seo": {
            "type": "object",
            "properties": {
                "schema_type": {"type": "string"}
            },
            "required": ["schema_type"]
        },
        "branding": {
            "type": "object",
            "properties": {
                "primary_color": {"type": "string"}
            }
        },
        "sections": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string"},
                    "content": {"type": "string"}
                }
            }
        }
    },
    "required": ["domain", "seo", "branding", "sections"]
}

# Task 3.3: Static Site Assembler (JSON to HTML/CSS)
def assemble_site(data):
    jsonschema.validate(instance=data, schema=SCHEMA)
    
    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>{data['domain']}</title>
    <style>
        body {{
            background-color: {data.get('branding', {}).get('primary_color', '#fff')};
        }}
    </style>
    <!-- SEO Schema Type: {data['seo']['schema_type']} -->
</head>
<body>
"""
    for section in data.get('sections', []):
        if section['type'] == 'hero':
            html += f"    <section class='hero'>{section.get('content', '')}</section>\n"
            
    html += "</body>\n</html>"
    return html

import sys
import time

# The engine and the CLI must produce byte-identical signatures, so both use
# the helper in deploy.py. Make the import work even when this script is
# invoked from the repository root (e.g. `python3 ai-landing-engine/main.py`).
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from deploy import sign  # noqa: E402

# Task 3.4: Deployment webhook (HMAC signature generation)
def deploy_to_host(html_content, domain="ai-landing.com", secret_key=None, url=None):
    # Package the generated assets and upload them to the host's deploy
    # webhook. The signature covers "<timestamp>.<body>", matching the host's
    # verification in edge-host/src/deploy.h.
    secret = secret_key or os.environ.get("DEPLOY_SECRET", "")
    payload = html_content.encode('utf-8')
    timestamp = str(int(time.time()))
    signature = sign(secret, timestamp, payload)

    headers = {
        'X-Tenant-Signature': signature,
        'X-Tenant-Timestamp': timestamp,
        'X-Tenant-Domain': domain,
        'Content-Type': 'application/x-tar',
    }

    print(f"Deploying {domain} to host with signature: {signature}")
    # Publishing goes through the signed CLI so the same code path is used:
    #   python3 deploy.py --site-dir output/<domain> --domain <domain>
    # (kept as a dry run here so `python main.py` stays offline.)
    return headers

def main():
    print("Starting AI Landing Engine...")
    mock_llm_output = {
        "domain": "ai-landing.com",
        "seo": {"schema_type": "WebSite"},
        "branding": {"primary_color": "#ff0000"},
        "sections": [{"type": "hero", "content": "Welcome to AI Landing"}]
    }
    
    try:
        html_output = assemble_site(mock_llm_output)
        print("Generated HTML successfully:\n", html_output)
        deploy_to_host(html_output)
    except jsonschema.exceptions.ValidationError as e:
        print("Validation Error:", e)

if __name__ == "__main__":
    main()
