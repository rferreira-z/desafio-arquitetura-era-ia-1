"""Testes de caracterização (Feathers).

Nas tags v1-coupled e v2-decoupled, esta suíte fixa o comportamento observado da v1 (tudo
síncrono). Na main, F2 e F3 mudaram de modo de execução por decisão deliberada (ADR 0004): os
testes delas foram atualizados para o contrato novo (F2 em SSE, F3 em Asynchronous Request-Reply),
fixando o mesmo conteúdo de antes. F1 e F4 seguem idênticas.

Exercitam as features pela borda (localhost:8000), com o provider simulado em modo normal. Só
usam a biblioteca padrão, além do pytest.
"""

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

BASE_URL = os.environ.get("HELPDESK_URL", "http://localhost:8000")
PROVIDER_URL = os.environ.get("PROVIDER_URL", "http://localhost:8090")
GOLDEN = Path(__file__).parent / "golden"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def request(method: str, path: str, body=None, timeout: float = 60):
    """Faz a requisição sem seguir redirects. Devolve (status, headers, corpo bruto)."""
    data = None
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
    req = urllib.request.Request(f"{BASE_URL}{path}", data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with _opener.open(req, timeout=timeout) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read()


def post(path: str, body, timeout: float = 60) -> tuple[int, dict]:
    status, _, raw = request("POST", path, body, timeout)
    return status, json.loads(raw)


def sse_events(path: str, body, timeout: float = 60) -> tuple[int, str, list[tuple[str, dict]]]:
    """Consome um stream SSE. Devolve (status, content-type, [(evento, dados)]); evento "message" sem nome."""
    req = urllib.request.Request(f"{BASE_URL}{path}", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        events, name = [], "message"
        for raw in response:
            line = raw.decode("utf-8").rstrip("\n")
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                events.append((name, json.loads(line[5:])))
                name = "message"
        return response.status, response.headers["Content-Type"], events


def wait_report(location: str, limit: float = 60) -> tuple[int, dict]:
    """Segue o Asynchronous Request-Reply: consulta o status até o 303 e busca o resultado."""
    deadline = time.time() + limit
    while time.time() < deadline:
        status, headers, raw = request("GET", location)
        if status == 303:
            status, _, raw = request("GET", headers["Location"])
            return status, json.loads(raw)
        assert status == 200, raw
        body = json.loads(raw)
        assert body["state"] in ("pending", "running"), body
        time.sleep(1)
    raise AssertionError(f"relatório não terminou em {limit} s")


def golden(name: str) -> str:
    return (GOLDEN / name).read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def provider_normal():
    """Todo teste começa com o provider simulado em modo normal."""
    urllib.request.urlopen(urllib.request.Request(f"{PROVIDER_URL}/admin/reset", method="POST"), timeout=5)
    yield
