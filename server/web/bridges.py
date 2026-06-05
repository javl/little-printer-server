"""Printer management routes: overview, claim, print."""
import logging
import datetime

from fastapi import APIRouter, Request, Form, Depends, UploadFile, File, HTTPException
from fastapi.responses import RedirectResponse, HTMLResponse
from sqlalchemy.orm import Session, joinedload

from server.db import get_db
from server.coding import claiming, image_encoding, encoders
from server.models.hardware import Bridge, Printer, ClaimCode, PrintKey, user_print_key
from server.models.messages import Message
from server.protocol import registry
from server.models.user import User
from server.coding import design_renderer
from server.web.deps import templates, get_current_user, require_admin, require_user, flash

logger = logging.getLogger(__name__)

router = APIRouter()

@router.get("/bridges/all", response_class=HTMLResponse)
async def all_bridges_page(request: Request, db: Session = Depends(get_db)):
    user = require_admin(request, db)
    bridges = (
        db.query(Bridge)
        # .options(joinedload(Bridge.users))
        .order_by(Bridge.created.desc(), Bridge.id.desc())
        .all()
    )
    return templates.TemplateResponse(request, "all_bridges.html", {
        "user": user,
        "num_users": len(db.query(User).all()),
        "bridges": bridges,
    })

