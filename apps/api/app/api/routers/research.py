from __future__ import annotations

from uuid import UUID
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from redis.asyncio import Redis
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.deps import get_db
from app.core.config import get_settings
from app.core.queue import RedisQueue
from app.schemas.research import ResearchRunCreate
from app.services.generation import GenerationService
from app.services.research import ResearchService

router = APIRouter(prefix="/research")


def _queue() -> RedisQueue:
    settings = get_settings()
    return RedisQueue(Redis.from_url(settings.redis_url))


def _now() -> datetime:
    return datetime.now(timezone.utc)


@router.post("/run")
async def run_research(payload: ResearchRunCreate, session: AsyncSession = Depends(get_db)):
    run = await ResearchService.create_run(
        session,
        user_id=UUID(payload.user_id),
        brand_id=UUID(payload.brand_id) if payload.brand_id else None,
        conversation_id=UUID(payload.conversation_id) if payload.conversation_id else None,
        query_text=payload.query_text,
    )
    cache_key = ResearchService.build_cache_key(
        user_id=UUID(payload.user_id),
        brand_id=UUID(payload.brand_id) if payload.brand_id else None,
        query_text=payload.query_text,
    )
    cached = await ResearchService.get_cache(session, cache_key=cache_key)
    if cached and cached.expires_at > _now() and not payload.force_refresh:
        await ResearchService.complete_run(
            session,
            run_id=run.id,
            result_summary=str(cached.payload_json.get("summary") or ""),
            result_json=cached.payload_json,
            sources_json={"sources": cached.payload_json.get("sources", [])},
            query_plan_json=cached.payload_json.get("query_plan", {}),
            cache_key=cache_key,
        )
        return {"run": await ResearchService.get_run(session, run_id=run.id), "job": None, "cached": True}

    job = await GenerationService.create_job(
        session,
        _queue(),
        user_id=UUID(payload.user_id),
        brand_id=UUID(payload.brand_id) if payload.brand_id else None,
        conversation_id=UUID(payload.conversation_id) if payload.conversation_id else None,
        artifact_id=None,
        job_type="research",
        input_json={
            "run_id": str(run.id),
            "query_text": payload.query_text,
            "force_refresh": payload.force_refresh,
        },
    )
    return {"run": run, "job": job, "cached": False}


@router.get("/runs")
async def list_runs(user_id: str, session: AsyncSession = Depends(get_db)):
    return await ResearchService.list_runs(session, user_id=UUID(user_id))


@router.get("/runs/{run_id}")
async def get_run(run_id: str, session: AsyncSession = Depends(get_db)):
    run = await ResearchService.get_run(session, run_id=UUID(run_id))
    if run is None:
        raise HTTPException(status_code=404, detail="Research run not found")
    return run


@router.get("/runs/{run_id}/sources")
async def list_sources(run_id: str, session: AsyncSession = Depends(get_db)):
    sources = await ResearchService.list_sources(session, run_id=UUID(run_id))
    return sources
