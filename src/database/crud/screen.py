from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.database.models import Screen


async def create_screen(session: AsyncSession, user_id: int, payload: dict[str, str | None]) -> Screen:
    screen = Screen(user_id=user_id, **payload)
    session.add(screen)
    await session.flush()
    await session.refresh(screen)
    return screen


async def list_screens(session: AsyncSession, user_id: int) -> list[Screen]:
    query: Select[tuple[Screen]] = select(Screen).where(Screen.user_id == user_id).order_by(Screen.created_at.desc(), Screen.id.desc())
    result = await session.execute(query)
    return list(result.scalars().all())


async def get_screen(session: AsyncSession, user_id: int, screen_id: int) -> Screen | None:
    query: Select[tuple[Screen]] = select(Screen).where(Screen.user_id == user_id, Screen.id == screen_id)
    result = await session.execute(query)
    return result.scalar_one_or_none()
