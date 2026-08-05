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
from server.models.publications import Publication, PublicationSubscription
from server.models.user import User


@pytest.fixture()
def db_session():
    from server.models import user, hardware, messages, publications  # noqa: register models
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


@pytest.fixture()
def publication(db_session, printer):
    """A publication with two subscribed printers (one shared with `printer`)."""
    owner = User(username="owner", display_name="Owner")
    db_session.add(owner)
    db_session.commit()

    printer.name = "Alpha"
    p2 = Printer(device_address="DDEEFF445566", hardware_xor=0, name="Beta")
    db_session.add(p2)
    db_session.commit()

    pub = Publication(owner_id=owner.id, title="Daily News", key=Publication.generate_key())
    db_session.add(pub)
    db_session.commit()

    db_session.add(PublicationSubscription(publication_id=pub.id, printer_id=printer.id, subscriber_id=owner.id))
    db_session.add(PublicationSubscription(publication_id=pub.id, printer_id=p2.id, subscriber_id=owner.id))
    db_session.commit()
    db_session.refresh(pub)
    return pub


def _post_pub_json(client, pub_keys: list[str], blocks: list, print_keys: Optional[list[str]] = None, username: str = "tester"):
    files = [("design_json", (None, json.dumps(blocks)))]
    files += [("publication_keys", (None, k)) for k in pub_keys]
    files += [("print_keys", (None, k)) for k in (print_keys or [])]
    files.append(("username", (None, username)))
    return client.post("/api/v1/print", files=files)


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


def _post_fields(client, keys: list[str], extra: list[tuple], username: str = "tester"):
    files = list(extra)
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

    def test_no_keys_returns_400(self, client):
        resp = client.post(
            "/api/v1/print",
            files=[("design_json", (None, json.dumps([]))), ("username", (None, "u"))],
        )
        assert resp.status_code == 400

    def test_publication_key_fans_out(self, client, publication):
        from server.models.messages import Message
        blocks = [{"type": "text", "text": "Hi", "fontSize": 20}]
        with patch("server.protocol.registry.send_to_device", new=AsyncMock(return_value=True)) as mock_send:
            resp = _post_pub_json(client, [publication.key], blocks)
        assert resp.status_code == 200
        results = resp.json()["results"]
        assert len(results) == 2  # two subscribed printers
        assert all(r["publication_key"] == publication.key for r in results)
        assert mock_send.call_count == 2

    def test_unknown_publication_key_returns_404(self, client):
        resp = _post_pub_json(client, ["nopublicationkey0000"], [{"type": "text", "text": "x"}])
        assert resp.status_code == 404

    def test_print_and_pub_combined_dedup(self, client, publication, active_key):
        # active_key targets `printer`, which is also subscribed to `publication`.
        blocks = [{"type": "text", "text": "Hi", "fontSize": 20}]
        with patch("server.protocol.registry.send_to_device", new=AsyncMock(return_value=True)) as mock_send:
            resp = _post_pub_json(client, [publication.key], blocks, print_keys=[active_key.secret])
        assert resp.status_code == 200
        # Two printers total (shared one deduped) -> two sends.
        assert mock_send.call_count == 2
        results = resp.json()["results"]
        # One entry per print key + one per publication subscription.
        assert len(results) == 3
        assert sum("print_key" in r for r in results) == 1
        assert sum("publication_key" in r for r in results) == 2

    def test_image_b64_valid(self, client, active_key):
        import base64
        b64 = base64.b64encode(_png_bytes()).decode()
        with patch("server.protocol.registry.send_to_device", new=AsyncMock(return_value=True)):
            resp = _post_fields(client, [active_key.secret], [("image_b64", (None, b64))])
        assert resp.status_code == 200
        assert resp.json()["results"][0]["status"] == "sent"

    def test_image_b64_data_url_prefix(self, client, active_key):
        import base64
        b64 = "data:image/png;base64," + base64.b64encode(_png_bytes()).decode()
        with patch("server.protocol.registry.send_to_device", new=AsyncMock(return_value=True)):
            resp = _post_fields(client, [active_key.secret], [("image_b64", (None, b64))])
        assert resp.status_code == 200

    def test_invalid_image_b64_returns_400(self, client, active_key):
        resp = _post_fields(client, [active_key.secret], [("image_b64", (None, "!!!not-base64!!!"))])
        assert resp.status_code == 400

    def test_image_url_fetches_and_prints(self, client, active_key):
        fetch = AsyncMock(return_value=(_png_bytes(), "image/png"))
        with patch("server.protocol.registry.send_to_device", new=AsyncMock(return_value=True)), \
             patch("server.web.api.fetch_remote_image", new=fetch):
            resp = _post_fields(client, [active_key.secret], [("image_url", (None, "https://example.com/a.png"))])
        assert resp.status_code == 200
        assert resp.json()["results"][0]["status"] == "sent"
        fetch.assert_awaited_once()

    def test_image_url_blocked_returns_error(self, client, active_key):
        from server.web.image_fetch import ImageFetchError
        fetch = AsyncMock(side_effect=ImageFetchError("URL not allowed", 400))
        with patch("server.web.api.fetch_remote_image", new=fetch):
            resp = _post_fields(client, [active_key.secret], [("image_url", (None, "http://169.254.169.254/"))])
        assert resp.status_code == 400

    def test_multiple_sources_returns_400(self, client, active_key):
        import base64
        b64 = base64.b64encode(_png_bytes()).decode()
        resp = _post_fields(client, [active_key.secret],
                            [("image", ("t.png", _png_bytes(), "image/png")), ("image_b64", (None, b64))])
        assert resp.status_code == 400

    def test_face_defaults_to_true(self, client, active_key):
        with patch("server.protocol.registry.send_to_device", new=AsyncMock(return_value=True)), \
             patch("server.web.api.encoders.encode_print", wraps=__import__("server.coding.encoders", fromlist=["encode_print"]).encode_print) as mock_encode:
            resp = _post_image(client, [active_key.secret])
        assert resp.status_code == 200
        assert mock_encode.call_args.kwargs["face"] is True

    def test_face_false_passed_through(self, client, active_key):
        import base64
        b64 = base64.b64encode(_png_bytes()).decode()
        with patch("server.protocol.registry.send_to_device", new=AsyncMock(return_value=True)), \
             patch("server.web.api.encoders.encode_print", wraps=__import__("server.coding.encoders", fromlist=["encode_print"]).encode_print) as mock_encode:
            resp = _post_fields(client, [active_key.secret], [("image_b64", (None, b64)), ("face", (None, "false"))])
        assert resp.status_code == 200
        assert mock_encode.call_args.kwargs["face"] is False

    def test_renders_per_target_with_printername(self, client, publication, active_key):
        # `printer` (named "Alpha", reached via print key) + pub subscriber "Beta".
        from PIL import Image as _Image
        captured = []

        def fake_render(blocks, **kwargs):
            captured.append(kwargs.get("printername"))
            return _Image.new("RGBA", (384, 10), (255, 255, 255, 255))

        blocks = [{"type": "text", "text": "On {printername}", "fontSize": 20}]
        with patch("server.protocol.registry.send_to_device", new=AsyncMock(return_value=True)), \
             patch("server.web.api.design_renderer.render_blocks", side_effect=fake_render):
            resp = _post_pub_json(client, [publication.key], blocks, print_keys=[active_key.secret])
        assert resp.status_code == 200
        # Two unique printers, rendered once each. Shared printer takes the print key's
        # name ("Alpha"); the other takes the publication title.
        assert len(captured) == 2
        assert set(captured) == {"Alpha", "Daily News"}


