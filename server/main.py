import asyncio
import logging

from fastapi import FastAPI, WebSocket
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from server.config import settings
from server.db import engine
from server.models.user import User
from server.models.hardware import Bridge, Printer, ClaimCode, PrintKey
from server.models.messages import Message
from server.db import Base
from server.protocol import handler, registry
from server.web import auth, printers, api, printkey, design
from server.web import settings as web_settings

logging.basicConfig(level=logging.DEBUG if settings.DEBUG else logging.INFO)


def create_app() -> FastAPI:
    app = FastAPI(title="Little Printer Server")

    app.add_middleware(SessionMiddleware, secret_key=settings.SECRET_KEY)

    app.mount("/static", StaticFiles(directory="server/web/static"), name="static")

    app.include_router(auth.router, prefix="/login")
    app.include_router(printers.router)
    app.include_router(web_settings.router)
    app.include_router(design.router)
    app.include_router(api.router)
    app.include_router(printkey.router)

    @app.websocket("/api/v1/connection")
    async def ws_bridge(websocket: WebSocket):
        await handler.accept(websocket)

    @app.on_event("startup")
    async def startup():
        Base.metadata.create_all(bind=engine)
        asyncio.create_task(registry.timeout_loop())

    return app


app = create_app()
