import datetime
from typing import Optional

from sqlalchemy import (
    Boolean, String, DateTime, Integer, ForeignKey, LargeBinary, UniqueConstraint
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from server.db import Base


class Publication(Base):
    __tablename__ = "publication"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created: Mapped[datetime.datetime] = mapped_column(DateTime, default=datetime.datetime.utcnow)
    owner_id: Mapped[int] = mapped_column(Integer, ForeignKey("user.id"))
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    cover_image: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)

    owner = relationship("User", back_populates="owned_publications")
    subscriptions = relationship("PublicationSubscription", back_populates="publication", cascade="all, delete-orphan")


class PublicationSubscription(Base):
    __tablename__ = "publication_subscription"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created: Mapped[datetime.datetime] = mapped_column(DateTime, default=datetime.datetime.utcnow)
    publication_id: Mapped[int] = mapped_column(Integer, ForeignKey("publication.id"))
    printer_id: Mapped[int] = mapped_column(Integer, ForeignKey("printer.id"))
    subscriber_id: Mapped[int] = mapped_column(Integer, ForeignKey("user.id"))

    publication = relationship("Publication", back_populates="subscriptions")
    printer = relationship("Printer", back_populates="publication_subscriptions")
    subscriber = relationship("User", back_populates="publication_subscriptions")

    __table_args__ = (
        UniqueConstraint("publication_id", "printer_id", name="uq_publication_subscription"),
    )
