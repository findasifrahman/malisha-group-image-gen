from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from uuid import UUID, uuid4

from sqlalchemy import Column, DateTime, ForeignKey, JSON, String, Text
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ConversationStatus(str, Enum):
    active = "active"
    archived = "archived"
    deleted = "deleted"


class MessageRole(str, Enum):
    user = "user"
    assistant = "assistant"
    system = "system"
    tool = "tool"


class ArtifactType(str, Enum):
    poster = "poster"
    ppt = "ppt"
    article = "article"
    script = "script"
    video = "video"


class ArtifactStatus(str, Enum):
    draft = "draft"
    generating = "generating"
    ready = "ready"
    failed = "failed"
    archived = "archived"


class JobStatus(str, Enum):
    queued = "queued"
    running = "running"
    retrying = "retrying"
    succeeded = "succeeded"
    failed = "failed"
    cancelled = "cancelled"


class ResearchStatus(str, Enum):
    queued = "queued"
    running = "running"
    completed = "completed"
    failed = "failed"


class PreferenceScope(str, Enum):
    user = "user"
    brand = "brand"


class User(SQLModel, table=True):
    __tablename__ = "users"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    email: str = Field(index=True, unique=True, max_length=255)
    name: str | None = None
    avatar_url: str | None = None
    timezone: str | None = None
    locale: str | None = None
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class Brand(SQLModel, table=True):
    __tablename__ = "brands"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    slug: str = Field(index=True, unique=True, max_length=120)
    name: str = Field(max_length=255)
    description: str | None = None
    primary_color: str | None = None
    secondary_color: str | None = None
    logo_placeholder: str | None = None
    contact_info: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    voice_tone: str | None = None
    default_language: str | None = None
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class Conversation(SQLModel, table=True):
    __tablename__ = "conversations"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", index=True)
    brand_id: UUID = Field(foreign_key="brands.id", index=True)
    title: str | None = Field(default=None, index=True)
    status: ConversationStatus = Field(default=ConversationStatus.active, index=True)
    current_summary_id: UUID | None = Field(default=None, foreign_key="summaries.id", index=True, unique=True)
    last_message_at: datetime | None = Field(default=None, index=True)
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class Message(SQLModel, table=True):
    __tablename__ = "messages"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    conversation_id: UUID = Field(foreign_key="conversations.id", index=True)
    parent_message_id: UUID | None = Field(default=None, foreign_key="messages.id", index=True)
    role: MessageRole = Field(index=True)
    content: str = Field(sa_column=Column(Text, nullable=False))
    message_type: str = Field(default="chat", index=True)
    content_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    token_count: int | None = None
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class MessageAttachment(SQLModel, table=True):
    __tablename__ = "message_attachments"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", index=True)
    brand_id: UUID | None = Field(default=None, foreign_key="brands.id", index=True)
    conversation_id: UUID | None = Field(default=None, foreign_key="conversations.id", index=True)
    message_id: UUID | None = Field(default=None, foreign_key="messages.id", index=True)
    file_name: str = Field(max_length=255)
    mime_type: str = Field(default="application/octet-stream", max_length=120)
    size_bytes: int | None = None
    storage_bucket: str = Field(default="assets", max_length=120)
    storage_object_key: str = Field(index=True, max_length=512)
    thumbnail_object_key: str | None = Field(default=None, index=True, max_length=512)
    public_url: str | None = Field(default=None, max_length=1024)
    thumbnail_url: str | None = Field(default=None, max_length=1024)
    metadata_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class BrandAsset(SQLModel, table=True):
    __tablename__ = "brand_assets"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    brand_id: UUID = Field(foreign_key="brands.id", index=True)
    asset_type: str = Field(index=True, max_length=80)
    file_name: str = Field(max_length=255)
    mime_type: str = Field(default="application/octet-stream", max_length=120)
    storage_object_key: str | None = Field(default=None, index=True, max_length=512)
    public_url: str | None = Field(default=None, max_length=1024)
    local_path: str | None = Field(default=None, max_length=1024)
    metadata_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class Summary(SQLModel, table=True):
    __tablename__ = "summaries"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    conversation_id: UUID = Field(foreign_key="conversations.id", index=True)
    summary_version: int = Field(index=True)
    summary_text: str = Field(sa_column=Column(Text, nullable=False))
    summary_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    coverage_start_message_id: UUID | None = Field(default=None, foreign_key="messages.id")
    coverage_end_message_id: UUID | None = Field(default=None, foreign_key="messages.id")
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class Preference(SQLModel, table=True):
    __tablename__ = "preferences"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", index=True)
    brand_id: UUID | None = Field(default=None, foreign_key="brands.id", index=True)
    scope: PreferenceScope = Field(default=PreferenceScope.user, index=True)
    preference_key: str = Field(index=True)
    preference_value: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    confidence: float = 0.8
    source_message_id: UUID | None = Field(default=None, foreign_key="messages.id")
    source_type: str = Field(default="inferred", index=True)
    active: bool = Field(default=True, index=True)
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class MemoryEvent(SQLModel, table=True):
    __tablename__ = "memory_events"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", index=True)
    conversation_id: UUID | None = Field(default=None, foreign_key="conversations.id", index=True)
    brand_id: UUID | None = Field(default=None, foreign_key="brands.id", index=True)
    event_type: str = Field(index=True)
    payload: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    source_message_id: UUID | None = Field(default=None, foreign_key="messages.id")
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class Artifact(SQLModel, table=True):
    __tablename__ = "artifacts"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", index=True)
    brand_id: UUID = Field(foreign_key="brands.id", index=True)
    conversation_id: UUID = Field(foreign_key="conversations.id", index=True)
    created_by_message_id: UUID = Field(foreign_key="messages.id", index=True)
    artifact_type: ArtifactType = Field(index=True)
    title: str = Field(max_length=255)
    status: ArtifactStatus = Field(default=ArtifactStatus.draft, index=True)
    current_version_id: UUID | None = Field(default=None, foreign_key="artifact_versions.id", index=True, unique=True)
    context_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class ArtifactVersion(SQLModel, table=True):
    __tablename__ = "artifact_versions"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    artifact_id: UUID = Field(foreign_key="artifacts.id", index=True)
    version_number: int = Field(index=True)
    plan_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    render_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    output_format: str = Field(index=True)
    storage_object_key: str | None = Field(default=None, index=True)
    preview_object_key: str | None = Field(default=None, index=True)
    checksum: str = Field(index=True)
    render_status: str = Field(default="pending", index=True)
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class ArtifactMessageLink(SQLModel, table=True):
    __tablename__ = "message_artifacts"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    message_id: UUID = Field(foreign_key="messages.id", index=True)
    artifact_id: UUID = Field(foreign_key="artifacts.id", index=True)
    relationship_type: str = Field(index=True)
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class GenerationJob(SQLModel, table=True):
    __tablename__ = "generation_jobs"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", index=True)
    brand_id: UUID | None = Field(default=None, foreign_key="brands.id", index=True)
    conversation_id: UUID | None = Field(default=None, foreign_key="conversations.id", index=True)
    artifact_id: UUID | None = Field(default=None, foreign_key="artifacts.id", index=True)
    job_type: str = Field(index=True)
    priority: int = Field(default=100, index=True)
    status: JobStatus = Field(default=JobStatus.queued, index=True)
    attempt_count: int = 0
    max_attempts: int = 5
    input_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    output_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    error_code: str | None = None
    error_message: str | None = None
    scheduled_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class ResearchRun(SQLModel, table=True):
    __tablename__ = "research_runs"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", index=True)
    brand_id: UUID | None = Field(default=None, foreign_key="brands.id", index=True)
    conversation_id: UUID | None = Field(default=None, foreign_key="conversations.id", index=True)
    query_text: str = Field(sa_column=Column(Text, nullable=False))
    query_plan_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    status: ResearchStatus = Field(default=ResearchStatus.queued, index=True)
    result_summary: str | None = Field(default=None, sa_column=Column(Text))
    result_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    sources_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    cache_key: str | None = Field(default=None, index=True)
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class ResearchSource(SQLModel, table=True):
    __tablename__ = "research_sources"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    research_run_id: UUID = Field(foreign_key="research_runs.id", index=True)
    query_text: str = Field(sa_column=Column(Text, nullable=False))
    source_url: str = Field(index=True)
    source_title: str | None = None
    source_rank: int = Field(default=0, index=True)
    content_hash: str | None = Field(default=None, index=True)
    excerpt_text: str | None = Field(default=None, sa_column=Column(Text))
    cleaned_text: str | None = Field(default=None, sa_column=Column(Text))
    metadata_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class ResearchCache(SQLModel, table=True):
    __tablename__ = "research_cache"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    cache_key: str = Field(index=True, unique=True)
    user_id: UUID = Field(foreign_key="users.id", index=True)
    brand_id: UUID | None = Field(default=None, foreign_key="brands.id", index=True)
    conversation_id: UUID | None = Field(default=None, foreign_key="conversations.id", index=True)
    query_text: str = Field(sa_column=Column(Text, nullable=False))
    payload_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    source_count: int = Field(default=0, index=True)
    expires_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))
