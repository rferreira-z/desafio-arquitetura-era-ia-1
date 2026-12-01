import json

from conftest import golden, post, request, wait_report

ROUTE = "/reports/topics"


def accept(period: dict) -> str:
    status, headers, raw = request("POST", ROUTE, period)
    assert status == 202, raw
    assert headers["Retry-After"]
    assert headers["Location"].startswith("/reports/topics/status/")
    return headers["Location"]


def test_relatorio_de_dois_dias_agrega_os_lotes():
    # Contrato novo (ADR 0004): 202 + Location, e o mesmo relatório da v1 obtido depois.
    status, body = wait_report(accept({"start": "2026-08-01", "end": "2026-08-02"}))
    assert status == 200
    assert body == json.loads(golden("topics_2026-08-01_2026-08-02.json"))


def test_periodo_sem_tickets_devolve_relatorio_vazio():
    status, body = wait_report(accept({"start": "2026-09-01", "end": "2026-09-30"}))
    assert status == 200
    assert body == {"start": "2026-09-01", "end": "2026-09-30", "total_tickets": 0, "topics": []}


def test_data_inicial_depois_da_final_e_recusada():
    status, body = post(ROUTE, {"start": "2026-08-10", "end": "2026-08-01"})
    assert status == 422
    assert body == {"detail": "A data inicial é posterior à data final"}


def test_data_invalida_e_recusada():
    status, body = post(ROUTE, {"start": "2026-13-01", "end": "2026-08-01"})
    assert status == 422
    assert body["detail"][0]["loc"] == ["body", "start"]


def test_status_de_relatorio_inexistente():
    status, _, _ = request("GET", "/reports/topics/status/naoexiste")
    assert status == 404
