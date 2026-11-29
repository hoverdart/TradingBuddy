"""Read-only historical HTTP transport; never imports Alpaca trading clients.

Use HTTP response bodies instead of SDK model serialization to preserve raw pages.
The installed alpaca-py version remains part of each reproducibility manifest.
"""

import hashlib
import json
import os
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import requests

ENDPOINTS = {
    "bars": "/v2/stocks/bars",
    "quotes": "/v2/stocks/quotes",
    "corporate_actions": "/v1/corporate-actions",
}


class MissingCredentials(RuntimeError):
    pass


class FetchError(RuntimeError):
    def __init__(self, status: int, code: str, message: str, body_hash: str = "") -> None:
        self.status, self.code, self.message, self.body_hash = status, code, message, body_hash
        super().__init__(f"Historical data request failed: HTTP {status}, {code}: {message}")

    @property
    def entitlement_refusal(self) -> bool:
        message = self.message.lower()
        return self.status == 403 and any(
            token in message
            for token in (
                "subscription",
                "entitlement",
                "not permitted to query",
                "not entitled",
            )
        )


@dataclass(frozen=True)
class Credentials:
    key: str = field(repr=False)
    secret: str = field(repr=False)

    @classmethod
    def from_environment(cls) -> "Credentials":
        missing = [
            name
            for name in ("ALPACA_API_KEY", "ALPACA_SECRET_KEY")
            if not os.environ.get(name, "").strip()
        ]
        if missing:
            raise MissingCredentials("Set environment variables: " + ", ".join(missing))
        if os.environ.get("ALPACA_PAPER", "true").lower() != "true":
            raise MissingCredentials("ALPACA_PAPER must be true for this research workflow")
        return cls(os.environ["ALPACA_API_KEY"], os.environ["ALPACA_SECRET_KEY"])


@dataclass(frozen=True)
class Page:
    body: bytes
    payload: dict[str, Any]
    parameters: dict[str, Any]
    retrieved_at: str


class HistoricalClient:
    def __init__(
        self,
        credentials: Credentials,
        *,
        session: Any = None,
        sleep: Callable[[float], None] = time.sleep,
        attempts: int = 5,
    ) -> None:
        if attempts < 1:
            raise ValueError("at least one attempt required")
        self._credentials = credentials
        self._session = session if session is not None else requests.Session()
        self._sleep, self._attempts = sleep, attempts

    def _redact(self, value: str) -> str:
        for secret in (self._credentials.key, self._credentials.secret):
            value = value.replace(secret, "[redacted]")
        return value

    def get(self, kind: str, params: dict[str, Any]) -> Page:
        if kind not in ENDPOINTS:
            raise ValueError("only historical data endpoints are allowed")
        allowed = {
            "symbols",
            "start",
            "end",
            "limit",
            "feed",
            "adjustment",
            "timeframe",
            "asof",
            "sort",
            "page_token",
            "types",
            "data_quality",
            "region",
        }
        if set(params) - allowed:
            raise ValueError("unsupported request parameters")
        for attempt in range(self._attempts):
            self._sleep(0.35)  # Conservative pacing below 200 requests/minute.
            try:
                response = self._session.get(
                    "https://data.alpaca.markets" + ENDPOINTS[kind],
                    params=params,
                    headers={
                        "APCA-API-KEY-ID": self._credentials.key,
                        "APCA-API-SECRET-KEY": self._credentials.secret,
                        "Accept-Encoding": "identity",
                    },
                    timeout=(10, 60),
                    allow_redirects=False,
                )
            except (
                requests.Timeout,
                requests.ConnectionError,
                requests.exceptions.ChunkedEncodingError,
            ):
                if attempt + 1 == self._attempts:
                    raise FetchError(0, "transport", "bounded network retries exhausted") from None
                self._sleep(min(2**attempt, 30))
                continue
            if response.status_code == 200:
                try:
                    payload = json.loads(response.content)
                except (ValueError, UnicodeDecodeError):
                    raise FetchError(200, "schema", "response is not JSON") from None
                if not isinstance(payload, dict):
                    raise FetchError(200, "schema", "response is not a mapping")
                if response.headers.get("X-RateLimit-Remaining") == "0":
                    reset = float(response.headers.get("X-RateLimit-Reset", time.time() + 60))
                    self._sleep(max(0, reset - time.time()))
                return Page(response.content, payload, dict(params), datetime.now(UTC).isoformat())
            if (
                response.status_code == 429 or response.status_code >= 500
            ) and attempt + 1 < self._attempts:
                delay = response.headers.get("Retry-After")
                if delay:
                    try:
                        seconds = float(delay)
                    except ValueError:
                        seconds = (parsedate_to_datetime(delay) - datetime.now(UTC)).total_seconds()
                else:
                    reset = response.headers.get("X-RateLimit-Reset")
                    seconds = float(reset) - time.time() if reset else min(2**attempt, 30)
                self._sleep(max(0, seconds))
                continue
            try:
                payload = json.loads(response.content)
            except (ValueError, UnicodeDecodeError):
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            raise FetchError(
                response.status_code,
                self._redact(str(payload.get("code", "unknown"))),
                self._redact(str(payload.get("message", "request refused")))[:500],
                hashlib.sha256(response.content).hexdigest(),
            )
        raise AssertionError("unreachable")

    def pages(self, kind: str, params: dict[str, Any]) -> Iterator[Page]:
        request = dict(params)
        seen = set()
        while True:
            page = self.get(kind, request)
            yield page
            token = page.payload.get("next_page_token")
            if token is None or token == "":
                return
            if not isinstance(token, str) or token in seen:
                raise FetchError(200, "pagination", "invalid or repeated continuation token")
            seen.add(token)
            request = {**params, "page_token": token}
