import datetime
from typing import Optional

from sqlalchemy import String, DateTime, Integer, ForeignKey, LargeBinary, select, func, delete
from sqlalchemy.orm import Mapped, mapped_column, relationship, Session

from server.db import Base

TIMEOUT_SECONDS = 60


class Message(Base):
    __tablename__ = "message"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created: Mapped[datetime.datetime] = mapped_column(DateTime, default=datetime.datetime.utcnow, index=True)
    pixels: Mapped[bytes] = mapped_column(LargeBinary)
    print_id: Mapped[int] = mapped_column(Integer, unique=True)
    sender_name: Mapped[str] = mapped_column(String, default="")
    target_printer_id: Mapped[int] = mapped_column(Integer, ForeignKey("printer.id"))
    response_timestamp: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    failure_message: Mapped[Optional[str]] = mapped_column(String, nullable=True)

    printer = relationship("Printer", back_populates="messages")

    @staticmethod
    def get_next_print_id(db: Session) -> int:
        result = db.execute(select(func.max(Message.print_id))).scalar()
        return (result or 0) + 1

    @staticmethod
    def ack(db: Session, print_id: int, return_code: int) -> None:
        msg = db.execute(select(Message).where(Message.print_id == print_id)).scalar_one_or_none()
        if msg is None:
            return
        msg.response_timestamp = datetime.datetime.utcnow()
        msg.failure_message = None if return_code == 0 else f"device error code {return_code}"
        db.commit()

    @staticmethod
    def timeout_updates(db: Session) -> None:
        cutoff = datetime.datetime.utcnow() - datetime.timedelta(seconds=TIMEOUT_SECONDS)
        msgs = db.execute(
            select(Message).where(
                Message.response_timestamp.is_(None),
                Message.created < cutoff,
            )
        ).scalars().all()
        for msg in msgs:
            msg.response_timestamp = datetime.datetime.utcnow()
            msg.failure_message = "timed out"
        db.commit()

    @property
    def status(self) -> str:
        if self.failure_message:
            return "failed"
        if self.response_timestamp:
            return "printed"
        return "printing"

    def __repr__(self) -> str:
        return f"Message {self.print_id}"

    @staticmethod
    def prune_history(db: Session, printer_id: int, keep: int) -> None:
        """Delete old messages for a printer, keeping only the `keep` most recent."""
        if keep <= 0:
            db.execute(delete(Message).where(Message.target_printer_id == printer_id))
        else:
            keep_ids_subq = (
                select(Message.id)
                .where(Message.target_printer_id == printer_id)
                .order_by(Message.created.desc())
                .limit(keep)
                .subquery()
            )
            db.execute(
                delete(Message).where(
                    Message.target_printer_id == printer_id,
                    Message.id.not_in(select(keep_ids_subq.c.id)),
                )
            )
        db.commit()
