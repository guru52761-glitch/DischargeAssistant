"""Pipeline worker. Polls pipeline_jobs and processes due documents.

Run:  python -m app.pipeline.worker
SQLite-safe claim (single process). For PostgreSQL the same query uses
`FOR UPDATE SKIP LOCKED` — see claim_next_job_pg below.
"""

from __future__ import annotations

import time

from sqlalchemy import select, text

from app.core.logging import configure_logging, get_logger
from app.db.models import PipelineJob
from app.db.session import SessionLocal, engine
from app.pipeline.orchestrator import process_document_job

logger = get_logger("worker")


def claim_next_job(db) -> PipelineJob | None:
    if engine.dialect.name == "postgresql":
        row = db.execute(
            text(
                "SELECT id FROM pipeline_jobs WHERE status='queued' AND run_after <= now() "
                "ORDER BY run_after LIMIT 1 FOR UPDATE SKIP LOCKED"
            )
        ).first()
        job_id = row[0] if row else None
        if job_id is None:
            return None
        job = db.get(PipelineJob, job_id)
    else:
        job = db.execute(
            select(PipelineJob)
            .where(PipelineJob.status == "queued")
            .order_by(PipelineJob.run_after)
            .limit(1)
        ).scalars().first()
    if job is None:
        return None
    job.status = "running"
    job.attempts += 1
    job.locked_by = "worker"
    db.commit()
    return job


def run_once() -> bool:
    db = SessionLocal()
    try:
        job = claim_next_job(db)
        if job is None:
            return False
        logger.info("worker.processing document_id=%s stage=%s", job.document_id, job.stage)
        process_document_job(job.document_id)
        job.status = "succeeded"
        db.commit()
        return True
    except Exception as exc:
        db.rollback()
        logger.error("worker.job_failed %s", type(exc).__name__)
        return True
    finally:
        db.close()


def main() -> None:  # pragma: no cover - long-running
    configure_logging("INFO")
    logger.info("worker.started")
    while True:
        did_work = run_once()
        if not did_work:
            time.sleep(2)


if __name__ == "__main__":  # pragma: no cover
    main()
