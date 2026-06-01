# Alembic: Model Change Workflow

## The short version

Every time you change a SQLAlchemy model, you must:

1. Generate a migration file (local)
2. Review and fix it
3. Apply it (local dev or Docker)

---

## Step-by-step

### 1. Change the model

Edit the relevant file in `server/models/`. For example, add a column to `PrintKey` in `server/models/hardware.py`.

### 2. Generate a migration (run locally)

From inside `little-printer-server/`:

```bash
.venv/bin/alembic revision --autogenerate -m "describe your change"
```

This creates a new file in `migrations/versions/`. The `--autogenerate` flag compares your models against the current DB schema and writes the `upgrade()` / `downgrade()` functions.

**Run this locally**, not in Docker. Alembic reads your model code directly, so it needs the local venv and the `server/` source tree.

### 3. Review the generated file

Always open the new file and check it before applying. Autogenerate is not perfect:

- It misses: renamed columns (sees drop + add instead), index changes on some dialects, custom types
- It may include: noise from external tables or schema drift
- Check `upgrade()` does what you expect; check `downgrade()` actually reverses it

### 4. Apply the migration

**Local dev (SQLite or local Postgres):**

```bash
.venv/bin/alembic upgrade head
```

**Docker (Postgres container):**

```bash
docker compose build && docker compose run --rm server alembic upgrade head
```

The `migrations/` directory is baked into the Docker image, not volume-mounted. **Always rebuild the image** before running migrations in Docker, otherwise the container won't see new migration files and will silently report "already at head".

Run this after any deployment or `docker compose up` when there are pending migrations.

---

## Common problems

### "Target database is not up to date"

Your DB is behind. Run `upgrade head` first, then try again.

### Autogenerate produces an empty migration

Alembic did not import your model. Check `migrations/env.py` — new model files must be imported there:

```python
from server.models import user, hardware, messages  # noqa
```

Add your new module here if you created a new file.

### Column added but with wrong default / nullable

Autogenerate infers nullable and defaults from Python, but SQLite does not enforce `NOT NULL` on existing rows. For a new `NOT NULL` column on an existing table, either:

- Use `server_default="value"` in the migration (not just `default=` on the model), or
- Make it `nullable=True` first, backfill, then alter

### Docker reports "already at head" but column still missing

`migrations/` is baked into the image at build time. If you created a migration after the last `docker compose build`, the container doesn't have it. Fix:

```bash
docker compose build
docker compose run --rm server alembic upgrade head
```

### Migration applied twice / "already at head"

Check current state:

```bash
.venv/bin/alembic current
.venv/bin/alembic history --verbose
```

### Need to undo the last migration

```bash
.venv/bin/alembic downgrade -1
```

Or in Docker:

```bash
docker compose run --rm server alembic downgrade -1
```

---

## Quick reference

| Task | Command |
|------|---------|
| Generate migration | `.venv/bin/alembic revision --autogenerate -m "message"` |
| Apply all pending | `.venv/bin/alembic upgrade head` |
| Apply in Docker | `docker compose run --rm server alembic upgrade head` |
| Undo last | `.venv/bin/alembic downgrade -1` |
| Check current version | `.venv/bin/alembic current` |
| Show history | `.venv/bin/alembic history` |

---

## Rule of thumb

**Generate locally. Apply anywhere.**

- `revision --autogenerate`: always local (needs model source code)
- `upgrade head`: local or Docker, depending on which DB you're targeting
