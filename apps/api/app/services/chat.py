from __future__ import annotations

from datetime import datetime, timezone
import re
from uuid import UUID

from sqlalchemy import desc, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_settings
from app.core.queue import RedisQueue
from app.models import ArtifactMessageLink, ArtifactType, Brand, Conversation, ConversationStatus, Message, MessageAttachment, MessageRole, Summary, User
from app.services.artifacts import create_artifact_from_message
from app.services.context import build_context
from app.services.generation import GenerationService
from app.services.memory import create_memory_event, extract_preferences_from_message, upsert_preference
from app.services.providers import ProviderService
from redis.asyncio import Redis


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _naive_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


async def _ensure_user_exists(session: AsyncSession, user_id: UUID) -> None:
    existing = await session.get(User, user_id)
    if existing is not None:
        return
    session.add(
        User(
            id=user_id,
            email=f"{user_id}@malisha.local",
            name="Malisha Dev",
        )
    )
    await session.commit()


def _normalize_title_fragment(value: str, *, limit: int = 48) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9\s-]+", " ", value.strip())
    words = [word for word in re.split(r"\s+", cleaned) if word]
    stopwords = {
        "a",
        "an",
        "and",
        "apply",
        "at",
        "about",
        "build",
        "create",
        "depicting",
        "design",
        "for",
        "from",
        "in",
        "make",
        "of",
        "on",
        "the",
        "to",
        "upcoming",
        "use",
        "with",
        "write",
        "text",
        "clearly",
        "show",
        "showing",
        "announcement",
        "infograph",
        "infographic",
        "poster",
        "deck",
        "ppt",
        "pptx",
        "video",
        "script",
        "article",
        "session",
        "please",
        "now",
        "this",
        "that",
        "it",
        "is",
        "will",
        "be",
    }
    filtered = [word for word in words if word.lower() not in stopwords]
    cleaned = " ".join(filtered)
    cleaned = re.sub(r"\bfor\s+[A-Za-z0-9_-]+\b", " ", cleaned, flags=re.I)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return "New thread"
    title = " ".join(cleaned.split()[:8]).strip()
    if len(title) > limit:
        title = title[:limit].rstrip()
    return title or "New thread"


async def _auto_title_thread(session: AsyncSession, *, conversation: Conversation, content: str) -> Conversation:
    current = (conversation.title or "").strip().lower()
    if current and not current.endswith("thread") and current not in {"untitled notebook", "new thread"}:
        return conversation
    brand_name = "Notebook"
    brand = (await session.exec(select(Brand).where(Brand.id == conversation.brand_id))).scalars().first()
    if brand is not None:
        brand_name = brand.name
    base_title = _normalize_title_fragment(content)
    base_title = f"{base_title}"
    existing = await session.exec(
        select(Conversation.title).where(
            Conversation.user_id == conversation.user_id,
            Conversation.brand_id == conversation.brand_id,
            Conversation.title.is_not(None),
        )
    )
    seen_titles = {str(item).strip().lower() for item in existing.scalars().all() if str(item).strip()}
    candidate = base_title
    counter = 2
    while candidate.lower() in seen_titles:
        candidate = f"{base_title} ({counter})"
        counter += 1
    if not candidate.lower().startswith(brand_name.lower()):
        candidate = f"{brand_name} - {candidate}"
    conversation.title = candidate[:120]
    conversation.updated_at = _now()
    session.add(conversation)
    await session.commit()
    await session.refresh(conversation)
    return conversation


