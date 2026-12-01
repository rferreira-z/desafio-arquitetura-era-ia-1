from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from . import config, extraction, report, suggestion
from .adapters.gateway_client import GatewayClient
from .classification import Classifier
from .ports import ModelOutputError
from .schemas import (Classification, OrderData, PeriodInput, ReplySuggestion, TicketInput,
                      TopicsReport)

app = FastAPI(title="Helpdesk")

# Ponto de composição: monta o adaptador do gateway e injeta nas features.
gateway = GatewayClient()
classifier = Classifier(gateway, config.CLASSIFY_CAPABILITY)


@app.exception_handler(ModelOutputError)
def model_output_error(request: Request, error: ModelOutputError):
    return JSONResponse(status_code=502, content={"detail": str(error)})


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/tickets/classification")
def classify_ticket(ticket: TicketInput) -> Classification:
    return classifier.classify(ticket)


@app.post("/tickets/reply-suggestion")
def suggest_reply(ticket: TicketInput) -> ReplySuggestion:
    return suggestion.suggest(ticket)


@app.post("/tickets/extraction")
def extract_order_data(ticket: TicketInput) -> OrderData:
    return extraction.extract(ticket)


@app.post("/reports/topics")
def topics_report(period: PeriodInput) -> TopicsReport:
    return report.topics(period)
