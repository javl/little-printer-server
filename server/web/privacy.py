"""User settings: change password, delete account."""
from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import RedirectResponse, HTMLResponse
from sqlalchemy.orm import Session

from server.db import get_db
from server.web.deps import get_current_user, templates, require_user

router = APIRouter(prefix="/privacy")


@router.get("", response_class=HTMLResponse)
async def privacy_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    return templates.TemplateResponse(request, "privacy.html", {"user": user})

