def hardware_xor_from_device_address(device_address: str) -> int:
    """Derive 24-bit hardware XOR from BE-hex device address string."""
    b = bytearray.fromhex(device_address)
    b.reverse()  # BE → LE
    return (
        (b[2] ^ b[4] ^ b[7]) << 16 |
        (b[1] ^ b[3] ^ b[6]) << 8 |
        (b[0] ^ b[5])
    )