class ConversationService:
    @staticmethod
    async def create_thread(session: AsyncSession, *, user_id: UUID, brand_id: UUID, title: str | None) -> Conversation:
        await _ensure_user_exists(session, user_id)
        conversation = Conversation(user_id=user_id, brand_id=brand_id, title=title)
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        return conversation

    @staticmethod
    async def list_threads(session: AsyncSession, *, user_id: UUID, limit: int = 50, offset: int = 0) -> list[Conversation]:
        stmt = (
            select(Conversation)
            .where(Conversation.user_id == user_id)
            .order_by(desc(Conversation.last_message_at), desc(Conversation.created_at))
            .offset(offset)
            .limit(limit)
        )
        return list((await session.exec(stmt)).scalars().all())

    @staticmethod
    async def rename_thread(session: AsyncSession, *, conversation_id: UUID, title: str) -> Conversation | None:
        convo = (await session.exec(select(Conversation).where(Conversation.id == conversation_id))).scalars().first()
        if convo is None:
            return None
        convo.title = title
        convo.updated_at = _now()
        session.add(convo)
        await session.commit()
        await session.refresh(convo)
        return convo

    @staticmethod
    async def archive_thread(session: AsyncSession, *, conversation_id: UUID) -> Conversation | None:
        convo = (await session.exec(select(Conversation).where(Conversation.id == conversation_id))).scalars().first()
        if convo is None:
            return None
        convo.status = ConversationStatus.archived
        convo.updated_at = _now()
        session.add(convo)
        await session.commit()
        await session.refresh(convo)
        return convo

    @staticmethod
    async def delete_thread(session: AsyncSession, *, conversation_id: UUID) -> Conversation | None:
        convo = (await session.exec(select(Conversation).where(Conversation.id == conversation_id))).scalars().first()
        if convo is None:
            return None
        convo.status = ConversationStatus.deleted
        convo.updated_at = _now()
        session.add(convo)
        await session.commit()
        await session.refresh(convo)
        return convo


