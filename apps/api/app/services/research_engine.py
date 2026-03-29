from __future__ import annotations

import asyncio
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import desc, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_settings
from app.models import Brand, ResearchCache, ResearchRun, ResearchSource, ResearchStatus
from app.providers.base import LLMProvider
from app.services.providers import ProviderService
from app.schemas.research import ResearchCitationItem, ResearchOutput, ResearchQueryPlan, ResearchSourceItem
from app.services.research import ResearchService
from app.services.search import DuckDuckGoSearchProvider, PageFetcher, SearchResult, search_fallback_queries


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _sha256(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _normalize_topic(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip()).lower()


@dataclass(slots=True)
class ResearchArtifacts:
    query_plan: ResearchQueryPlan
    sources: list[ResearchSourceItem]
    citations: list[ResearchCitationItem]
    summary: str
    article: str
    speech: str


class ResearchEngine:
    def __init__(self, provider: ProviderService | None = None) -> None:
        self.provider = provider or ProviderService()
        self.search_provider = DuckDuckGoSearchProvider()
        self.fetcher = PageFetcher()
        self.cleaner = None

    async def execute(
        self,
        session: AsyncSession,
        *,
        run_id: UUID,
        force_refresh: bool = False,
    ) -> ResearchRun:
        run = await ResearchService.get_run(session, run_id=run_id)
        if run is None:
            raise ValueError(f"research run not found: {run_id}")

        settings = get_settings()
        cache_key = ResearchService.build_cache_key(
            user_id=run.user_id,
            brand_id=run.brand_id,
            query_text=run.query_text,
        )
        run.cache_key = cache_key
        session.add(run)
        await session.commit()
        await session.refresh(run)

        if not force_refresh:
            cached = await ResearchService.get_cache(session, cache_key=cache_key)
            if cached and cached.expires_at > _now():
                payload = cached.payload_json or {}
                cached_sources = payload.get("sources", []) or []
                if cached_sources:
                    await ResearchService.record_sources(session, run_id=run.id, source_rows=cached_sources)
                return await ResearchService.complete_run(
                    session,
                    run_id=run.id,
                    result_summary=str(payload.get("summary") or ""),
                    result_json=payload,
                    sources_json={"sources": payload.get("sources", [])},
                    query_plan_json=payload.get("query_plan", {}),
                    cache_key=cache_key,
                )

        await ResearchService.mark_running(session, run_id=run.id)
        query_plan = await self._build_query_plan(run.query_text, run.brand_id, force_refresh=force_refresh)
        artifacts = await self._gather_artifacts(
            run.query_text,
            query_plan,
            brand_id=run.brand_id,
        )
        payload = ResearchOutput(
            topic=run.query_text,
            query_plan=query_plan,
            summary=artifacts.summary,
            article=artifacts.article,
            speech=artifacts.speech,
            citations=artifacts.citations,
            sources=artifacts.sources,
            cache_key=cache_key,
        )

        source_rows = []
        for item in artifacts.sources:
            source_rows.append(
                {
                    "query": item.query,
                    "url": item.url,
                    "title": item.title,
                    "snippet": item.snippet,
                    "content_hash": item.content_hash,
                    "excerpt": item.excerpt,
                    "cleaned_text": item.cleaned_text,
                    "retrieved_at": item.retrieved_at,
                }
            )

        await ResearchService.record_sources(session, run_id=run.id, source_rows=source_rows)
        result_json = payload.model_dump(mode="json")
        await ResearchService.complete_run(
            session,
            run_id=run.id,
            result_summary=artifacts.summary,
            result_json=result_json,
            sources_json={"sources": source_rows},
            query_plan_json=query_plan.model_dump(mode="json"),
            cache_key=cache_key,
        )
        await ResearchService.upsert_cache(
            session,
            cache_key=cache_key,
            user_id=run.user_id,
            brand_id=run.brand_id,
            conversation_id=run.conversation_id,
            query_text=run.query_text,
            payload_json=result_json,
            ttl_seconds=settings.research_cache_ttl_seconds,
            source_count=len(source_rows),
        )
        updated = await ResearchService.get_run(session, run_id=run.id)
        if updated is None:
            raise ValueError(f"research run missing after completion: {run.id}")
        return updated

    async def _build_query_plan(self, query_text: str, brand_id: UUID | None, *, force_refresh: bool) -> ResearchQueryPlan:
        topic = query_text.strip()
        schema = {"job_type": "research_query_plan", "brand_id": str(brand_id) if brand_id else None}
        try:
            raw = await self.provider.generate_structured_json(
                system="You generate concise search queries for research.",
                user=topic,
                schema=schema,
            )
            plan = ResearchQueryPlan.model_validate(raw)
            if not plan.queries:
                raise ValueError("empty query plan")
            plan.max_results_per_query = max(1, min(plan.max_results_per_query, get_settings().research_max_results_per_query))
            plan.queries = plan.queries[: get_settings().research_max_queries]
            return plan
        except Exception:
            return ResearchQueryPlan(
                topic=topic,
                queries=search_fallback_queries(topic, max_queries=get_settings().research_max_queries),
                max_results_per_query=get_settings().research_max_results_per_query,
                focus="fact-based marketing research",
            )

    async def _gather_artifacts(
        self,
        topic: str,
        query_plan: ResearchQueryPlan,
        *,
        brand_id: UUID | None,
    ) -> ResearchArtifacts:
        results = await self._search(topic, query_plan)
        cleaned_sources = await self._fetch_and_clean(results)
        citations = self._build_citations(cleaned_sources)
        summary = self._summarize(topic, cleaned_sources, citations, query_plan)
        article = self._build_article(topic, summary, cleaned_sources, citations, query_plan)
        speech = self._build_speech(topic, summary, cleaned_sources, citations, query_plan)
        return ResearchArtifacts(
            query_plan=query_plan,
            sources=cleaned_sources,
            citations=citations,
            summary=summary,
            article=article,
            speech=speech,
        )

    async def _search(self, topic: str, query_plan: ResearchQueryPlan) -> list[SearchResult]:
        queries = query_plan.queries or search_fallback_queries(topic, max_queries=get_settings().research_max_queries)
        gathered: list[SearchResult] = []
        for query in queries[: get_settings().research_max_queries]:
            try:
                results = await asyncio.wait_for(
                    self.search_provider.search(query, max_results=query_plan.max_results_per_query),
                    timeout=get_settings().research_search_timeout_seconds,
                )
                gathered.extend(results)
            except Exception:
                continue
        deduped: list[SearchResult] = []
        seen: set[str] = set()
        for result in gathered:
            key = result.url.split("#", 1)[0]
            if key in seen:
                continue
            seen.add(key)
            deduped.append(result)
        return deduped

    async def _fetch_and_clean(self, results: list[SearchResult]) -> list[ResearchSourceItem]:
        cleaned: list[ResearchSourceItem] = []
        for result in results:
            try:
                page = await asyncio.wait_for(self.fetcher.fetch(result.url), timeout=get_settings().research_fetch_timeout_seconds)
                html = page.get("html") or ""
                content_hash = _sha256({"url": page.get("url") or result.url, "html": html[:50000]})
                text = self._clean_html(html)
                excerpt = text[:1200]
                cleaned.append(
                    ResearchSourceItem(
                        query=result.query,
                        url=page.get("url") or result.url,
                        title=result.title,
                        snippet=result.snippet,
                        content_hash=content_hash,
                        excerpt=excerpt,
                        cleaned_text=text[:8000],
                        retrieved_at=_now().isoformat(),
                    )
                )
            except Exception:
                continue
        return cleaned

    def _clean_html(self, html_text: str) -> str:
        if not html_text:
            return ""
        cleaner = None
        try:  # pragma: no cover - optional dependency path
            from scrapling import Adaptor as ScraplingAdaptor  # type: ignore

            cleaner = ScraplingAdaptor
        except Exception:
            cleaner = None
        if cleaner is not None:
            try:
                page = cleaner(html_text)
                text = page.get_all_text(strip=True)  # type: ignore[attr-defined]
                if text:
                    return self._normalize_text(text)
            except Exception:
                pass
        text = re.sub(r"(?is)<script.*?>.*?</script>", " ", html_text)
        text = re.sub(r"(?is)<style.*?>.*?</style>", " ", text)
        text = re.sub(r"(?is)<[^>]+>", " ", text)
        return self._normalize_text(text)

    @staticmethod
    def _normalize_text(value: str) -> str:
        return re.sub(r"\s+", " ", value).strip()

    def _build_citations(self, sources: list[ResearchSourceItem]) -> list[ResearchCitationItem]:
        citations: list[ResearchCitationItem] = []
        for source in sources[:10]:
            citations.append(
                ResearchCitationItem(
                    source_url=source.url,
                    source_title=source.title,
                    quote=(source.excerpt or source.cleaned_text or "")[:200],
                    relevance=source.snippet,
                )
            )
        return citations

    def _summarize(
        self,
        topic: str,
        sources: list[ResearchSourceItem],
        citations: list[ResearchCitationItem],
        query_plan: ResearchQueryPlan,
    ) -> str:
        if not sources:
            return f"No reliable sources were found for {topic}."
        title_lines = [f"- {source.title or source.url}" for source in sources[:5]]
        evidence = []
        for source in sources[:3]:
            evidence.append(source.excerpt or source.cleaned_text or "")
        summary = [
            f"Research topic: {topic}",
            f"Search focus: {query_plan.focus or 'general fact-finding'}",
            "Key sources:",
            *title_lines,
            "Evidence summary:",
            *[line[:250] for line in evidence if line],
        ]
        return "\n".join(summary).strip()

    def _build_article(
        self,
        topic: str,
        summary: str,
        sources: list[ResearchSourceItem],
        citations: list[ResearchCitationItem],
        query_plan: ResearchQueryPlan,
    ) -> str:
        sections = [
            f"# {topic}",
            "",
            "## Summary",
            summary,
            "",
            "## Findings",
        ]
        for idx, source in enumerate(sources[:5], start=1):
            sections.extend(
                [
                    f"### Finding {idx}",
                    source.excerpt[:400] if source.excerpt else (source.cleaned_text[:400] if source.cleaned_text else source.title or source.url),
                    "",
                ]
            )
        sections.extend(
            [
                "## Citations",
                *[f"- {citation.source_title or citation.source_url} ({citation.source_url})" for citation in citations[:10]],
            ]
        )
        return "\n".join(sections).strip()

    def _build_speech(
        self,
        topic: str,
        summary: str,
        sources: list[ResearchSourceItem],
        citations: list[ResearchCitationItem],
        query_plan: ResearchQueryPlan,
    ) -> str:
        opening = f"Today we are looking at {topic}. Here are the facts we can trust."
        key_points = []
        for source in sources[:4]:
            point = source.excerpt or source.cleaned_text or source.title or source.url
            key_points.append(f"- {point[:180]}")
        close = "These findings can be turned into a clear message, with citations kept attached for review."
        return "\n".join([opening, summary[:500], *key_points, close]).strip()
