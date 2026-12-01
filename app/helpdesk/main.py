"""Ponto de composição: lê o ambiente, monta os adaptadores, injeta nas features e expõe a API HTTP.

É o único módulo que importa `adapters.*`. O modo de execução de cada feature segue o ADR 0004:
F1 e F4 síncronas com timeout explícito, F2 em streaming (SSE) e F3 assíncrona (Asynchronous
Request-Reply: 202 + Location, status com 303 para o resultado).
"""

import json
import os
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse

from .adapters.gateway_client import GatewayClient, GatewayUnavailable
from .adapters.ticket_file import TicketFile
from .classification import Classifier, InvalidClassification
from .extraction import InvalidOrderNumber, OrderExtractor
from .jobs import JobRegistry
from .report import InvalidPeriod, TopicsReporter
from .schemas import Classification, OrderData, PeriodInput, TicketInput, TopicsReport
from .suggestion import ReplySuggester

# Capacidades lógicas do AI Gateway, uma por feature (o modelo físico é decidido no gateway).
CLASSIFY_CAPABILITY = "classify-ticket"
SUGGESTION_CAPABILITY = "draft-reply"
REPORT_CAPABILITY = "summarize-topics"
EXTRACTION_CAPABILITY = "extract-order"

# Timeout de cada chamada ao gateway, do ponto de vista da aplicação (ADR 0008). Cobre os retries e
# fallbacks que acontecem dentro do gateway e fica abaixo dos 15 s exigidos para as síncronas e
# dos 30 s de paciência da borda. Em streaming, vale até o primeiro trecho e entre trechos.
TIMEOUTS = {
    CLASSIFY_CAPABILITY: 12.0,
    EXTRACTION_CAPABILITY: 12.0,
    SUGGESTION_CAPABILITY: 12.0,
    REPORT_CAPABILITY: 50.0,
}

MAX_OUTPUT_TOKENS = 2000
TICKETS_PER_CALL = 150
REPORT_CONCURRENCY = 34      # os 34 lotes do mês de uma vez: ~10 s no normal, ~27 s com o primário em timeout
REPORT_DEADLINE_SECONDS = 55  # uma tarefa que não termina chega a failed em menos de 60 s
REPORT_RETRY_AFTER = "5"


@dataclass(frozen=True)
class Settings:
    """O que vem do ambiente: endereço e chave do gateway e o caminho do arquivo de tickets."""

    gateway_url: str
    gateway_api_key: str
    tickets_file: str

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            gateway_url=os.environ["GATEWAY_URL"],
            gateway_api_key=os.environ["GATEWAY_API_KEY"],
            tickets_file=os.environ.get("TICKETS_FILE", "/data/tickets.jsonl"),
        )


def describe_report_error(error: Exception) -> str:
    """Motivo legível para uma tarefa de relatório que falhou."""
    while isinstance(error, ExceptionGroup):  # o TaskGroup agrupa a falha do lote
        error = error.exceptions[0]
    if isinstance(error, GatewayUnavailable):
        return f"Serviço de IA indisponível para o relatório: {error}"
    return f"Falha ao gerar o relatório: {error}"


settings = Settings.from_env()
gateway = GatewayClient(settings.gateway_url, settings.gateway_api_key, MAX_OUTPUT_TOKENS, TIMEOUTS)
tickets = TicketFile(settings.tickets_file)

classifier = Classifier(gateway, CLASSIFY_CAPABILITY)
suggester = ReplySuggester(gateway, SUGGESTION_CAPABILITY)
extractor = OrderExtractor(gateway, EXTRACTION_CAPABILITY)
reporter = TopicsReporter(gateway, REPORT_CAPABILITY, tickets, TICKETS_PER_CALL, REPORT_CONCURRENCY)
report_jobs = JobRegistry(REPORT_DEADLINE_SECONDS, describe_report_error)

app = FastAPI(title="Helpdesk")


# Tradução dos erros de domínio e de infraestrutura para HTTP.
@app.exception_handler(InvalidClassification)
@app.exception_handler(InvalidOrderNumber)
def invalid_model_output(request: Request, error: Exception):
    return JSONResponse(status_code=502, content={"detail": str(error)})


