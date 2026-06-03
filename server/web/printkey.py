"""Public print-key endpoint — no login required."""
import datetime
import io
import logging

from fastapi import APIRouter, Request, Depends, UploadFile, File, HTTPException
from fastapi.responses import JSONResponse, HTMLResponse
from sqlalchemy.orm import Session

from server.db import get_db
from server.coding import image_encoding, encoders
from server.models.hardware import PrintKey
from server.models.messages import Message
from server.protocol import registry
from server.web.deps import templates

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/printkey/{secret}", response_class=HTMLResponse)
async def printkey_info(secret: str, request: Request, db: Session = Depends(get_db)):
    key = _get_key(secret, db)
    return templates.TemplateResponse(request, "printkey.html", {
        "key": key,
        "printer": key.printer,
        "is_online": registry.device_is_online(key.printer.device_address),
    })


@router.post("/printkey/{secret}")
async def printkey_print(
    secret: str,
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    key = _get_key(secret, db)
    printer = key.printer

    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(400, "Image file required")

    data = await file.read()
    try:
        pixels_image = image_encoding.png_pipeline(data)
    except Exception as e:
        raise HTTPException(400, f"Could not process image: {e}")

    if printer.rotate_180:
        pixels_image = pixels_image.rotate(180)

    print_id = Message.get_next_print_id(db)
    cmd = encoders.encode_print(print_id, printer.device_address, pixels_image, rotate_180=printer.rotate_180, cut_after_print=printer.cut_after_print)
    sent = await registry.send_to_device(printer.device_address, cmd)
    if not sent:
        return JSONResponse({"status": "failed"}, status_code=503)

    key.times_used += 1
    key.last_used = datetime.datetime.utcnow()

    buf = io.BytesIO()
    pixels_image.save(buf, format="PNG")
    msg = Message(
        pixels=buf.getvalue(),
        print_id=print_id,
        sender_name=f"printkey:{key.label or key.secret[:8]}",
        target_printer_id=printer.id,
    )
    db.add(msg)
    printer.times_used += 1
    db.commit()
    keep = max((u.print_history_amount for u in printer.users), default=10)
    Message.prune_history(db, printer.id, keep)

    return JSONResponse({"status": "sent"})


def _get_key(secret: str, db: Session) -> PrintKey:
    key = db.query(PrintKey).filter_by(secret=secret).first()
    if key is None:
        raise HTTPException(404)
    if not key.is_active:
        raise HTTPException(403, "This print key has been disabled.")
    return key
