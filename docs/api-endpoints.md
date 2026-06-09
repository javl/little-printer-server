# API Endpoints

Programmatic endpoints for printing and external integrations.

---

## Authentication Methods

| Method | How | Where to find |
|--------|-----|---------------|
| **Session** | Cookie from `/login` | Browser login |
| **API Key** | `X-API-Key: <key>` header | Settings page |
| **Print Key** | URL path (`/printkey/{secret}`) | Printer detail page |

---

## Print via API Key

### `POST /api/v1/printer/{printer_id}/print`

Print an image to a specific printer. Requires a valid session cookie or `X-API-Key` header.

**Path parameters**

| Param | Type | Description |
|-------|------|-------------|
| `printer_id` | int | Printer ID (shown in the printer detail URL) |

**Request body** (`application/json`)

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `image_b64` | string | Yes | Base64-encoded PNG image |
| `sender_name` | string | No | Label shown in print history |

**Responses**

| Status | Body | Meaning |
|--------|------|---------|
| 200 | `{"status": "sent", "print_id": 123}` | Accepted and queued |
| 503 | `{"status": "failed"}` | Printer is offline |
| 400 | `{"detail": "Invalid image: ..."}` | Bad image data |
| 401 | `{"detail": "Authentication required"}` | No valid session or API key |
| 404 | `{"detail": "Printer not found"}` | Unknown ID or no access |

---

## Print via Print Keys

### `POST /api/v1/print`

Print to one or more printers using print keys. No login required.

**Request** (`multipart/form-data`)

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `print_keys` | string[] | Yes | One or more print key secrets |
| `username` | string | No | Sender name shown in print history |
| `image` | file | Either/or | Image file to print |
| `design_json` | string | Either/or | JSON array of design block objects |

Provide `image` **or** `design_json`, not both.

**Response** `200`

```json
{
  "results": [
    {
      "print_key": "abc123...",
      "printer": "00:11:22:33:44:55",
      "status": "sent",
      "print_id": 42
    }
  ]
}
```

`status` is `"sent"` if queued, `"failed"` if the printer was offline.

**Error responses**

| Status | Body | Meaning |
|--------|------|---------|
| 400 | `{"detail": "Provide either 'image' or 'design_json'"}` | Neither field provided |
| 400 | `{"detail": "Provide either 'image' or 'design_json', not both"}` | Both fields provided |
| 400 | `{"detail": "Invalid image: ..."}` | Bad image data |
| 400 | `{"detail": "Invalid design_json: ..."}` | Bad block JSON |
| 403 | `{"detail": "Print key disabled: <key>"}` | Key is disabled |
| 404 | `{"detail": "Print key not found: <key>"}` | Unknown key |

---

## Print Key Page

### `POST /printkey/{secret}`

Print an image to the printer associated with a print key. No login required.

**Path parameters**

| Param | Type | Description |
|-------|------|-------------|
| `secret` | string | 32-character print key secret |

**Request** (`multipart/form-data`)

| Field | Type | Description |
|-------|------|-------------|
| `file` | file | Image to print |

**Response**

```json
{"status": "sent"}
```

or

```json
{"status": "failed"}
```

---

## Receipt Designer API

Used by the `/design` designer tool; also available for custom integrations.

### `GET /design/status`

Returns available printers and network status.

**Authentication:** Optional (returns printers accessible to the current user)

**Response**

```json
{
  "printers": [
    {
      "id": 1,
      "name": "My Printer",
      "address": "00:11:22:33:44:55",
      "online": true
    }
  ],
  "network": "up"
}
```

---

### `POST /design/fetch-image`

Fetch an external image by URL for use in the designer (SSRF-protected).

**Authentication:** User session required

**Request** (`multipart/form-data`)

| Field | Type | Description |
|-------|------|-------------|
| `url` | string | URL of the image to fetch |

**Response**

```json
{"data": "data:image/png;base64,..."}
```

---

### `POST /design/print-image`

Print an uploaded image from the designer.

**Authentication:** User session required

**Request** (`multipart/form-data`)

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `image` | file | Yes | Image file |
| `printer_address` | string | Yes | Target printer device address |
| `dither` | string | No | Dithering algorithm |
| `no_face` | string | No | Skip personality face |

**Response**

```json
{"status": "ok", "print_id": 42}
```

---

### `POST /design/print-json`

Render a design block layout and print it.

**Authentication:** User session required

**Request** (`multipart/form-data`)

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `blocks` | string | Yes | JSON array of design block objects |
| `printer_address` | string | Yes | Target printer device address |
| `dither` | string | No | Dithering algorithm |
| `no_face` | string | No | Skip personality face |

**Response**

```json
{"status": "ok", "print_id": 42}
```

---

## WebSocket Bridge

### `WS /api/v1/connection`

Hardware bridges connect here using the `little-printer-v1` WebSocket subprotocol. This is the device-side connection point — not for general use.
