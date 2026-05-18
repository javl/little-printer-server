# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

When creating new CLI commands make sure to add them to README.md and to create a pytest for them.

```bash
# Setup
uv venv .venv
uv pip install -e .

# Run dev server
.venv/bin/uvicorn server.main:app --reload

# Run migrations
.venv/bin/alembic upgrade head

# Docker (includes PostgreSQL)
docker compose up
docker compose run --rm server alembic upgrade head

# CLI tools
python -m server.cli create-user <username>
python -m server.cli fake-printer          # creates test printer with claim code
python -m server.cli set-admin <username>
python -m server.cli set-admin <username> --revoke
python -m server.cli reset-password <username>
python -m server.cli list-users

# Run tests
.venv/bin/pytest tests/ -v
```

No linter configured.

## Architecture

FastAPI app (`server/main.py`) with three main concerns:

**HTTP layer** (`server/web/`) — Jinja2-rendered HTML routes plus JSON API:
- `auth.py` — session-based login/register/logout (signed cookies via `itsdangerous`)
- `printers.py` — dashboard, claim printer, print upload, admin views
- `api.py` — external JSON printing via API key (header `X-API-Key`)
- `printkey.py` — unauthenticated printing via print key (URL path)
- `settings.py`, `personality.py`, `design.py` — user/printer configuration
- `deps.py` — shared `get_current_user()`, Jinja2 template instance, API key extraction

**WebSocket bridge** (`server/protocol/`) — real Little Printer hardware connects here:
- `handler.py` — accepts WebSocket at `/api/v1/connection`, dispatches JSON messages
- `registry.py` — tracks which bridges/printers are currently online

**Image pipeline** — PNG upload → 384px-wide 1-bit black/white → RLE-encoded pixels → binary protocol commands:
- `server/coding/image_encoding.py` — `png_pipeline()` then `rle_from_bw()`
- `server/coding/encoders.py` — wraps encoded image in printer control commands
- `server/coding/claiming.py` — encrypt/decrypt claim codes (pycryptodome + device XOR key)

## Data Models

`server/models/`:
- `User` — username, password_hash, api_key, is_admin, display_name, print_history_amount
- `Printer` — device_address, hardware_xor, name; many-to-many with User via `printer_user` table
- `Message` — print job record with RLE pixel blob, stored per-printer up to `print_history_amount`
- `PrintKey` — 32-char secret enabling unauthenticated printing to a specific printer
- `ClaimCode` — encrypted pairing token generated when bridge sees unknown device
- `Bridge` — bridge hardware address

Migrations in `migrations/versions/` managed by Alembic.

## Config

Environment variables (see `.env.example`):
- `DATABASE_URL` — defaults to `sqlite:///./data-dev.sqlite`
- `SECRET_KEY` — required for session signing
- `REGISTRATION_ENABLED` — toggle public registration

## Device Pairing Flow

1. Bridge WebSocket connects with subprotocol `little-printer-v1`
2. Bridge reports unknown device → server generates `ClaimCode` (AES-encrypted with device's XOR key)
3. User enters claim code in UI → server decrypts, verifies device, links `Printer` to `User`
