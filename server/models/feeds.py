import datetime
from typing import Optional

from sqlalchemy import (
    Boolean, String, DateTime, Integer, ForeignKey, LargeBinary, UniqueConstraint
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from server.db import Base


class Feed(Base):
    __tablename__ = "feed"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created: Mapped[datetime.datetime] = mapped_column(DateTime, default=datetime.datetime.utcnow)
    owner_id: Mapped[int] = mapped_column(Integer, ForeignKey("user.id"))
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    cover_image: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)

    owner = relationship("User", back_populates="owned_feeds")
    subscriptions = relationship("FeedSubscription", back_populates="feed", cascade="all, delete-orphan")


class FeedSubscription(Base):
    __tablename__ = "feed_subscription"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created: Mapped[datetime.datetime] = mapped_column(DateTime, default=datetime.datetime.utcnow)
    feed_id: Mapped[int] = mapped_column(Integer, ForeignKey("feed.id"))
    printer_id: Mapped[int] = mapped_column(Integer, ForeignKey("printer.id"))
    subscriber_id: Mapped[int] = mapped_column(Integer, ForeignKey("user.id"))

    feed = relationship("Feed", back_populates="subscriptions")
    printer = relationship("Printer", back_populates="feed_subscriptions")
    subscriber = relationship("User", back_populates="feed_subscriptions")

    __table_args__ = (
        UniqueConstraint("feed_id", "printer_id", name="uq_feed_subscription"),
    )
