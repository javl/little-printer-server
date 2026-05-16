"""Login, register, logout routes."""
import logging

from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import RedirectResponse, HTMLResponse
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy.orm import Session

from server.db import get_db
from server.models.user import User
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


@router.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)
