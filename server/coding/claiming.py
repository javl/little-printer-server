from .crc16 import crc16
from Crypto.Cipher import AES

import struct
import base64

ZBEE_SEC_CONST_BLOCKSIZE = 16

CLAIM_CODE_SALT = [0x38, 0x96, 0x10, 0xd9,
                   0xb6, 0xb1, 0x0d, 0x16,
                   0x9e, 0xe9, 0xbf, 0x87,
                   0x95, 0x32, 0x62, 0x5b]

# Maps base32 digits to five-bit values.
# 'A' omitted. 'I'/'L' → '1', 'U' → 'V' for user error tolerance.
CLAIMCODE_BASE32_DICT = {
    '0': 0x00, '1': 0x01, '2': 0x02, '3': 0x03, '4': 0x04,
    '5': 0x05, '6': 0x06, '7': 0x07, '8': 0x08, '9': 0x09,
    'B': 0x0A, 'C': 0x0B, 'D': 0x0C, 'E': 0x0D, 'F': 0x0E,
    'G': 0x0F, 'H': 0x10, 'I': 0x01, 'J': 0x11, 'K': 0x12,
    'L': 0x01, 'M': 0x13, 'N': 0x14, 'O': 0x15, 'P': 0x16,
    'Q': 0x17, 'R': 0x18, 'S': 0x19, 'T': 0x1A, 'U': 0x1B,
    'V': 0x1B, 'W': 0x1C, 'X': 0x1D, 'Y': 0x1E, 'Z': 0x1F,
}

CC_ENCODE_LIST = [
    '0', '1', '2', '3', '4', '5', '6', '7', '8', '9',
    'b', 'c', 'd', 'e', 'f', 'g', 'h', 'j', 'k', 'm',
    'n', 'o', 'p', 'q', 'r', 's', 't', 'v', 'w', 'x', 'y', 'z',
]


class InvalidClaimCode(Exception):
    pass


def canonicalize(claim_code):
    return claim_code.upper().replace('L', '1').replace('I', '1').replace('U', 'V')


def unpack_claim_code(claim_code):
    clean = claim_code.replace("-", "").upper()

    if len(clean) != 16:
        raise InvalidClaimCode("claim codes should be 16 characters")

    value = 0
    for i, c in enumerate(clean):
        if c in CLAIMCODE_BASE32_DICT:
            value += CLAIMCODE_BASE32_DICT[c] * (32 ** (15 - i))
        else:
            raise InvalidClaimCode(f"{c} is not a valid character")

    device = value & 0xffffff              # 24-bit hardware address xor
    secret = (value >> 24) & 0xffffffffff  # 40-bit secret
    crc = value >> 64                      # 16-bit crc

    return (device, secret, crc, value)


def generate_link_key(input):
    """Derive 16-byte Zigbee link key from 5-byte secret.
    Algorithm from Wireshark dissectors/packet-zbee-security.c.
    """
    input_length = len(input) + len(CLAIM_CODE_SALT)

    if len(input) <= 5:
        input = input + b'\x80' + b'\x00' * (ZBEE_SEC_CONST_BLOCKSIZE - 2 - len(input) - 1)
        input = input + bytes([((input_length * 8) >> 8 & 0xff)])
        input = input + bytes([((input_length * 8) >> 0 & 0xff)])
    elif input_length != ZBEE_SEC_CONST_BLOCKSIZE:
        raise InvalidClaimCode(f"cannot handle input size {input_length}")

    blocks = [bytes(CLAIM_CODE_SALT), input]
    output = bytes(16)

    for block in blocks:
        h = AES.new(output, AES.MODE_ECB).encrypt(block)
        output = bytes(h[i] ^ block[i] for i in range(16))

    return output


def process_claim_code(claim_code):
    """Returns (hardware_xor, base64_link_key) or raises InvalidClaimCode."""
    hardware_xor, secret, crc, raw_value = unpack_claim_code(claim_code)

    data_for_crc = struct.pack("<Q", raw_value & 0xffffffffffffffff)
    server_crc = crc16(data_for_crc)

    if server_crc != crc:
        raise InvalidClaimCode("CRC mismatch")

    packed_secret = struct.pack("<Q", secret)[0:5]
    link_key = generate_link_key(packed_secret)
    return (hardware_xor, base64.b64encode(link_key))


def key_from_claim_code(claim_code):
    _, key = process_claim_code(claim_code)
    return key


def encode(device, secret):
    """Encode device XOR + secret into a 16-char claim code string."""
    device = device & 0xffffff
    secret = secret & 0xffffffffff

    value = device | (secret << 24)
    data = bytearray(struct.pack("<Q", value))
    crc = crc16(data, 0xffff)
    cc = value | (crc << 64)

    text = ''
    i = 16
    while i > 0:
        text = CC_ENCODE_LIST[cc & 0x1f] + text
        cc = cc >> 5
        if i in (5, 9, 13):
            text = '-' + text
        i -= 1

    return text
