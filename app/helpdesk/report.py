import asyncio
import json
from collections.abc import Callable

from .ports import LLMGateway, TicketSource
from .schemas import PeriodInput, Ticket, Topic, TopicsReport


class InvalidPeriod(Exception):
    """O período pedido tem a data inicial depois da data final."""


class TopicsReporter:
    def __init__(self, gateway: LLMGateway, capability: str, tickets: TicketSource,
                 tickets_per_call: int, concurrency: int) -> None:
        self._gateway = gateway
        self._capability = capability
        self._tickets = tickets
        self._tickets_per_call = tickets_per_call
        self._concurrency = concurrency

    def validate(self, period: PeriodInput) -> None:
        if period.start > period.end:
            raise InvalidPeriod("A data inicial é posterior à data final")

    def select(self, period: PeriodInput) -> list[Ticket]:
        self.validate(period)
        return self._tickets.in_period(period.start, period.end)

    async def topics(self, period: PeriodInput, selected: list[Ticket],
                     on_progress: Callable[[int], None]) -> TopicsReport:
        # O mês inteiro não cabe numa chamada: divide em lotes e processa vários ao mesmo tempo,
        # até `concurrency` em paralelo. Se um lote falha (depois dos retries e fallbacks do gateway),
        # o TaskGroup cancela os outros: o relatório é tudo ou nada.
        batches = [selected[i:i + self._tickets_per_call]
                   for i in range(0, len(selected), self._tickets_per_call)]
        limit = asyncio.Semaphore(self._concurrency)
        done = 0

        async def run(batch: list[Ticket]) -> dict:
            nonlocal done
            async with limit:
                content = "\n".join(f"[{t.id}] {t.text}" for t in batch)
                answer = json.loads(await self._gateway.complete(self._capability, "topics", content))
            done += len(batch)
            on_progress(done)
            return answer

        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(run(batch)) for batch in batches]

        # A junção segue a ordem dos lotes (não a de chegada), para o resultado ser o mesmo da v1.
        totals: dict[str, dict] = {}
        for task in tasks:
            for item in task.result()["topics"]:
                current = totals.setdefault(item["topic"], {"count": 0, "examples": []})
                current["count"] += item["count"]
                current["examples"] = (current["examples"] + item["examples"])[:3]

        items = [Topic(topic=name, **data) for name, data in totals.items()]
        items.sort(key=lambda t: (-t.count, t.topic))
        return TopicsReport(start=period.start, end=period.end, total_tickets=len(selected), topics=items)
