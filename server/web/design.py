"""Design tool routes."""
import io

from fastapi import APIRouter, Request, Depends, UploadFile, File, Form
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session

from server.db import get_db
from server.coding import image_encoding, encoders
from server.models.hardware import Printer
from server.models.messages import Message
from server.protocol import registry
from server.web.deps import templates, require_user, get_current_user

router = APIRouter(prefix="/design")


@router.get("", response_class=HTMLResponse)
async def design_page(request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    return templates.TemplateResponse(request, "design_tool.html", {"user": user})


@router.get("/status")
async def design_status(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return JSONResponse({"printer": None, "busy": False, "network": "down"})

    printers = db.query(Printer).filter_by(owner_id=user.id).all()
    online = next((p for p in printers if registry.device_is_online(p.device_address)), None)
    return JSONResponse({
        "printer": online.device_address if online else None,
        "busy": False,
        "network": "up" if online else "down",
    })


@router.post("/print-image")
async def design_print_image(
    request: Request,
    image: UploadFile = File(...),
    dither: str = Form("false"),
    no_face: str = Form("false"),
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    if not user:
        return JSONResponse({"error": "not authenticated"}, status_code=401)

    printers = db.query(Printer).filter_by(owner_id=user.id).all()
    printer = next((p for p in printers if registry.device_is_online(p.device_address)), None)
    if not printer:
        return JSONResponse({"error": "no printer online"}, status_code=503)

    image_data = await image.read()
    try:
        pixels_image = image_encoding.png_pipeline(image_data)
    except Exception as e:
        return JSONResponse({"error": f"image error: {e}"}, status_code=400)

    print_id = Message.get_next_print_id(db)
    cmd = encoders.encode_print(print_id, printer.device_address, pixels_image)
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
    db.commit()

    return JSONResponse({"status": "ok", "print_id": print_id})
