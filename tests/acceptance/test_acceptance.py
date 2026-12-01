"""Critérios de aceite executáveis, sempre pela borda (localhost:8000) e conferidos no /admin/calls.

O número máximo de tentativas por destino declarado no README é 3 (1 + 2 retries) para 500/429,
e 1 para timeout.
"""

import time

import pytest

from acc import EDGE, GATEWAY, MASTER_KEY, TICKET, calls, http, report, reset, sse

LARGE_DOWN = ({"provider": "openai", "model": "gpt-fake-large", "mode": "error_500"},
              {"provider": "anthropic", "model": "claude-fake-large", "mode": "error_500"})
ALL_DOWN = ({"provider": "openai", "mode": "error_500"}, {"provider": "anthropic", "mode": "error_500"})
MAX_ATTEMPTS = 3


def models(entries):
    return [(c["model"], c["status"]) for c in entries]


# ---------- fluxos no modo normal ----------

def test_f1_resultado_completo_em_ate_3s():
    reset()
    status, _, body, elapsed = http("POST", f"{EDGE}/tickets/classification", TICKET)
    assert status == 200 and body["category"] == "product_defect"
    assert elapsed <= 3


def test_f2_primeiro_trecho_em_ate_1_5s_e_antes_da_metade():
    reset()
    status, ctype, events, first, total = sse("/tickets/reply-suggestion", TICKET)
    assert status == 200 and ctype.startswith("text/event-stream")
    assert first <= 1.5 and first < total / 2
    assert events[-1][0] == "end"


def test_f3_aceita_em_ate_1s_e_cobre_5000_tickets():
    reset()
    accepted, final, _ = report({"start": "2026-08-01", "end": "2026-08-31"})
    status, headers, _, elapsed = accepted
    assert status == 202 and elapsed <= 1
    assert headers["Location"] and headers["Retry-After"]
    assert final[0] == 200 and final[2]["total_tickets"] == 5000
    topics_calls = [c for c in calls() if c["task"] == "topics"]
    assert len(topics_calls) == 34 and all(c["status"] == 200 for c in topics_calls)


# ---------- fallback técnico: primário em error_500 ----------

@pytest.mark.parametrize("route, primary, alternative", [
    ("/tickets/classification", "gpt-fake-large", "claude-fake-large"),
    ("/tickets/extraction", "gpt-fake-large", "claude-fake-large"),
])
def test_primario_em_500_responde_pelo_equivalente_do_outro_provider(route, primary, alternative):
    provider = "openai" if primary.startswith("gpt") else "anthropic"
    reset({"provider": provider, "model": primary, "mode": "error_500"})
    status, _, _, elapsed = http("POST", f"{EDGE}{route}", TICKET)
    assert status == 200 and elapsed <= 15
    seen = models(calls())
    assert seen[:-1] == [(primary, 500)] * len(seen[:-1]) and 1 <= len(seen[:-1]) <= MAX_ATTEMPTS
    assert seen[-1] == (alternative, 200)


def test_f2_primario_em_500_faz_stream_pelo_outro_provider():
    reset({"provider": "anthropic", "model": "claude-fake-large", "mode": "error_500"})
    status, _, events, _, _ = sse("/tickets/reply-suggestion", TICKET)
    assert status == 200 and events[-1][0] == "end"
    seen = models(calls())
    assert seen == [("claude-fake-large", 500)] * MAX_ATTEMPTS + [("gpt-fake-large", 200)]


def test_f3_primario_em_500_conclui_pelo_outro_provider():
    reset({"provider": "anthropic", "model": "claude-fake-large", "mode": "error_500"})
    _, final, _ = report({"start": "2026-08-01", "end": "2026-08-01"})
    assert final[0] == 200 and final[2]["total_tickets"] == 137
    assert models(calls())[-1] == ("gpt-fake-large", 200)


# ---------- sem nenhum modelo large: tabela de fallback do README ----------

def test_sem_large_f1_responde_com_mini():
    reset(*LARGE_DOWN)
    status, _, body, elapsed = http("POST", f"{EDGE}/tickets/classification", TICKET)
    assert status == 200 and body == {"ticket_id": "TK-00042", "category": "product_defect", "priority": "high"}
    assert elapsed <= 15 and models(calls())[-1] == ("gpt-fake-mini", 200)


