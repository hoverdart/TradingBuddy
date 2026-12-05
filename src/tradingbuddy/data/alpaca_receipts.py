"""Preserve HTTP body receipt separately from the historical client's page handoff."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import requests

from tradingbuddy.data.alpaca import Credentials, HistoricalClient, Page


@dataclass(frozen=True)
class ReceiptPage(Page):
    response_received_at: str


class _ReceiptSession:
    def __init__(self, session: Any) -> None:
        self.session = session
        self.response_received_at = ""

    def get(self, url: str, **kwargs: Any) -> requests.Response:
        response = self.session.get(url, **kwargs)
        self.response_received_at = datetime.now(UTC).isoformat()
        return response


class HistoricalReceiptClient(HistoricalClient):
    """Use the registered transport's pacing and timestamp its non-streamed response."""

    def __init__(
        self,
        credentials: Credentials,
        *,
        session: Any = None,
        sleep: Callable[[float], None] = time.sleep,
        attempts: int = 5,
    ) -> None:
        self._receipts = _ReceiptSession(session if session is not None else requests.Session())
        super().__init__(credentials, session=self._receipts, sleep=sleep, attempts=attempts)

    def get(self, kind: str, params: dict[str, Any]) -> ReceiptPage:
        page = super().get(kind, params)
        return ReceiptPage(
            page.body,
            page.payload,
            page.parameters,
            page.retrieved_at,
            self._receipts.response_received_at,
        )
