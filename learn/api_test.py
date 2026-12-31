"""Step 4a test: call the RUNNING PolicyPilot API like any client app would.

1st terminal (keep it open):  .venv\\Scripts\\python.exe -m uvicorn policypilot.api.main:app --reload
2nd terminal:                 .venv\\Scripts\\python.exe -m learn.api_test
Uses only Python's built-in urllib, so nothing extra to install.
"""
import json
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8000"


def call(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body else None
    request = urllib.request.Request(BASE + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:          # 4xx / 5xx still have a JSON body
        return error.code, json.loads(error.read())


print("GET /health ->", call("GET", "/health"), "\n")

CASES = [
    ("What is the cataract limit in ICICI Lombard Arogya Sanjeevani?", 200, "answered"),
    ("What is the cataract limit in Arogya Sanjeevani?", 200, "clarify"),
    ("Does the Star Comprehensive policy cover space travel to the moon?", 200, None),   # answered or not_found
    ("hi", 422, None),                                                                      # too short -> rejected
]
ok = 0
for question, want_code, want_status in CASES:
    code, body = call("POST", "/ask", {"question": question})
    good = code == want_code and (want_status is None or body.get("status") == want_status)
    ok += good
    print(f"{'OK' if good else 'XX'}  {code}  {question}")
    if code == 200:
        print(f"    status={body['status']}  llm={body['llm']}  time={body['time_ms']} ms")
        print(f"    answer: {body['answer'][:200]}")
        if body["sources"]:
            print("    sources:", [(s["file_name"], s["page_start"]) for s in body["sources"]])
        if body["clarify_insurers"]:
            print("    buttons:", body["clarify_insurers"])
    else:
        print("    error:", str(body)[:150])
print(f"\n{ok}/{len(CASES)} as expected")