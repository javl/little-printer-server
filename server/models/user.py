import datetime
import random
import string
from typing import Optional

from sqlalchemy import Boolean, String, DateTime, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship

from server.db import Base
from server.config import settings

class User(Base):
    __tablename__ = "user"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created: Mapped[datetime.datetime] = mapped_column(
        DateTime, default=datetime.datetime.utcnow
    )
    username: Mapped[str] = mapped_column(String)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    password_hash: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    recovery_code: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    recovery_code_generated_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    api_key: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    print_history_amount: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    printers = relationship("Printer", secondary="printer_user", back_populates="users")
    added_print_keys = relationship("PrintKey", secondary="user_print_key", back_populates="users")
    owned_publications = relationship("Publication", back_populates="owner")
    publication_subscriptions = relationship("PublicationSubscription", back_populates="subscriber")

    def generate_api_key(self) -> None:
        self.api_key = "".join(
            random.choice(string.ascii_letters + string.digits) for _ in range(32)
        )

    def __repr__(self) -> str:
        return f"User {self.username}"
