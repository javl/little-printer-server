"""Safe server-side image fetching for user-supplied URLs.

Centralises the SSRF protections used by the design tool and the print API:
scheme allowlist, public-IP-only resolution, IP pinning (defeats DNS rebinding),
no redirect following, image content-type enforcement, and a hard size cap.
"""
import asyncio
import ipaddress
import socket
from urllib.parse import urlparse, urlunparse

import httpx

MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB
FETCH_TIMEOUT = 10.0
BLOCKED_MIME = {"image/svg+xml", "image/svg"}


class ImageFetchError(Exception):
    """Raised when a remote image cannot be fetched. ``status`` is the HTTP code
    a route should return; ``message`` is safe to surface to the caller."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def _validate_and_resolve(url: str) -> tuple[str, str, str]:
    """Validate the URL and resolve its host to a single public IP to pin.

    Returns (pinned_ip, hostname, url_with_ip). Raises ImageFetchError.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ImageFetchError("invalid URL", 400)
    hostname = parsed.hostname
    if not hostname:
        raise ImageFetchError("invalid URL", 400)

    try:
        results = socket.getaddrinfo(hostname, parsed.port, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise ImageFetchError("URL not allowed", 400)
    if not results:
        raise ImageFetchError("URL not allowed", 400)

    # Every resolved address must be public, and we pin the first one for the
    # actual connection so a rebind between resolution and connect can't redirect
    # us to an internal host.
    pinned_ip = None
    for result in results:
        ip = ipaddress.ip_address(result[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            raise ImageFetchError("URL not allowed", 400)
        if pinned_ip is None:
            pinned_ip = result[4][0]

    # Rebuild the URL with the literal IP as host (bracketing IPv6), preserving
    # the port. The real hostname is sent via the Host header and TLS SNI.
    host_literal = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    netloc = host_literal if parsed.port is None else f"{host_literal}:{parsed.port}"
    url_with_ip = urlunparse(parsed._replace(netloc=netloc))
    return pinned_ip, hostname, url_with_ip


async def fetch_remote_image(url: str) -> tuple[bytes, str]:
    """Fetch a remote image safely. Returns (raw_bytes, mime). Raises ImageFetchError."""
    _pinned_ip, hostname, url_with_ip = await asyncio.to_thread(_validate_and_resolve, url)

    try:
        async with httpx.AsyncClient(follow_redirects=False, timeout=FETCH_TIMEOUT) as client:
            # Connect to the pinned IP; Host header + SNI keep the request and TLS
            # verification bound to the original hostname.
            request = client.build_request(
                "GET", url_with_ip,
                headers={"Host": hostname, "User-Agent": "Mozilla/5.0"},
                extensions={"sni_hostname": hostname},
            )
            response = await client.send(request, stream=True)
            try:
                # Reject redirects outright: a public URL must not bounce us to an
                # internal target.
                if 300 <= response.status_code < 400:
                    raise ImageFetchError("redirects are not allowed", 400)
                if response.status_code >= 400:
                    raise ImageFetchError(f"remote returned {response.status_code}", 502)

                mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
                if not mime.startswith("image/"):
                    raise ImageFetchError("URL is not an image", 422)
                if mime in BLOCKED_MIME:
                    raise ImageFetchError("SVG images not supported", 422)

                chunks = []
                total = 0
                async for chunk in response.aiter_bytes(65536):
                    total += len(chunk)
                    if total > MAX_IMAGE_BYTES:
                        raise ImageFetchError("image too large (max 10 MB)", 413)
                    chunks.append(chunk)
            finally:
                await response.aclose()
    except ImageFetchError:
        raise
    except Exception as exc:
        raise ImageFetchError(f"fetch failed: {exc}", 502)

    return b"".join(chunks), mime
