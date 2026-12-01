"""Adaptador que lê os tickets de um arquivo JSON Lines (um ticket por linha)."""

import json
from datetime import date, datetime

from ..ports import TicketSource
from ..schemas import Ticket


class TicketFile(TicketSource):
    def __init__(self, path: str) -> None:
        self._path = path

    def in_period(self, start: date, end: date) -> list[Ticket]:
        selected = []
        with open(self._path, encoding="utf-8") as file:
            for line in file:
                row = json.loads(line)
                day = datetime.fromisoformat(row["created_at"]).date()
                if start <= day <= end:
                    selected.append(Ticket.model_validate(row))
        return selected
