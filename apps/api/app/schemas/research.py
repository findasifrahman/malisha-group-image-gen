from __future__ import annotations

from pydantic import BaseModel, Field
from uuid import UUID


class ResearchRunCreate(BaseModel):
    user_id: str
    brand_id: str | None = None
    conversation_id: str | None = None
    query_text: str
    force_refresh: bool = False


class ResearchQueryPlan(BaseModel):
    topic: str
    queries: list[str] = Field(default_factory=list)
    max_results_per_query: int = 4
    focus: str | None = None
    output_types: list[str] = Field(default_factory=lambda: ["summary", "article", "speech"])


class ResearchSourceItem(BaseModel):
    query: str
    url: str
    title: str | None = None
    snippet: str | None = None
    content_hash: str | None = None
    excerpt: str | None = None
    cleaned_text: str | None = None
    retrieved_at: str | None = None


class ResearchCitationItem(BaseModel):
    source_url: str
    source_title: str | None = None
    quote: str | None = None
    relevance: str | None = None


class ResearchOutput(BaseModel):
    topic: str
    query_plan: ResearchQueryPlan
    summary: str
    article: str
    speech: str
    citations: list[ResearchCitationItem] = Field(default_factory=list)
    sources: list[ResearchSourceItem] = Field(default_factory=list)
    cache_key: str | None = None


class ResearchRunOut(BaseModel):
    id: UUID
    user_id: UUID
    brand_id: UUID | None = None
    conversation_id: UUID | None = None
    query_text: str
    query_plan_json: dict
    status: str
    result_summary: str | None = None
    result_json: dict
    sources_json: dict
    cache_key: str | None = None


class ResearchSourceOut(BaseModel):
    id: UUID
    research_run_id: UUID
    query_text: str
    source_url: str
    source_title: str | None = None
    source_rank: int
    content_hash: str | None = None
    excerpt_text: str | None = None
    cleaned_text: str | None = None
    metadata_json: dict
    created_at: str