def test_sem_large_f2_faz_stream_com_mini():
    reset(*LARGE_DOWN)
    status, _, events, _, _ = sse("/tickets/reply-suggestion", TICKET)
    assert status == 200 and events[-1][0] == "end"
    assert models(calls())[-1] == ("gpt-fake-mini", 200)


def test_sem_large_f3_conclui_com_mini():
    reset(*LARGE_DOWN)
    _, final, _ = report({"start": "2026-08-01", "end": "2026-08-01"})
    assert final[0] == 200 and final[2]["total_tickets"] == 137
    assert models(calls())[-1] == ("gpt-fake-mini", 200)


def test_sem_large_f4_falha_explicitamente_sem_chamar_mini():
    reset(*LARGE_DOWN)
    status, _, body, elapsed = http("POST", f"{EDGE}/tickets/extraction", TICKET)
    assert status == 503 and "Extração indisponível" in body["detail"]
    assert elapsed <= 15
    assert all(model != "gpt-fake-mini" for model, _ in models(calls()))


# ---------- falhas extremas ----------

def test_f3_com_providers_fora_chega_a_failed_com_motivo_em_60s():
    reset(*ALL_DOWN)
    _, final, elapsed = report({"start": "2026-08-01", "end": "2026-08-31"})
    status, _, body, _ = final
    assert status == 200 and body["state"] == "failed" and body["reason"]
    assert elapsed <= 60


def test_f1_com_primario_em_timeout_responde_em_15s():
    reset({"provider": "openai", "model": "gpt-fake-large", "mode": "timeout"})
    status, _, _, elapsed = http("POST", f"{EDGE}/tickets/classification", TICKET)
    assert status in (200, 503) and status != 504
    assert elapsed <= 15


def test_f1_com_providers_em_timeout_da_erro_explicito_em_15s():
    reset({"provider": "openai", "mode": "timeout"}, {"provider": "anthropic", "mode": "timeout"})
    status, _, body, elapsed = http("POST", f"{EDGE}/tickets/classification", TICKET)
    assert status == 503 and body["detail"]
    assert elapsed <= 15


def test_f2_erro_no_meio_do_stream_chega_como_evento_error():
    reset({"provider": "anthropic", "model": "claude-fake-large", "mode": "midstream_error"})
    status, ctype, events, first, _ = sse("/tickets/reply-suggestion", TICKET)
    assert status == 200 and ctype.startswith("text/event-stream")
    assert events[0][0] == "message"  # texto chegou antes do erro
    assert events[-1] == ("error", {"ticket_id": "TK-00042", "message": "A geração foi interrompida"})


# ---------- governança ----------

def gateway_call(key):
    return http("POST", f"{GATEWAY}/v1/chat/completions", {
        "model": "classify-ticket",
        "messages": [{"role": "user", "content": "TASK: classify\nMeu pedido não chegou"}]},
        headers={"Authorization": f"Bearer {key}"})


def test_orcamento_estourado_e_recusado_sem_chegar_ao_provider():
    http("POST", f"{GATEWAY}/key/update", {"key": "sk-demo-budget-0001", "spend": 0},
         headers={"Authorization": f"Bearer {MASTER_KEY}"})
    reset()
    assert gateway_call("sk-demo-budget-0001")[0] == 200
    status, _, body, _ = gateway_call("sk-demo-budget-0001")
    assert status == 429 and body["error"]["type"] == "budget_exceeded"
    assert len(calls()) == 1


def test_limite_de_requisicoes_e_recusado_sem_chegar_ao_provider():
    time.sleep(61 - time.time() % 60)  # começa numa janela de minuto nova
    reset()
    assert [gateway_call("sk-demo-rpm-0001")[0] for _ in range(2)] == [200, 200]
    status, _, body, _ = gateway_call("sk-demo-rpm-0001")
    assert status == 429 and "Rate limit" in body["error"]["message"]
    assert len(calls()) == 2
