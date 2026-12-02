# Little Printer Server

Server for the Little Printer. Handles device pairing, print jobs, and user accounts.

Built with FastAPI + SQLAlchemy 2.0 + Python 3.12. Heavily based on the [sirius](https://github.com/nordprojects/sirius) server.

Printers connect to this server through a bridge, such as the [little-printer-esp-bridge](https://github.com/javl/little-printer-esp-bridge) firmware for the ESP32-C6.

## PLEASE READ THIS FIRST!
I've waited a little while to open-source this because I wanted to prevent immediate fragmentation of the remaining Little Printer users when everyone hosts their own server. Hosting the only server and ESP firmware also meant users would let me know when they ran into issues, instead of simply creating a fix in their own branch.

But in the end I think a lot of people would like to:

 1. make sure my code doesn't do anything sneaky
 2. own their own devices and services
 3. have access to all the code to prevent another mass extinction of Little Printers if my server were to disappear.

So, feel free to use this code in any way you like, but please credit me/this version of the project when you share it further. And if you fix or add something all users can benefit from, feel free to create a pull request or open an issue to let me know!

~ Jasper

## Requirements

- Python 3.12+
- [uv](https://github.com/astral-sh/uv) (or pip)
- SQLite (dev) or PostgreSQL (production)

## Setup

```bash
# Install dependencies
uv venv .venv
uv pip install -e .

# Configure environment
cp .env.example .env
# Edit .env — set SECRET_KEY to long random string
```

Generate random values for `.env`:
```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

## Database

Run migrations before starting the server for the first time, and after each update:

```bash
# Local dev
.venv/bin/alembic upgrade head

# Docker (tables already exist from a previous create_all? stamp first)
docker compose exec server alembic stamp head   # only needed once on existing DBs
docker compose exec server alembic upgrade head
```

In Docker, migrations also run automatically on container startup.

### Creating a migration after model changes

After changing a model, generate a migration with autogenerate:

```bash
.venv/bin/alembic revision --autogenerate -m "describe your change"
```

Review the generated file in `migrations/versions/` to confirm the change was detected correctly, then apply:

```bash
.venv/bin/alembic upgrade head
```

## Create a user account

```bash
.venv/bin/python -m server.cli create-user yourusername
# Prompts for password
```

## Run the server

```bash
.venv/bin/uvicorn server.main:app --reload
```

Server listens on `http://localhost:8000`.

## Claim a printer

1. Connect the zigbee bridge, pointed at `ws://your-server/api/v1/connection`
2. Power on the Little Printer — it will appear as a join request
3. Sign in to the web UI and navigate to **Claim a printer**
4. Enter the claim code printed on the label on the bottom of the printer
5. Power-cycle the printer to complete pairing

## Print

Upload a PNG via the web UI at `/printer/{id}/print`. The image is cropped to 384 px wide and converted to 1-bit black and white before sending.

## Print keys

Print keys are public endpoints that let anyone print to a specific printer without logging in — useful for integrations and automations. Create one from the printer detail page. Send a POST with a PNG file:

```bash
curl -X POST http://localhost:8000/printkey/<secret> \
  -F "file=@image.png"
```

Returns `{"status": "sent"}` or `{"status": "failed-offline"}` (HTTP 504).

## External API

### `POST /api/v1/print`

No user login required — authenticate with the keys themselves. Target one or more
printers with **print keys** (created per-printer from the printer detail page) and/or
fan out to a publication's subscribers with a **publication key** (shown on the
publication detail page). Provide **exactly one** content source: `design_json`,
`image`, `image_b64`, or `image_url`.

Content is rendered **once per target printer**, so `design_json` variables like
`{printername}` resolve to each printer's own name.

```bash
# Print an image file to one or more printers
curl -X POST http://localhost:8000/api/v1/print \
  -F "print_keys=<secret1>" \
  -F "print_keys=<secret2>" \
  -F "username=my-script" \
  -F "image=@image.png"

# Print a design-tool JSON block array to printers and a publication's subscribers
curl -X POST http://localhost:8000/api/v1/print \
  -F "print_keys=<printer-key>" \
  -F "publication_keys=<publication-key>" \
  -F "username=my-script" \
  -F 'design_json=[{"type":"text","text":"Hi {username} on {printername}","fontSize":32,"align":"center"}]'
```

**Form fields:**

| Field | Required | Description |
|-------|----------|-------------|
| `print_keys` | at least one key | PrintKey secret(s); repeat for multiple printers |
| `publication_keys` | (across both) | Publication key(s); each expands to all subscribers |
| `username` | optional | Sender name; also fills the `{username}` variable |
| `design_json` | exactly one source | JSON array of design-tool blocks |
| `image` | exactly one source | Uploaded PNG/JPEG file |
| `image_b64` | exactly one source | Base64 image (optional `data:` prefix); max 10 MB |
| `image_url` | exactly one source | http(s) URL the server fetches (public hosts only, no redirects, image only, max 10 MB) |
| `face` | optional | Print face after receipt; `true`/`false`, defaults to `true` |

`design_json` blocks: `text` (`text`, `fontFamily`, `fontSize`, `bold`, `align`,
`layout`), `image` (`imageSrc` data URL), `border` (`thickness`, `stroke`). Text
variables: `{username}`, `{user}`, `{printername}`, `{time}`. Full reference at
`/api-info` in the running app.

**Response:**
```json
{
  "results": [
    {"print_key": "abc123", "printer": "AABBCC112233", "status": "sent", "print_id": 42},
    {"publication_key": "def456", "printer": "DDEEFF445566", "status": "sent", "print_id": 43}
  ]
}
```

`status` is `"sent"` or `"failed"` (offline printer). Multiple keys pointing to the
same printer are deduplicated — the printer receives one print job (rendered with the
first matching target's name).

**Font note:** Design JSON rendering uses Liberation fonts if available
(`apt-get install fonts-liberation`). Falls back to a bitmap font if not installed.

## CLI reference

```bash
# Create user (prompts for password)
python -m server.cli create-user <username>

# Reset password
.venv/bin/python -m server.cli reset-password <username>

# Create a fake printer record for testing (prints claim code)
.venv/bin/python -m server.cli fake-printer

# Apply pending database migrations
.venv/bin/python -m server.cli db-upgrade

# creates test printer with claim code
python -m server.cli fake-printer

# turn user into admin
python -m server.cli set-admin <username>

# revoke admin rights from user
python -m server.cli set-admin <username> --revoke

# print all usernames
python -m server.cli list-users


```

## Tests

```bash
# Install pytest (first time only)
uv pip install --python .venv/bin/python pytest

# Run all tests
.venv/bin/pytest tests/ -v

# Run a single test file
.venv/bin/pytest tests/test_cli.py -v
```

## Docker

```bash
# Copy and edit .env first
cp .env.example .env

docker compose up
```

The compose file starts the server on port 8000 and stores the default SQLite database under `./data/` so it persists across container rebuilds. For production, set `DATABASE_URL` to a PostgreSQL connection string in `.env`.

## Bridge

The companion bridge firmware is at [little-printer-zigbee-bridge](../little-printer-zigbee-bridge). Point it at this server:

```bash
python -m bridge.main --sirius-server ws://your-server:8000/api/v1/connection
```

The bridge and server speak the `little-printer-v1` WebSocket subprotocol.

## Environment variables

| Variable | Required | Description |
|---|---|---|
| `DATABASE_URL` | No | SQLAlchemy URL. Defaults to `sqlite:///./data-dev.sqlite` |
| `SECRET_KEY` | **Yes (prod)** | Signs session cookies. Use a long random string. |
| `DEBUG` | No | Set to `true` for debug logging |
| `ESP_FIRMWARE_MANIFEST_URL` | No | ESP Web Tools manifest URL for the ESP bridge installer page. Installer hidden if unset. |
