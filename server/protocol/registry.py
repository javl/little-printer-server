"""In-memory registry of connected bridges and their printers.

Single asyncio event loop — no locks needed.
"""
import asyncio
import datetime
import json
import logging
from dataclasses import dataclass, field
from typing import Optional

from fastapi import WebSocket

from server.config import settings

logger = logging.getLogger(__name__)


@dataclass
class BridgeConn:
    """ Represents a currently connected bridge and the printers it has seen recently.
    """
    websocket: WebSocket
    address: str
    connected_devices: set = field(default_factory=set)
    last_seen: dict = field(default_factory=dict)  # device_address → datetime

    async def send(self, msg: dict) -> None:
        """Send a message to the bridge."""
        logger.debug("→ bridge %s: %s", self.address, msg)
        await self.websocket.send_text(json.dumps(msg, separators=(',', ':')))

    def mark_alive(self, device_address: str) -> None:
        """Mark a device as alive (called when we receive a message from it)."""
        self.connected_devices.add(device_address)
        self.last_seen[device_address] = datetime.datetime.utcnow()

    def mark_dead(self, device_address: str) -> None:
        """Mark a device as dead (called when we determine it is offline)."""
        self.connected_devices.discard(device_address)
        self.last_seen.pop(device_address, None)

    def mark_dead_by_timeout(self) -> None:
        """Mark devices as dead if we haven't heard from them in a while."""
        cutoff = datetime.datetime.utcnow() - datetime.timedelta(
            seconds=settings.PRINTER_OFFLINE_CUTOFF_SECONDS
        )
        dead = [a for a, t in self.last_seen.items() if t < cutoff]
        for a in dead:
            logger.info("Bridge %s: device %s timed out", self.address, a)
            self.mark_dead(a)


_bridges: dict[str, BridgeConn] = {}

# Tracks device_address → bridge_address for devices that sent printer_join_request
# but had no matching claim code yet. Persists beyond the online timeout so
# claim_submit can send add_key even after the device is marked offline.
_pending_key_bridges: dict[str, str] = {}


def register(bridge: BridgeConn) -> None:
    """Register a newly connected bridge."""
    _bridges[bridge.address] = bridge
    logger.info("Bridge %s connected", bridge.address)


def deregister(bridge_conn: BridgeConn) -> None:
    """Deregister a bridge that has disconnected."""
    if _bridges.get(bridge_conn.address) is bridge_conn:
        _bridges.pop(bridge_conn.address)
        to_remove = [addr for addr, b in _pending_key_bridges.items() if b == bridge_conn.address]
        for addr in to_remove:
            _pending_key_bridges.pop(addr)
        logger.info("Bridge %s disconnected", bridge_conn.address)


def get(bridge_address: str) -> Optional[BridgeConn]:
    """Get the BridgeConn for a given bridge address."""
    return _bridges.get(bridge_address)


def find_bridge_for_device(device_address: str) -> Optional[BridgeConn]:
    """Find the bridge that a printer device is connected to."""
    for bridge in _bridges.values():
        if device_address in bridge.connected_devices:
            return bridge
    return None


def device_is_online(device_address: str) -> bool:
    """Check if a device is currently online (i.e. connected to any bridge)."""
    return find_bridge_for_device(device_address) is not None


def mark_pending_key(device_address: str, bridge_address: str) -> None:
    """Record that this device needs a key from the given bridge."""
    _pending_key_bridges[device_address] = bridge_address


def clear_pending_key(device_address: str) -> None:
    """Clear any pending key record for this device (called when claim code is submitted)."""
    _pending_key_bridges.pop(device_address, None)


def find_bridge_for_key_install(device_address: str) -> Optional[BridgeConn]:
    """Find the bridge to send add_key to. Online device takes priority;
    falls back to the bridge that last received a join request from this device."""
    bridge = find_bridge_for_device(device_address)
    if bridge:
        return bridge
    bridge_address = _pending_key_bridges.get(device_address)
    if bridge_address:
        return _bridges.get(bridge_address)
    return None


async def send_to_device(device_address: str, msg: dict) -> bool:
    """Send a message to the bridge for the given device, if it's online. Returns True if sent."""
    bridge = find_bridge_for_device(device_address)
    if bridge is None:
        return False
    await bridge.send(msg)
    return True


async def timeout_loop() -> None:
    """Background loop to mark devices as offline after a timeout."""
    while True:
        await asyncio.sleep(5)
        for bridge in list(_bridges.values()):
            bridge.mark_dead_by_timeout()
