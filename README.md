# Little Printer Server

Server for the Little Printer. Handles device pairing, print jobs, and user accounts.

Built with FastAPI + SQLAlchemy 2.0 + Python 3.12. Heavily based on the [sirius](https://github.com/nordprojects/sirius) server.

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

### Print via user API key

Requires authentication via `?api_key=<key>` (find your key on the overview page).

```bash
# Print a base64-encoded PNG
curl -X POST "http://localhost:8000/api/v1/printer/<id>/print?api_key=<key>" \
  -H "Content-Type: application/json" \
  -d '{"image_b64": "<base64 PNG>", "sender_name": "my script"}'
```

### Print via print keys

No user login required — authenticate with one or more print key secrets. Print keys
are created per-printer from the printer detail page.

```bash
# Print an image file to one or more printers
curl -X POST http://localhost:8000/api/v1/print \
  -F "print_keys=<secret1>" \
  -F "print_keys=<secret2>" \
  -F "username=my-script" \
  -F "image=@image.png"

# Print a design-tool JSON block array
curl -X POST http://localhost:8000/api/v1/print \
  -F "print_keys=<secret>" \
  -F "username=my-script" \
  -F 'design_json=[{"type":"text","text":"Hello","fontFamily":"sans-serif","fontSize":32,"bold":false,"align":"left","layout":"word"}]'
```

**Form fields:**

| Field | Required | Description |
|-------|----------|-------------|
| `print_keys` | yes (repeat for multiple) | PrintKey secret(s) |
| `username` | yes | Stored as sender name on the print job |
| `image` | one of | PNG/JPEG file to print |
| `design_json` | one of | JSON array of design-tool blocks |

**Response:**
```json
{
  "results": [
    {"print_key": "abc123", "printer": "AABBCC112233", "status": "sent", "print_id": 42}
  ]
}
```

`status` is `"sent"` or `"failed"` (offline printer). Multiple keys pointing to the
same printer are deduplicated — the printer receives one print job.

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
