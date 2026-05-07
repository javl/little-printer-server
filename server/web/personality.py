"""Personality (face images) management routes."""
import logging
from pathlib import Path

from fastapi import APIRouter, Request, Depends, UploadFile, File, HTTPException
from fastapi.responses import RedirectResponse, HTMLResponse
from sqlalchemy.orm import Session

from server.db import get_db
from server.coding import image_encoding, encoders
from server.models.hardware import Printer
from server.models.messages import Message
from server.models.user import User
from server.protocol import registry
from server.web.deps import templates, require_user, flash

logger = logging.getLogger(__name__)
router = APIRouter()

FACES_DIR = Path("server/web/static/faces")
FACE_SLOTS = [
    ("personality",      "personality.png",      "Personality face"),
    ("nothing_to_print", "nothing_to_print.png",  "Nothing to print"),
    ("no_bridge",        "no_bridge.png",          "Can't see bridge"),
    ("no_internet",      "no_internet.png",        "Can't see internet"),
]


@router.get("/printer/{printer_id}/personality", response_class=HTMLResponse)
async def personality_page(printer_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    printer = _get_owned_printer(printer_id, user.id, db)
    return templates.TemplateResponse(request, "personality.html", {
        "user": user,
        "printer": printer,
        "is_online": registry.device_is_online(printer.device_address),
        "slots": FACE_SLOTS,
    })


@router.post("/printer/{printer_id}/personality")
async def personality_submit(
    printer_id: int,
    request: Request,
    personality: UploadFile = File(None),
    nothing_to_print: UploadFile = File(None),
    no_bridge: UploadFile = File(None),
    no_internet: UploadFile = File(None),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    printer = _get_owned_printer(printer_id, user.id, db)

    uploads = [personality, nothing_to_print, no_bridge, no_internet]
    face_images = []

    for (slot_name, default_filename, _label), upload in zip(FACE_SLOTS, uploads):
        if upload and upload.filename:
            data = await upload.read()
            if not data:
                face_images.append(None)
                continue
            try:
                image = image_encoding.png_pipeline(data)
            except Exception as e:
                flash(request, f"Could not process image for '{_label}': {e}")
                return RedirectResponse(f"/printer/{printer_id}/personality", status_code=303)
            face_images.append(image)
        else:
            face_images.append(None)

    # Fill any missing slots with the default face images
    for i, (slot_name, default_filename, _label) in enumerate(FACE_SLOTS):
        if face_images[i] is None:
            default_path = FACES_DIR / default_filename
            try:
                with open(default_path, "rb") as f:
                    face_images[i] = image_encoding.png_pipeline(f.read())
            except Exception as e:
                flash(request, f"Could not load default image for '{_label}': {e}")
                return RedirectResponse(f"/printer/{printer_id}/personality", status_code=303)

    print_id = Message.get_next_print_id(db)
    cmd = encoders.encode_personality(print_id, printer.device_address, face_images)
    sent = await registry.send_to_device(printer.device_address, cmd)
    if not sent:
        flash(request, "Could not reach printer.")
        return RedirectResponse(f"/printer/{printer_id}/personality", status_code=303)

    flash(request, "Personality sent to printer.")
    return RedirectResponse(f"/printer/{printer_id}", status_code=303)


def _get_owned_printer(printer_id: int, user_id: int, db: Session) -> Printer:
    printer = (
        db.query(Printer)
        .join(Printer.users)
        .filter(Printer.id == printer_id, User.id == user_id)
        .first()
    )
    if printer is None:
        raise HTTPException(404)
    return printer
