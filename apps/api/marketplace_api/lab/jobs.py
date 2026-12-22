"""Small benchmark runs started from the Framework Lab. A job runs the benchmark command line in a
subprocess, so the API process never loads a framework for it, and keeps the last lines of output.
Only one job runs at a time: the model server is shared with the copilot."""

from __future__ import annotations

import asyncio
import sys
import uuid
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

TAIL_LINES = 40


@dataclass
class Job:
    job_id: str
    split: str
    limit: int
    frameworks: list[str]
    repetitions: int
    started_by: str
    status: str = "running"
    started_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    finished_at: str | None = None
    exit_code: int | None = None
    tail: deque[str] = field(default_factory=lambda: deque(maxlen=TAIL_LINES))

    def public(self) -> dict[str, object]:
        return {
            "job_id": self.job_id,
            "status": self.status,
            "split": self.split,
            "limit": self.limit,
            "frameworks": self.frameworks,
            "repetitions": self.repetitions,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "exit_code": self.exit_code,
            "output": list(self.tail),
        }


Runner = Callable[[Job], Awaitable[int]]


async def subprocess_runner(job: Job) -> int:
    command = [
        sys.executable,
        "-m",
        "benchmark",
        "run",
        "--split",
        job.split,
        "--limit",
        str(job.limit),
        "--repetitions",
        str(job.repetitions),
        "--frameworks",
        *job.frameworks,
        "--temperatures",
        "0.0",
        "--skip-faults",
        "--skip-coldstart",
        "--no-report",
    ]
    process = await asyncio.create_subprocess_exec(
        *command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
    )
    assert process.stdout is not None  # noqa: S101
    async for line in process.stdout:
        job.tail.append(line.decode("utf-8", "replace").rstrip()[:300])
    return await process.wait()


class JobRegistry:
    def __init__(self, runner: Runner = subprocess_runner, keep: int = 20) -> None:
        self.runner = runner
        self.keep = keep
        self.jobs: dict[str, Job] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def running(self) -> Job | None:
        return next((j for j in self.jobs.values() if j.status == "running"), None)

    def start(self, job: Job) -> Job:
        self.jobs[job.job_id] = job
        for old in list(self.jobs)[: -self.keep]:
            self.jobs.pop(old, None)
        task = asyncio.create_task(self._run(job))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job

    async def _run(self, job: Job) -> None:
        try:
            job.exit_code = await self.runner(job)
            job.status = "finished" if job.exit_code == 0 else "failed"
        except Exception as exc:  # noqa: BLE001
            job.tail.append(f"{type(exc).__name__}: {str(exc)[:200]}")
            job.status = "failed"
        finally:
            job.finished_at = datetime.now(UTC).isoformat()

    def new_job(self, **kwargs: object) -> Job:
        return Job(job_id=uuid.uuid4().hex, **kwargs)  # type: ignore[arg-type]
