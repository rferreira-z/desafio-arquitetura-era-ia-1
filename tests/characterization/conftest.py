"""Testes de caracterização (Feathers): fixam o comportamento observado da v1-coupled.

Exercitam as quatro features pela API HTTP, sempre pela borda (localhost:8000), com o
provider simulado em modo normal. Só usam a biblioteca padrão, além do pytest.
"""

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

import pytest

BASE_URL = os.environ.get("HELPDESK_URL", "http://localhost:8000")
PROVIDER_URL = os.environ.get("PROVIDER_URL", "http://localhost:8090")
GOLDEN = Path(__file__).parent / "golden"


def post(path: str, body, timeout: float = 60) -> tuple[int, dict]:
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    request = urllib.request.Request(f"{BASE_URL}{path}", data=data, method="POST",
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def golden(name: str) -> str:
    return (GOLDEN / name).read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def provider_normal():
    """Todo teste começa com o provider simulado em modo normal."""
    urllib.request.urlopen(urllib.request.Request(f"{PROVIDER_URL}/admin/reset", method="POST"), timeout=5)
    yield
