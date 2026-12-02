"""Printer management routes: overview, claim, print."""
import logging
import datetime

from fastapi import APIRouter, Request, Form, Depends, UploadFile, File, HTTPException
from fastapi.responses import RedirectResponse, HTMLResponse
from sqlalchemy import select, func
from sqlalchemy.orm import Session, joinedload

from server.db import get_db
from server.coding import claiming, image_encoding, encoders
from server.models.hardware import Bridge, Printer, ClaimCode, PrintKey, user_print_key
from server.models.messages import Message
from server.models.publications import Publication, PublicationSubscription
from server.protocol import registry
from server.models.user import User
from server.coding import design_renderer
from server.web.deps import templates, get_current_user, require_admin, require_user, flash

logger = logging.getLogger(__name__)

_WELCOME_BLOCKS = [
    {
        "type": "border",
        "thickness": 2,
        "stroke": "dashed",
    },
    {
        "type": "text",
        "text": "Successfully claimed printer \"{printername}\"\n\nHappy printing!\n~ Jasper ",
        "fontFamily": "sans-serif",
        "fontSize": 23,
        "bold": False,
        "align": "center",
        "layout": "word",
    },
    {
        "type": "border",
        "thickness": 2,
        "stroke": "dashed",
    },
]

_PASSWORD_RECOVERY_BLOCKS = [
    {
        "type": "border",
        "thickness": 2,
        "stroke": "dashed",
    },
    {
        "type": "text",
        "text": "Recovery code requested at {time}",
        "fontFamily": "sans-serif",
        "fontSize": 23,
        "bold": False,
        "align": "center",
        "layout": "word",
    },
    {
        "type": "text",
        "text": "{recovery_code}",
        "fontFamily": "sans-serif",
        "fontSize": 32,
        "bold": True,
        "align": "center",
        "layout": "word",
    },
    {
        "type": "border",
        "thickness": 2,
        "stroke": "dashed",
    },
]


router = APIRouter()


# @router.get("/", response_class=HTMLResponse)
# async def landing(request: Request, db: Session = Depends(get_db)):
#     user = get_current_user(request, db)
#     if user:
#         printers = _get_owned_printers(user.id, db)
#         pending_claims = _get_pending_claims(user.id, db)
#         shared_keys = _get_shared_keys(user.id, db)
#         publications = _get_subscribed_publications(user.id, db)
#         online = {p.device_address for p in printers if registry.device_is_online(p.device_address)}
#         online |= {k.printer.device_address for k in shared_keys if registry.device_is_online(k.printer.device_address)}
#         return templates.TemplateResponse(request, "dashboard.html", {
#             "user": user,
#             "printers": printers,
#             "pending_claims": pending_claims,
#             "shared_keys": shared_keys,
#             "publications": publications,
#             "online": online,
#         })
#     return templates.TemplateResponse(request, "landing.html")


