"""Tests for the bergcloud-bridge-v1 (original hardware) compatibility shim."""
import asyncio
import json

from server.coding import decoders
from server.protocol.registry import BridgeConn


# --- Inbound: legacy BridgeEvent/DeviceEvent/*Response envelopes ---

def test_decode_legacy_power_on():
    data = {
        "type": "BridgeEvent",
        "bridge_address": "000d6f000123abcd",
        "timestamp": 1234.5,
        "json_payload": {"name": "power_on", "firmware_version": "1.2.3"},
    }
    msg = decoders.decode_message(data)
    assert msg == decoders.BridgeOnline(bridge_address="000d6f000123abcd", firmware_version="1.2.3")


def test_decode_legacy_device_connect_disconnect():
    connect = decoders.decode_message({
        "type": "BridgeEvent",
        "bridge_address": "bridge1",
        "json_payload": {"name": "device_connect", "device_address": "dev1"},
    })
    assert connect == decoders.PrinterConnected(bridge_address="bridge1", device_address="dev1")

    disconnect = decoders.decode_message({
        "type": "BridgeEvent",
        "bridge_address": "bridge1",
        "json_payload": {"name": "device_disconnect", "device_address": "dev1"},
    })
    assert disconnect == decoders.PrinterDisconnected(bridge_address="bridge1", device_address="dev1")


def test_decode_legacy_encryption_key_required():
    device_address = "000d6f000123abcd"
    msg = decoders.decode_message({
        "type": "BridgeEvent",
        "bridge_address": "bridge1",
        "json_payload": {"name": "encryption_key_required", "device_address": device_address},
    })
    assert isinstance(msg, decoders.PrinterJoinRequest)
    assert msg.bridge_address == "bridge1"
    assert msg.device_address == device_address
    assert msg.hardware_xor == decoders.bitshuffle.hardware_xor_from_device_address(device_address)


def test_decode_legacy_device_event_matches_new_format():
    import base64
    import struct

    payload = struct.pack("<HII", 1, 0, 4) + struct.pack("<I", 20)  # heartbeat, uptime=20
    legacy = decoders.decode_message({
        "type": "DeviceEvent",
        "bridge_address": "bridge1",
        "device_address": "dev1",
        "binary_payload": base64.b64encode(payload).decode(),
    })
    new = decoders.decode_message({
        "type": "printer_event",
        "bridge_address": "bridge1",
        "device_address": "dev1",
        "payload": base64.b64encode(payload).decode(),
    })
    assert legacy == new == decoders.PrinterEvent(bridge_address="bridge1", device_address="dev1", payload=payload)

    sub = decoders.decode_printer_event("dev1", legacy.payload)
    assert sub == decoders.Heartbeat(device_address="dev1", uptime=20)


def test_decode_legacy_acks():
    key_ack = decoders.decode_message({"type": "BridgeCommandResponse", "command_id": 5, "return_code": 0})
    assert key_ack == decoders.KeyAck(command_id=5, success=True)

    key_fail = decoders.decode_message({"type": "BridgeCommandResponse", "command_id": 5, "return_code": 1})
    assert key_fail == decoders.KeyAck(command_id=5, success=False)

    print_ack = decoders.decode_message({"type": "DeviceCommandResponse", "command_id": 9, "return_code": 0})
    assert print_ack == decoders.PrintAck(command_id=9, success=True)


def test_decode_legacy_bridge_log_ignored():
    msg = decoders.decode_message({"type": "BridgeLog", "bridge_address": "bridge1", "records": []})
    assert isinstance(msg, decoders.UnknownMessage)


# --- Outbound: BridgeConn.send() rewraps into legacy envelope ---

class _FakeWebSocket:
    def __init__(self):
        self.sent = []

    async def send_text(self, text):
        self.sent.append(json.loads(text))


def test_bridge_conn_send_wraps_add_key_for_legacy():
    ws = _FakeWebSocket()
    conn = BridgeConn(websocket=ws, address="bridge1", legacy=True)
    asyncio.run(conn.send({
        "type": "add_key",
        "command_id": 1,
        "device_address": "dev1",
        "key": "c2VjcmV0",
    }))
    assert ws.sent == [{
        "type": "BridgeCommand",
        "bridge_address": "bridge1",
        "command_id": 1,
        "timestamp": "0",
        "json_payload": {
            "name": "add_device_encryption_key",
            "params": {"device_address": "dev1", "encryption_key": "c2VjcmV0"},
        },
    }]


def test_bridge_conn_send_wraps_print_for_legacy():
    ws = _FakeWebSocket()
    conn = BridgeConn(websocket=ws, address="bridge1", legacy=True)
    asyncio.run(conn.send({
        "type": "print",
        "command_id": 2,
        "device_address": "dev1",
        "payload": "AAAA",
        "rotate_180": True,
        "cut_after_print": False,
    }))
    assert ws.sent == [{
        "type": "DeviceCommand",
        "bridge_address": "bridge1",
        "command_id": 2,
        "timestamp": "0",
        "device_address": "dev1",
        "binary_payload": "AAAA",
    }]


def test_bridge_conn_send_passthrough_for_new_protocol():
    ws = _FakeWebSocket()
    conn = BridgeConn(websocket=ws, address="bridge1", legacy=False)
    msg = {"type": "print", "command_id": 2, "device_address": "dev1", "payload": "AAAA"}
    asyncio.run(conn.send(msg))
    assert ws.sent == [msg]
