from conftest import golden, post, sse_events

ROUTE = "/tickets/reply-suggestion"


def test_sugere_resposta_em_trechos_sse():
    # Contrato novo (ADR 0004): o mesmo texto da v1, entregue em trechos SSE e encerrado por "end".
    status, content_type, events = sse_events(ROUTE, {
        "ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"})
    assert status == 200
    assert content_type.startswith("text/event-stream")
    chunks = [data["chunk"] for name, data in events if name == "message"]
    assert len(chunks) > 1
    assert "".join(chunks) == golden("suggestion_TK-00042.txt")
    assert events[-1] == ("end", {"ticket_id": "TK-00042"})


def test_ticket_id_vazio_e_recusado():
    status, body = post(ROUTE, {"ticket_id": "", "text": "Meu pedido não chegou"})
    assert status == 422
    assert body["detail"][0]["type"] == "string_too_short"
    assert body["detail"][0]["loc"] == ["body", "ticket_id"]
