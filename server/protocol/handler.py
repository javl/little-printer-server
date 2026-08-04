"""WebSocket handler for bridge connections."""
import asyncio
import json
import logging
import random
from typing import Annotated

from fastapi import WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

from server.coding import decoders, encoders
from server.models.hardware import Printer, ClaimCode, Bridge
from server.models.messages import Message
from server.protocol import registry
from server.db import SessionLocal

logger = logging.getLogger(__name__)


def _get_db() -> Session:
    return SessionLocal()


LEGACY_SUBPROTOCOL = "bergcloud-bridge-v1"
DEFAULT_SUBPROTOCOL = "little-printer-v1"


async def accept(websocket: WebSocket) -> None:
    """Accept a new bridge connection and handle its messages until it disconnects."""
    offered = websocket.scope.get("subprotocols", [])
    subprotocol = LEGACY_SUBPROTOCOL if LEGACY_SUBPROTOCOL in offered else DEFAULT_SUBPROTOCOL
    await websocket.accept(subprotocol=subprotocol)
    legacy = subprotocol == LEGACY_SUBPROTOCOL

    # First message must be bridge_online
    try:
        raw = await websocket.receive_text()
        data = json.loads(raw)
    except WebSocketDisconnect:
        logger.info("Bridge disconnected before handshake completed")
        return
    except Exception as e:
        logger.warning("Bridge sent invalid first message: %s", e)
        await websocket.close()
        return

    msg = decoders.decode_message(data)
    if not isinstance(msg, decoders.BridgeOnline):
        logger.warning("Expected bridge_online, got %s", type(msg).__name__)
        await websocket.close()
        return

    bridge_conn = registry.BridgeConn(
        websocket=websocket,
        address=msg.bridge_address,
        legacy=legacy,
    )
    registry.register(bridge_conn)

    db = _get_db()
    # test_task = asyncio.create_task(_test_message_loop(bridge_conn))
    try:
        _ensure_bridge(db, msg.bridge_address)

        async for raw in _message_iter(websocket):
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                logger.warning("Bridge %s sent invalid JSON", msg.bridge_address)
                continue
            await _dispatch(bridge_conn, decoders.decode_message(data), db)
    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.exception("Bridge %s error: %s", msg.bridge_address, e)
    finally:
        # test_task.cancel()
        registry.deregister(bridge_conn)
        db.close()


# async def _test_message_loop(bridge: registry.BridgeConn) -> None:
#     try:
#         while True:
#             await asyncio.sleep(30)
#             msg = {"type": "test", "value": random.randint(0, 999999)}
#             logger.info("→ test bridge=%s value=%s", bridge.address, msg["value"])
#             await bridge.send(msg)
#     except asyncio.CancelledError:
#         pass


async def _message_iter(websocket: WebSocket):
    """Async generator yielding incoming messages until the connection is closed."""
    while True:
        try:
            yield await websocket.receive_text()
        except WebSocketDisconnect:
            return


async def _dispatch(bridge: registry.BridgeConn, msg, db: Session) -> None:
    """Dispatch an incoming message from a bridge to the appropriate handler."""
    if isinstance(msg, decoders.PrinterJoinRequest):
        await _handle_join_request(bridge, msg, db)

    elif isinstance(msg, decoders.PrinterConnected):
        bridge.mark_alive(msg.device_address)
        _phone_home(db, msg.device_address, msg.device_address, printer_type=msg.printer_type)

    elif isinstance(msg, decoders.PrinterDisconnected):
        bridge.mark_dead(msg.device_address)

    elif isinstance(msg, decoders.PrinterEvent):
        bridge.mark_alive(msg.device_address)
        sub = decoders.decode_printer_event(msg.device_address, msg.payload)
        if isinstance(sub, decoders.DidPrint):
            Message.ack(db, sub.print_id, 0)

    elif isinstance(msg, decoders.PrintAck):
        if not msg.success:
            # Mark as failed — we don't know the print_id here without
            # tracking pending commands; bridge sends command_id back
            logger.warning("Print command %d failed", msg.command_id)

    elif isinstance(msg, decoders.KeyAck):
        if not msg.success:
            logger.warning("add_key command %d failed", msg.command_id)

    elif isinstance(msg, decoders.UnknownMessage):
        logger.debug("Unknown message: %s", msg.data.get("type"))


async def _handle_join_request(
    bridge: registry.BridgeConn,
    msg: decoders.PrinterJoinRequest,
    db: Session,
) -> None:
    """Handle a printer_join_request message by registering the printer and sending any pending claim code."""
    bridge.mark_alive(msg.device_address)
    _phone_home(db, msg.device_address, msg.device_address, printer_type=msg.printer_type)

    printer = db.query(Printer).filter_by(device_address=msg.device_address).first()
    if printer is None or printer.used_claim_code is None:
        registry.mark_pending_key(msg.device_address, bridge.address)
        logger.info("Printer %s joined but no claim code found", msg.device_address)
        return

    claim = db.query(ClaimCode).filter_by(claim_code=printer.used_claim_code).first()
    if claim is None:
        registry.mark_pending_key(msg.device_address, bridge.address)
        logger.info("Printer %s has used_claim_code but no matching ClaimCode record", msg.device_address)
        return

    registry.clear_pending_key(msg.device_address)
    command_id = Message.get_next_print_id(db)
    cmd = encoders.encode_add_key(command_id, msg.device_address, claim.claim_code)
    await bridge.send(cmd)
    logger.info("Sent encryption key to bridge for printer %s", msg.device_address)


def _phone_home(db: Session, device_address: str, hardware_address: str, printer_type: str = "littleprinter") -> None:
    """Register printer on first seen; attach any matching claimants."""
    from server.coding.bitshuffle import hardware_xor_from_device_address
    xor = hardware_xor_from_device_address(device_address)

    printer = db.query(Printer).filter_by(device_address=device_address).first()
    if printer is None:
        printer = Printer(device_address=device_address, hardware_xor=xor, type=printer_type)
        db.add(printer)
        db.flush()

    claims = db.query(ClaimCode).filter_by(hardware_xor=xor).order_by(ClaimCode.created.asc()).all()
    if claims and printer.used_claim_code is None:
        printer.used_claim_code = claims[0].claim_code
    if claims and printer.name is None:
        printer.name = claims[0].name

    # A printer has a single owner: the holder of the active claim code (the one
    # used to claim it), falling back to the most recent claim.
    if claims:
        active = next((c for c in claims if c.claim_code == printer.used_claim_code), claims[-1])
        if list(printer.users) != [active.by]:
            printer.users = [active.by]

    db.commit()


def _ensure_bridge(db: Session, bridge_address: str) -> None:
    """Ensure the bridge is in the database (called on every connection)."""
    if not db.query(Bridge).filter_by(bridge_address=bridge_address).first():
        db.add(Bridge(bridge_address=bridge_address))
        db.commit()