@app.exception_handler(InvalidPeriod)
def invalid_period(request: Request, error: InvalidPeriod):
    return JSONResponse(status_code=422, content={"detail": str(error)})


@app.exception_handler(GatewayUnavailable)
def gateway_unavailable(request: Request, error: GatewayUnavailable):
    return JSONResponse(status_code=503, content={"detail": "Serviço de IA indisponível"})


@app.get("/health")
def health():
    return {"status": "ok"}


# F1: síncrona. O cliente espera na tela e a resposta (~1,1 s) cabe no orçamento de 3 s.
@app.post("/tickets/classification")
async def classify_ticket(ticket: TicketInput) -> Classification:
    return await classifier.classify(ticket)


# F2: streaming (SSE). O atendente lê enquanto o texto chega.
def sse(data: dict, event: str | None = None) -> str:
    head = f"event: {event}\n" if event else ""
    return f"{head}data: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.post("/tickets/reply-suggestion")
async def suggest_reply(ticket: TicketInput):
    pieces = suggester.stream(ticket)
    # Espera o primeiro trecho antes de responder: se o gateway falhar antes de gerar qualquer texto
    # (depois dos fallbacks), ainda dá para devolver um status HTTP de erro explícito.
    try:
        first = await anext(pieces, "")
    except GatewayUnavailable:
        return JSONResponse(status_code=503, content={"detail": "Serviço de IA indisponível"})

    async def events():
        try:
            if first:
                yield sse({"chunk": first})
            async for piece in pieces:
                yield sse({"chunk": piece})
        except GatewayUnavailable:
            # O 200 já foi enviado: o erro vai dentro do próprio stream, e o stream termina.
            yield sse({"ticket_id": ticket.ticket_id, "message": "A geração foi interrompida"}, event="error")
            return
        yield sse({"ticket_id": ticket.ticket_id}, event="end")

    # X-Accel-Buffering: no desliga o buffer da borda (nginx) para esta resposta.
    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# F4: síncrona, com falha explícita quando não há modelo confiável (sem fallback com modelo fraco).
@app.post("/tickets/extraction")
async def extract_order_data(ticket: TicketInput) -> OrderData:
    try:
        return await extractor.extract(ticket)
    except GatewayUnavailable:
        return JSONResponse(status_code=503, content={
            "detail": "Extração indisponível: nenhum modelo confiável respondeu. "
                      "Nada foi extraído; tente novamente mais tarde."})


# F3: assíncrona (Asynchronous Request-Reply). Ninguém espera olhando, e o mês inteiro não cabe
# nos 30 s da borda.
@app.post("/reports/topics", status_code=202)
async def request_topics_report(period: PeriodInput):
    selected = reporter.select(period)  # valida o período na hora: 422 continua síncrono
    job = report_jobs.submit(len(selected), lambda progress: reporter.topics(period, selected, progress))
    location = f"/reports/topics/status/{job.id}"
    return JSONResponse(status_code=202, content={"id": job.id, **job.status().model_dump(exclude_none=True)},
                        headers={"Location": location, "Retry-After": REPORT_RETRY_AFTER})


@app.get("/reports/topics/status/{job_id}")
async def topics_report_status(job_id: str):
    job = report_jobs.get(job_id)
    if job is None:
        return JSONResponse(status_code=404, content={"detail": "Relatório não encontrado"})
    if job.state == "done":
        return RedirectResponse(f"/reports/topics/{job.id}", status_code=303)
    headers = {"Retry-After": REPORT_RETRY_AFTER} if job.state in ("pending", "running") else {}
    return JSONResponse(status_code=200, content=job.status().model_dump(exclude_none=True), headers=headers)


@app.get("/reports/topics/{job_id}")
async def topics_report_result(job_id: str) -> TopicsReport:
    job = report_jobs.get(job_id)
    if job is None or job.state != "done":
        return JSONResponse(status_code=404, content={"detail": "Relatório não encontrado ou ainda não concluído"})
    return job.result
