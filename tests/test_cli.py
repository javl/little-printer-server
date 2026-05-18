"""Tests for server/cli.py management commands."""
import pytest
from click.testing import CliRunner
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from werkzeug.security import check_password_hash

from server.cli import cli


@pytest.fixture()
def runner():
    return CliRunner()


@pytest.fixture(autouse=True)
def in_memory_db(monkeypatch):
    """Patch CLI's engine/SessionLocal/Base to use an isolated in-memory SQLite DB."""
    from server.models import user, hardware, messages  # noqa: register models with Base
    from server.db import Base

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=True, autocommit=False)

    monkeypatch.setattr("server.cli.engine", engine)
    monkeypatch.setattr("server.cli.SessionLocal", Session)
    monkeypatch.setattr("server.cli.Base", Base)

    yield Session


# ---------------------------------------------------------------------------
# create-user
# ---------------------------------------------------------------------------

class TestCreateUser:
    def test_creates_user(self, runner, in_memory_db):
        result = runner.invoke(cli, ["create-user", "alice", "Alice A"], input="pass1234\npass1234\n")
        assert result.exit_code == 0
        assert "Created user 'alice'" in result.output
        assert "api_key:" in result.output

    def test_api_key_in_output(self, runner, in_memory_db):
        result = runner.invoke(cli, ["create-user", "bob", "Bob B"], input="secret\nsecret\n")
        assert result.exit_code == 0
        # API key is 32 chars
        line = next(l for l in result.output.splitlines() if "api_key" in l)
        api_key = line.split("api_key: ")[1].rstrip(")")
        assert len(api_key) == 32

    def test_duplicate_username_fails(self, runner, in_memory_db):
        runner.invoke(cli, ["create-user", "alice", "Alice A"], input="pass1\npass1\n")
        result = runner.invoke(cli, ["create-user", "alice", "Alice Again"], input="pass2\npass2\n")
        assert result.exit_code != 0
        assert "already registered" in result.output

    def test_password_hashed_in_db(self, runner, in_memory_db):
        runner.invoke(cli, ["create-user", "charlie", "Charlie C"], input="mypassword\nmypassword\n")
        from server.models.user import User
        db = in_memory_db()
        user = db.query(User).filter_by(username="charlie").first()
        db.close()
        assert user is not None
        assert check_password_hash(user.password_hash, "mypassword")
        assert not check_password_hash(user.password_hash, "wrongpassword")

    def test_display_name_stored(self, runner, in_memory_db):
        runner.invoke(cli, ["create-user", "dana", "Dana D"], input="pw\npw\n")
        from server.models.user import User
        db = in_memory_db()
        user = db.query(User).filter_by(username="dana").first()
        db.close()
        assert user.display_name == "Dana D"


# ---------------------------------------------------------------------------
# reset-password
# ---------------------------------------------------------------------------

class TestResetPassword:
    def _create(self, runner, username="user1"):
        runner.invoke(cli, ["create-user", username, "User One"], input="oldpass\noldpass\n")

    def test_resets_password(self, runner, in_memory_db):
        self._create(runner)
        result = runner.invoke(cli, ["reset-password", "user1"], input="newpass\nnewpass\n")
        assert result.exit_code == 0
        assert "Password reset for 'user1'" in result.output

    def test_new_hash_validates(self, runner, in_memory_db):
        self._create(runner)
        runner.invoke(cli, ["reset-password", "user1"], input="newpass\nnewpass\n")
        from server.models.user import User
        db = in_memory_db()
        user = db.query(User).filter_by(username="user1").first()
        db.close()
        assert check_password_hash(user.password_hash, "newpass")
        assert not check_password_hash(user.password_hash, "oldpass")

    def test_unknown_user_fails(self, runner, in_memory_db):
        result = runner.invoke(cli, ["reset-password", "nobody"], input="pw\npw\n")
        assert result.exit_code != 0
        assert "not found" in result.output


# ---------------------------------------------------------------------------
# set-admin
# ---------------------------------------------------------------------------

class TestSetAdmin:
    def _create(self, runner, username="admin_user"):
        runner.invoke(cli, ["create-user", username, "Admin User"], input="pw\npw\n")

    def test_grants_admin(self, runner, in_memory_db):
        self._create(runner)
        result = runner.invoke(cli, ["set-admin", "admin_user"])
        assert result.exit_code == 0
        assert "granted" in result.output

    def test_is_admin_in_db(self, runner, in_memory_db):
        self._create(runner)
        runner.invoke(cli, ["set-admin", "admin_user"])
        from server.models.user import User
        db = in_memory_db()
        user = db.query(User).filter_by(username="admin_user").first()
        db.close()
        assert user.is_admin is True

    def test_revoke_admin(self, runner, in_memory_db):
        self._create(runner)
        runner.invoke(cli, ["set-admin", "admin_user"])
        result = runner.invoke(cli, ["set-admin", "--revoke", "admin_user"])
        assert result.exit_code == 0
        assert "revoked" in result.output

    def test_revoke_clears_flag(self, runner, in_memory_db):
        self._create(runner)
        runner.invoke(cli, ["set-admin", "admin_user"])
        runner.invoke(cli, ["set-admin", "--revoke", "admin_user"])
        from server.models.user import User
        db = in_memory_db()
        user = db.query(User).filter_by(username="admin_user").first()
        db.close()
        assert user.is_admin is False

    def test_unknown_user_fails(self, runner, in_memory_db):
        result = runner.invoke(cli, ["set-admin", "ghost"])
        assert result.exit_code != 0
        assert "not found" in result.output


# ---------------------------------------------------------------------------
# fake-printer
# ---------------------------------------------------------------------------

class TestFakePrinter:
    def test_creates_printer_record(self, runner, in_memory_db, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = runner.invoke(cli, ["fake-printer"])
        assert result.exit_code == 0
        from server.models.hardware import Printer
        db = in_memory_db()
        count = db.query(Printer).count()
        db.close()
        assert count == 1

    def test_output_contains_claim_code(self, runner, in_memory_db, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = runner.invoke(cli, ["fake-printer"])
        assert "claim code:" in result.output
        assert "address:" in result.output
        assert "DB id:" in result.output

    def test_writes_dot_printer_file(self, runner, in_memory_db, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = runner.invoke(cli, ["fake-printer"])
        assert result.exit_code == 0
        printer_files = list(tmp_path.glob("*.printer"))
        assert len(printer_files) == 1
        content = printer_files[0].read_text()
        assert "claim code:" in content
        assert "address:" in content

    def test_file_name_matches_device_address(self, runner, in_memory_db, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = runner.invoke(cli, ["fake-printer"])
        address_line = next(l for l in result.output.splitlines() if "address:" in l)
        address = address_line.split("address:")[1].strip()
        expected_file = tmp_path / f"{address}.printer"
        assert expected_file.exists()

    def test_multiple_printers_unique_addresses(self, runner, in_memory_db, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        runner.invoke(cli, ["fake-printer"])
        runner.invoke(cli, ["fake-printer"])
        from server.models.hardware import Printer
        db = in_memory_db()
        printers = db.query(Printer).all()
        db.close()
        assert len(printers) == 2
        assert printers[0].device_address != printers[1].device_address
