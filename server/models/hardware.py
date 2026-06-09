import datetime
import secrets
from typing import Optional

from sqlalchemy import Boolean, String, DateTime, Integer, ForeignKey, Table, Column
from sqlalchemy.orm import Mapped, mapped_column, relationship

from server.db import Base


printer_user = Table(
    "printer_user",
    Base.metadata,
    Column("printer_id", ForeignKey("printer.id"), primary_key=True),
    Column("user_id", ForeignKey("user.id"), primary_key=True),
    Column("created", DateTime, nullable=False, default=datetime.datetime.utcnow),
)

user_print_key = Table(
    "user_print_key",
    Base.metadata,
    Column("user_id", ForeignKey("user.id", ondelete="CASCADE"), primary_key=True),
    Column("print_key_id", ForeignKey("print_key.id", ondelete="CASCADE"), primary_key=True),
    Column("created", DateTime, nullable=False, default=datetime.datetime.utcnow),
)


class Bridge(Base):
    __tablename__ = "bridge"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created: Mapped[datetime.datetime] = mapped_column(DateTime, default=datetime.datetime.utcnow)
    bridge_address: Mapped[str] = mapped_column(String, unique=True)

    def __repr__(self) -> str:
        return f"Bridge {self.bridge_address}"


class Printer(Base):
    __tablename__ = "printer"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created: Mapped[datetime.datetime] = mapped_column(DateTime, default=datetime.datetime.utcnow)
    device_address: Mapped[str] = mapped_column(String, unique=True)
    hardware_xor: Mapped[int] = mapped_column(Integer)
    name: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    used_claim_code: Mapped[Optional[str]] = mapped_column(String, unique=True, nullable=True)
    times_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_print_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    allow_announcements: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    rotate_180: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    cut_after_print: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Extra blank rows (0-200 px) fed after a faceless print so the receipt sticks
    # further out of the printer. Only applied when printing without a face.
    print_margin: Mapped[int] = mapped_column(Integer, default=40, nullable=False)
    type: Mapped[str] = mapped_column(String, default="littleprinter")  # "littleprinter", "usb" or "fake"

    users = relationship("User", secondary=printer_user, back_populates="printers")
    print_keys = relationship("PrintKey", back_populates="printer", cascade="all, delete-orphan")
    messages = relationship("Message", back_populates="printer", cascade="all, delete-orphan")
    publication_subscriptions = relationship("PublicationSubscription", back_populates="printer", cascade="all, delete-orphan")

    # TODO: check the usage of this field; might be odd to have on class?
    ownership = ""  # set to owned or shared via _get_accessible_printers()

    def __repr__(self) -> str:
        return f"Printer {self.device_address} ({self.type})"


class ClaimCode(Base):
    __tablename__ = "claim_code"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created: Mapped[datetime.datetime] = mapped_column(DateTime, default=datetime.datetime.utcnow)
    by_id: Mapped[int] = mapped_column(Integer, ForeignKey("user.id"))
    hardware_xor: Mapped[int] = mapped_column(Integer)
    claim_code: Mapped[str] = mapped_column(String, unique=True)
    name: Mapped[str] = mapped_column(String)

    by = relationship("User", backref="claim_codes")

    def __repr__(self) -> str:
        return f"ClaimCode {self.claim_code}"


class PrintKey(Base):
    __tablename__ = "print_key"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created: Mapped[datetime.datetime] = mapped_column(DateTime, default=datetime.datetime.utcnow)
    printer_id: Mapped[int] = mapped_column(Integer, ForeignKey("printer.id"))
    secret: Mapped[str] = mapped_column(String, unique=True)
    label: Mapped[str] = mapped_column(String, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    times_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_used: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)

    printer = relationship("Printer", back_populates="print_keys")
    users = relationship("User", secondary="user_print_key", back_populates="added_print_keys")

    @staticmethod
    def generate_secret() -> str:
        return secrets.token_hex(16)  # 32 hex chars, 128 bits

    def __repr__(self) -> str:
        return f"PrintKey {self.secret[:8]}…"