class MessageService:
    @staticmethod
    async def store_message(
        session: AsyncSession,
        *,
        conversation_id: UUID,
        role: MessageRole,
        content: str,
        message_type: str = "chat",
        parent_message_id: UUID | None = None,
        content_json: dict | None = None,
    ) -> Message:
        message = Message(
            conversation_id=conversation_id,
            role=role,
            content=content,
            message_type=message_type,
            parent_message_id=parent_message_id,
            content_json=content_json or {},
        )
        session.add(message)
        await session.commit()
        await session.refresh(message)

        convo = (await session.exec(select(Conversation).where(Conversation.id == conversation_id))).scalars().first()
        if convo is not None:
            convo.last_message_at = _naive_utc(message.created_at)
            convo.updated_at = _now()
            session.add(convo)
            await session.commit()
            await session.refresh(convo)

        return message

    @staticmethod
    async def attach_artifact(session: AsyncSession, *, message_id: UUID, artifact_id: UUID, relationship_type: str) -> ArtifactMessageLink:
        link = ArtifactMessageLink(message_id=message_id, artifact_id=artifact_id, relationship_type=relationship_type)
        session.add(link)
        await session.commit()
        await session.refresh(link)
        return link

    @staticmethod
    async def send_message(
        session: AsyncSession,
        *,
        conversation_id: UUID,
        user_id: UUID,
        content: str,
        message_type: str = "chat",
        parent_message_id: UUID | None = None,
        attachment_ids: list[UUID] | None = None,
        requested_size: str = "1024x1024",
        quality_mode: str = "standard",
        image_model: str = "gpt-image-1.5",
        image_aspect_ratio: str | None = None,
        image_resolution: str | None = None,
        image_size: str | None = None,
        use_prompt_optimizer: bool = True,
        use_db_contact_defaults: bool = True,
        template_id: str | None = None,
        company_context: str | None = None,
    ) -> dict:
        await _ensure_user_exists(session, user_id)
        conversation = (await session.exec(select(Conversation).where(Conversation.id == conversation_id))).scalars().first()
        if conversation is None:
            raise ValueError("Conversation not found")

        attachment_rows: list[MessageAttachment] = []
        if attachment_ids:
            attachment_stmt = select(MessageAttachment).where(MessageAttachment.id.in_(attachment_ids))
            attachment_rows = list((await session.exec(attachment_stmt)).scalars().all())
            for attachment in attachment_rows:
                attachment.conversation_id = conversation_id
                attachment.user_id = user_id
                attachment.brand_id = conversation.brand_id
                session.add(attachment)
            await session.commit()

        user_message = await MessageService.store_message(
            session,
            conversation_id=conversation_id,
            role=MessageRole.user,
            content=content,
            message_type=message_type,
            parent_message_id=parent_message_id,
            content_json={
                "attachment_ids": [str(attachment.id) for attachment in attachment_rows],
                "attachment_count": len(attachment_rows),
            },
        )

        conversation = await _auto_title_thread(session, conversation=conversation, content=content)

        artifact_response = None
        artifact_job = None
        artifact_mode_map = {
            "poster": ArtifactType.poster,
            "ppt": ArtifactType.ppt,
            "article": ArtifactType.article,
            "script": ArtifactType.script,
            "video": ArtifactType.video,
        }
        normalized_type = (message_type or "chat").lower()
        if normalized_type in artifact_mode_map:
            artifact_type = artifact_mode_map[normalized_type]
            artifact_title = _normalize_title_fragment(content, limit=60)
            artifact = await create_artifact_from_message(
                session,
                user_id=user_id,
                brand_id=conversation.brand_id,
                conversation_id=conversation_id,
                created_by_message_id=user_message.id,
                artifact_type=artifact_type,
                title=artifact_title,
                context_json={
                    "prompt": content,
                    "source": "chat_composer",
                    "selected_mode": normalized_type,
                    "attachment_ids": [str(attachment.id) for attachment in attachment_rows],
                    "requested_size": requested_size,
                    "quality_mode": quality_mode,
                    "image_model": image_model,
                    "image_aspect_ratio": image_aspect_ratio,
                    "image_resolution": image_resolution,
                    "image_size": image_size,
                    "use_prompt_optimizer": use_prompt_optimizer,
                    "use_db_contact_defaults": use_db_contact_defaults,
                    "template_id": template_id,
                    "company_context": company_context,
                },
            )
            queue = RedisQueue(Redis.from_url(get_settings().redis_url))
            artifact_job = await GenerationService.create_job(
                session,
                queue,
                user_id=user_id,
                brand_id=conversation.brand_id,
                conversation_id=conversation_id,
                artifact_id=artifact.id,
                job_type=normalized_type,
                input_json={
                    "prompt": content,
                    "artifact_id": str(artifact.id),
                    "conversation_id": str(conversation_id),
                    "attachment_ids": [str(attachment.id) for attachment in attachment_rows],
                    "requested_size": requested_size,
                    "quality_mode": quality_mode,
                    "image_model": image_model,
                    "image_aspect_ratio": image_aspect_ratio,
                    "image_resolution": image_resolution,
                    "image_size": image_size,
                    "use_prompt_optimizer": use_prompt_optimizer,
                    "use_db_contact_defaults": use_db_contact_defaults,
                    "template_id": template_id,
                    "company_context": company_context,
                },
            )
            artifact_response = artifact

        for attachment in attachment_rows:
            attachment.message_id = user_message.id
            session.add(attachment)
        if attachment_rows:
            await session.commit()

        memory_hits = extract_preferences_from_message(content)
        for pref in memory_hits:
            await upsert_preference(
                session,
                user_id=user_id,
                brand_id=conversation.brand_id,
                preference_key=pref["preference_key"],
                preference_value=pref["preference_value"],
                confidence=0.86,
                source_message_id=user_message.id,
                source_type="inferred",
            )
        await create_memory_event(
            session,
            user_id=user_id,
            conversation_id=conversation_id,
            brand_id=conversation.brand_id,
            event_type="message_received",
            payload={
                "content": content,
                "message_type": message_type,
                "attachment_ids": [str(attachment.id) for attachment in attachment_rows],
            },
            source_message_id=user_message.id,
        )

        context = await build_context(session, conversation_id=str(conversation_id), user_id=str(user_id))
        provider = ProviderService()
        brand_name = context["brand"].name if context.get("brand") else "the brand"
        recent_transcript = "\n".join(f"{msg.role}: {msg.content}" for msg in context["recent_messages"])
        artifact_context = ""
        if context.get("artifact"):
            artifact = context["artifact"]
            artifact_context = f"\nActive artifact: {artifact.artifact_type} - {artifact.title}"
        attachment_context = ""
        if attachment_rows:
            lines = []
            for attachment in attachment_rows:
                preview = attachment.thumbnail_url or attachment.public_url or attachment.storage_object_key
                lines.append(f"- {attachment.file_name} ({attachment.mime_type}) preview: {preview}")
            attachment_context = "\nAttached images:\n" + "\n".join(lines)
        if artifact_response is not None:
            assistant_text = (
                f"I've queued a {normalized_type} for {brand_name}. "
                "The draft is now being rendered with the saved brand assets, and I’ll keep the logo at the top and QR/footer at the bottom."
            )
        else:
            assistant_text = await provider.generate_text(
                system=f"You are Malisha's marketing agent for {brand_name}. Use the brand context and thread history to answer helpfully.",
                user=f"Recent thread:\n{recent_transcript}{artifact_context}{attachment_context}\n\nUser request:\n{content}",
            )
        assistant_message = await MessageService.store_message(
            session,
            conversation_id=conversation_id,
            role=MessageRole.assistant,
            content=assistant_text,
            message_type="chat",
            parent_message_id=user_message.id,
        )

        await SummaryService.update_rolling_summary(session, conversation_id=conversation_id)

        return {
            "user_message": user_message,
            "assistant_message": assistant_message,
            "context": context,
            "artifact": artifact_response,
            "job": artifact_job,
        }


