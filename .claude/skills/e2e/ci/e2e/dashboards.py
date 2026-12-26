# Upload of the dashboards to the four providers, faked on the runner: they accept everything,
# then refuse everything
import http.server
import json
import re
import subprocess
import urllib.request

from reporters import create_certificate, start

SITE, PORT = "e2e.test", 443
NEW_RELIC = "api.newrelic.com"
HOSTS = (f"api.{SITE}", NEW_RELIC)
REFUSAL = "E2E-REFUSED"
MANIFEST = "https://raw.githubusercontent.com/oxsecurity/megalinter/main/docs/dashboards/manifest.json"
VARIABLES = {
    "GRAFANA_URL": f"https://api.{SITE}/",
    "GRAFANA_TOKEN": "e2e-fake",
    "DD_SITE": SITE,
    "DD_API_KEY": "e2e-fake",
    "DD_APP_KEY": "e2e-fake",
    "KIBANA_URL": f"https://api.{SITE}/",
    "ELASTIC_API_KEY": "e2e-fake",
    "NEW_RELIC_API_KEY": "e2e-fake",
    "NEW_RELIC_ACCOUNT_ID": "1",
}


class State:
    def __init__(self):
        self.refuse = False
        self.received = []


STATE = State()


class ProviderHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def answer(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_request(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode("utf-8", "replace")
        if "/graphql" in self.path:
            self.answer(200, new_relic(json.loads(body)))
        elif "_import" in self.path:
            self.answer(200, kibana(body))
        elif STATE.refuse:
            self.answer(403, {"message": REFUSAL})
        elif self.path == "/api/folders":
            self.answer(412 if STATE.received else 200, {})
        elif self.path == "/api/dashboards/db":
            STATE.received.append(body)
            self.answer(200, {"url": "/d/e2e"})
        elif self.command == "GET":
            self.answer(200, {"dashboards": []})
        else:
            # Datadog: created, then updated with the links to itself
            if self.command == "PUT":
                STATE.received.append(body)
            self.answer(200, {"id": "e2e", "url": "/dashboard/e2e"})

    do_GET = do_POST = do_PUT = handle_request


# Kibana and New Relic refuse with the HTTP status 200
def kibana(body):
    if STATE.refuse:
        errors = [{"id": "e2e", "error": {"type": REFUSAL}}]
        return {"success": False, "successCount": 0, "errors": errors}
    STATE.received.append(body)
    return {"success": True, "successCount": 1}


def new_relic(request):
    if STATE.refuse:
        return {"data": None, "errors": [{"message": REFUSAL}]}
    if "entitySearch" in request["query"]:
        return {"data": {"actor": {"entitySearch": {"results": {"entities": []}}}}}
    pages = request["variables"]["dashboard"].get("pages", [])
    result = {
        "guid": "e2e",
        "pages": [
            {"guid": f"page-{index}", "name": page["name"]}
            for index, page in enumerate(pages)
        ],
    }
    update = "dashboardUpdate" in request["query"]
    if update:
        STATE.received.append(json.dumps(request["variables"]))
    mutation = "dashboardUpdate" if update else "dashboardCreate"
    return {"data": {mutation: {"entityResult": result, "errors": None}}}


def read_url(url):
    with urllib.request.urlopen(url, timeout=60) as answer:
        return answer.read()


def upload_dashboards(context):
    tls, bundle = create_certificate(context, HOSTS)
    start(ProviderHandler, PORT, tls, "127.0.0.1")
    subprocess.run(
        ["sudo", "tee", "-a", "/etc/hosts"],
        input=f"127.0.0.1 {' '.join(HOSTS)}\n".encode(),
        stdout=subprocess.DEVNULL,
        check=True,
    )
    variables = {**VARIABLES, "NODE_EXTRA_CA_CERTS": bundle}
    dashboards = json.loads(read_url(MANIFEST))["dashboards"]
    for provider in sorted({dashboard["provider"] for dashboard in dashboards}):
        expected = len([item for item in dashboards if item["provider"] == provider])
        for refuse in (False, True):
            STATE.refuse, STATE.received = refuse, []
            name = f"dashboards-{provider}{'-refused' if refuse else ''}"
            result = context.run_runner(
                name,
                context.work_dir,
                *("--upload-dashboards", provider),
                env=variables,
            )
            if refuse:
                passed = result.code != 0 and REFUSAL in result.log
            else:
                # Links between dashboards that were not replaced: __SELF_URL__...
                left = re.findall(r"__[A-Z_]+__", "".join(STATE.received))
                passed = result.code == 0 and len(STATE.received) == expected
                passed = passed and not left
            context.check(
                name.upper(),
                passed,
                f"exit code {result.code}, {len(STATE.received)} received of {expected}, "
                f"{result.excerpt(lines=2)}",
            )
