"""Tarefas assíncronas em memória, no processo da aplicação (ADR 0010).

Cada tarefa roda como uma task do asyncio e tem prazo máximo: se não termina dentro dele, é
cancelada e marcada como failed, com o motivo. Nenhuma tarefa fica presa em running.
"""

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from .schemas import JobStatus

Work = Callable[[Callable[[int], None]], Awaitable[Any]]


class Job:
    def __init__(self, total: int) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.state = "pending"
        self.total = total
        self.done = 0
        self.result: Any = None
        self.reason: str | None = None

    def progress(self, done: int) -> None:
        self.done = done

    def status(self) -> JobStatus:
        return JobStatus(state=self.state, progress=f"{self.done}/{self.total}", reason=self.reason)


class JobRegistry:
    def __init__(self, deadline_seconds: float, describe_error: Callable[[Exception], str]) -> None:
        self._jobs: dict[str, Job] = {}
        self._tasks: set[asyncio.Task] = set()
        self._deadline = deadline_seconds
        self._describe_error = describe_error

    def submit(self, total: int, work: Work) -> Job:
        job = Job(total)
        self._jobs[job.id] = job
        task = asyncio.create_task(self._run(job, work))
        self._tasks.add(task)  # mantém referência até terminar
        task.add_done_callback(self._tasks.discard)
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    async def _run(self, job: Job, work: Work) -> None:
        job.state = "running"
        try:
            job.result = await asyncio.wait_for(work(job.progress), timeout=self._deadline)
            job.state = "done"
        except TimeoutError:
            job.state = "failed"
            job.reason = f"O relatório não terminou em {self._deadline:.0f} s e foi cancelado"
        except Exception as error:  # noqa: BLE001 - toda falha vira estado visível ao cliente
            job.state = "failed"
            job.reason = self._describe_error(error)
