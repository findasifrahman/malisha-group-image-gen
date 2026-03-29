from collections.abc import AsyncIterator

from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import get_session


async def get_db() -> AsyncIterator[AsyncSession]:
    async for session in get_session():
        yield session
