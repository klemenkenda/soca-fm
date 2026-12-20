"""What operators see: the scheduler, a job's log, the loader."""

from __future__ import annotations

import datetime as dt
from typing import Any

from pydantic import Field

from .common import Model


class OpsAlerts(Model):
    open: list[dict[str, Any]] = Field(description="Open problems: key, level, title, text, since, job, mailed.")
    mail_error: Any = None


class OpsJobs(Model):
    """The supervisor's own record, as it wrote it. Its times are seconds since 1970 (UTC)."""

    age_s: float | None = Field(None, description="Seconds since the supervisor last wrote; null: never.")
    now: float
    host: str | None = None
    role: str | None = None
    started: float | None = None
    boot: float | None = None
    free_gb: float | None = None
    services: dict[str, Any] | None = Field(None, description="What is scheduled, by job name.")
    jobs: dict[str, Any] | None = Field(None, description="The state of each job, by name.")
    downloads: dict[str, Any] | None = Field(None, description="One-off downloads, by command.")
    peer: Any = Field(None, description="What is known of the other machine.")
    alerts: OpsAlerts
    runs: dict[str, list[list[Any]]] = Field(
        description="Per job its last runs, oldest first: started, finished, exit code, errors, writes, rows."
    )
    solved: list[dict[str, Any]] = Field(description="Problems that closed lately, the newest first.")


class OpsLog(Model):
    job: str
    lines: list[str] = Field(description="The end of the job's log, credentials blanked.")


class IngestSource(Model):
    source: str
    last_loaded: dt.datetime | None = None
    files: int = Field(description="Files finished in the last 24 hours.")
    rows_loaded: int = Field(description="Rows loaded from them.")
    failed: int = Field(description="Of those files, the ones that failed.")


class IngestFile(Model):
    file_id: int
    path: str = Field(description="Relative to the data directory.")
    source: str
    bytes: int | None = None
    mtime: dt.datetime | None = None
    rows_read: int | None = None
    rows_loaded: int | None = None
    series_new: int | None = None
    first_ts: dt.datetime | None = None
    last_ts: dt.datetime | None = None
    status: str = Field(examples=["loaded"])
    error: str | None = None
    host: str | None = None
    loaded_at: dt.datetime


class OpsIngest(Model):
    last_loaded: dt.datetime | None = Field(None, description="When the loader last finished a file.")
    loader_lag_s: float | None = Field(None, description="Seconds since then.")
    sources: list[IngestSource]
    files: list[IngestFile] = Field(description="The files finished last, the newest first.")
