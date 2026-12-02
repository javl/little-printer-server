import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from server.config import settings, DEFAULT_SECRET_KEY
from server.models.user import User
from server.models.hardware import Bridge, Printer, ClaimCode, PrintKey
from server.models.messages import Message
from server.protocol import handler, registry
from server.web import about, auth, printers, api, printkey, design, personality, publications, api_info, esp_bridge, raspberry_pi_bridge, privacy
from server.web import settings as web_settings

logging.basicConfig(level=logging.DEBUG if settings.DEBUG else logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI):
    asyncio.create_task(registry.timeout_loop())
    logging.getLogger(__name__).debug("DEBUG logging is active")
    yield


def create_app() -> FastAPI:
    if not settings.DEBUG and settings.SECRET_KEY in ("", DEFAULT_SECRET_KEY):
        raise RuntimeError("SECRET_KEY must be set to a long random value when DEBUG is off")

    app = FastAPI(title="Little Printer Server", lifespan=lifespan)

    app.add_middleware(SessionMiddleware, secret_key=settings.SECRET_KEY)

    app.mount("/static", StaticFiles(directory="server/web/static"), name="static")
    app.mount("/fonts", StaticFiles(directory="server/fonts"), name="fonts")

    app.include_router(auth.router, prefix="/login")
    app.include_router(printers.router)
    app.include_router(personality.router)
    app.include_router(web_settings.router)
    app.include_router(design.router)
    app.include_router(api.router)
    app.include_router(printkey.router)
    app.include_router(about.router)
    app.include_router(privacy.router)
    app.include_router(raspberry_pi_bridge.router)
    app.include_router(esp_bridge.router)
    app.include_router(publications.router)
    app.include_router(api_info.router)

    @app.websocket("/api/v1/connection")
    async def ws_bridge(websocket: WebSocket):
        await handler.accept(websocket)

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    return app


app = create_app()
