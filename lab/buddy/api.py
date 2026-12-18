"""Local-only research API. No file routes beyond the compiled public client."""

import re
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .journal import HOME, KINDS, db, digest, latest, put, rows, settings, stamp, utc
from .model import MODEL
from .research import exclusive, normalize, review_thesis, run


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Question(Strict):
    reply_to: int | None = Field(default=None, ge=1)
    text: str = Field(min_length=3, max_length=700)


class Objection(Strict):
    reason: str = Field(min_length=3, max_length=500)


class Watch(Strict):
    type: Literal["private", "public", "issuer", "removed"]
    text: str = Field(min_length=1, max_length=120)


class Policy(Strict):
    calls: int = Field(ge=1, le=30)
    documents: int = Field(ge=1, le=20)
    rounds: int = Field(ge=1, le=3)
    minutes: int = Field(ge=1, le=45)
    paused: bool
    network: bool


def public(row):
    return {k: v for k, v in row.items() if k not in ("request", "response")}


def create(home=HOME, web=None):
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def local(req: Request, call_next):
        host = req.headers.get("host", "")
        if (
            not re.fullmatch(r"127\.0\.0\.1(:\d{1,5})?", host)
            or req.headers.get("origin", "http://" + host) != "http://" + host
        ):
            return JSONResponse({"detail": "Local access only"}, 403)
        if req.method != "GET" and (
            req.headers.get("x-research") != "1"
            or req.headers.get("content-type") != "application/json"
        ):
            return JSONResponse({"detail": "Invalid local request"}, 403)
        resp = await call_next(req)
        resp.headers.update(
            {
                "Content-Security-Policy": "default-src 'self'; object-src "
                "'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
            }
        )
        return resp

    def active():
        try:
            with exclusive(home):
                return False
        except RuntimeError:
            return True

    @app.get("/api/v1/status")
    def status():
        with db(home) as c:
            return {
                "policy": settings(c),
                "model": MODEL,
                "installed": (home / "model/qwen.gguf").is_file(),
                "contact": (home / "sec-contact").is_file(),
                "active": active(),
                "scheduled": (
                    Path.home() / "Library/LaunchAgents/org.tradingbuddy.research.daily.plist"
                ).is_file(),
            }

    @app.get("/api/v1/records")
    def records(
        kinds: str, q: str = "", at: datetime | None = None, history: bool = False, offset: int = 0
    ):
        types = kinds.split(",")
        if not set(types) <= set(KINDS) or offset < 0 or (at and (at.tzinfo is None or at > utc())):
            raise HTTPException(400, "Invalid records request")
        with db(home) as c:
            found = rows(c, types, q, at, history)
            return {"items": [public(r) for r in found[offset : offset + 100]], "total": len(found)}

    @app.get("/api/v1/records/{item}")
    def detail(item: int):
        from .journal import unpack

        with db(home) as c:
            row = unpack(
                c.execute(
                    "SELECT * FROM event WHERE id=? AND available<=?", (item, stamp())
                ).fetchone()
            )
            if not row:
                raise HTTPException(404, "Record unavailable")
            return {
                "record": public(row),
                "current": latest(c, row["kind"], row["name"])["id"] == item,
                "links": [
                    public(unpack(r))
                    for r in c.execute(
                        "SELECT * FROM event WHERE available<=? AND ("
                        "id IN (SELECT parent FROM edge WHERE child=?) OR id=?) ORDER BY id DESC",
                        (stamp(), item, row["previous"]),
                    )
                ],
            }

    @app.put("/api/v1/settings")
    def update(p: Policy):
        with db(home) as c:
            return put(c, "settings", "policy", "Research settings", policy=p.model_dump())

    @app.post("/api/v1/watch")
    def watch(w: Watch):
        text = w.text.strip()
        if not text or (w.type == "issuer" and not re.fullmatch(r"[0-9]{10}", text)):
            raise HTTPException(400, "Enter a topic or ten-digit CIK")
        with db(home) as c:
            return put(c, "watch", digest(normalize(text)), text, status=w.type)

    def run_checked(text=None, reply_to=None):
        try:
            return run(home, text, reply_to=reply_to)
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from e
        except Exception as e:
            raise HTTPException(
                503, "Research unavailable. Check Activity and model installation."
            ) from e

    @app.post("/api/v1/theses/{revision}/challenge")
    def challenge(revision: int, objection: Objection):
        if len(objection.reason.strip()) < 3:
            raise HTTPException(400, "Explain what the evidence is missing")
        try:
            return review_thesis(home, revision, objection.reason.strip())
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from e

    @app.post("/api/v1/theses/{revision}/restore")
    def restore(revision: int):
        try:
            return review_thesis(home, revision)
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from e

    @app.post("/api/v1/questions")
    def ask(q: Question):
        if len(q.text.strip()) < 3:
            raise HTTPException(400, "Enter a question")
        return run_checked(q.text.strip(), q.reply_to)

    @app.post("/api/v1/cycles")
    def cycle():
        return run_checked()

    if web:
        app.mount("/", StaticFiles(directory=web, html=True))
    return app
