from sqlalchemy import desc, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models import Artifact, ArtifactVersion, Brand, Conversation, Message, Preference, Summary


SHORT_TERM_WINDOW = 12


async def build_context(session: AsyncSession, *, conversation_id: str, user_id: str) -> dict:
    conversation_stmt = select(Conversation).where(Conversation.id == conversation_id)
    conversation = (await session.exec(conversation_stmt)).scalars().first()
    if conversation is None:
        return {
            "conversation": None,
            "recent_messages": [],
            "summary": None,
            "preferences": [],
            "brand": None,
        }

    messages_stmt = (
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(desc(Message.created_at))
        .limit(SHORT_TERM_WINDOW)
    )
    summaries_stmt = (
        select(Summary)
        .where(Summary.conversation_id == conversation_id)
        .order_by(desc(Summary.summary_version))
        .limit(1)
    )
    prefs_stmt = (
        select(Preference)
        .where(Preference.user_id == user_id, Preference.active.is_(True))
        .order_by(desc(Preference.updated_at))
    )
    brand_stmt = select(Brand).where(Brand.id == conversation.brand_id)

    recent_messages = list((await session.exec(messages_stmt)).scalars().all())[::-1]
    summary = (await session.exec(summaries_stmt)).scalars().first()
    preferences = list((await session.exec(prefs_stmt)).scalars().all())
    brand = (await session.exec(brand_stmt)).scalars().first()
    artifact_stmt = (
        select(Artifact)
        .where(Artifact.conversation_id == conversation_id)
        .order_by(desc(Artifact.updated_at))
        .limit(1)
    )
    artifact = (await session.exec(artifact_stmt)).scalars().first()
    artifact_version = None
    if artifact is not None and artifact.current_version_id is not None:
        artifact_version = (
            await session.exec(select(ArtifactVersion).where(ArtifactVersion.id == artifact.current_version_id))
        ).scalars().first()

    return {
        "conversation": conversation,
        "recent_messages": recent_messages,
        "summary": summary,
        "preferences": preferences,
        "brand": brand,
        "artifact": artifact,
        "artifact_version": artifact_version,
    }
