"""Feed (publication/subscription) routes."""
import io
import datetime
import logging

from fastapi import APIRouter, Request, Depends, UploadFile, File, Form, HTTPException
from fastapi.responses import RedirectResponse, HTMLResponse, Response
from PIL import Image
from sqlalchemy.orm import Session, joinedload

from server.db import get_db
from server.models.feeds import Feed, FeedSubscription
from server.models.hardware import Printer
from server.models.messages import Message
from server.models.user import User
from server.coding import image_encoding, encoders
from server.protocol import registry
from server.web.deps import templates, require_user, get_current_user, flash

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/feeds", response_class=HTMLResponse)
async def feeds_list(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    feeds = (
        db.query(Feed)
        .options(joinedload(Feed.owner), joinedload(Feed.subscriptions))
        .order_by(Feed.created.desc())
        .all()
    )
    return templates.TemplateResponse(request, "feeds.html", {
        "user": user, "feeds": feeds,
    })


@router.get("/feeds/create", response_class=HTMLResponse)
async def feed_create_page(request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    return templates.TemplateResponse(request, "feed_create.html", {
        "user": user, "feed": None,
    })


@router.post("/feeds/create")
async def feed_create_submit(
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
        return RedirectResponse("/feeds/create", status_code=303)

    cover_bytes = None
    if cover_image and cover_image.filename:
        data = await cover_image.read()
        try:
            cover_bytes = _process_cover_image(data)
        except Exception as e:
            flash(request, f"Could not process cover image: {e}")
            return RedirectResponse("/feeds/create", status_code=303)

    feed = Feed(
        owner_id=user.id,
        title=title,
        description=description.strip() or None,
        cover_image=cover_bytes,
    )
    db.add(feed)
    db.commit()
    flash(request, f"Feed '{title}' created.")
    return RedirectResponse(f"/feeds/{feed.id}", status_code=303)


@router.get("/feeds/{feed_id}", response_class=HTMLResponse)
async def feed_detail(feed_id: int, request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    feed = (
        db.query(Feed)
        .options(
            joinedload(Feed.owner),
            joinedload(Feed.subscriptions).joinedload(FeedSubscription.printer),
            joinedload(Feed.subscriptions).joinedload(FeedSubscription.subscriber),
        )
        .filter(Feed.id == feed_id)
        .first()
    )
    if feed is None:
        raise HTTPException(404)

    is_owner = user is not None and user.id == feed.owner_id

    subscribed_printer_ids = {s.printer_id for s in feed.subscriptions}
    user_printers = []       # owned printers not yet subscribed
    user_subscriptions = []  # this user's subscriptions to this feed

    if user:
        owned = (
            db.query(Printer)
            .join(Printer.users)
            .filter(User.id == user.id)
            .all()
        )
        user_printers = [p for p in owned if p.id not in subscribed_printer_ids]
        user_subscriptions = [s for s in feed.subscriptions if s.subscriber_id == user.id]

    online = {
        s.printer.device_address
        for s in feed.subscriptions
        if registry.device_is_online(s.printer.device_address)
    }

    return templates.TemplateResponse(request, "feed_detail.html", {
        "user": user,
        "feed": feed,
        "is_owner": is_owner,
        "user_printers": user_printers,
        "user_subscriptions": user_subscriptions,
        "online": online,
    })


@router.get("/feeds/{feed_id}/image")
async def feed_image(feed_id: int, db: Session = Depends(get_db)):
    feed = db.query(Feed).filter_by(id=feed_id).first()
    if feed is None or not feed.cover_image:
        raise HTTPException(404)
    return Response(content=feed.cover_image, media_type="image/png")


@router.get("/feeds/{feed_id}/edit", response_class=HTMLResponse)
async def feed_edit_page(feed_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    feed = db.query(Feed).filter_by(id=feed_id, owner_id=user.id).first()
    if feed is None:
        raise HTTPException(404)
    return templates.TemplateResponse(request, "feed_create.html", {
        "user": user, "feed": feed,
    })


@router.post("/feeds/{feed_id}/edit")
async def feed_edit_submit(
    feed_id: int,
    request: Request,
    title: str = Form(...),
    description: str = Form(""),
    cover_image: UploadFile = File(None),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    feed = db.query(Feed).filter_by(id=feed_id, owner_id=user.id).first()
    if feed is None:
        raise HTTPException(404)

    title = title.strip()
    if not title:
        flash(request, "Title is required.")
        return RedirectResponse(f"/feeds/{feed_id}/edit", status_code=303)

    feed.title = title
    feed.description = description.strip() or None

    if cover_image and cover_image.filename:
        data = await cover_image.read()
        try:
            feed.cover_image = _process_cover_image(data)
        except Exception as e:
            flash(request, f"Could not process cover image: {e}")
            return RedirectResponse(f"/feeds/{feed_id}/edit", status_code=303)

    db.commit()
    flash(request, "Feed updated.")
    return RedirectResponse(f"/feeds/{feed_id}", status_code=303)


@router.post("/feeds/{feed_id}/delete")
async def feed_delete(feed_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    feed = db.query(Feed).filter_by(id=feed_id, owner_id=user.id).first()
    if feed is None:
        raise HTTPException(404)
    db.delete(feed)
    db.commit()
    flash(request, f"Feed '{feed.title}' deleted.")
    return RedirectResponse("/feeds", status_code=303)


@router.post("/feeds/{feed_id}/subscribe")
async def feed_subscribe(
    feed_id: int,
    request: Request,
    printer_id: int = Form(...),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    feed = db.query(Feed).filter_by(id=feed_id).first()
    if feed is None:
        raise HTTPException(404)

    printer = (
        db.query(Printer)
        .join(Printer.users)
        .filter(Printer.id == printer_id, User.id == user.id)
        .first()
    )
    if printer is None:
        raise HTTPException(403, "You don't own this printer.")

    existing = db.query(FeedSubscription).filter_by(feed_id=feed_id, printer_id=printer_id).first()
    if existing:
        flash(request, "This printer is already subscribed.")
    else:
        sub = FeedSubscription(feed_id=feed_id, printer_id=printer_id, subscriber_id=user.id)
        db.add(sub)
        db.commit()
        flash(request, f"'{printer.name or printer.device_address}' subscribed to '{feed.title}'.")

    return RedirectResponse(f"/feeds/{feed_id}", status_code=303)


@router.post("/feeds/{feed_id}/unsubscribe/{subscription_id}")
async def feed_unsubscribe(
    feed_id: int,
    subscription_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    sub = db.query(FeedSubscription).filter_by(id=subscription_id, feed_id=feed_id).first()
    if sub is None:
        raise HTTPException(404)

    # Must own the printer OR be the feed owner to remove a subscription
    owns_printer = (
        db.query(Printer)
        .join(Printer.users)
        .filter(Printer.id == sub.printer_id, User.id == user.id)
        .first()
    ) is not None
    is_feed_owner = user.id == sub.feed.owner_id

    if not owns_printer and not is_feed_owner:
        raise HTTPException(403)

    db.delete(sub)
    db.commit()
    flash(request, "Printer unsubscribed.")
    return RedirectResponse(f"/feeds/{feed_id}", status_code=303)


@router.post("/feeds/{feed_id}/publish")
async def feed_publish(
    feed_id: int,
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    feed = (
        db.query(Feed)
        .options(joinedload(Feed.subscriptions).joinedload(FeedSubscription.printer))
        .filter(Feed.id == feed_id, Feed.owner_id == user.id)
        .first()
    )
    if feed is None:
        raise HTTPException(404)

    if not file.content_type or not file.content_type.startswith("image/"):
        flash(request, "Please upload an image file.")
        return RedirectResponse(f"/feeds/{feed_id}", status_code=303)

    data = await file.read()
    try:
        pixels_image = image_encoding.png_pipeline(data)
    except Exception as e:
        flash(request, f"Could not process image: {e}")
        return RedirectResponse(f"/feeds/{feed_id}", status_code=303)

    if not feed.subscriptions:
        flash(request, "No subscribers yet.")
        return RedirectResponse(f"/feeds/{feed_id}", status_code=303)

    buf = io.BytesIO()
    pixels_image.save(buf, format="PNG")
    pixels_png = buf.getvalue()

    sent_count = 0
    failed_count = 0

    for sub in feed.subscriptions:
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
            sender_name=f"feed:{feed.title}",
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
    return RedirectResponse(f"/feeds/{feed_id}", status_code=303)


@router.post("/feeds/subscription/{subscription_id}/cancel")
async def subscription_cancel_from_printer(
    subscription_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    """Unsubscribe triggered from the printer detail page; redirects back there."""
    user = require_user(request, db)
    sub = db.query(FeedSubscription).filter_by(id=subscription_id).first()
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
    flash(request, "Unsubscribed from feed.")
    return RedirectResponse(f"/printer/{printer_id}", status_code=303)


def _process_cover_image(data: bytes, max_width: int = 600) -> bytes:
    img = Image.open(io.BytesIO(data)).convert("RGB")
    if img.width > max_width:
        ratio = max_width / img.width
        img = img.resize((max_width, int(img.height * ratio)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
