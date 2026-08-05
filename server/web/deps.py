"""Shared dependencies and helpers for web routes."""
import hashlib
import pathlib
import subprocess
from typing import Optional

from fastapi import Request, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from jinja2 import Environment, FileSystemLoader
from sqlalchemy.orm import Session

from server.models.user import User
from server.config import settings, VERSION


def _css_hash() -> str:
    """Compute a hash of all CSS files for cache busting."""
    h = hashlib.md5()
    css_dir = pathlib.Path("server/web/static/css")
    for fname in ["tokens.css", "layout.css", "components.css"]:
        p = css_dir / fname
        if p.exists():
            h.update(p.read_bytes())
    # Also include old style.css for design_tool.html
    old = pathlib.Path("server/web/static/style.css")
    if old.exists():
        h.update(old.read_bytes())
    return h.hexdigest()[:8]


def _git_branch() -> str:
    """Current git branch name, blank if unavailable (e.g. detached HEAD, no git)."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2,
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


_env = Environment(
    loader=FileSystemLoader("server/web/templates"),
    auto_reload=settings.DEBUG,
)
_env.globals["css_version"] = _css_hash()
_env.globals["app_version"] = VERSION
_env.globals["git_branch"] = _git_branch()
templates = Jinja2Templates(env=_env)


def get_current_user(request: Request, db: Session) -> Optional[User]:
    user_id = request.session.get("user_id")
    if user_id is None:
        return None
    user = db.query(User).filter_by(id=user_id).first()
    if user and not request.session.get("username"):
        request.session["username"] = user.username
    return user


def require_user(request: Request, db: Session) -> User:
    user = get_current_user(request, db)
    if user is None:
        raise HTTPException(status_code=303, headers={"Location": "/login"})
    return user


def require_admin(request: Request, db: Session) -> User:
    user = require_user(request, db)
    if not user.is_admin:
        raise HTTPException(status_code=403)
    return user


def require_guest(request: Request) -> None:
    if request.session.get("user_id"):
        raise HTTPException(status_code=303, headers={"Location": "/"})


def flash(request: Request, message: str) -> None:
    messages = request.session.setdefault("flash", [])
    messages.append(message)


def get_api_key_user(request: Request, db: Session) -> Optional[User]:
    api_key = request.headers.get("X-Api-Key")
    if api_key:
        return db.query(User).filter_by(api_key=api_key).first()
    return None
