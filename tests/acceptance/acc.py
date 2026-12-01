"""Utilitários dos testes de aceite: borda, provider simulado e gateway."""

import json
import os
import time
import urllib.error
import urllib.request

EDGE = os.environ.get("HELPDESK_URL", "http://localhost:8000")
PROVIDER = os.environ.get("PROVIDER_URL", "http://localhost:8090")
GATEWAY = os.environ.get("GATEWAY_URL", "http://localhost:4000")
MASTER_KEY = os.environ.get("LITELLM_MASTER_KEY", "sk-gateway-master-0001")
TICKET = {"ticket_id": "TK-00042",
          "text": "Tenho aqui a nota fiscal 530720. O produto veio quebrado, pedido #605065, urgente"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def http(method, url, body=None, headers=None, timeout=90):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    started = time.monotonic()
    try:
        with _opener.open(req, timeout=timeout) as r:
            raw, status, hdrs = r.read(), r.status, r.headers
    except urllib.error.HTTPError as e:
        raw, status, hdrs = e.read(), e.code, e.headers
    elapsed = time.monotonic() - started
    try:
        body = json.loads(raw)
    except ValueError:
        body = raw.decode()
    return status, hdrs, body, elapsed


def reset(*failures):
    http("POST", f"{PROVIDER}/admin/reset")
    for failure in failures:
        http("POST", f"{PROVIDER}/admin/failures", failure)


def calls(last=500):
    """Chamadas recebidas pelo provider, da mais antiga para a mais recente."""
    return list(reversed(http("GET", f"{PROVIDER}/admin/calls?last={last}")[2]))


def sse(path, body, timeout=90):
    """Consome o SSE pela borda, medindo o tempo do primeiro trecho e o total."""
    req = urllib.request.Request(f"{EDGE}{path}", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    started = time.monotonic()
    first, events, name = None, [], "message"
    try:
        r = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        return e.code, e.headers["Content-Type"], [("http_error", json.loads(e.read()))], None, time.monotonic() - started
    with r:
        for raw in r:
            line = raw.decode().rstrip("\n")
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                if name == "message" and first is None:
                    first = time.monotonic() - started
                events.append((name, json.loads(line[5:])))
                name = "message"
        return r.status, r.headers["Content-Type"], events, first, time.monotonic() - started


def report(period, limit=90):
    """Pede o relatório e segue o status até done (303) ou failed. Devolve (aceite, final, segundos)."""
    accepted = http("POST", f"{EDGE}/reports/topics", period)
    location = accepted[1]["Location"]
    started = time.monotonic()
    while time.monotonic() - started < limit:
        status, headers, body, _ = http("GET", f"{EDGE}{location}")
        if status == 303:
            return accepted, http("GET", f"{EDGE}{headers['Location']}"), time.monotonic() - started
        if body["state"] == "failed":
            return accepted, (status, headers, body, 0), time.monotonic() - started
        time.sleep(1)
    raise AssertionError("o relatório ficou preso")
