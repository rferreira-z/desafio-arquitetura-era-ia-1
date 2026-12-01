import pytest

from conftest import post

ROUTE = "/tickets/extraction"


@pytest.mark.parametrize("text, order_number, product", [
    # O número da nota fiscal aparece antes do pedido: o campo certo é o do pedido.
    ("Tenho aqui a nota fiscal 530720. O produto veio quebrado na caixa, pedido #605065.", "#605065", None),
    ("Quero trocar a air fryer do pedido nº 732789, veio com defeito", "#732789", "air fryer"),
    ("O smartwatch que comprei parou de funcionar", None, "smartwatch"),
    ("O código de rastreio não mostra nenhuma atualização", None, None),
])
def test_extrai_dados_do_pedido(text, order_number, product):
    status, body = post(ROUTE, {"ticket_id": "TK-00002", "text": text})
    assert status == 200
    assert body == {"ticket_id": "TK-00002", "order_number": order_number, "product": product}


def test_ticket_id_ausente_e_recusado():
    status, body = post(ROUTE, {"text": "x"})
    assert status == 422
    assert body == {"detail": [{"type": "missing", "loc": ["body", "ticket_id"], "msg": "Field required",
                                "input": {"text": "x"}}]}
