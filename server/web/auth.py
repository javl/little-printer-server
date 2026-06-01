"""Login, register, logout routes."""
import datetime
import io
import logging
import secrets

from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import RedirectResponse, HTMLResponse
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy.orm import Session

from server.coding import encoders, image_encoding
from server.db import get_db
from server.models.messages import Message
from server.models.user import User
from server.protocol import registry
from server.web.deps import templates, require_guest, flash

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("", response_class=HTMLResponse)
async def login_page(request: Request):
    require_guest(request)
    return templates.TemplateResponse(request, "login.html")


@router.post("")
async def login_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter_by(username=username).first()
    if user is None or user.password_hash is None or not check_password_hash(user.password_hash, password):
        flash(request, "Invalid username or password.")
        return templates.TemplateResponse(request, "login.html", status_code=400)

    request.session["user_id"] = user.id
    request.session["username"] = user.username
    return RedirectResponse("/", status_code=303)


@router.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    require_guest(request)
    return templates.TemplateResponse(request, "register.html")


@router.post("/register")
async def register_submit(
    request: Request,
    display_name: str | None = Form(None),
    username: str = Form(...),
    password: str = Form(...),
    password_confirm: str = Form(...),
    db: Session = Depends(get_db),
):
    errors = []
    if len(password) < 8:
        errors.append("Password must be at least 8 characters.")
    if password != password_confirm:
        errors.append("Passwords do not match.")
    if len(username.strip()) < 2:
        errors.append("Username must be at least 2 characters.")

    if db.query(User).filter_by(username=username).first():
        errors.append("An account with that username already exists.")

    if errors:
        for e in errors:
            flash(request, e)
        return templates.TemplateResponse(request, "register.html", status_code=400)

    normalized_display_name = (display_name or "").strip()
    user = User(username=username.strip(), display_name=normalized_display_name)
    user.password_hash = generate_password_hash(password)
    user.generate_api_key()
    db.add(user)
    db.commit()
    db.refresh(user)

    request.session["user_id"] = user.id
    request.session["username"] = user.username
    return RedirectResponse("/", status_code=303)


@router.get("/recover", response_class=HTMLResponse)
async def recover_page(request: Request):
    require_guest(request)
    return templates.TemplateResponse(request, "recover.html")


@router.post("/recover")
async def recover_submit(
    request: Request,
    username: str = Form(...),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter_by(username=username).first()
    if user is None:
        flash(request, "No account with that username.")
        return templates.TemplateResponse(request, "recover.html", status_code=400)

    online_printer = next(
        (p for p in user.printers if registry.device_is_online(p.device_address)),
        None,
    )
    if online_printer is None:
        flash(request, "No online printer found for this account. Turn on your printer and try again.")
        return templates.TemplateResponse(request, "recover.html", status_code=400)

    raw = secrets.token_hex(8)
    new_password = f"{raw[:4]}-{raw[4:8]}-{raw[8:12]}-{raw[12:]}"

    image = _make_recovery_image(new_password)
    # image.save("/tmp/recovery_print_debug.png")
    print_id = Message.get_next_print_id(db)
    cmd = encoders.encode_print(print_id, online_printer.device_address, image, rotate_180=online_printer.rotate_180)
    sent = await registry.send_to_device(online_printer.device_address, cmd)
    if not sent:
        flash(request, "Could not reach printer. Please try again.")
        return templates.TemplateResponse(request, "recover.html", status_code=400)

    # If we got here, the print was successfully sent, so update the user's password
    # but don't log the printing of this message as it contains the generated password
    user.password_hash = generate_password_hash(new_password)
    db.commit()
    # buf = io.BytesIO()
    # image.save(buf, format="PNG")
    # msg = Message(
    #     pixels=buf.getvalue(),
    #     print_id=print_id,
    #     sender_name="Account Recovery",
    #     target_printer_id=online_printer.id,
    # )
    # db.add(msg)
    # online_printer.last_print_at = datetime.datetime.utcnow()
    # db.commit()
    # Message.prune_history(db, online_printer.id, 10)

    flash(request, "New password printed to your printer.")
    return templates.TemplateResponse(request, "recover.html")


def _make_recovery_image(password: str):
    from PIL import Image, ImageDraw, ImageFont

    try:
        font_large = ImageFont.load_default(size=24)
        font_small = ImageFont.load_default(size=16)
    except TypeError:
        font_large = ImageFont.load_default()
        font_small = ImageFont.load_default()

    width = 384
    pad = 14

    lines = [
        (font_large, "Account Recovery", 34),
        (None, None, 10),
        (font_small, "Your new password:", 26),
        (None, None, 8),
        (font_large, password, 38),
        (None, None, 10),
        (font_small, "Log in and change it in Settings.", 26),
    ]

    height = sum(lh for _, _, lh in lines) + pad * 2
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)

    y = pad
    for font, text, lh in lines:
        if font is not None:
            draw.text((pad, y), text, fill="black", font=font)
        y += lh

    return image_encoding.png_pipeline(img)


@router.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)