class TestApiPrintByPrinterId:
    """POST /api/v1/printer/{printer_id}/print (API-key authenticated)."""

    @pytest.fixture()
    def api_user(self, db_session, printer):
        user = User(username="apiuser", display_name="API User", api_key="testapikey123")
        printer.users.append(user)
        db_session.add(user)
        db_session.commit()
        db_session.refresh(user)
        return user

    def _post(self, client, printer_id, api_user, extra: dict | None = None):
        import base64
        body = {"image_b64": base64.b64encode(_png_bytes()).decode(), **(extra or {})}
        return client.post(
            f"/api/v1/printer/{printer_id}/print",
            json=body,
            headers={"X-Api-Key": api_user.api_key},
        )

    def test_face_defaults_to_true(self, client, printer, api_user):
        with patch("server.protocol.registry.send_to_device", new=AsyncMock(return_value=True)), \
             patch("server.web.api.encoders.encode_print", wraps=__import__("server.coding.encoders", fromlist=["encode_print"]).encode_print) as mock_encode:
            resp = self._post(client, printer.id, api_user)
        assert resp.status_code == 200
        assert mock_encode.call_args.kwargs["face"] is True

    def test_face_false_passed_through(self, client, printer, api_user):
        with patch("server.protocol.registry.send_to_device", new=AsyncMock(return_value=True)), \
             patch("server.web.api.encoders.encode_print", wraps=__import__("server.coding.encoders", fromlist=["encode_print"]).encode_print) as mock_encode:
            resp = self._post(client, printer.id, api_user, {"face": False})
        assert resp.status_code == 200
        assert mock_encode.call_args.kwargs["face"] is False


class TestImageFetchSSRF:
    """SSRF protections in server.web.image_fetch._validate_and_resolve."""

    def _addrinfo(self, ip):
        family = 10 if ":" in ip else 2  # AF_INET6 / AF_INET
        return [(family, 1, 6, "", (ip, 0))]

    def test_rejects_non_http_scheme(self):
        from server.web.image_fetch import _validate_and_resolve, ImageFetchError
        with pytest.raises(ImageFetchError):
            _validate_and_resolve("file:///etc/passwd")

    def test_rejects_private_ip(self):
        from server.web import image_fetch
        from server.web.image_fetch import _validate_and_resolve, ImageFetchError
        with patch.object(image_fetch.socket, "getaddrinfo", return_value=self._addrinfo("10.0.0.5")):
            with pytest.raises(ImageFetchError):
                _validate_and_resolve("http://internal.example.com/x.png")

    def test_rejects_link_local_metadata(self):
        from server.web import image_fetch
        from server.web.image_fetch import _validate_and_resolve, ImageFetchError
        with patch.object(image_fetch.socket, "getaddrinfo", return_value=self._addrinfo("169.254.169.254")):
            with pytest.raises(ImageFetchError):
                _validate_and_resolve("http://metadata/x.png")

    def test_public_ip_pins_to_ip(self):
        from server.web import image_fetch
        from server.web.image_fetch import _validate_and_resolve
        with patch.object(image_fetch.socket, "getaddrinfo", return_value=self._addrinfo("93.184.216.34")):
            ip, host, url_with_ip = _validate_and_resolve("https://example.com/a.png")
        assert ip == "93.184.216.34"
        assert host == "example.com"
        assert "93.184.216.34" in url_with_ip
