"""External JSON API for programmatic printing."""
import io
import base64
import logging
import datetime

from fastapi import APIRouter, Request, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from server.db import get_db
from server.coding import image_encoding, encoders
from server.models.hardware import Printer
from server.models.messages import Message
from server.models.user import User
from server.protocol import registry
from server.web.deps import get_api_key_user, get_current_user

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1")


class PrintRequest(BaseModel):
    image_b64: str  # base64-encoded PNG
    sender_name: str = ""


@router.post("/printer/{printer_id}/print")
async def api_print(
    printer_id: int,
    body: PrintRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    user = get_api_key_user(request, db) or get_current_user(request, db)
    if user is None:
        raise HTTPException(401, "Authentication required")

    printer = (
        db.query(Printer)
        .join(Printer.users)
        .filter(Printer.id == printer_id, User.id == user.id)
        .first()
    )
    if printer is None:
        raise HTTPException(404, "Printer not found")

    try:
        png_bytes = base64.b64decode(body.image_b64)
        pixels_image = image_encoding.png_pipeline(png_bytes)
    except Exception as e:
        raise HTTPException(400, f"Invalid image: {e}")

    print_id = Message.get_next_print_id(db)
    cmd = encoders.encode_print(print_id, printer.device_address, pixels_image)
    sent = await registry.send_to_device(printer.device_address, cmd)
    if not sent:
        return JSONResponse({"status": "failed"}, status_code=503)

    buf = io.BytesIO()
    pixels_image.save(buf, format="PNG")
    msg = Message(
        pixels=buf.getvalue(),
        print_id=print_id,
        sender_name=body.sender_name,
        target_printer_id=printer.id,
    )
    db.add(msg)
    printer.last_print_at = datetime.datetime.utcnow()
    db.commit()
    Message.prune_history(db, printer.id, user.print_history_amount)

    return JSONResponse({"status": "sent", "print_id": print_id})
