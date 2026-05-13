"""User settings: change password, delete account."""
from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import RedirectResponse, HTMLResponse
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy.orm import Session

from server.db import get_db
from server.models.user import User
from server.models.hardware import ClaimCode
from server.web.deps import templates, require_user, flash

router = APIRouter(prefix="/settings")


@router.get("", response_class=HTMLResponse)
async def settings_page(request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    return templates.TemplateResponse(request, "settings.html", {"user": user})


@router.post("/change-password")
async def change_password(
    request: Request,
    current_password: str = Form(...),
    new_password: str = Form(...),
    new_password_confirm: str = Form(...),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)

    if not user.password_hash or not check_password_hash(user.password_hash, current_password):
        flash(request, "Current password is incorrect.")
        return RedirectResponse("/settings", status_code=303)

    errors = []
    if len(new_password) < 8:
        errors.append("New password must be at least 8 characters.")
    if new_password != new_password_confirm:
        errors.append("New passwords do not match.")

    if errors:
        for e in errors:
            flash(request, e)
        return RedirectResponse("/settings", status_code=303)

    user.password_hash = generate_password_hash(new_password)
    db.commit()
    flash(request, "Password changed.")
    return RedirectResponse("/settings", status_code=303)


@router.post("/change-display-name")
async def change_display_name(
    request: Request,
    display_name: str = Form(...),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    display_name = display_name.strip()
    if not display_name:
        flash(request, "Display name cannot be empty.")
        return RedirectResponse("/settings", status_code=303)
    user.display_name = display_name[:64]
    db.commit()
    flash(request, "Display name updated.")
    return RedirectResponse("/settings", status_code=303)


@router.post("/delete-account")
async def delete_account(
    request: Request,
    confirm_password: str = Form(...),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)

    if not user.password_hash or not check_password_hash(user.password_hash, confirm_password):
        flash(request, "Incorrect password.")
        return RedirectResponse("/settings", status_code=303)

    for printer in list(user.printers):
        printer.users = [printer_user for printer_user in printer.users if printer_user.id != user.id]

    db.query(ClaimCode).filter_by(by_id=user.id).delete()
    db.delete(user)
    db.commit()

    request.session.clear()
    return RedirectResponse("/", status_code=303)
