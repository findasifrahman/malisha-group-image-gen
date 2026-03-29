from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.deps import get_db
from app.models import GenerationJob

router = APIRouter(prefix="/generation")


@router.get("/jobs")
async def list_jobs(user_id: str, session: AsyncSession = Depends(get_db)):
    stmt = select(GenerationJob).where(GenerationJob.user_id == UUID(user_id)).order_by(desc(GenerationJob.created_at))
    return list((await session.exec(stmt)).scalars().all())


@router.get("/jobs/{job_id}")
async def get_job(job_id: str, session: AsyncSession = Depends(get_db)):
    job = (await session.exec(select(GenerationJob).where(GenerationJob.id == UUID(job_id)))).scalars().first()
    if job is None:
        raise HTTPException(status_code=404, detail="Generation job not found")
    return job


@router.post("/jobs/{job_id}/retry")
async def retry_job(job_id: str, session: AsyncSession = Depends(get_db)):
    job = (await session.exec(select(GenerationJob).where(GenerationJob.id == UUID(job_id)))).scalars().first()
    if job is None:
        raise HTTPException(status_code=404, detail="Generation job not found")
    job.status = "queued"  # type: ignore[assignment]
    session.add(job)
    await session.commit()
    await session.refresh(job)
    return job
