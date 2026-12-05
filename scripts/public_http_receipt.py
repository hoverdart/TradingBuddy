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


def request_prefix(url, *, prefix_bytes):
    return request_byte_range(url, byte_range=f"bytes=0-{prefix_bytes - 1}", limit=prefix_bytes)


def request_byte_range(url, *, byte_range, limit, etag=None):
    started = now_utc()
    headers = {"Range": byte_range, "Accept-Encoding": "identity"}
    if etag is not None:
        headers["If-Match"] = etag
    with requests.get(
        url,
        headers=headers,
        allow_redirects=False,
        timeout=(4, 12),
        stream=True,
    ) as response:
        if response.status_code != 206:
            raise ValueError(f"Server did not serve the bounded range: HTTP {response.status_code}")
        body = response.raw.read(limit + 1)
        return {
            "url": url,
            "range_requested": byte_range,
            "requested_at_utc": started.isoformat(),
            "received_at_utc": now_utc().isoformat(),
            "http_status": response.status_code,
            "headers": {
                field: response.headers[field]
                for field in ("Content-Range", "Content-Type", "Date", "ETag", "Last-Modified")
                if field in response.headers
            },
            "body_sha256": sha256(body).hexdigest(),
            "body": base64.b64encode(body).decode("ascii"),
        }


def verify_prefix(record, url, compressed_bytes, *, prefix_bytes):
    body, received = verify_response(record, url, now_utc())
    last_byte = prefix_bytes - 1
    if (
        body is None
        or len(body) != prefix_bytes
        or record["http_status"] != 206
        or record["range_requested"] != f"bytes=0-{last_byte}"
        or record["headers"].get("Content-Range") != f"bytes 0-{last_byte}/{compressed_bytes}"
    ):
        raise ValueError("HTTP prefix does not match the fixed byte range")
    return body, received
