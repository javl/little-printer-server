"""In-memory registry of connected bridges and their printers.

Single asyncio event loop — no locks needed.
"""
import asyncio
import datetime
import json
import logging
from dataclasses import dataclass, field

from fastapi import WebSocket

from server.config import settings

logger = logging.getLogger(__name__)


@dataclass
class BridgeConn:
    websocket: WebSocket
    address: str
    connected_devices: set = field(default_factory=set)
    last_seen: dict = field(default_factory=dict)  # device_address → datetime

    async def send(self, msg: dict) -> None:
        logger.debug("→ bridge %s: %s", self.address, msg)
        await self.websocket.send_text(json.dumps(msg))

    def mark_alive(self, device_address: str) -> None:
        self.connected_devices.add(device_address)
        self.last_seen[device_address] = datetime.datetime.utcnow()

    def mark_dead(self, device_address: str) -> None:
        self.connected_devices.discard(device_address)
        self.last_seen.pop(device_address, None)

    def mark_dead_by_timeout(self) -> None:
        cutoff = datetime.datetime.utcnow() - datetime.timedelta(
            seconds=settings.PRINTER_OFFLINE_CUTOFF_SECONDS
        )
        dead = [a for a, t in self.last_seen.items() if t < cutoff]
        for a in dead:
            logger.info("Bridge %s: device %s timed out", self.address, a)
            self.mark_dead(a)


_bridges: dict[str, BridgeConn] = {}


def register(bridge: BridgeConn) -> None:
    _bridges[bridge.address] = bridge
    logger.info("Bridge %s connected", bridge.address)


def deregister(bridge_conn: BridgeConn) -> None:
    if _bridges.get(bridge_conn.address) is bridge_conn:
        _bridges.pop(bridge_conn.address)
        logger.info("Bridge %s disconnected", bridge_conn.address)


def get(bridge_address: str) -> BridgeConn | None:
    return _bridges.get(bridge_address)


def find_bridge_for_device(device_address: str) -> BridgeConn | None:
    for bridge in _bridges.values():
        if device_address in bridge.connected_devices:
            return bridge
    return None


def device_is_online(device_address: str) -> bool:
    return find_bridge_for_device(device_address) is not None


async def send_to_device(device_address: str, msg: dict) -> bool:
    bridge = find_bridge_for_device(device_address)
    if bridge is None:
        return False
    await bridge.send(msg)
    return True


async def timeout_loop() -> None:
    while True:
        await asyncio.sleep(5)
        for bridge in list(_bridges.values()):
            bridge.mark_dead_by_timeout()
