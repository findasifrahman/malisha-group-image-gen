from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import delete, false, or_, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models import (
    Artifact,
    ArtifactMessageLink,
    ArtifactVersion,
    Conversation,
    GenerationJob,
    MemoryEvent,
    Message,
    MessageAttachment,
    ResearchCache,
    ResearchRun,
    ResearchSource,
    Summary,
)
from app.services.storage import ArtifactStorageService

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _collect_storage_keys(payload: Any) -> list[str]:
    keys: list[str] = []
    if not isinstance(payload, dict):
        return keys
    for key, value in payload.items():
        if isinstance(value, str) and value and key.endswith("_key"):
            keys.append(value)
        elif isinstance(value, dict):
            keys.extend(_collect_storage_keys(value))
        elif isinstance(value, list):
            for item in value:
                keys.extend(_collect_storage_keys(item))
    return keys


class ConversationCleanupService:
    @staticmethod
    async def purge_conversation(session: AsyncSession, *, conversation_id: UUID) -> dict[str, Any]:
        storage = ArtifactStorageService()
        convo = await session.get(Conversation, conversation_id)
        if convo is None:
            return {"conversation_id": str(conversation_id), "deleted": False}

        messages = list(
            (await session.exec(select(Message).where(Message.conversation_id == conversation_id))).scalars().all()
        )
        message_ids = [message.id for message in messages]

        attachments = list(
            (await session.exec(select(MessageAttachment).where(MessageAttachment.conversation_id == conversation_id))).scalars().all()
        )
        summaries = list(
            (await session.exec(select(Summary).where(Summary.conversation_id == conversation_id))).scalars().all()
        )
        artifacts = list(
            (await session.exec(select(Artifact).where(Artifact.conversation_id == conversation_id))).scalars().all()
        )
        artifact_ids = [artifact.id for artifact in artifacts]
        versions = (
            list((await session.exec(select(ArtifactVersion).where(ArtifactVersion.artifact_id.in_(artifact_ids)))).scalars().all())
            if artifact_ids
            else []
        )
        links = (
            list(
                (
                    await session.exec(select(ArtifactMessageLink).where(ArtifactMessageLink.artifact_id.in_(artifact_ids)))
                )
                .scalars()
                .all()
            )
            if artifact_ids
            else []
        )
        jobs = list(
            (await session.exec(select(GenerationJob).where(GenerationJob.conversation_id == conversation_id))).scalars().all()
        )
        runs = list(
            (await session.exec(select(ResearchRun).where(ResearchRun.conversation_id == conversation_id))).scalars().all()
        )
        run_ids = [run.id for run in runs]
        sources = (
            list((await session.exec(select(ResearchSource).where(ResearchSource.research_run_id.in_(run_ids)))).scalars().all())
            if run_ids
            else []
        )
        caches = list(
            (await session.exec(select(ResearchCache).where(ResearchCache.conversation_id == conversation_id))).scalars().all()
        )
        memory_events = list(
            (await session.exec(select(MemoryEvent).where(MemoryEvent.conversation_id == conversation_id))).scalars().all()
        )

        cleanup_summary = {
            "conversation_id": str(conversation_id),
            "attachments": len(attachments),
            "messages": len(messages),
            "artifacts": len(artifacts),
            "versions": len(versions),
            "links": len(links),
            "jobs": len(jobs),
            "runs": len(runs),
            "sources": len(sources),
            "caches": len(caches),
            "summaries": len(summaries),
            "memory_events": len(memory_events),
            "storage": defaultdict(list),
        }

        try:
            if convo.current_summary_id is not None:
                convo.current_summary_id = None
            convo.updated_at = _now()
            session.add(convo)
            for artifact in artifacts:
                artifact.current_version_id = None
                session.add(artifact)
            for message in messages:
                if message.parent_message_id is not None:
                    message.parent_message_id = None
                    session.add(message)
            await session.commit()
        except Exception:  # noqa: BLE001
            logger.exception("failed to prepare conversation cleanup state: %s", conversation_id)

        grouped_keys: dict[str, set[str]] = defaultdict(set)
        for attachment in attachments:
            if attachment.storage_object_key:
                grouped_keys[attachment.storage_bucket].add(attachment.storage_object_key)
            if attachment.thumbnail_object_key:
                grouped_keys[attachment.storage_bucket].add(attachment.thumbnail_object_key)

        for version in versions:
            if version.storage_object_key:
                grouped_keys[storage.bucket_artifacts].add(version.storage_object_key)
            if version.preview_object_key:
                grouped_keys[storage.bucket_artifacts].add(version.preview_object_key)
            render_json = version.render_json if isinstance(version.render_json, dict) else {}
            storage_json = render_json.get("storage") if isinstance(render_json, dict) else {}
            for key in _collect_storage_keys(storage_json):
                grouped_keys[storage.bucket_artifacts].add(key)

        for bucket, keys in grouped_keys.items():
            if not keys:
                continue
            try:
                deleted_keys = await storage.delete_objects(bucket=bucket, object_keys=sorted(keys))
                cleanup_summary["storage"][bucket].extend(deleted_keys)
            except Exception:  # noqa: BLE001
                logger.exception("failed to delete remote objects for conversation %s bucket=%s", conversation_id, bucket)

        delete_order = [
            delete(ArtifactMessageLink).where(
                or_(
                    ArtifactMessageLink.message_id.in_(message_ids) if message_ids else false(),
                    ArtifactMessageLink.artifact_id.in_(artifact_ids) if artifact_ids else false(),
                )
            ),
            delete(MessageAttachment).where(MessageAttachment.conversation_id == conversation_id),
            delete(GenerationJob).where(GenerationJob.conversation_id == conversation_id),
            delete(ResearchSource).where(ResearchSource.research_run_id.in_(run_ids) if run_ids else false()),
            delete(ResearchCache).where(ResearchCache.conversation_id == conversation_id),
            delete(ResearchRun).where(ResearchRun.conversation_id == conversation_id),
            delete(MemoryEvent).where(MemoryEvent.conversation_id == conversation_id),
            delete(Summary).where(Summary.conversation_id == conversation_id),
            delete(ArtifactVersion).where(ArtifactVersion.artifact_id.in_(artifact_ids) if artifact_ids else false()),
            delete(Artifact).where(Artifact.id.in_(artifact_ids) if artifact_ids else false()),
            delete(Message).where(Message.conversation_id == conversation_id),
        ]

        try:
            for statement in delete_order:
                await session.exec(statement)
            await session.commit()
        except Exception:  # noqa: BLE001
            logger.exception("failed to delete conversation rows for %s", conversation_id)
            await session.rollback()

        logger.info(
            "conversation cleanup finished conversation_id=%s attachments=%s messages=%s artifacts=%s versions=%s storage=%s",
            conversation_id,
            len(attachments),
            len(messages),
            len(artifacts),
            len(versions),
            {bucket: len(keys) for bucket, keys in cleanup_summary["storage"].items()},
        )
        return cleanup_summary
