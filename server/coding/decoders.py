"""Decode bridge→server messages into typed dataclasses."""
import base64
import struct
from dataclasses import dataclass, field
from typing import Any

from server.coding import bitshuffle


# --- Message types ---

@dataclass
class BridgeOnline:
    bridge_address: str
    firmware_version: str = ""

@dataclass
class PrinterJoinRequest:
    bridge_address: str
    device_address: str
    hardware_xor: int
    printer_type: str = "littleprinter"

@dataclass
class PrinterConnected:
    bridge_address: str
    device_address: str
    printer_type: str = "littleprinter"

@dataclass
class PrinterDisconnected:
    bridge_address: str
    device_address: str

@dataclass
class PrinterEvent:
    bridge_address: str
    device_address: str
    payload: bytes  # decoded from base64

@dataclass
class PrintAck:
    command_id: int
    success: bool

@dataclass
class KeyAck:
    command_id: int
    success: bool

@dataclass
class UnknownMessage:
    data: dict


# --- Device event sub-types (decoded from PrinterEvent.payload) ---

@dataclass
class Heartbeat:
    device_address: str
    uptime: int

@dataclass
class DidPrint:
    device_address: str
    print_id: int
    print_type: int


EVENT_HEARTBEAT = 1
EVENT_DID_PRINT = 2
EVENT_HEADER_SIZE = 10  # code(2) + command_id(4) + payload_length(4)


def decode_message(data: dict):
    t = data.get("type")
    if t == "bridge_online":
        return BridgeOnline(
            bridge_address=data["bridge_address"],
            firmware_version=data.get("firmware_version", ""),
        )
    elif t == "printer_join_request":
        addr = data["device_address"]
        return PrinterJoinRequest(
            bridge_address=data["bridge_address"],
            device_address=addr,
            hardware_xor=bitshuffle.hardware_xor_from_device_address(addr),
            printer_type=data.get("printer_type", "littleprinter"),
        )
    elif t == "printer_connected":
        return PrinterConnected(
            bridge_address=data["bridge_address"],
            device_address=data["device_address"],
            printer_type=data.get("printer_type", "littleprinter"),
        )
    elif t == "printer_disconnected":
        return PrinterDisconnected(
            bridge_address=data["bridge_address"],
            device_address=data["device_address"],
        )
    elif t == "printer_event":
        try:
            payload = base64.b64decode(data["payload"])
        except Exception:
            return UnknownMessage(data)
        return PrinterEvent(
            bridge_address=data["bridge_address"],
            device_address=data["device_address"],
            payload=payload,
        )
    elif t == "print_ack":
        return PrintAck(command_id=data.get("command_id", 0), success=data.get("success", True))
    elif t == "key_ack":
        return KeyAck(command_id=data.get("command_id", 0), success=data.get("success", True))

    # --- Legacy bergcloud-bridge-v1 envelope (original BERG bridge hardware) ---
    elif t == "BridgeEvent":
        return _decode_legacy_bridge_event(data)
    elif t == "DeviceEvent":
        try:
            payload = base64.b64decode(data["binary_payload"])
        except Exception:
            return UnknownMessage(data)
        return PrinterEvent(
            bridge_address=data["bridge_address"],
            device_address=data["device_address"],
            payload=payload,
        )
    elif t == "BridgeCommandResponse":
        return KeyAck(command_id=data.get("command_id", 0), success=data.get("return_code", 0) == 0)
    elif t == "DeviceCommandResponse":
        return PrintAck(command_id=data.get("command_id", 0), success=data.get("return_code", 0) == 0)
    elif t == "BridgeLog":
        return UnknownMessage(data)
    else:
        return UnknownMessage(data)


def _decode_legacy_bridge_event(data: dict):
    """Decode a legacy bergcloud-bridge-v1 BridgeEvent into the same dataclasses
    used for the little-printer-v1 protocol."""
    json_payload = data.get("json_payload", {})
    name = json_payload.get("name")
    bridge_address = data["bridge_address"]

    if name == "power_on":
        return BridgeOnline(
            bridge_address=bridge_address,
            firmware_version=json_payload.get("firmware_version", ""),
        )
    elif name == "device_connect":
        return PrinterConnected(bridge_address=bridge_address, device_address=json_payload["device_address"])
    elif name == "device_disconnect":
        return PrinterDisconnected(bridge_address=bridge_address, device_address=json_payload["device_address"])
    elif name == "encryption_key_required":
        addr = json_payload["device_address"]
        return PrinterJoinRequest(
            bridge_address=bridge_address,
            device_address=addr,
            hardware_xor=bitshuffle.hardware_xor_from_device_address(addr),
        )
    return UnknownMessage(data)


def decode_printer_event(device_address: str, payload: bytes):
    """Decode the binary payload from a PrinterEvent."""
    if len(payload) < EVENT_HEADER_SIZE:
        return None
    code, command_id, payload_length = struct.unpack_from("<HII", payload, 0)
    body = payload[EVENT_HEADER_SIZE:]

    if code == EVENT_HEARTBEAT and len(body) >= 4:
        uptime, = struct.unpack_from("<I", body, 0)
        return Heartbeat(device_address=device_address, uptime=uptime)
    elif code == EVENT_DID_PRINT and len(body) >= 5:
        print_type, print_id = struct.unpack_from("<BI", body, 0)
        return DidPrint(device_address=device_address, print_id=print_id, print_type=print_type)
    return None
