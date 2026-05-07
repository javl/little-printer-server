import datetime
import hmac
import hashlib
import random
import string

from sqlalchemy import Boolean, String, DateTime, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship

from server.db import Base
from server.config import settings


def hash_email(email: str) -> str:
    pepper = settings.EMAIL_PEPPER.encode()
    normalised = email.strip().lower().encode()
    return hmac.new(pepper, normalised, hashlib.sha256).hexdigest()


class User(Base):
    __tablename__ = "user"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created: Mapped[datetime.datetime] = mapped_column(
        DateTime, default=datetime.datetime.utcnow
    )
    username: Mapped[str] = mapped_column(String)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    email_hash: Mapped[str | None] = mapped_column(String(64), unique=True, index=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(256), nullable=True)
    api_key: Mapped[str | None] = mapped_column(String, nullable=True)

    printers = relationship("Printer", secondary="printer_user", back_populates="users")

    def generate_api_key(self) -> None:
        self.api_key = "".join(
            random.choice(string.ascii_letters + string.digits) for _ in range(32)
        )

    def __repr__(self) -> str:
        return f"User {self.username}"
