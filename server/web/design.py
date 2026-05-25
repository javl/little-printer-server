"""Design tool routes."""
import io

from fastapi import APIRouter, Request, Depends, UploadFile, File, Form
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session

from server.db import get_db
from server.coding import image_encoding, encoders
from server.models.hardware import Printer
from server.models.messages import Message
from server.models.user import User
from server.protocol import registry
from server.web.deps import templates, require_user, get_current_user
import datetime

router = APIRouter(prefix="/design")


@router.get("", response_class=HTMLResponse)
async def design_page(request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    return templates.TemplateResponse(request, "design_tool.html", {"user": user})


@router.get("/status")
async def design_status(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return JSONResponse({"printers": [], "network": "down"})

    printers = db.query(Printer).join(Printer.users).filter(User.id == user.id).all()
    printer_list = [
        {
            "address": p.device_address,
            "name": p.name or p.device_address,
            "online": registry.device_is_online(p.device_address),
        }
        for p in printers
    ]
    return JSONResponse({
        "printers": printer_list,
        "network": "up" if any(p["online"] for p in printer_list) else "down",
    })


@router.post("/print-image")
async def design_print_image(
    request: Request,
    image: UploadFile = File(...),
    dither: str = Form("false"),
    no_face: str = Form("false"),
    printer_address: str = Form(""),
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    if not user:
        return JSONResponse({"error": "not authenticated"}, status_code=401)

    printers = db.query(Printer).join(Printer.users).filter(User.id == user.id).all()
    if printer_address:
        printer = next((p for p in printers if p.device_address == printer_address), None)
    else:
        printer = next((p for p in printers if registry.device_is_online(p.device_address)), None) or (printers[0] if printers else None)
    if not printer:
        return JSONResponse({"error": "no printer"}, status_code=503)

    image_data = await image.read()
    try:
        pixels_image = image_encoding.png_pipeline(image_data)
    except Exception as e:
        return JSONResponse({"error": f"image error: {e}"}, status_code=400)

    print_id = Message.get_next_print_id(db)
    cmd = encoders.encode_print(print_id, printer.device_address, pixels_image, face=no_face != "true")
    sent = await registry.send_to_device(printer.device_address, cmd)
    if not sent:
        return JSONResponse({"error": "could not reach printer"}, status_code=503)

    buf = io.BytesIO()
    pixels_image.save(buf, format="PNG")
    msg = Message(
        pixels=buf.getvalue(),
        print_id=print_id,
        sender_name=user.username,
        target_printer_id=printer.id,
    )
    db.add(msg)
    printer.last_print_at = datetime.datetime.utcnow()
    db.commit()
    Message.prune_history(db, printer.id, user.print_history_amount)

    return JSONResponse({"status": "ok", "print_id": print_id})
