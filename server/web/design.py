"""Design tool routes."""
import asyncio
import base64
import io
import ipaddress
import json
import socket
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Request, Depends, UploadFile, File, Form
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session

from server.db import get_db
from server.coding import design_renderer, image_encoding, encoders
from server.models.hardware import Printer
from server.models.messages import Message
from server.models.publications import Publication, PublicationSubscription

from server.protocol import registry
from server.web.deps import templates, require_user, get_current_user
import datetime

from sqlalchemy.orm import joinedload

from server.web.printers import _get_owned_printers, _get_shared_keys


def _get_owned_publications(user_id: int, db: Session) -> list[Publication]:
    return (
        db.query(Publication)
        .options(joinedload(Publication.subscriptions).joinedload(PublicationSubscription.printer))
        .filter(Publication.owner_id == user_id)
        .order_by(Publication.created.desc())
        .all()
    )


def _get_accessible_printers(user_id: int, db: Session) -> list[Printer]:
    owned = _get_owned_printers(user_id, db)
    for p in owned:
        p.ownership = "owned"
    seen = {p.id for p in owned}
    shared = [
        key.printer
        for key in _get_shared_keys(user_id, db)
        if key.is_active and key.printer_id not in seen
    ]
    for p in shared:
        p.ownership = "shared"
    return owned + shared

router = APIRouter(prefix="/design")

BLOCKED_SVG = {"image/svg+xml", "image/svg"}


