"""Capture and verify the original body and clock for a read-only HTTP request."""

import base64
from datetime import UTC, datetime
from hashlib import sha256

import requests

from buddycore.contracts import utc


def now_utc():
    return datetime.now(UTC)


def stamp(value):
    return utc(datetime.fromisoformat(value))


def request(url, *, headers=None):
    started = now_utc()
    response, failure = None, None
    try:
        response = requests.get(url, headers=headers, timeout=(4, 8), allow_redirects=False)
    except requests.RequestException as error:
        failure = type(error).__name__
    received = now_utc()
    body = response.content if response is not None else b""
    return {
        "url": url,
        "requested_at_utc": started.isoformat(),
        "received_at_utc": received.isoformat(),
        "http_status": response.status_code if response is not None else None,
        "error": failure,
        "headers": {
            field: response.headers[field]
            for field in ("Date", "Content-Type", "Age", "Last-Modified", "ETag")
            if response is not None and field in response.headers
        },
        "body_sha256": sha256(body).hexdigest(),
        "body": base64.b64encode(body).decode("ascii"),
    }


def verify_response(record, url, cutoff):
    received = stamp(record["received_at_utc"])
    if cutoff < received:
        return None, received
    requested = stamp(record["requested_at_utc"])
    if record["url"] != url or requested > received:
        raise ValueError("HTTP response request or receipt provenance disagrees")
    body = base64.b64decode(record["body"], validate=True)
    if record["body_sha256"] != sha256(body).hexdigest():
        raise ValueError("HTTP response body checksum mismatch")
    return body, received
