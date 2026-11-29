"""HTTPS-ready monitoring and settings web UI (FastAPI + Svelte).

```bash
cd software/web && npm run build
cd ../
uv run web --db water.db --host 0.0.0.0 --port 8080
```
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from water.db import (
    DEFAULT_ADMIN_PASSWORD,
    DEFAULT_ADMIN_USERNAME,
    Database,
    LoginBanned,
    LoginCooldown,
    Role,
    User,
)

SESSION_COOKIE = "water_session"
STATIC_DIR = Path(__file__).resolve().parents[2] / "web" / "build"


class LoginBody(BaseModel):
    username: str
    password: str


class SettingsBody(BaseModel):
    pulses_per_litre: int | None = None
    dose_litres: float | None = None
    heat_on_c: float | None = None
    heat_off_c: float | None = None


class CreateUserBody(BaseModel):
    username: str = Field(min_length=1)
    password: str = Field(min_length=1)
    role: Role


class UpdateUserBody(BaseModel):
    password: str | None = Field(default=None, min_length=1)
    role: Role | None = None


def _db(request: Request) -> Database:
    return request.app.state.db


def _current_user(
    request: Request,
    db: Annotated[Database, Depends(_db)],
) -> User:
    user = db.user_for_session(request.cookies.get(SESSION_COOKIE))
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="login required")
    return user


def _require_settings_editor(user: Annotated[User, Depends(_current_user)]) -> User:
    if not user.can_edit_settings():
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="read-only role")
    return user


def _require_admin(user: Annotated[User, Depends(_current_user)]) -> User:
    if not user.can_manage_users():
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="admin only")
    return user


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first = forwarded.split(",", 1)[0].strip()
        if first:
            return first
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def create_app(db: Database) -> FastAPI:
    app = FastAPI(title="Water Keeper", docs_url=None, redoc_url=None)
    app.state.db = db

    @app.post("/api/login")
    def login(
        body: LoginBody,
        request: Request,
        response: Response,
        database: Annotated[Database, Depends(_db)],
    ):
        ip = _client_ip(request)
        try:
            database.assert_login_allowed(ip)
        except LoginBanned as exc:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"ip banned until {exc.until.isoformat()}",
            ) from exc
        except LoginCooldown as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"wait {exc.retry_after_s}s before next login attempt",
                headers={"Retry-After": str(exc.retry_after_s)},
            ) from exc

        user = database.authenticate(body.username, body.password)
        if user is None:
            info = database.register_login_failure(ip)
            if info["banned"]:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"ip banned until {info['banned_until']}",
                )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=(
                    "invalid credentials; "
                    f"wait {info['retry_after_s']}s before next attempt "
                    f"({info['fail_count']}/10)"
                ),
            )
        database.clear_login_failures(ip)
        token = database.create_session(user.id)
        response.set_cookie(
            SESSION_COOKIE,
            token,
            httponly=True,
            samesite="lax",
            max_age=14 * 24 * 3600,
            path="/",
        )
        return {
            "id": user.id,
            "username": user.username,
            "role": user.role,
            "can_edit_settings": user.can_edit_settings(),
            "can_manage_users": user.can_manage_users(),
        }

    @app.post("/api/logout")
    def logout(
        request: Request,
        response: Response,
        database: Annotated[Database, Depends(_db)],
    ):
        database.delete_session(request.cookies.get(SESSION_COOKIE))
        response.delete_cookie(SESSION_COOKIE, path="/")
        return {"ok": True}

    @app.get("/api/me")
    def me(request: Request, database: Annotated[Database, Depends(_db)]):
        # Return null (200) for guests so the SPA bootstrap does not log a 401.
        user = database.user_for_session(request.cookies.get(SESSION_COOKIE))
        if user is None:
            return None
        return {
            "id": user.id,
            "username": user.username,
            "role": user.role,
            "can_edit_settings": user.can_edit_settings(),
            "can_manage_users": user.can_manage_users(),
        }

    @app.get("/api/overview")
    def overview(
        user: Annotated[User, Depends(_current_user)],
        database: Annotated[Database, Depends(_db)],
    ):
        del user
        settings = database.get_settings()
        climate = database.recent_climate(limit=1)
        return {
            "settings": settings.__dict__,
            "total_pulses": database.total_water_pulses(),
            "total_litres": database.total_water_pulses() / settings.pulses_per_litre,
            "latest_climate": climate[-1] if climate else None,
            "automaton": database.automaton_status(),
        }

    @app.get("/api/automaton")
    def automaton(
        user: Annotated[User, Depends(_current_user)],
        database: Annotated[Database, Depends(_db)],
    ):
        del user
        return database.automaton_status()

    @app.get("/api/settings")
    def get_settings(
        user: Annotated[User, Depends(_current_user)],
        database: Annotated[Database, Depends(_db)],
    ):
        del user
        return database.settings_view()

    @app.put("/api/settings")
    def put_settings(
        body: SettingsBody,
        user: Annotated[User, Depends(_require_settings_editor)],
        database: Annotated[Database, Depends(_db)],
    ):
        del user
        try:
            database.update_settings(
                pulses_per_litre=body.pulses_per_litre,
                dose_litres=body.dose_litres,
                heat_on_c=body.heat_on_c,
                heat_off_c=body.heat_off_c,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return database.settings_view()

    @app.get("/api/climate")
    def climate(
        user: Annotated[User, Depends(_current_user)],
        database: Annotated[Database, Depends(_db)],
        limit: int = 48,
    ):
        del user
        return database.recent_climate(limit=max(1, min(limit, 500)))

    @app.get("/api/consumption")
    def consumption(
        user: Annotated[User, Depends(_current_user)],
        database: Annotated[Database, Depends(_db)],
        limit: int = 48,
    ):
        del user
        return database.recent_consumption(limit=max(1, min(limit, 500)))

    @app.get("/api/doors")
    def doors(
        user: Annotated[User, Depends(_current_user)],
        database: Annotated[Database, Depends(_db)],
        limit: int = 50,
    ):
        del user
        return database.recent_doors(limit=max(1, min(limit, 500)))

    @app.get("/api/users")
    def list_users(
        user: Annotated[User, Depends(_current_user)],
        database: Annotated[Database, Depends(_db)],
    ):
        del user
        return [
            {"id": item.id, "username": item.username, "role": item.role}
            for item in database.list_users()
        ]

    @app.post("/api/users", status_code=201)
    def create_user(
        body: CreateUserBody,
        user: Annotated[User, Depends(_require_admin)],
        database: Annotated[Database, Depends(_db)],
    ):
        del user
        try:
            created = database.create_user(body.username, body.password, role=body.role)
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="username already exists") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"id": created.id, "username": created.username, "role": created.role}

    @app.patch("/api/users/{user_id}")
    def update_user(
        user_id: int,
        body: UpdateUserBody,
        actor: Annotated[User, Depends(_current_user)],
        database: Annotated[Database, Depends(_db)],
    ):
        target = database.get_user(user_id)
        if target is None:
            raise HTTPException(status_code=404, detail="user not found")
        if body.role is not None:
            if not actor.can_manage_users():
                raise HTTPException(status_code=403, detail="admin only")
            try:
                target = database.set_user_role(user_id, body.role)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        if body.password is not None:
            if actor.id != user_id and not actor.can_manage_users():
                raise HTTPException(status_code=403, detail="admin only")
            try:
                database.set_user_password(user_id, body.password)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"id": target.id, "username": target.username, "role": target.role}

    @app.delete("/api/users/{user_id}")
    def delete_user(
        user_id: int,
        user: Annotated[User, Depends(_require_admin)],
        database: Annotated[Database, Depends(_db)],
    ):
        del user
        try:
            database.delete_user(user_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True}

    @app.get("/api/bans")
    def list_bans(
        user: Annotated[User, Depends(_require_admin)],
        database: Annotated[Database, Depends(_db)],
    ):
        del user
        return database.list_banned_ips()

    @app.delete("/api/bans/{ip}")
    def unban(
        ip: str,
        user: Annotated[User, Depends(_require_admin)],
        database: Annotated[Database, Depends(_db)],
    ):
        del user
        if not database.unban_ip(ip):
            raise HTTPException(status_code=404, detail="ban not found")
        return {"ok": True}

    if STATIC_DIR.is_dir():
        assets = STATIC_DIR / "_app"
        if assets.is_dir():
            app.mount("/_app", StaticFiles(directory=assets), name="assets")

        @app.get("/{full_path:path}")
        def spa(full_path: str):
            candidate = STATIC_DIR / full_path
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            index = STATIC_DIR / "index.html"
            if index.is_file():
                return FileResponse(index)
            raise HTTPException(status_code=404, detail="UI not built; run npm run build in software/web")

    return app


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run the water-keeper web UI.")
    parser.add_argument("--db", type=Path, default=Path("water.db"))
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args(argv)

    import uvicorn

    db = Database(args.db)
    app = create_app(db)
    print(
        f"web UI on http://{args.host}:{args.port} "
        f"(default login {DEFAULT_ADMIN_USERNAME}/{DEFAULT_ADMIN_PASSWORD})"
    )
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main(sys.argv[1:])
