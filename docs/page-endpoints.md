# Page Endpoints

All endpoints return HTML (Jinja2-rendered) unless noted otherwise.

## Access Levels

| Level | Description |
|-------|-------------|
| **Public** | No authentication required |
| **Guest only** | Redirects to `/` if already logged in |
| **User** | Requires active session; redirects to `/login` if not |
| **Owner** | User who owns the printer (subset of User) |
| **Admin** | User with `is_admin = True` |

---

## Authentication (`/login`)

| Method | Path | Access | Description |
|--------|------|--------|-------------|
| GET | `/login` | Guest only | Sign-in form |
| POST | `/login` | Guest only | Submit credentials; redirects to `/` on success |
| GET | `/login/register` | Guest only | Registration form (requires `REGISTRATION_ENABLED=true`) |
| POST | `/login/register` | Guest only | Create account; redirects to `/` on success |
| GET | `/login/recover` | Guest only | Password recovery form |
| POST | `/login/recover` | Guest only | Request recovery code (prints to printer) |
| POST | `/login/recover_code` | Guest only | Submit recovery code to set new password |
| GET | `/login/logout` | User | Clear session and redirect to `/` |

---

## Main / Dashboard

| Method | Path | Access | Description |
|--------|------|--------|-------------|
| GET | `/` | Public | Landing page (guest) or dashboard with printer cards (user) |

---

## Printers

| Method | Path | Access | Description |
|--------|------|--------|-------------|
| GET | `/printers` | User | List owned printers, shared print keys, and pending claims |
| GET | `/claim` | User | Claim printer form |
| POST | `/claim` | User | Submit claim code to link printer to account |
| GET | `/claim/{claim_id}/delete` | User | Cancel a pending claim |
| GET | `/printers/add-by-key` | User | Add a shared printer via print key form |
| POST | `/printers/add-by-key` | User | Submit print key to gain access to printer |
| GET | `/printer/{printer_id}` | User | Printer detail: history, print keys, settings |
| GET | `/printer/{printer_id}/print` | User | Image upload form |
| POST | `/printer/{printer_id}/print` | User | Upload image and send to printer |
| POST | `/printer/{printer_id}/rename` | Owner | Rename printer |
| POST | `/printer/{printer_id}/remove` | Owner | Remove printer from account |
| POST | `/printer/{printer_id}/toggle_rotate_180` | Owner | Toggle 180° rotation |
| POST | `/printer/{printer_id}/toggle_cut_after_print` | Owner | Toggle auto-cut after print |
| POST | `/printer/{printer_id}/printkey/add` | Owner | Generate new print key |
| POST | `/printer/{printer_id}/printkey/{key_id}/toggle` | Owner | Enable or disable a print key |
| POST | `/printer/{printer_id}/printkey/{key_id}/delete` | Owner | Delete a disabled print key |
| POST | `/printer/{printer_id}/message/{message_id}/reprint` | User | Reprint a previous message |

---

## Printer Personality

| Method | Path | Access | Description |
|--------|------|--------|-------------|
| GET | `/printer/{printer_id}/personality` | Owner | View and upload printer face images |
| POST | `/printer/{printer_id}/personality` | Owner | Upload one or more personality face images |

Face slots: `personality`, `nothing_to_print`, `no_bridge`, `no_internet`

---

## Receipt Designer

| Method | Path | Access | Description |
|--------|------|--------|-------------|
| GET | `/design` | User | Interactive receipt layout designer |

---

## Settings

| Method | Path | Access | Description |
|--------|------|--------|-------------|
| GET | `/settings` | User | Account settings page |
| POST | `/settings/change-display-name` | User | Update display name |
| POST | `/settings/change-password` | User | Change password |
| POST | `/settings/change-print-history-amount` | User | Set print history retention count (0–10) |
| POST | `/settings/delete-account` | User | Permanently delete account and all data |

---

## Admin: Printers

| Method | Path | Access | Description |
|--------|------|--------|-------------|
| GET | `/printers/all` | Admin | All printers in the database with stats |
| POST | `/printers/all/{printer_id}/delete` | Admin | Delete a printer and all associated data |

---

## Admin: Bridges

| Method | Path | Access | Description |
|--------|------|--------|-------------|
| GET | `/bridges/all` | Admin | All bridges in the database |

---

## Hardware Setup

| Method | Path | Access | Description |
|--------|------|--------|-------------|
| GET | `/esp-bridge` | Public | ESP32 bridge firmware installer |
| GET | `/raspberry-pi-bridge` | Public | Raspberry Pi bridge setup instructions |

---

## Informational

| Method | Path | Access | Description |
|--------|------|--------|-------------|
| GET | `/about` | Public | About Little Printer |
| GET | `/privacy` | Public | Privacy policy |
| GET | `/publications` | Public | Media and publications |
| GET | `/api-info` | Public | API documentation page |

---

## Print Key Public Page

| Method | Path | Access | Description |
|--------|------|--------|-------------|
| GET | `/printkey/{secret}` | Public | View print key info and printer online status |
| POST | `/printkey/{secret}` | Public | Upload image and print via print key (returns JSON) |
