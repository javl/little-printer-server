"""Management CLI commands."""
import datetime
import os
import shutil
import subprocess
import sys

import click
from werkzeug.security import generate_password_hash

from server.config import settings
from server.db import engine, SessionLocal, Base


def _init_db():
    from server.models import user, hardware, messages, publications  # noqa: register all models
    Base.metadata.create_all(bind=engine)


@click.group()
def cli():
    pass


@cli.command("create-user")
@click.argument("username")
@click.argument("display-name")
@click.password_option(prompt="Password")
def create_user(username, display_name, password):
    """Create a new user account."""
    _init_db()
    from server.models.user import User
    db = SessionLocal()
    try:
        if db.query(User).filter_by(username=username).first():
            click.echo("Error: username already registered.", err=True)
            sys.exit(1)
        user = User(username=username, display_name=display_name)
        user.password_hash = generate_password_hash(password)
        user.generate_api_key()
        db.add(user)
        db.commit()
        click.echo(f"Created user '{username}' (api_key: {user.api_key})")
    finally:
        db.close()


@cli.command("reset-password")
@click.argument("username")
@click.password_option(prompt="New password")
def reset_password(username, password):
    """Reset a user's password."""
    _init_db()
    from server.models.user import User
    db = SessionLocal()
    try:

        user = db.query(User).filter_by(username=username).first()
        if user is None:
            click.echo(f"User '{username}' not found.", err=True)
            sys.exit(1)
        user.password_hash = generate_password_hash(password)
        db.commit()
        click.echo(f"Password reset for '{username}'.")
    finally:
        db.close()


@cli.command("fake-printer")
def fake_printer():
    """Create a fake printer record for testing and print its claim code."""
    _init_db()
    from server.models.hardware import Printer
    from server.coding.bitshuffle import hardware_xor_from_device_address
    from server.coding.claiming import encode

    device_address = os.urandom(8).hex()
    xor = hardware_xor_from_device_address(device_address)
    secret = int(os.urandom(5).hex(), 16)
    claim_code = encode(xor, secret)

    db = SessionLocal()
    try:
        printer = Printer(device_address=device_address, hardware_xor=xor)
        db.add(printer)
        db.commit()
        db.refresh(printer)
    finally:
        db.close()

    path = device_address + ".printer"
    lines = [
        f"     address: {device_address}",
        f"       DB id: {printer.id}",
        f"  claim code: {claim_code}",
    ]
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")

    for line in lines:
        click.echo(line)
    click.echo(f"\nSaved to {path}")


@cli.command("set-admin")
@click.argument("username")
@click.option("--revoke", is_flag=True, default=False, help="Remove admin role instead.")
def set_admin(username, revoke):
    """Grant or revoke admin role for a user."""
    _init_db()
    from server.models.user import User
    db = SessionLocal()
    try:
        user = db.query(User).filter_by(username=username).first()
        if user is None:
            click.echo(f"User '{username}' not found.", err=True)
            sys.exit(1)
        user.is_admin = not revoke
        db.commit()
        action = "revoked" if revoke else "granted"
        click.echo(f"Admin role {action} for '{username}'.")
    finally:
        db.close()

@cli.command("list-users")
def list_users():
    """Print all usernames."""
    _init_db()
    from server.models.user import User
    db = SessionLocal()
    try:
        users = db.query(User).all()
        if not users:
            click.echo("No users found.")
        else:
            for user in users:
                if user.is_admin:
                    click.echo(f"{user.username} (admin)")
                else:
                    click.echo(user.username)
    finally:
        db.close()


@cli.command("db-upgrade")
def db_upgrade():
    """Run Alembic migrations (upgrade head)."""
    from alembic.config import Config
    from alembic import command
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")


@cli.command("db-backup")
@click.argument("output", required=False)
def db_backup(output):
    """Backup the database. OUTPUT defaults to backup_YYYYMMDD_HHMMSS.<ext>."""
    url = settings.DATABASE_URL
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

    if url.startswith("sqlite"):
        db_path = url[len("sqlite:///"):]
        if not output:
            output = f"backup_{timestamp}.sqlite"
        import sqlite3
        src = sqlite3.connect(db_path)
        dst = sqlite3.connect(output)
        src.backup(dst)
        src.close()
        dst.close()
        click.echo(f"SQLite backup saved to {output}")

    elif url.startswith("postgresql") or url.startswith("postgres"):
        if not output:
            output = f"backup_{timestamp}.dump"
        result = subprocess.run(
            ["pg_dump", "--format=custom", f"--dbname={url}", f"--file={output}"]
        )
        if result.returncode != 0:
            click.echo("Backup failed.", err=True)
            sys.exit(1)
        click.echo(f"PostgreSQL backup saved to {output}")

    else:
        click.echo(f"Unsupported DATABASE_URL scheme: {url}", err=True)
        sys.exit(1)


@cli.command("db-restore")
@click.argument("backup_file")
@click.option("--yes", is_flag=True, default=False, help="Skip confirmation prompt.")
def db_restore(backup_file, yes):
    """Restore the database from a backup file. Overwrites existing data."""
    if not os.path.exists(backup_file):
        click.echo(f"File not found: {backup_file}", err=True)
        sys.exit(1)

    url = settings.DATABASE_URL

    if not yes:
        click.confirm(
            f"Restore from '{backup_file}'? This will overwrite the current database.",
            abort=True,
        )

    if url.startswith("sqlite"):
        db_path = url[len("sqlite:///"):]
        shutil.copy2(backup_file, db_path)
        click.echo(f"SQLite database restored from {backup_file}")

    elif url.startswith("postgresql") or url.startswith("postgres"):
        result = subprocess.run(
            ["pg_restore", "--clean", "--if-exists", f"--dbname={url}", backup_file]
        )
        if result.returncode != 0:
            click.echo("Restore failed.", err=True)
            sys.exit(1)
        click.echo(f"PostgreSQL database restored from {backup_file}")

    else:
        click.echo(f"Unsupported DATABASE_URL scheme: {url}", err=True)
        sys.exit(1)


if __name__ == "__main__":
    cli()
