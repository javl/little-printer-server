"""Publication (publication/subscription) routes."""
import io
import datetime
import logging

from fastapi import APIRouter, Request, Depends, UploadFile, File, Form, HTTPException
from fastapi.responses import RedirectResponse, HTMLResponse, Response
from PIL import Image
from sqlalchemy.orm import Session, joinedload

from server.db import get_db
from server.models.publications import Publication, PublicationSubscription
from server.models.hardware import Printer
from server.models.messages import Message
from server.models.user import User
from server.coding import image_encoding, encoders
from server.protocol import registry
from server.web.deps import templates, require_user, get_current_user, flash

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/publications", response_class=HTMLResponse)
async def publications_list(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    publications = (
        db.query(Publication)
        .options(joinedload(Publication.owner), joinedload(Publication.subscriptions))
        .order_by(Publication.created.desc())
        .all()
    )
    return templates.TemplateResponse(request, "publications.html", {
        "user": user, "publications": publications,
    })


@router.get("/publications/create", response_class=HTMLResponse)
async def publication_create_page(request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    return templates.TemplateResponse(request, "publication_create.html", {
        "user": user, "publication": None,
    })


@router.post("/publications/create")
async def publication_create_submit(
    request: Request,
    title: str = Form(...),
    description: str = Form(""),
    cover_image: UploadFile = File(None),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    title = title.strip()
    if not title:
        flash(request, "Title is required.")
        return RedirectResponse("/publications/create", status_code=303)

    cover_bytes = None
    if cover_image and cover_image.filename:
        data = await cover_image.read()
        try:
            cover_bytes = _process_cover_image(data)
        except Exception as e:
            flash(request, f"Could not process cover image: {e}")
            return RedirectResponse("/publications/create", status_code=303)

    publication = Publication(
        owner_id=user.id,
        title=title,
        description=description.strip() or None,
        cover_image=cover_bytes,
        key=Publication.generate_key(),
    )
    db.add(publication)
    db.commit()
    flash(request, f"Publication '{title}' created.")
    return RedirectResponse(f"/publications/{publication.id}", status_code=303)


@router.get("/publications/{publication_id}", response_class=HTMLResponse)
async def publication_detail(publication_id: int, request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    publication = (
        db.query(Publication)
        .options(
            joinedload(Publication.owner),
            joinedload(Publication.subscriptions).joinedload(PublicationSubscription.printer),
            joinedload(Publication.subscriptions).joinedload(PublicationSubscription.subscriber),
        )
        .filter(Publication.id == publication_id)
        .first()
    )
    if publication is None:
        raise HTTPException(404)

    is_owner = user is not None and user.id == publication.owner_id

    subscribed_printer_ids = {s.printer_id for s in publication.subscriptions}
    user_printers = []       # owned printers not yet subscribed
    user_subscriptions = []  # this user's subscriptions to this publication

    if user:
        owned = (
            db.query(Printer)
            .join(Printer.users)
            .filter(User.id == user.id)
            .all()
        )
        user_printers = [p for p in owned if p.id not in subscribed_printer_ids]
        user_subscriptions = [s for s in publication.subscriptions if s.subscriber_id == user.id]

    online = {
        s.printer.device_address
        for s in publication.subscriptions
        if registry.device_is_online(s.printer.device_address)
    }

    return templates.TemplateResponse(request, "publication_detail.html", {
        "user": user,
        "publication": publication,
        "is_owner": is_owner,
        "user_printers": user_printers,
        "user_subscriptions": user_subscriptions,
        "online": online,
    })


@router.get("/publications/{publication_id}/image")
async def publication_image(publication_id: int, db: Session = Depends(get_db)):
    publication = db.query(Publication).filter_by(id=publication_id).first()
    if publication is None or not publication.cover_image:
        raise HTTPException(404)
    return Response(content=publication.cover_image, media_type="image/png")


@router.get("/publications/{publication_id}/edit", response_class=HTMLResponse)
async def publication_edit_page(publication_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    publication = db.query(Publication).filter_by(id=publication_id, owner_id=user.id).first()
    if publication is None:
        raise HTTPException(404)
    return templates.TemplateResponse(request, "publication_create.html", {
        "user": user, "publication": publication,
    })


@router.post("/publications/{publication_id}/edit")
async def publication_edit_submit(
    publication_id: int,
    request: Request,
    title: str = Form(...),
    description: str = Form(""),
    cover_image: UploadFile = File(None),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    publication = db.query(Publication).filter_by(id=publication_id, owner_id=user.id).first()
    if publication is None:
        raise HTTPException(404)

    title = title.strip()
    if not title:
        flash(request, "Title is required.")
        return RedirectResponse(f"/publications/{publication_id}/edit", status_code=303)

    publication.title = title
    publication.description = description.strip() or None

    if cover_image and cover_image.filename:
        data = await cover_image.read()
        try:
            publication.cover_image = _process_cover_image(data)
        except Exception as e:
            flash(request, f"Could not process cover image: {e}")
            return RedirectResponse(f"/publications/{publication_id}/edit", status_code=303)

    db.commit()
    flash(request, "Publication updated.")
    return RedirectResponse(f"/publications/{publication_id}", status_code=303)


@router.post("/publications/{publication_id}/regenerate-key")
async def publication_regenerate_key(publication_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    publication = db.query(Publication).filter_by(id=publication_id, owner_id=user.id).first()
    if publication is None:
        raise HTTPException(404)
    # Replaces the key without touching subscriptions; old key stops working.
    publication.key = Publication.generate_key()
    db.commit()
    flash(request, "Publication print key regenerated. The old key no longer works.")
    return RedirectResponse(f"/publications/{publication_id}", status_code=303)


@router.post("/publications/{publication_id}/delete")
async def publication_delete(publication_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    publication = db.query(Publication).filter_by(id=publication_id, owner_id=user.id).first()
    if publication is None:
        raise HTTPException(404)
    db.delete(publication)
    db.commit()
    flash(request, f"Publication '{publication.title}' deleted.")
    return RedirectResponse("/publications", status_code=303)


@router.post("/publications/{publication_id}/subscribe")
async def publication_subscribe(
    publication_id: int,
    request: Request,
    printer_id: int = Form(...),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    publication = db.query(Publication).filter_by(id=publication_id).first()
    if publication is None:
        raise HTTPException(404)

    printer = (
        db.query(Printer)
        .join(Printer.users)
        .filter(Printer.id == printer_id, User.id == user.id)
        .first()
    )
    if printer is None:
        raise HTTPException(403, "You don't own this printer.")

    existing = db.query(PublicationSubscription).filter_by(publication_id=publication_id, printer_id=printer_id).first()
    if existing:
        flash(request, "This printer is already subscribed.")
    else:
        sub = PublicationSubscription(publication_id=publication_id, printer_id=printer_id, subscriber_id=user.id)
        db.add(sub)
        db.commit()
        flash(request, f"'{printer.name or printer.device_address}' subscribed to '{publication.title}'.")

    return RedirectResponse(f"/publications/{publication_id}", status_code=303)


@router.post("/publications/{publication_id}/unsubscribe/{subscription_id}")
async def publication_unsubscribe(
    publication_id: int,
    subscription_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    sub = db.query(PublicationSubscription).filter_by(id=subscription_id, publication_id=publication_id).first()
    if sub is None:
        raise HTTPException(404)

    # Must own the printer OR be the publication owner to remove a subscription
    owns_printer = (
        db.query(Printer)
        .join(Printer.users)
        .filter(Printer.id == sub.printer_id, User.id == user.id)
        .first()
    ) is not None
    is_publication_owner = user.id == sub.publication.owner_id

    if not owns_printer and not is_publication_owner:
        raise HTTPException(403)

    db.delete(sub)
    db.commit()
    flash(request, "Printer unsubscribed.")
    return RedirectResponse(f"/publications/{publication_id}", status_code=303)


@router.post("/publications/{publication_id}/publish")
async def publication_publish(
    publication_id: int,
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    publication = (
        db.query(Publication)
        .options(joinedload(Publication.subscriptions).joinedload(PublicationSubscription.printer))
        .filter(Publication.id == publication_id, Publication.owner_id == user.id)
        .first()
    )
    if publication is None:
        raise HTTPException(404)

    if not file.content_type or not file.content_type.startswith("image/"):
        flash(request, "Please upload an image file.")
        return RedirectResponse(f"/publications/{publication_id}", status_code=303)

    data = await file.read()
    try:
        pixels_image = image_encoding.png_pipeline(data)
    except Exception as e:
        flash(request, f"Could not process image: {e}")
        return RedirectResponse(f"/publications/{publication_id}", status_code=303)

    if not publication.subscriptions:
        flash(request, "No subscribers yet.")
        return RedirectResponse(f"/publications/{publication_id}", status_code=303)

    buf = io.BytesIO()
    pixels_image.save(buf, format="PNG")
    pixels_png = buf.getvalue()

    sent_count = 0
    failed_count = 0

    for sub in publication.subscriptions:
        printer = sub.printer
        send_image = pixels_image.rotate(180) if printer.rotate_180 else pixels_image
        print_id = Message.get_next_print_id(db)
        cmd = encoders.encode_print(
            print_id, printer.device_address, send_image,
            rotate_180=printer.rotate_180, cut_after_print=printer.cut_after_print,
        )
        sent = await registry.send_to_device(printer.device_address, cmd)

        msg = Message(
            pixels=pixels_png,
            print_id=print_id,
            sender_name=f"publication:{publication.title}",
            target_printer_id=printer.id,
        )
        db.add(msg)
        printer.last_print_at = datetime.datetime.utcnow()
        printer.times_used += 1
        db.commit()
        keep = max((u.print_history_amount for u in printer.users), default=10)
        Message.prune_history(db, printer.id, keep)

        if sent:
            sent_count += 1
        else:
            failed_count += 1

    parts = [f"Published to {sent_count} printer(s)."]
    if failed_count:
        parts.append(f"{failed_count} offline.")
    flash(request, " ".join(parts))
    return RedirectResponse(f"/publications/{publication_id}", status_code=303)


@router.post("/publications/subscription/{subscription_id}/cancel")
async def subscription_cancel_from_printer(
    subscription_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    """Unsubscribe triggered from the printer detail page; redirects back there."""
    user = require_user(request, db)
    sub = db.query(PublicationSubscription).filter_by(id=subscription_id).first()
    if sub is None:
        raise HTTPException(404)

    printer = (
        db.query(Printer)
        .join(Printer.users)
        .filter(Printer.id == sub.printer_id, User.id == user.id)
        .first()
    )
    if printer is None:
        raise HTTPException(403)

    printer_id = sub.printer_id
    db.delete(sub)
    db.commit()
    flash(request, "Unsubscribed from publication.")
    return RedirectResponse(f"/printer/{printer_id}", status_code=303)


def _process_cover_image(data: bytes, max_width: int = 600) -> bytes:
    img = Image.open(io.BytesIO(data)).convert("RGB")
    if img.width > max_width:
        ratio = max_width / img.width
        img = img.resize((max_width, int(img.height * ratio)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
