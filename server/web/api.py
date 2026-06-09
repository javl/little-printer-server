"""External JSON API for programmatic printing."""
import io
import base64
import json
import logging
import datetime
from typing import Annotated, Optional

from fastapi import APIRouter, Request, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session, joinedload

from server.db import get_db
from server.coding import design_renderer, image_encoding, encoders
from server.models.hardware import Printer, PrintKey
from server.models.messages import Message
from server.models.publications import Publication, PublicationSubscription
from server.models.user import User
from server.protocol import registry
from server.web.deps import get_api_key_user, get_current_user

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1")


class PrintRequest(BaseModel):
    image_b64: str  # base64-encoded PNG
    sender_name: str = ""


@router.post("/printer/{printer_id}/print")
async def api_print(
    printer_id: int,
    body: PrintRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    user = get_api_key_user(request, db) or get_current_user(request, db)
    if user is None:
        raise HTTPException(401, "Authentication required")

    printer = (
        db.query(Printer)
        .join(Printer.users)
        .filter(Printer.id == printer_id, User.id == user.id)
        .first()
    )
    if printer is None:
        raise HTTPException(404, "Printer not found")

    try:
        png_bytes = base64.b64decode(body.image_b64)
        pixels_image = image_encoding.png_pipeline(png_bytes)
    except Exception as e:
        raise HTTPException(400, f"Invalid image: {e}")

    if printer.rotate_180:
        pixels_image = pixels_image.rotate(180)

    print_id = Message.get_next_print_id(db)
    cmd = encoders.encode_print(print_id, printer.device_address, pixels_image, rotate_180=printer.rotate_180, cut_after_print=printer.cut_after_print)
    sent = await registry.send_to_device(printer.device_address, cmd)
    if not sent:
        return JSONResponse({"status": "failed"}, status_code=503)

    buf = io.BytesIO()
    pixels_image.save(buf, format="PNG")
    msg = Message(
        pixels=buf.getvalue(),
        print_id=print_id,
        sender_name=body.sender_name,
        target_printer_id=printer.id,
    )
    db.add(msg)
    printer.last_print_at = datetime.datetime.utcnow()
    printer.times_used += 1
    db.commit()
    Message.prune_history(db, printer.id, user.print_history_amount)

    return JSONResponse({"status": "sent", "print_id": print_id})


@router.post("/print")
async def api_print_by_keys(
    request: Request,
    print_keys: Annotated[list[str], Form()] = [],
    publication_keys: Annotated[list[str], Form()] = [],
    username: Annotated[str, Form()] = "",
    image: Annotated[Optional[UploadFile], File()] = None,
    design_json: Annotated[Optional[str], Form()] = None,
    db: Session = Depends(get_db),
):
    """Print via one or more print keys and/or publication keys.

    Provide either an image file or a design_json block array (not both).
    Authentication is via the keys themselves — no user login required. A
    publication key fans out to every printer subscribed to that publication.

    The content is rendered once per target printer, so design_json variables
    like {printername} resolve to each printer's own name.
    """
    if image is None and not design_json:
        raise HTTPException(400, "Provide either 'image' or 'design_json'")
    if image is not None and design_json:
        raise HTTPException(400, "Provide either 'image' or 'design_json', not both")
    if not print_keys and not publication_keys:
        raise HTTPException(400, "Provide at least one 'print_keys' or 'publication_keys'")

    # Validate all keys before rendering (fail fast)
    validated_keys: list[tuple[str, PrintKey]] = []
    for secret in print_keys:
        key = db.query(PrintKey).filter_by(secret=secret).first()
        if key is None:
            raise HTTPException(404, f"Print key not found: {secret}")
        if not key.is_active:
            raise HTTPException(403, f"Print key disabled: {secret}")
        validated_keys.append((secret, key))

    validated_pubs: list[tuple[str, Publication]] = []
    for pubkey in publication_keys:
        publication = (
            db.query(Publication)
            .options(joinedload(Publication.subscriptions).joinedload(PublicationSubscription.printer))
            .filter_by(key=pubkey)
            .first()
        )
        if publication is None:
            raise HTTPException(404, f"Publication key not found: {pubkey}")
        validated_pubs.append((pubkey, publication))

    # Prepare payload. Image content is rendered once (no variables); design_json
    # is rendered per target so {printername} differs.
    blocks = None
    shared_image = None
    if image is not None:
        if not image.content_type or not image.content_type.startswith("image/"):
            raise HTTPException(400, "Image file required")
        img_data = await image.read()
        try:
            shared_image = image_encoding.png_pipeline(img_data)
        except Exception as exc:
            raise HTTPException(400, f"Invalid image: {exc}")
    else:
        try:
            blocks = json.loads(design_json)
            if not isinstance(blocks, list):
                raise ValueError("Expected a JSON array")
        except Exception as exc:
            raise HTTPException(400, f"Invalid design_json: {exc}")

    # Build ordered, deduplicated targets as (printer, printername); first label wins.
    targets: list[tuple[Printer, str]] = []
    seen_printer_ids: set[int] = set()

    def add_target(printer: Printer, printername: str) -> None:
        if printer.id in seen_printer_ids:
            return
        seen_printer_ids.add(printer.id)
        targets.append((printer, printername))

    for _secret, key in validated_keys:
        add_target(key.printer, key.printer.name or key.printer.device_address)
    for _pubkey, publication in validated_pubs:
        for sub in publication.subscriptions:
            add_target(sub.printer, publication.title)

    # Render + send per target; record result keyed by printer_id for reporting.
    printer_results: dict[int, dict] = {}
    for printer, printername in targets:
        if shared_image is not None:
            pixels_image = shared_image
        else:
            # {user} resolves to the target printer's owner display name.
            display_name = printer.users[0].display_name if printer.users else ""
            try:
                rgba = design_renderer.render_blocks(blocks, username=username, display_name=display_name, printername=printername)
                pixels_image = image_encoding.png_pipeline(rgba)
            except Exception as exc:
                raise HTTPException(400, f"Render failed: {exc}")

        send_image = pixels_image.rotate(180) if printer.rotate_180 else pixels_image
        print_id = Message.get_next_print_id(db)
        cmd = encoders.encode_print(print_id, printer.device_address, send_image, rotate_180=printer.rotate_180, cut_after_print=printer.cut_after_print)
        sent = await registry.send_to_device(printer.device_address, cmd)

        buf = io.BytesIO()
        pixels_image.save(buf, format="PNG")
        msg = Message(
            pixels=buf.getvalue(),
            print_id=print_id,
            sender_name=username,
            target_printer_id=printer.id,
        )
        db.add(msg)
        printer.last_print_at = datetime.datetime.utcnow()
        printer.times_used += 1
        db.commit()
        keep = max((u.print_history_amount for u in printer.users), default=10)
        Message.prune_history(db, printer.id, keep)

        printer_results[printer.id] = {
            "printer": printer.device_address,
            "status": "sent" if sent else "failed",
            "print_id": print_id,
        }

    results = [
        {"print_key": secret, **printer_results[key.printer_id]}
        for secret, key in validated_keys
    ]
    for pubkey, publication in validated_pubs:
        for sub in publication.subscriptions:
            results.append({"publication_key": pubkey, **printer_results[sub.printer_id]})
    return JSONResponse({"results": results})