@router.get("/", response_class=HTMLResponse)
@router.get("/printers", response_class=HTMLResponse)
async def printers_page(request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    Message.timeout_updates(db)
    printers = _get_owned_printers(user.id, db)
    pending_claims = _get_pending_claims(user.id, db)
    shared_keys = _get_shared_keys(user.id, db)
    online = {p.device_address for p in printers if registry.device_is_online(p.device_address)}
    online |= {k.printer.device_address for k in shared_keys if registry.device_is_online(k.printer.device_address)}
    printer_ids = [p.id for p in printers]
    last_messages = {}
    if printer_ids:
        latest_ids = (
            select(func.max(Message.id))
            .where(Message.target_printer_id.in_(printer_ids))
            .group_by(Message.target_printer_id)
        )
        last_messages = {
            m.target_printer_id: m
            for m in db.query(Message).filter(Message.id.in_(latest_ids)).all()
        }
    return templates.TemplateResponse(request, "overview.html", {
        "user": user,
        "printers": printers,
        "pending_claims": pending_claims,
        "shared_keys": shared_keys,
        "online": online,
        "last_messages": last_messages,
    })


@router.get("/admin", response_class=HTMLResponse)
async def admin_page(request: Request, db: Session = Depends(get_db)):
    user = require_admin(request, db)
    printers = (
        db.query(Printer)
        .options(joinedload(Printer.users))
        .order_by(Printer.created.desc(), Printer.id.desc())
        .all()
    )
    bridges = (
        db.query(Bridge)
        .order_by(Bridge.created.desc(), Bridge.id.desc())
        .all()
    )
    printers_online = {p.device_address for p in printers if registry.device_is_online(p.device_address)}
    bridges_online = {b.bridge_address for b in bridges if registry.get(b.bridge_address) is not None}
    return templates.TemplateResponse(request, "admin.html", {
        "user": user,
        # "num_users": len(db.query(User).all()),
        "users": db.query(User).order_by(User.created.desc(), User.id.desc()).all(),
        "printers": printers,
        "bridges": bridges,
        "printers_online": printers_online,
        "bridges_online": bridges_online,
    })


@router.post("/admin/printers/{printer_id}/delete")
async def admin_delete_printer(printer_id: int, request: Request, db: Session = Depends(get_db)):
    require_admin(request, db)
    printer = db.query(Printer).filter_by(id=printer_id).first()
    if printer is None:
        raise HTTPException(404)
    # Delete matching claim codes so the device address can be re-paired from scratch
    db.query(ClaimCode).filter_by(hardware_xor=printer.hardware_xor).delete()
    db.delete(printer)
    db.commit()
    flash(request, f"Printer {printer.device_address} fully deleted.")
    return RedirectResponse("/admin", status_code=303)


@router.post("/admin/bridges/{bridge_id}/delete")
async def admin_delete_bridge(bridge_id: int, request: Request, db: Session = Depends(get_db)):
    require_admin(request, db)
    bridge = db.query(Bridge).filter_by(id=bridge_id).first()
    if bridge is None:
        raise HTTPException(404)
    db.delete(bridge)
    db.commit()
    flash(request, f"Bridge {bridge.bridge_address} deleted.")
    return RedirectResponse("/admin", status_code=303)


@router.get("/claim", response_class=HTMLResponse)
async def claim_page(request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    return templates.TemplateResponse(request, "claim.html", {
        "user": user,
        "claim_code": "",
        "printer_name": "",
        "conflict_printer": None,
        "allow_announcements": True,
        "print_welcome": True,
    })


@router.post("/claim")
async def claim_submit(
    request: Request,
    claim_code: str = Form(...),
    printer_name: str = Form(...),
    overwrite_existing: bool = Form(False),
    allow_announcements: bool = Form(False),
    print_welcome: bool = Form(False),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    printer_name = printer_name.strip()
    try:
        hardware_xor, link_key = claiming.process_claim_code(claim_code)
    except claiming.InvalidClaimCode as e:
        flash(request, f"Invalid claim code: {e}")
        return templates.TemplateResponse(request, "claim.html", {
            "user": user,
            "claim_code": claim_code,
            "printer_name": printer_name,
            "conflict_printer": None,
            "allow_announcements": allow_announcements,
            "print_welcome": print_welcome,
        }, status_code=400)

    code = claiming.canonicalize(claim_code)
    existing = db.query(ClaimCode).filter_by(claim_code=code).first()
    if existing and existing.by_id != user.id:
        flash(request, f"That claim code is already in use by another user.")
        return templates.TemplateResponse(request, "claim.html", {
            "user": user,
            "claim_code": claim_code,
            "printer_name": printer_name,
            "conflict_printer": None,
            "allow_announcements": allow_announcements,
            "print_welcome": print_welcome,
        }, status_code=400)

    printer = db.query(Printer).filter_by(hardware_xor=hardware_xor).first()
    already_owned = printer is not None and _user_has_printer(printer, user.id)
    if already_owned and not overwrite_existing:
        return templates.TemplateResponse(request, "claim.html", {
            "user": user,
            "claim_code": code,
            "printer_name": printer_name,
            "conflict_printer": printer,
            "allow_announcements": allow_announcements,
            "print_welcome": print_welcome,
        }, status_code=409)

    if existing is None:
        existing = ClaimCode(
            by_id=user.id,
            hardware_xor=hardware_xor,
            claim_code=code,
            name=printer_name,
        )
        db.add(existing)
    else:
        existing.hardware_xor = hardware_xor
        existing.name = printer_name

    if printer is not None:
        # A printer has a single owner. Claiming reassigns it to the new user,
        # removing any previous owner. Sharing is done via print keys, not ownership.
        printer.users = [user]
        printer.used_claim_code = code
        if printer.name is None or already_owned:
            printer.name = printer_name
        printer.allow_announcements = allow_announcements

        bridge_conn = registry.find_bridge_for_key_install(printer.device_address)
        if bridge_conn:
            import asyncio
            command_id = Message.get_next_print_id(db)
            cmd = encoders.encode_add_key(command_id, printer.device_address, code)
            asyncio.create_task(bridge_conn.send(cmd))
            registry.clear_pending_key(printer.device_address)

    db.commit()

    if print_welcome and printer is not None:
        try:
            import io as _io
            rgba = design_renderer.render_blocks(_WELCOME_BLOCKS, username=user.display_name or "", printername=printer_name)
            welcome_image = image_encoding.png_pipeline(rgba)
            buf = _io.BytesIO()
            welcome_image.save(buf, format="PNG")
            print_id = Message.get_next_print_id(db)
            cmd = encoders.encode_print(print_id, printer.device_address, welcome_image, rotate_180=printer.rotate_180, cut_after_print=printer.cut_after_print)
            sent = await registry.send_to_device(printer.device_address, cmd)
            if sent:
                msg = Message(
                    pixels=buf.getvalue(),
                    print_id=print_id,
                    sender_name="system",
                    target_printer_id=printer.id,
                )
                db.add(msg)
                printer.last_print_at = datetime.datetime.utcnow()
                printer.times_used += 1
                db.commit()
                Message.prune_history(db, printer.id, user.print_history_amount)
        except Exception:
            logger.exception("Failed to send welcome message to printer %s", printer.device_address)

    flash(request, f"Printer '{printer_name}' claimed. You might need to power-cycle the printer to complete pairing.")
    return RedirectResponse("/", status_code=303)


@router.get("/printer/{printer_id}", response_class=HTMLResponse)
async def printer_detail(printer_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    printer, is_owner = _get_accessible_printer(printer_id, user.id, db)
    if not is_owner:
        return RedirectResponse(f"/printer/{printer_id}/print", status_code=303)
    Message.timeout_updates(db)
    messages = (
        db.query(Message)
        .filter_by(target_printer_id=printer_id)
        .order_by(Message.created.desc())
        .limit(10)
        .all()
    )
    return templates.TemplateResponse(request, "printer.html", {
        "user": user, "printer": printer, "is_owner": True,
        "messages": messages, "last_message": messages[0] if messages else None,
        "is_online": registry.device_is_online(printer.device_address),
        "key_is_active": True,
    })


@router.get("/printer/{printer_id}/print", response_class=HTMLResponse)
async def print_page(printer_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    printer, is_owner = _get_accessible_printer(printer_id, user.id, db)
    if not is_owner and not _user_has_active_key_access(printer_id, user.id, db):
        flash(request, "Your print key has been disabled.")
        return RedirectResponse(f"/printer/{printer_id}", status_code=303)
    return templates.TemplateResponse(request, "print.html", {
        "user": user, "printer": printer,
        "is_online": registry.device_is_online(printer.device_address),
    })


@router.post("/printer/{printer_id}/print")
async def print_submit(
    printer_id: int,
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    printer, is_owner = _get_accessible_printer(printer_id, user.id, db)
    if not is_owner and not _user_has_active_key_access(printer_id, user.id, db):
        flash(request, "Your print key has been disabled.")
        return RedirectResponse(f"/printer/{printer_id}", status_code=303)

    pixels_image, err = await _process_upload(file)
    if err:
        flash(request, err)
        return RedirectResponse(f"/printer/{printer_id}/print", status_code=303)

    return await _send_print(request, db, printer, pixels_image, sender_name=user.username, keep=user.print_history_amount)


@router.post("/printer/{printer_id}/printkey/add")
async def add_print_key(
    printer_id: int,
    request: Request,
    label: str = Form(""),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    printer = _get_owned_printer(printer_id, user.id, db)
    key = PrintKey(printer_id=printer.id, secret=PrintKey.generate_secret(), label=label.strip())
    db.add(key)
    db.commit()
    return RedirectResponse(f"/printer/{printer_id}", status_code=303)


@router.post("/printer/{printer_id}/printkey/{key_id}/toggle")
async def toggle_print_key(
    printer_id: int, key_id: int, request: Request, db: Session = Depends(get_db)
):
    user = require_user(request, db)
    printer = _get_owned_printer(printer_id, user.id, db)
    key = db.query(PrintKey).filter_by(id=key_id, printer_id=printer.id).first()
    if key:
        key.is_active = not key.is_active
        db.commit()
    return RedirectResponse(f"/printer/{printer_id}", status_code=303)


@router.post("/printer/{printer_id}/printkey/{key_id}/delete")
async def delete_print_key(
    printer_id: int, key_id: int, request: Request, db: Session = Depends(get_db)
):
    user = require_user(request, db)
    printer = _get_owned_printer(printer_id, user.id, db)
    key = db.query(PrintKey).filter_by(id=key_id, printer_id=printer.id).first()
    if key and not key.is_active:
        db.delete(key)
        db.commit()
    return RedirectResponse(f"/printer/{printer_id}", status_code=303)


@router.get("/printers/add-by-key", response_class=HTMLResponse)
async def add_by_key_page(request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    return templates.TemplateResponse(request, "add_by_key.html", {"user": user, "key_value": ""})


@router.post("/printers/add-by-key")
async def add_by_key_submit(
    request: Request,
    key_value: str = Form(...),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    key_value = key_value.strip()
    print_key = (
        db.query(PrintKey)
        .filter_by(secret=key_value)
        .first()
    )
    if print_key is None or not print_key.is_active:
        flash(request, "Print key not found or disabled.")
        return templates.TemplateResponse(request, "add_by_key.html", {"user": user, "key_value": key_value}, status_code=400)

    if _user_has_printer(print_key.printer, user.id):
        flash(request, "You already own this printer.")
        return RedirectResponse("/printers", status_code=303)

    if user in print_key.users:
        flash(request, "You already have access to this printer via this key.")
        return RedirectResponse("/printers", status_code=303)

    print_key.users.append(user)
    db.commit()
    printer_name = print_key.printer.name or print_key.printer.device_address
    flash(request, f"Access granted to '{printer_name}'.")
    return RedirectResponse("/printers", status_code=303)


@router.post("/printer/{printer_id}/rename")
async def rename_printer(
    printer_id: int,
    request: Request,
    name: str = Form(...),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    printer = _get_owned_printer(printer_id, user.id, db)
    printer.name = name.strip() or None
    db.commit()
    flash(request, "Printer renamed.")
    return RedirectResponse(f"/printer/{printer_id}", status_code=303)


@router.post("/printer/{printer_id}/toggle_rotate_180")
async def toggle_rotate_180(printer_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    printer = _get_owned_printer(printer_id, user.id, db)
    printer.rotate_180 = not printer.rotate_180
    db.commit()
    return RedirectResponse(f"/printer/{printer_id}", status_code=303)

@router.post("/printer/{printer_id}/toggle_cut_after_print")
async def toggle_cut_after_print(printer_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    printer = _get_owned_printer(printer_id, user.id, db)
    printer.cut_after_print = not printer.cut_after_print
    db.commit()
    return RedirectResponse(f"/printer/{printer_id}", status_code=303)

@router.post("/printer/{printer_id}/set_print_margin")
async def set_print_margin(printer_id: int, request: Request, print_margin: int = Form(...), db: Session = Depends(get_db)):
    user = require_user(request, db)
    printer = _get_owned_printer(printer_id, user.id, db)
    printer.print_margin = max(0, min(200, print_margin))
    db.commit()
    return RedirectResponse(f"/printer/{printer_id}", status_code=303)


@router.post("/printer/{printer_id}/remove")
async def remove_printer(printer_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    # printer = _get_owned_printer(printer_id, user.id, db)
    # printer.users = [printer_user for printer_user in printer.users if printer_user.id != user.id]
    # db.commit()
    # printer = db.query(Printer).filter_by(id=printer_id).first()
    printer = _get_owned_printer(printer_id, user.id, db)
    if printer is None:
        raise HTTPException(404)
    # Delete matching claim codes so the device address can be re-paired from scratch
    db.query(ClaimCode).filter_by(hardware_xor=printer.hardware_xor).delete()
    db.delete(printer)
    db.commit()
    flash(request, "Printer removed.")
    return RedirectResponse("/printers", status_code=303)


@router.get("/claim/{claim_id}/delete")
async def delete_claim(claim_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    claim = db.query(ClaimCode).filter_by(id=claim_id, by_id=user.id).first()
    if claim is None:
        raise HTTPException(404)
    db.delete(claim)
    db.commit()
    flash(request, "Pending claim removed.")
    return RedirectResponse("/printers", status_code=303)


@router.post("/printer/{printer_id}/message/{message_id}/reprint")
async def reprint(
    printer_id: int, message_id: int, request: Request, db: Session = Depends(get_db)
):
    user = require_user(request, db)
    printer = _get_owned_printer(printer_id, user.id, db)
    msg = db.query(Message).filter_by(id=message_id, target_printer_id=printer.id).first()
    if msg is None:
        raise HTTPException(404)

    pixels_image = image_encoding.png_pipeline(msg.pixels)
    return await _send_print(request, db, printer, pixels_image, sender_name=user.username, keep=user.print_history_amount)


# --- helpers ---

def _get_accessible_printer(printer_id: int, user_id: int, db: Session) -> tuple[Printer, bool]:
    """Returns (printer, is_owner). Raises 404 if user has no access at all.

    Key users only pass when their key is active — a disabled key is treated as no access.
    """
    printer = (
        db.query(Printer)
        .join(Printer.users)
        .filter(Printer.id == printer_id, User.id == user_id)
        .first()
    )
    if printer:
        return printer, True
    printer = (
        db.query(Printer)
        .join(PrintKey, PrintKey.printer_id == Printer.id)
        .join(user_print_key, user_print_key.c.print_key_id == PrintKey.id)
        .filter(
            Printer.id == printer_id,
            user_print_key.c.user_id == user_id,
            PrintKey.is_active == True,
        )
        .first()
    )
    if printer:
        return printer, False
    raise HTTPException(404)


def _user_has_active_key_access(printer_id: int, user_id: int, db: Session) -> bool:
    return (
        db.query(PrintKey)
        .join(user_print_key, user_print_key.c.print_key_id == PrintKey.id)
        .filter(
            PrintKey.printer_id == printer_id,
            PrintKey.is_active == True,
            user_print_key.c.user_id == user_id,
        )
        .first()
    ) is not None


def _get_owned_printer(printer_id: int, user_id: int, db: Session) -> Printer:
    printer = (
        db.query(Printer)
        .join(Printer.users)
        .filter(Printer.id == printer_id, User.id == user_id)
        .first()
    )
    if printer is None:
        raise HTTPException(404)
    return printer


def _get_owned_printers(user_id: int, db: Session) -> list[Printer]:
    printers = (
        db.query(Printer)
        .join(Printer.users)
        .filter(User.id == user_id)
        .order_by(Printer.created.desc(), Printer.id.desc())
        .all()
    )
    for printer in printers:
        printer.ownership = "owned"
    return printers


def _get_pending_claims(user_id: int, db: Session) -> list[ClaimCode]:
    return (
        db.query(ClaimCode)
        .outerjoin(Printer, Printer.hardware_xor == ClaimCode.hardware_xor)
        .filter(ClaimCode.by_id == user_id, Printer.id.is_(None))
        .order_by(ClaimCode.created.desc(), ClaimCode.id.desc())
        .all()
    )


def _get_shared_keys(user_id: int, db: Session) -> list[PrintKey]:
    """Return PrintKey objects the user added to their account (active and inactive)."""
    printers = (
        db.query(PrintKey)
        .join(user_print_key, user_print_key.c.print_key_id == PrintKey.id)
        .filter(user_print_key.c.user_id == user_id)
        .options(joinedload(PrintKey.printer))
        .order_by(PrintKey.created.desc())
        .all()
    )
    for printer in printers:
        printer.ownership = "shared"
    return printers


def _get_subscribed_publications(user_id: int, db: Session) -> list[dict]:
    """Publications the user subscribed to, deduped by publication.

    Each entry: publication, printer count, last print date across the user's
    subscribed printers for that publication.
    """
    subs = (
        db.query(PublicationSubscription)
        .options(joinedload(PublicationSubscription.publication).joinedload(Publication.owner))
        .filter(PublicationSubscription.subscriber_id == user_id)
        .all()
    )

    by_publication: dict[int, dict] = {}
    for sub in subs:
        entry = by_publication.setdefault(sub.publication_id, {"publication": sub.publication, "printer_ids": []})
        entry["printer_ids"].append(sub.printer_id)

    publications = []
    for entry in by_publication.values():
        publication = entry["publication"]
        last_print = db.execute(
            select(func.max(Message.created)).where(
                Message.sender_name == f"publication:{publication.title}",
                Message.target_printer_id.in_(entry["printer_ids"]),
            )
        ).scalar()
        publications.append({
            "publication": publication,
            "printer_count": len(entry["printer_ids"]),
            "last_print_at": last_print,
        })

    publications.sort(key=lambda p: p["publication"].title.lower())
    return publications


def _user_has_printer(printer: Printer, user_id: int) -> bool:
    return any(u.id == user_id for u in printer.users)


async def _process_upload(file: UploadFile):
    if not file.content_type or not file.content_type.startswith("image/"):
        return None, "Please upload an image file."
    data = await file.read()
    try:
        image = image_encoding.png_pipeline(data)
        return image, None
    except Exception as e:
        return None, f"Could not process image: {e}"


async def _send_print(request, db, printer, pixels_image, sender_name="", keep: int = 10):
    import io as _io
    if printer.rotate_180:
        pixels_image = pixels_image.rotate(180)
    buf = _io.BytesIO()
    pixels_image.save(buf, format="PNG")
    pixels_bytes = buf.getvalue()

    print_id = Message.get_next_print_id(db)
    cmd = encoders.encode_print(print_id, printer.device_address, pixels_image, rotate_180=printer.rotate_180, cut_after_print=printer.cut_after_print)

    sent = await registry.send_to_device(printer.device_address, cmd)
    if not sent:
        flash(request, "Could not reach printer.")
        return RedirectResponse(f"/printer/{printer.id}/print", status_code=303)

    msg = Message(
        pixels=pixels_bytes,
        print_id=print_id,
        sender_name=sender_name,
        target_printer_id=printer.id,
    )
    db.add(msg)
    printer.last_print_at = datetime.datetime.utcnow()
    printer.times_used += 1
    db.commit()
    Message.prune_history(db, printer.id, keep)

    flash(request, "Sent to printer.")
    return RedirectResponse(f"/printer/{printer.id}", status_code=303)
