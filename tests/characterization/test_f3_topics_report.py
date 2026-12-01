import json

from conftest import golden, post

ROUTE = "/reports/topics"


def test_relatorio_de_dois_dias_agrega_os_lotes():
    # Dois dias de agosto passam de 150 tickets: o relatório junta mais de um lote.
    status, body = post(ROUTE, {"start": "2026-08-01", "end": "2026-08-02"}, timeout=120)
    assert status == 200
    assert body == json.loads(golden("topics_2026-08-01_2026-08-02.json"))


def test_periodo_sem_tickets_devolve_relatorio_vazio():
    status, body = post(ROUTE, {"start": "2026-09-01", "end": "2026-09-30"})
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
