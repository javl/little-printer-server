"""Login, register, logout routes."""
import copy
from datetime import datetime
import logging
import secrets
from typing import Optional

from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import RedirectResponse, HTMLResponse
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy.orm import Session

from server.coding import encoders, image_encoding, design_renderer
from server.db import get_db
from server.models.messages import Message
from server.models.user import User
from server.protocol import registry
from server.web.deps import templates, require_guest, flash
from server.web.printers import _PASSWORD_RECOVERY_BLOCKS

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
    display_name: Optional[str] = Form(None),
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

    last_recovery_code_time = user.recovery_code_generated_at or datetime.min
    if (datetime.utcnow() - last_recovery_code_time).total_seconds() < 60:
        flash(request, "A recovery code was recently generated for this account. Please wait a minute and try again.")
        return templates.TemplateResponse(request, "recover.html", status_code=400)

    online_printer = next(
        (p for p in user.printers if registry.device_is_online(p.device_address)),
        None,
    )
    if online_printer is None:
        flash(request, "No online printer found for this account. Turn on your printer and try again.")
        return templates.TemplateResponse(request, "recover.html", status_code=400)

    raw = secrets.token_hex(8)
    recovery_code = f"{raw[:4]}-{raw[4:8]}-{raw[8:12]}-{raw[12:]}"

    blocks = copy.deepcopy(_PASSWORD_RECOVERY_BLOCKS)
    image = image_encoding.png_pipeline(design_renderer.render_blocks(blocks, username=username, recovery_code=recovery_code))
    # image.save("/tmp/recovery_print_debug.png")
    print_id = Message.get_next_print_id(db)
    cmd = encoders.encode_print(print_id, online_printer.device_address, image, rotate_180=online_printer.rotate_180, cut_after_print=online_printer.cut_after_print)
    sent = await registry.send_to_device(online_printer.device_address, cmd)
    if not sent:
        flash(request, "Could not reach printer. Please try again.")
        return templates.TemplateResponse(request, "recover.html", status_code=400)

    # If we got here, the print was successfully sent, so update the user's recovery code
    # but don't log the printing of this message as it contains the generated recovery code
    user.recovery_code = recovery_code
    user.recovery_code_generated_at = datetime.utcnow()
    db.commit()

    flash(request, "Recovery code printed to your printer(s). Enter it below to recover your account.")
    return templates.TemplateResponse(request, "recover.html", {"code_printed": True})

@router.post("/recover_code")
async def recover_code_submit(
    request: Request,
    recovery_code: str = Form(...),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter_by(recovery_code=recovery_code).first()
    if user is None:
        flash(request, "Invalid recovery code.")
        return templates.TemplateResponse(request, "recover.html", {"code_printed": True}, status_code=400)

    # Set the password to the recovery code and clear the code
    user.password_hash = generate_password_hash(recovery_code)
    user.recovery_code = None
    db.commit()

    request.session["user_id"] = user.id
    request.session["username"] = user.username
    flash(request, "Account recovered successfully. Your password is now set to the recovery code. Please change it in your account settings!")
    return RedirectResponse("/", status_code=303)


@router.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)
