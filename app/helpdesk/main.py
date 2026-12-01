"""Ponto de composição: lê o ambiente, monta os adaptadores, injeta nas features e traduz erros para HTTP.

É o único módulo que importa `adapters.*`.
"""

import os
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .adapters.gateway_client import GatewayClient, GatewayUnavailable
from .adapters.ticket_file import TicketFile
from .classification import Classifier, InvalidClassification
from .extraction import InvalidOrderNumber, OrderExtractor
from .report import InvalidPeriod, TopicsReporter
from .schemas import (Classification, OrderData, PeriodInput, ReplySuggestion, TicketInput,
                      TopicsReport)
from .suggestion import ReplySuggester

# Capacidades lógicas do AI Gateway, uma por feature (o modelo físico é decidido no gateway).
CLASSIFY_CAPABILITY = "classify-ticket"
SUGGESTION_CAPABILITY = "draft-reply"
REPORT_CAPABILITY = "summarize-topics"
EXTRACTION_CAPABILITY = "extract-order"

MAX_OUTPUT_TOKENS = 2000
TICKETS_PER_CALL = 150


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


settings = Settings.from_env()
gateway = GatewayClient(settings.gateway_url, settings.gateway_api_key, MAX_OUTPUT_TOKENS)
tickets = TicketFile(settings.tickets_file)

classifier = Classifier(gateway, CLASSIFY_CAPABILITY)
suggester = ReplySuggester(gateway, SUGGESTION_CAPABILITY)
extractor = OrderExtractor(gateway, EXTRACTION_CAPABILITY)
reporter = TopicsReporter(gateway, REPORT_CAPABILITY, tickets, TICKETS_PER_CALL)

app = FastAPI(title="Helpdesk")


# Tradução dos erros de domínio e de infraestrutura para o mesmo status e mensagem da v1.
@app.exception_handler(InvalidClassification)
@app.exception_handler(InvalidOrderNumber)
def invalid_model_output(request: Request, error: Exception):
    return JSONResponse(status_code=502, content={"detail": str(error)})


@app.exception_handler(InvalidPeriod)
def invalid_period(request: Request, error: InvalidPeriod):
    return JSONResponse(status_code=422, content={"detail": str(error)})


@app.exception_handler(GatewayUnavailable)
def gateway_unavailable(request: Request, error: GatewayUnavailable):
    return JSONResponse(status_code=502, content={"detail": "Serviço de IA indisponível"})


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/tickets/classification")
def classify_ticket(ticket: TicketInput) -> Classification:
    return classifier.classify(ticket)


@app.post("/tickets/reply-suggestion")
def suggest_reply(ticket: TicketInput) -> ReplySuggestion:
    return suggester.suggest(ticket)


@app.post("/tickets/extraction")
def extract_order_data(ticket: TicketInput) -> OrderData:
    return extractor.extract(ticket)


@app.post("/reports/topics")
def topics_report(period: PeriodInput) -> TopicsReport:
    return reporter.topics(period)
