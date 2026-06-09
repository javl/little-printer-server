"""Encode server→bridge commands as JSON-serialisable dicts."""
import struct
import base64

from server.coding import image_encoding
from server.coding import claiming


def _encode_pixels(pixel_count, rle_image):
    printer_control = struct.pack(
        "<13B",
        0x1d, 0x73, 0x03, 0xe8,  # max printer speed
        0x1d, 0x61, 0xd0,         # printer acceleration
        0x1d, 0x2f, 0x0f,         # peak current
        0x1d, 0x44, 0x80,         # max intensity
    )
    printer_byte_count = pixel_count // 8
    n3, n3_remainder = divmod(printer_byte_count, 65536)
    n2, n1 = divmod(n3_remainder, 256)
    printer_data = struct.pack("<8B", 0x1b, 0x2a, n1, n2, n3, 0, 0, 48)
    header_region = struct.pack("<BI", 0, len(printer_control) + len(printer_data))
    header_region += printer_control + printer_data

    payload = struct.pack("<IB", len(header_region) + len(rle_image) + 1, 0)
    payload += header_region + rle_image
    return payload


def _encode_printer_message(command, payload, print_id):
    LITTLE_PRINTER_DEVICE_ID = 1
    header = struct.pack("<BBHII", LITTLE_PRINTER_DEVICE_ID, 0, command, print_id, 0)
    return header + struct.pack("<I", len(payload)) + payload


def _payload_from_pixels(pixels):
    pixel_count, rle_pixels = image_encoding.rle_from_bw(pixels)
    return _encode_pixels(pixel_count, rle_pixels)


def encode_add_key(command_id: int, device_address: str, claim_code: str) -> dict:
    key = claiming.key_from_claim_code(claim_code).decode()
    return {
        "type": "add_key",
        "command_id": command_id,
        "device_address": device_address,
        "key": key,
    }


def encode_print(command_id: int, device_address: str, pixels, face: bool = True, rotate_180: bool = False, cut_after_print: bool = False, print_margin: int = 0) -> dict:
    command = 0x1 if face else 0x11
    # Faceless prints stick out hardly past the slot; pad blank rows at the end
    # so the receipt feeds further out. Margin is ignored when a face is printed.
    if not face and print_margin > 0:
        pixels = image_encoding.pad_print_end(pixels, print_margin)
    payload = _payload_from_pixels(pixels)
    binary = _encode_printer_message(command, payload, command_id)
    return {
        "type": "print",
        "command_id": command_id,
        "device_address": device_address,
        "payload": base64.b64encode(binary).decode(),
        "rotate_180": rotate_180,
        "cut_after_print": cut_after_print,
    }


def encode_personality(command_id: int, device_address: str, face_images: list) -> dict:
    """Build a set_personality command (0x0102) with four image slots.

    face_images: list of four PIL images in order:
      [personality, nothing_to_print, no_bridge, no_internet]
    """
    CMD_SET_PERSONALITY = 0x0102
    payload = b""
    for pixels in face_images:
        payload += _payload_from_pixels(pixels)
    binary = _encode_printer_message(CMD_SET_PERSONALITY, payload, command_id)
    return {
        "type": "print",
        "command_id": command_id,
        "device_address": device_address,
        "payload": base64.b64encode(binary).decode(),
    }
