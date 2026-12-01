from conftest import golden, post

ROUTE = "/tickets/reply-suggestion"


def test_sugere_resposta_completa_no_corpo():
    status, body = post(ROUTE, {"ticket_id": "TK-00042",
                                "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"})
    assert status == 200
    assert body == {"ticket_id": "TK-00042", "suggestion": golden("suggestion_TK-00042.txt")}


def test_ticket_id_vazio_e_recusado():
    status, body = post(ROUTE, {"ticket_id": "", "text": "Meu pedido não chegou"})
    assert status == 422
    assert body["detail"][0]["type"] == "string_too_short"
    assert body["detail"][0]["loc"] == ["body", "ticket_id"]
