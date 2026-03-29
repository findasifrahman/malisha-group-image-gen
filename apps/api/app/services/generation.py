from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.queue import QueueMessage, RedisQueue
from app.models import Artifact, ArtifactStatus, GenerationJob, JobStatus


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _naive_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


class GenerationService:
    @staticmethod
    async def create_job(
        session: AsyncSession,
        queue: RedisQueue,
        *,
        user_id: UUID,
        brand_id: UUID | None,
        conversation_id: UUID | None,
        artifact_id: UUID | None,
        job_type: str,
        input_json: dict,
        priority: int = 100,
    ) -> GenerationJob:
        job = GenerationJob(
            user_id=user_id,
            brand_id=brand_id,
            conversation_id=conversation_id,
            artifact_id=artifact_id,
            job_type=job_type,
            priority=priority,
            status=JobStatus.queued,
            input_json=input_json,
            output_json={},
        )
        session.add(job)
        await session.commit()
        await session.refresh(job)
        if artifact_id is not None:
            artifact = await session.get(Artifact, artifact_id)
            if artifact is not None:
                artifact.status = ArtifactStatus.generating
                artifact.updated_at = _now()
                session.add(artifact)
                await session.commit()
        await queue.enqueue("generation", QueueMessage(job_type=job_type, payload={"job_id": str(job.id)}))
        return job

    @staticmethod
    async def mark_running(session: AsyncSession, *, job: GenerationJob) -> GenerationJob:
        job.status = JobStatus.running
        job.started_at = _naive_utc(_now())
        job.updated_at = _now()
        session.add(job)
        await session.commit()
        await session.refresh(job)
        return job

    @staticmethod
    async def mark_succeeded(session: AsyncSession, *, job: GenerationJob, output_json: dict) -> GenerationJob:
        job.status = JobStatus.succeeded
        job.output_json = output_json
        job.finished_at = _naive_utc(_now())
        job.updated_at = _now()
        session.add(job)
        await session.commit()
        await session.refresh(job)
        return job

    @staticmethod
    async def mark_failed(session: AsyncSession, *, job: GenerationJob, error_message: str, retry: bool) -> GenerationJob:
        job.attempt_count += 1
        job.status = JobStatus.retrying if retry else JobStatus.failed
        job.error_message = error_message
        job.finished_at = _naive_utc(_now()) if not retry else _naive_utc(job.finished_at)
        job.updated_at = _now()
        session.add(job)
        await session.commit()
        await session.refresh(job)
        return job
