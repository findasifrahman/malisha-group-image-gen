from __future__ import annotations

import re
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import desc, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models import MemoryEvent, Preference, PreferenceScope


def _now() -> datetime:
    return datetime.now(timezone.utc)


def extract_preferences_from_message(content: str) -> list[dict]:
    preferences: list[dict] = []
    text = content.lower()

    if "short" in text or "concise" in text:
        preferences.append({"preference_key": "response_length", "preference_value": {"value": "short"}})
    if "formal" in text:
        preferences.append({"preference_key": "tone", "preference_value": {"value": "formal"}})
    if "friendly" in text or "warm" in text:
        preferences.append({"preference_key": "tone", "preference_value": {"value": "friendly"}})
    if "bangla" in text or "bengali" in text:
        preferences.append({"preference_key": "language", "preference_value": {"value": "bn"}})
    if match := re.search(r"(\d+)\s*slides?", text):
        preferences.append({"preference_key": "ppt_slide_limit", "preference_value": {"value": int(match.group(1))}})

    return preferences


async def upsert_preference(
    session: AsyncSession,
    *,
    user_id: UUID,
    brand_id: UUID | None,
    preference_key: str,
    preference_value: dict,
    confidence: float,
    source_message_id: UUID | None,
    source_type: str,
) -> Preference:
    scope = PreferenceScope.brand if brand_id else PreferenceScope.user
    stmt = select(Preference).where(
        Preference.user_id == user_id,
        Preference.preference_key == preference_key,
        Preference.active.is_(True),
        Preference.scope == scope,
    )
    if brand_id is not None:
        stmt = stmt.where(Preference.brand_id == brand_id)
    existing = (await session.exec(stmt)).scalars().first()
    if existing:
        existing.preference_value = preference_value
        existing.confidence = confidence
        existing.source_message_id = source_message_id
        existing.source_type = source_type
        existing.updated_at = _now()
        session.add(existing)
        await session.commit()
        await session.refresh(existing)
        return existing

    record = Preference(
        user_id=user_id,
        brand_id=brand_id,
        scope=scope,
        preference_key=preference_key,
        preference_value=preference_value,
        confidence=confidence,
        source_message_id=source_message_id,
        source_type=source_type,
        active=True,
    )
    session.add(record)
    await session.commit()
    await session.refresh(record)
    return record


async def create_memory_event(
    session: AsyncSession,
    *,
    user_id: UUID,
    conversation_id: UUID | None,
    brand_id: UUID | None,
    event_type: str,
    payload: dict,
    source_message_id: UUID | None,
) -> MemoryEvent:
    record = MemoryEvent(
        user_id=user_id,
        conversation_id=conversation_id,
        brand_id=brand_id,
        event_type=event_type,
        payload=payload,
        source_message_id=source_message_id,
    )
    session.add(record)
    await session.commit()
    await session.refresh(record)
    return record
