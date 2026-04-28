from collections.abc import Mapping, Sequence

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.database.models import Personage


async def create_personage(session: AsyncSession, user_id: int, payload: Mapping[str, str]) -> Personage:
    personage = Personage(user_id=user_id, **dict(payload))
    session.add(personage)
    await session.flush()
    await session.refresh(personage)
    return personage


async def list_personages(session: AsyncSession, user_id: int) -> list[Personage]:
    query: Select[tuple[Personage]] = select(Personage).order_by(Personage.created_at.desc(), Personage.id.desc())
    result = await session.execute(query)
    return list(result.scalars().all())


async def get_personage(session: AsyncSession, user_id: int, personage_id: int) -> Personage | None:
    query: Select[tuple[Personage]] = select(Personage).where(Personage.id == personage_id)
    result = await session.execute(query)
    return result.scalar_one_or_none()


async def get_personages_by_ids(session: AsyncSession, user_id: int, personage_ids: Sequence[int]) -> list[Personage]:
    if not personage_ids: return []

    query: Select[tuple[Personage]] = select(Personage).where(Personage.id.in_(list(personage_ids)))
    result = await session.execute(query)
    personages = {personage.id: personage for personage in result.scalars().all()}
    return [personages[personage_id] for personage_id in personage_ids if personage_id in personages]