class SummaryService:
    @staticmethod
    async def summarize_conversation(session: AsyncSession, *, conversation_id: UUID) -> Summary | None:
        stmt = select(Message).where(Message.conversation_id == conversation_id).order_by(Message.created_at.asc())
        messages = list((await session.exec(stmt)).scalars().all())
        if not messages:
            return None

        conversation = (await session.exec(select(Conversation).where(Conversation.id == conversation_id))).scalars().first()
        if conversation is None:
            return None

        version_stmt = select(func.coalesce(func.max(Summary.summary_version), 0)).where(Summary.conversation_id == conversation_id)
        next_version = int((await session.exec(version_stmt)).scalar_one()) + 1

        summary_text = " | ".join(message.content[:120] for message in messages[-6:])
        summary = Summary(
            conversation_id=conversation_id,
            summary_version=next_version,
            summary_text=summary_text,
            summary_json={
                "message_count": len(messages),
                "latest_intents": [message.content[:80] for message in messages[-3:]],
            },
            coverage_start_message_id=messages[0].id,
            coverage_end_message_id=messages[-1].id,
        )
        session.add(summary)
        await session.commit()
        await session.refresh(summary)

        conversation.current_summary_id = summary.id
        conversation.updated_at = _now()
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
        await create_memory_event(
            session,
            user_id=conversation.user_id,
            conversation_id=conversation_id,
            brand_id=conversation.brand_id,
            event_type="summary_updated",
            payload={"summary_id": str(summary.id), "summary_version": summary.summary_version},
            source_message_id=messages[-1].id,
        )
        return summary

    @staticmethod
    async def update_rolling_summary(session: AsyncSession, *, conversation_id: UUID) -> Summary | None:
        stmt = select(func.count(Message.id)).where(Message.conversation_id == conversation_id)
        message_count = int((await session.exec(stmt)).scalar_one())
        if message_count < 6:
            return None
        return await SummaryService.summarize_conversation(session, conversation_id=conversation_id)