def _resolve_host_safe(hostname: str) -> bool:
    """Return True only if hostname resolves exclusively to public IPs."""
    try:
        results = socket.getaddrinfo(hostname, None)
    except socket.gaierror:
        return False
    for result in results:
        ip = ipaddress.ip_address(result[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            return False
    return True


@router.get("", response_class=HTMLResponse)
async def design_page(request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    return templates.TemplateResponse(request, "design_tool.html", {"user": user})


@router.get("/status")
async def design_status(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return JSONResponse({"printers": [], "network": "down"})

    printers = _get_accessible_printers(user.id, db)
    printer_list = [
        {
            "address": p.device_address,
            "name": p.name or p.device_address,
            "online": registry.device_is_online(p.device_address),
            "ownership": p.ownership,
            "type": p.ownership,
        }
        for p in printers
    ]

    for pub in _get_owned_publications(user.id, db):
        online = any(
            registry.device_is_online(s.printer.device_address)
            for s in pub.subscriptions
        )
        printer_list.append({
            "address": f"pub:{pub.id}",
            "name": pub.title,
            "online": online,
            "ownership": "publication",
            "type": "publication",
            "subscriber_count": len(pub.subscriptions),
        })

    return JSONResponse({
        "printers": printer_list,
        "network": "up" if any(p["online"] for p in printer_list) else "down",
    })


@router.post("/fetch-image")
async def design_fetch_image(request: Request, url: str = Form(...), db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return JSONResponse({"error": "not authenticated"}, status_code=401)

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return JSONResponse({"error": "invalid URL"}, status_code=400)

    safe = await asyncio.to_thread(_resolve_host_safe, parsed.hostname or "")
    if not safe:
        return JSONResponse({"error": "URL not allowed"}, status_code=400)

    MAX = 10 * 1024 * 1024
    try:
        async with httpx.AsyncClient(follow_redirects=False, timeout=10.0) as client:
            async with client.stream("GET", url, headers={"User-Agent": "Mozilla/5.0"}) as resp:
                if resp.status_code >= 400:
                    return JSONResponse({"error": f"remote returned {resp.status_code}"}, status_code=502)
                ct = resp.headers.get("content-type", "")
                mime = ct.split(";")[0].strip().lower()
                if not mime.startswith("image/"):
                    return JSONResponse({"error": "URL is not an image"}, status_code=422)
                if mime in BLOCKED_SVG:
                    return JSONResponse({"error": "SVG images not supported"}, status_code=422)
                chunks = []
                total = 0
                async for chunk in resp.aiter_bytes(65536):
                    total += len(chunk)
                    if total > MAX:
                        return JSONResponse({"error": "image too large (max 10 MB)"}, status_code=413)
                    chunks.append(chunk)
    except Exception as e:
        return JSONResponse({"error": f"fetch failed: {e}"}, status_code=502)

    data = base64.b64encode(b"".join(chunks)).decode()
    return JSONResponse({"data": f"data:{mime};base64,{data}"})


@router.post("/print-image")
async def design_print_image(
    request: Request,
    image: UploadFile = File(...),
    dither: str = Form("false"),
    threshold: int = Form(128),
    no_face: str = Form("false"),
    printer_address: str = Form(""),
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    if not user:
        return JSONResponse({"error": "not authenticated"}, status_code=401)

    printers = _get_accessible_printers(user.id, db)
    if printer_address:
        printer = next((p for p in printers if p.device_address == printer_address), None)
    else:
        printer = next((p for p in printers if registry.device_is_online(p.device_address)), None) or (printers[0] if printers else None)
    if not printer:
        return JSONResponse({"error": "no printer"}, status_code=503)

    image_data = await image.read()
    try:
        pixels_image = image_encoding.png_pipeline(image_data, dither=dither == "true", threshold=threshold)
    except Exception as e:
        return JSONResponse({"error": f"image error: {e}"}, status_code=400)

    print_id = Message.get_next_print_id(db)
    cmd = encoders.encode_print(print_id, printer.device_address, pixels_image, face=no_face != "true", rotate_180=printer.rotate_180, cut_after_print=printer.cut_after_print, print_margin=printer.print_margin)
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
    printer.last_print_at = datetime.datetime.utcnow()
    db.commit()
    Message.prune_history(db, printer.id, user.print_history_amount)

    return JSONResponse({"status": "ok", "print_id": print_id})


def _resolve_targets(printer_address: str, user, db: Session):
    """Resolve the print target into a list of printers.

    Returns (printers, publication). ``printer_address`` may be a device
    address, empty (auto-pick), or ``pub:<id>`` to fan out to all printers
    subscribed to that publication.
    """
    if printer_address.startswith("pub:"):
        try:
            pub_id = int(printer_address[len("pub:"):])
        except ValueError:
            return [], None
        publication = (
            db.query(Publication)
            .options(joinedload(Publication.subscriptions).joinedload(PublicationSubscription.printer))
            .filter(Publication.id == pub_id, Publication.owner_id == user.id)
            .first()
        )
        if publication is None:
            return [], None
        return [s.printer for s in publication.subscriptions], publication

    printers = _get_accessible_printers(user.id, db)
    if printer_address:
        printer = next((p for p in printers if p.device_address == printer_address), None)
    else:
        printer = next((p for p in printers if registry.device_is_online(p.device_address)), None) or (printers[0] if printers else None)
    return ([printer] if printer else []), None


async def _send_to_printer(printer, pixels_image, *, no_face: str, sender_name: str, db: Session, keep: int) -> bool:
    """Encode and send a rendered image to one printer, recording a Message. Returns True if delivered."""
    print_id = Message.get_next_print_id(db)
    cmd = encoders.encode_print(
        print_id, printer.device_address, pixels_image,
        face=no_face != "true", rotate_180=printer.rotate_180, cut_after_print=printer.cut_after_print,
        print_margin=printer.print_margin,
    )
    sent = await registry.send_to_device(printer.device_address, cmd)

    buf = io.BytesIO()
    pixels_image.save(buf, format="PNG")
    msg = Message(
        pixels=buf.getvalue(),
        print_id=print_id,
        sender_name=sender_name,
        target_printer_id=printer.id,
    )
    db.add(msg)
    printer.last_print_at = datetime.datetime.utcnow()
    db.commit()
    Message.prune_history(db, printer.id, keep)
    return sent


@router.post("/print-json")
async def design_print_json(
    request: Request,
    blocks: str = Form(...),
    dither: str = Form("false"),
    threshold: int = Form(128),
    no_face: str = Form("false"),
    printer_address: str = Form(""),
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    if not user:
        return JSONResponse({"error": "not authenticated"}, status_code=401)

    targets, publication = _resolve_targets(printer_address, user, db)
    if not targets:
        if publication is not None:
            return JSONResponse({"error": "publication has no subscribers"}, status_code=503)
        return JSONResponse({"error": "no printer"}, status_code=503)

    try:
        block_list = json.loads(blocks)
        if not isinstance(block_list, list):
            raise ValueError("Expected a JSON array")
    except Exception as exc:
        return JSONResponse({"error": f"invalid blocks: {exc}"}, status_code=400)

    printername = publication.title if publication else (targets[0].name or "")
    try:
        rgba = design_renderer.render_blocks(block_list, username=user.display_name or "", printername=printername)
        pixels_image = image_encoding.png_pipeline(rgba, dither=dither == "true", threshold=threshold)
    except Exception as exc:
        return JSONResponse({"error": f"render error: {exc}"}, status_code=400)

    sender_name = f"publication:{publication.title}" if publication else user.username
    sent_count = 0
    for printer in targets:
        if await _send_to_printer(printer, pixels_image, no_face=no_face, sender_name=sender_name, db=db, keep=user.print_history_amount):
            sent_count += 1

    if sent_count == 0:
        return JSONResponse({"error": "could not reach printer"}, status_code=503)

    return JSONResponse({"status": "ok", "sent": sent_count, "targets": len(targets)})
