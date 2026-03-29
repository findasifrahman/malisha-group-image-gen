from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.deps import get_db
from app.models import Message, Preference, Summary
from app.schemas.memory import MemoryUpdateRequest, PreferenceUpsert
from app.services.memory import create_memory_event, extract_preferences_from_message, upsert_preference

router = APIRouter(prefix="/memory")


@router.get("/thread/{thread_id}")
async def get_thread_memory(thread_id: str, session: AsyncSession = Depends(get_db)):
    thread_id_uuid = UUID(thread_id)
    summaries = list((await session.exec(select(Summary).where(Summary.conversation_id == thread_id_uuid).order_by(desc(Summary.summary_version)))).scalars().all())
    messages = list((await session.exec(select(Message).where(Message.conversation_id == thread_id_uuid).order_by(desc(Message.created_at)).limit(12))).scalars().all())[::-1]
    if not summaries and not messages:
        raise HTTPException(status_code=404, detail="Conversation memory not found")
    return {"summaries": summaries, "messages": messages}


@router.post("/update")
async def update_memory(payload: MemoryUpdateRequest, session: AsyncSession = Depends(get_db)):
    if not payload.content or not payload.user_id or not payload.conversation_id:
        raise HTTPException(status_code=400, detail="content and identifiers are required")

    preferences = extract_preferences_from_message(payload.content)
    saved: list[Preference] = []
    for pref in preferences:
        saved.append(
            await upsert_preference(
                session,
                user_id=UUID(payload.user_id),
                brand_id=None,
                preference_key=pref["preference_key"],
                preference_value=pref["preference_value"],
                confidence=0.84,
                source_message_id=UUID(payload.message_id) if payload.message_id else None,
                source_type="inferred",
            )
        )
    await create_memory_event(
        session,
        user_id=UUID(payload.user_id),
        conversation_id=UUID(payload.conversation_id),
        brand_id=None,
        event_type="memory_update",
        payload={"content": payload.content, "preference_count": len(saved)},
        source_message_id=UUID(payload.message_id) if payload.message_id else None,
    )
    return {"preferences": saved}


@router.get("/preferences")
async def list_preferences(user_id: str, session: AsyncSession = Depends(get_db)):
    stmt = select(Preference).where(Preference.user_id == UUID(user_id), Preference.active.is_(True)).order_by(desc(Preference.updated_at))
    return list((await session.exec(stmt)).scalars().all())
