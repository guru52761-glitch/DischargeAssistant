from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import configure_logging, get_logger
from app.db.models.enums import JobStatus
from app.db.models.pipeline import PipelineJob
from app.db.session import SessionLocal
from app.pipeline.orchestrator import run_full_pipeline_for_document

logger = get_logger(__name__)
WORKER_ID = f"worker-{os.getpid()}"


def process_next_job(db: Session) -> bool:
    """Claim one queued pipeline job using SKIP LOCKED and execute it."""
    now = datetime.now(timezone.utc)
    stmt = (
        select(PipelineJob)
        .where(PipelineJob.status == JobStatus.QUEUED, PipelineJob.run_after <= now)
        .order_by(PipelineJob.created_at.asc())
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    job = db.scalar(stmt)
    if not job:
        return False

    job.status = JobStatus.RUNNING
    job.locked_at = now
    job.locked_by = WORKER_ID
    job.attempts += 1
    db.commit()

    try:
        run_full_pipeline_for_document(db, job.document_id)
        job.status = JobStatus.SUCCEEDED
        db.commit()
    except Exception as exc:
        job.status = JobStatus.FAILED if job.attempts >= 3 else JobStatus.QUEUED
        job.last_error = type(exc).__name__
        job.run_after = datetime.now(timezone.utc) + timedelta(seconds=30 * job.attempts)
        db.commit()
    return True


def main() -> None:
    configure_logging()
    logger.info("Pipeline worker started", extra={"extra_data": {"worker_id": WORKER_ID}})
    while True:
        with SessionLocal() as db:
            worked = process_next_job(db)
        if not worked:
            time.sleep(2.0)


if __name__ == "__main__":
    main()
