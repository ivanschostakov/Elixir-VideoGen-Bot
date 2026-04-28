from sqlalchemy import BigInteger, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.database.base import Base, BigIntPrimaryKeyMixin, TimestampMixin


class Personage(Base, BigIntPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "personages"

    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    appearance: Mapped[str] = mapped_column(Text, nullable=False)
    clothing: Mapped[str] = mapped_column(Text, nullable=False)
    age_marker: Mapped[str] = mapped_column(Text, nullable=False)
    personality: Mapped[str] = mapped_column(Text, nullable=False)
    voice_style: Mapped[str] = mapped_column(Text, nullable=False)
    backstory: Mapped[str] = mapped_column(Text, nullable=False)
    motivation: Mapped[str] = mapped_column(Text, nullable=False)
    habits: Mapped[str] = mapped_column(Text, nullable=False)
    signature_gestures: Mapped[str] = mapped_column(Text, nullable=False)
    props: Mapped[str] = mapped_column(Text, nullable=False)
    relationships: Mapped[str] = mapped_column(Text, nullable=False)
    boundaries: Mapped[str] = mapped_column(Text, nullable=False)
