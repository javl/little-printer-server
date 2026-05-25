from fastapi import APIRouter, Request, Depends
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from server.db import get_db
from server.web.deps import get_current_user, templates

router = APIRouter(prefix="/api-info")


@router.get("", response_class=HTMLResponse)
async def api_info_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    return templates.TemplateResponse(request, "api_info.html", {"user": user})
