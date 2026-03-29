from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import desc, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models import Artifact, ArtifactMessageLink, ArtifactStatus, ArtifactType, ArtifactVersion
from app.services.memory import create_memory_event


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ArtifactService:
    @staticmethod
    async def create_artifact(
        session: AsyncSession,
        *,
        user_id: UUID,
        brand_id: UUID,
        conversation_id: UUID,
        created_by_message_id: UUID,
        artifact_type: ArtifactType,
        title: str,
        context_json: dict | None = None,
    ) -> Artifact:
        artifact = Artifact(
            user_id=user_id,
            brand_id=brand_id,
            conversation_id=conversation_id,
            created_by_message_id=created_by_message_id,
            artifact_type=artifact_type,
            title=title,
            status=ArtifactStatus.draft,
            context_json=context_json or {},
        )
        session.add(artifact)
        await session.commit()
        await session.refresh(artifact)
        return artifact

    @staticmethod
    async def get_artifact(session: AsyncSession, *, artifact_id: UUID) -> Artifact | None:
        return (await session.exec(select(Artifact).where(Artifact.id == artifact_id))).scalars().first()

    @staticmethod
    async def list_versions(session: AsyncSession, *, artifact_id: UUID) -> list[ArtifactVersion]:
        stmt = select(ArtifactVersion).where(ArtifactVersion.artifact_id == artifact_id).order_by(
            desc(ArtifactVersion.version_number)
        )
        return list((await session.exec(stmt)).all())

    @staticmethod
    async def get_latest_version(session: AsyncSession, *, artifact_id: UUID) -> ArtifactVersion | None:
        stmt = (
            select(ArtifactVersion)
            .where(ArtifactVersion.artifact_id == artifact_id)
            .order_by(desc(ArtifactVersion.version_number))
            .limit(1)
        )
        return (await session.exec(stmt)).scalars().first()

    @staticmethod
    async def get_version_by_checksum(session: AsyncSession, *, artifact_id: UUID, checksum: str) -> ArtifactVersion | None:
        stmt = (
            select(ArtifactVersion)
            .where(ArtifactVersion.artifact_id == artifact_id, ArtifactVersion.checksum == checksum)
            .order_by(desc(ArtifactVersion.version_number))
            .limit(1)
        )
        return (await session.exec(stmt)).scalars().first()

    @staticmethod
    async def attach_message(
        session: AsyncSession,
        *,
        message_id: UUID,
        artifact_id: UUID,
        relationship_type: str,
    ) -> ArtifactMessageLink:
        link = ArtifactMessageLink(message_id=message_id, artifact_id=artifact_id, relationship_type=relationship_type)
        session.add(link)
        await session.commit()
        await session.refresh(link)
        return link

    @staticmethod
    async def revise_artifact(session: AsyncSession, *, artifact_id: UUID, revision_note: str) -> Artifact | None:
        artifact = await ArtifactService.get_artifact(session, artifact_id=artifact_id)
        if artifact is None:
            return None
        artifact.context_json = {**artifact.context_json, "revision_note": revision_note}
        artifact.updated_at = _now()
        session.add(artifact)
        await session.commit()
        await session.refresh(artifact)
        return artifact

    @staticmethod
    async def add_version(
        session: AsyncSession,
        *,
        artifact_id: UUID,
        plan_json: dict,
        render_json: dict,
        output_format: str,
        storage_object_key: str,
        preview_object_key: str | None,
        checksum: str,
        render_status: str,
    ) -> ArtifactVersion:
        existing = await ArtifactService.get_version_by_checksum(session, artifact_id=artifact_id, checksum=checksum)
        if existing is not None:
            artifact = await ArtifactService.get_artifact(session, artifact_id=artifact_id)
            if artifact is not None:
                artifact.current_version_id = existing.id
                artifact.status = ArtifactStatus.ready if render_status == "succeeded" else artifact.status
                artifact.updated_at = _now()
                session.add(artifact)
                await session.commit()
            return existing
        version_count_stmt = select(ArtifactVersion).where(ArtifactVersion.artifact_id == artifact_id)
        versions = list((await session.exec(version_count_stmt)).scalars().all())
        version = ArtifactVersion(
            artifact_id=artifact_id,
            version_number=len(versions) + 1,
            plan_json=plan_json,
            render_json=render_json,
            output_format=output_format,
            storage_object_key=storage_object_key,
            preview_object_key=preview_object_key,
            checksum=checksum,
            render_status=render_status,
        )
        session.add(version)
        await session.commit()
        await session.refresh(version)

        artifact = await ArtifactService.get_artifact(session, artifact_id=artifact_id)
        if artifact is not None:
            artifact.current_version_id = version.id
            artifact.status = ArtifactStatus.ready if render_status == "succeeded" else artifact.status
            artifact.updated_at = _now()
            session.add(artifact)
            await session.commit()
        return version


async def create_artifact_from_message(
    session: AsyncSession,
    *,
    user_id: UUID,
    brand_id: UUID,
    conversation_id: UUID,
    created_by_message_id: UUID,
    artifact_type: ArtifactType,
    title: str,
    context_json: dict | None = None,
) -> Artifact:
    artifact = await ArtifactService.create_artifact(
        session,
        user_id=user_id,
        brand_id=brand_id,
        conversation_id=conversation_id,
        created_by_message_id=created_by_message_id,
        artifact_type=artifact_type,
        title=title,
        context_json=context_json,
    )
    await create_memory_event(
        session,
        user_id=user_id,
        conversation_id=conversation_id,
        brand_id=brand_id,
        event_type="artifact_created",
        payload={"artifact_id": str(artifact.id), "artifact_type": artifact_type.value},
        source_message_id=created_by_message_id,
    )
    return artifact
