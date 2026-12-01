import pytest

from conftest import post

ROUTE = "/tickets/classification"


@pytest.mark.parametrize("text, category, priority", [
    ("Meu pedido #481516 não chegou e já passou do prazo, urgente", "delivery", "high"),
    ("Fui cobrado duas vezes no cartão pelo pedido #605065", "payment", "high"),
    ("Quero trocar o pedido #972600 porque o tamanho não serviu", "exchange_return", "medium"),
    ("O produto veio quebrado na caixa, pedido #605065", "product_defect", "medium"),
    ("Gostaria de saber se vocês têm loja física em Campinas", "other", "low"),
])
def test_classifica_ticket(text, category, priority):
    status, body = post(ROUTE, {"ticket_id": "TK-00042", "text": text})
    assert status == 200
    assert body == {"ticket_id": "TK-00042", "category": category, "priority": priority}


def test_texto_ausente_e_recusado():
    status, body = post(ROUTE, {"ticket_id": "TK-1"})
    assert status == 422
    assert body == {"detail": [{"type": "missing", "loc": ["body", "text"], "msg": "Field required",
                                "input": {"ticket_id": "TK-1"}}]}


def test_texto_vazio_e_recusado():
    status, body = post(ROUTE, {"ticket_id": "TK-1", "text": ""})
    assert status == 422
    assert body["detail"][0]["type"] == "string_too_short"
    assert body["detail"][0]["loc"] == ["body", "text"]


def test_corpo_que_nao_e_json_e_recusado():
    status, body = post(ROUTE, b"not json")
    assert status == 422
    assert body["detail"][0]["type"] == "json_invalid"
