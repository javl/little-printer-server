"""Tests for POST /api/v1/print endpoint."""
import io
import json
from typing import Optional
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from server.db import Base, get_db
from server.main import create_app
from server.models.hardware import Printer, PrintKey
from server.models.user import User


@pytest.fixture()
def db_session():
    from server.models import user, hardware, messages  # noqa: register models
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=True, autocommit=False)
    db = Session()
    yield db
    db.close()


@pytest.fixture()
def client(db_session):
    app = create_app()

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app, raise_server_exceptions=True)


@pytest.fixture()
def printer(db_session):
    p = Printer(device_address="AABBCC112233", hardware_xor=0)
    db_session.add(p)
    db_session.commit()
    db_session.refresh(p)
    return p


@pytest.fixture()
def active_key(db_session, printer):
    key = PrintKey(printer_id=printer.id, secret=PrintKey.generate_secret(), is_active=True)
    db_session.add(key)
    db_session.commit()
    db_session.refresh(key)
    return key


@pytest.fixture()
def inactive_key(db_session, printer):
    key = PrintKey(printer_id=printer.id, secret=PrintKey.generate_secret(), is_active=False)
    db_session.add(key)
    db_session.commit()
    db_session.refresh(key)
    return key


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new('RGB', (10, 10), (128, 128, 128)).save(buf, format='PNG')
    return buf.getvalue()


def _post_image(client, keys: list[str], username: str = "tester", png: Optional[bytes] = None):
    files = [("image", ("test.png", png or _png_bytes(), "image/png"))]
    files += [("print_keys", (None, k)) for k in keys]
    files.append(("username", (None, username)))
    return client.post("/api/v1/print", files=files)


def _post_json_blocks(client, keys: list[str], blocks: list, username: str = "tester"):
    files = [("design_json", (None, json.dumps(blocks)))]
    files += [("print_keys", (None, k)) for k in keys]
    files.append(("username", (None, username)))
    return client.post("/api/v1/print", files=files)


class TestApiPrintByKeys:
    def test_image_valid_key_returns_200(self, client, active_key):
        with patch("server.protocol.registry.send_to_device", new=AsyncMock(return_value=True)):
            resp = _post_image(client, [active_key.secret])
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["results"]) == 1
        assert data["results"][0]["status"] == "sent"

    def test_design_json_valid_key_returns_200(self, client, active_key):
        blocks = [{"type": "text", "text": "Hi", "fontFamily": "sans-serif",
                   "fontSize": 20, "bold": False, "align": "left", "layout": "word"}]
        with patch("server.protocol.registry.send_to_device", new=AsyncMock(return_value=True)):
            resp = _post_json_blocks(client, [active_key.secret], blocks)
        assert resp.status_code == 200
        assert resp.json()["results"][0]["status"] == "sent"

    def test_result_contains_print_key_and_printer(self, client, active_key, printer):
        with patch("server.protocol.registry.send_to_device", new=AsyncMock(return_value=True)):
            resp = _post_image(client, [active_key.secret])
        result = resp.json()["results"][0]
        assert result["print_key"] == active_key.secret
        assert result["printer"] == printer.device_address
        assert "print_id" in result

    def test_username_stored_as_sender_name(self, client, active_key, db_session):
        from server.models.messages import Message
        with patch("server.protocol.registry.send_to_device", new=AsyncMock(return_value=True)):
            _post_image(client, [active_key.secret], username="jasper")
        msg = db_session.query(Message).first()
        assert msg is not None
        assert msg.sender_name == "jasper"

    def test_multiple_keys_different_printers(self, client, db_session, active_key):
        p2 = Printer(device_address="DDEEFF445566", hardware_xor=0)
        db_session.add(p2)
        db_session.commit()
        db_session.refresh(p2)
        key2 = PrintKey(printer_id=p2.id, secret=PrintKey.generate_secret(), is_active=True)
        db_session.add(key2)
        db_session.commit()
        db_session.refresh(key2)

        with patch("server.protocol.registry.send_to_device", new=AsyncMock(return_value=True)):
            resp = _post_image(client, [active_key.secret, key2.secret])
        assert resp.status_code == 200
        results = resp.json()["results"]
        assert len(results) == 2

    def test_multiple_keys_same_printer_prints_once(self, client, db_session, printer, active_key):
        from server.models.messages import Message
        key2 = PrintKey(printer_id=printer.id, secret=PrintKey.generate_secret(), is_active=True)
        db_session.add(key2)
        db_session.commit()
        db_session.refresh(key2)

        with patch("server.protocol.registry.send_to_device", new=AsyncMock(return_value=True)) as mock_send:
            resp = _post_image(client, [active_key.secret, key2.secret])
        assert resp.status_code == 200
        # Two result entries but only one send call
        assert len(resp.json()["results"]) == 2
        assert mock_send.call_count == 1
        assert db_session.query(Message).count() == 1

    def test_offline_printer_returns_failed_status(self, client, active_key):
        with patch("server.protocol.registry.send_to_device", new=AsyncMock(return_value=False)):
            resp = _post_image(client, [active_key.secret])
        assert resp.status_code == 200
        assert resp.json()["results"][0]["status"] == "failed"

    def test_inactive_key_returns_403(self, client, inactive_key):
        resp = _post_image(client, [inactive_key.secret])
        assert resp.status_code == 403

    def test_unknown_key_returns_404(self, client):
        resp = _post_image(client, ["nonexistentsecret0000"])
        assert resp.status_code == 404

    def test_both_image_and_json_returns_400(self, client, active_key):
        resp = client.post(
            "/api/v1/print",
            files=[
                ("image", ("t.png", _png_bytes(), "image/png")),
                ("design_json", (None, json.dumps([]))),
                ("print_keys", (None, active_key.secret)),
                ("username", (None, "u")),
            ],
        )
        assert resp.status_code == 400

    def test_neither_image_nor_json_returns_400(self, client, active_key):
        resp = client.post(
            "/api/v1/print",
            files=[
                ("print_keys", (None, active_key.secret)),
                ("username", (None, "u")),
            ],
        )
        assert resp.status_code == 400

    def test_invalid_design_json_returns_400(self, client, active_key):
        resp = client.post(
            "/api/v1/print",
            files=[
                ("print_keys", (None, active_key.secret)),
                ("username", (None, "u")),
                ("design_json", (None, "not json {{{")),
            ],
        )
        assert resp.status_code == 400

    def test_design_json_not_array_returns_400(self, client, active_key):
        resp = client.post(
            "/api/v1/print",
            files=[
                ("print_keys", (None, active_key.secret)),
                ("username", (None, "u")),
                ("design_json", (None, '{"type": "text"}')),
            ],
        )
        assert resp.status_code == 400
