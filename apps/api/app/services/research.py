from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import desc, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models import ResearchCache, ResearchRun, ResearchSource, ResearchStatus


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_query(value: str) -> str:
    return " ".join((value or "").split()).strip().lower()


def _sha256(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class ResearchService:
    @staticmethod
    async def create_run(
        session: AsyncSession,
        *,
        user_id: UUID,
        brand_id: UUID | None,
        conversation_id: UUID | None,
        query_text: str,
    ) -> ResearchRun:
        run = ResearchRun(
            user_id=user_id,
            brand_id=brand_id,
            conversation_id=conversation_id,
            query_text=query_text,
            query_plan_json={},
            status=ResearchStatus.queued,
            result_json={},
        )
        session.add(run)
        await session.commit()
        await session.refresh(run)
        return run

    @staticmethod
    async def list_runs(session: AsyncSession, *, user_id: UUID) -> list[ResearchRun]:
        stmt = select(ResearchRun).where(ResearchRun.user_id == user_id).order_by(desc(ResearchRun.created_at))
        return list((await session.exec(stmt)).scalars().all())

    @staticmethod
    async def get_run(session: AsyncSession, *, run_id: UUID) -> ResearchRun | None:
        return (await session.exec(select(ResearchRun).where(ResearchRun.id == run_id))).scalars().first()

    @staticmethod
    async def list_sources(session: AsyncSession, *, run_id: UUID) -> list[ResearchSource]:
        stmt = select(ResearchSource).where(ResearchSource.research_run_id == run_id).order_by(
            ResearchSource.source_rank, ResearchSource.created_at
        )
        return list((await session.exec(stmt)).scalars().all())

    @staticmethod
    async def mark_running(session: AsyncSession, *, run_id: UUID) -> ResearchRun | None:
        run = await ResearchService.get_run(session, run_id=run_id)
        if run is None:
            return None
        run.status = ResearchStatus.running
        run.updated_at = _now()
        session.add(run)
        await session.commit()
        await session.refresh(run)
        return run

    @staticmethod
    async def complete_run(
        session: AsyncSession,
        *,
        run_id: UUID,
        result_summary: str,
        result_json: dict | None = None,
        sources_json: dict | None = None,
        query_plan_json: dict | None = None,
        cache_key: str | None = None,
    ) -> ResearchRun | None:
        run = await ResearchService.get_run(session, run_id=run_id)
        if run is None:
            return None
        run.status = ResearchStatus.completed
        run.result_summary = result_summary
        if result_json is not None:
            run.result_json = result_json
        if sources_json is not None:
            run.sources_json = sources_json
        if query_plan_json is not None:
            run.query_plan_json = query_plan_json
        if cache_key is not None:
            run.cache_key = cache_key
        run.updated_at = _now()
        session.add(run)
        await session.commit()
        await session.refresh(run)
        return run

    @staticmethod
    async def fail_run(session: AsyncSession, *, run_id: UUID, error_message: str) -> ResearchRun | None:
        run = await ResearchService.get_run(session, run_id=run_id)
        if run is None:
            return None
        run.status = ResearchStatus.failed
        run.result_summary = error_message
        run.updated_at = _now()
        session.add(run)
        await session.commit()
        await session.refresh(run)
        return run

    @staticmethod
    def build_cache_key(*, user_id: UUID, brand_id: UUID | None, query_text: str) -> str:
        return _sha256(
            {
                "user_id": str(user_id),
                "brand_id": str(brand_id) if brand_id else None,
                "query_text": _normalize_query(query_text),
            }
        )

    @staticmethod
    async def get_cache(session: AsyncSession, *, cache_key: str) -> ResearchCache | None:
        return (await session.exec(select(ResearchCache).where(ResearchCache.cache_key == cache_key))).scalars().first()

    @staticmethod
    async def upsert_cache(
        session: AsyncSession,
        *,
        cache_key: str,
        user_id: UUID,
        brand_id: UUID | None,
        conversation_id: UUID | None,
        query_text: str,
        payload_json: dict,
        ttl_seconds: int,
        source_count: int,
    ) -> ResearchCache:
        existing = await ResearchService.get_cache(session, cache_key=cache_key)
        expires_at = _now() + timedelta(seconds=ttl_seconds)
        if existing is None:
            cache = ResearchCache(
                cache_key=cache_key,
                user_id=user_id,
                brand_id=brand_id,
                conversation_id=conversation_id,
                query_text=query_text,
                payload_json=payload_json,
                source_count=source_count,
                expires_at=expires_at,
            )
            session.add(cache)
            await session.commit()
            await session.refresh(cache)
            return cache
        existing.user_id = user_id
        existing.brand_id = brand_id
        existing.conversation_id = conversation_id
        existing.query_text = query_text
        existing.payload_json = payload_json
        existing.source_count = source_count
        existing.expires_at = expires_at
        existing.updated_at = _now()
        session.add(existing)
        await session.commit()
        await session.refresh(existing)
        return existing

    @staticmethod
    async def record_sources(session: AsyncSession, *, run_id: UUID, source_rows: list[dict]) -> list[ResearchSource]:
        items: list[ResearchSource] = []
        for index, row in enumerate(source_rows):
            item = ResearchSource(
                research_run_id=run_id,
                query_text=row.get("query", ""),
                source_url=row.get("url", ""),
                source_title=row.get("title"),
                source_rank=index + 1,
                content_hash=row.get("content_hash"),
                excerpt_text=row.get("excerpt"),
                cleaned_text=row.get("cleaned_text"),
                metadata_json={k: v for k, v in row.items() if k not in {"query", "url", "title", "content_hash", "excerpt", "cleaned_text"}},
            )
            session.add(item)
            items.append(item)
        await session.commit()
        for item in items:
            await session.refresh(item)
        return items
