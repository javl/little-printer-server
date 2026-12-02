"""ESP bridge firmware installer page."""
from fastapi import APIRouter, Request, Depends
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from server.config import settings
from server.db import get_db
from server.web.deps import get_current_user, templates

router = APIRouter(prefix="/esp-bridge")


@router.get("", response_class=HTMLResponse)
async def esp_bridge_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    return templates.TemplateResponse(request, "esp_bridge.html", {
        "user": user,
        "manifest_url": settings.ESP_FIRMWARE_MANIFEST_URL,
    })
