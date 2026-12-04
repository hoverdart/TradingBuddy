"""Retain the Department of Labor's publicly linked post-release BLS copy."""

import argparse
import base64
import json
import re
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests
from audit_employment_quote_window import NEW_YORK, RELEASE, anchor
from audit_xlf_basket_sources import safe_path
from bs4 import BeautifulSoup
from check_forward_coverage import DEFAULT_ROOT
from observe_employment_release import SERIES_MONTH
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/employment-news-copy-v1")
INDEX = "https://www.dol.gov/newsroom/economicdata"
DOCUMENT = re.compile(r"/newsroom/economicdata/empsit_([0-9]{8})\.pdf")
TITLE = re.compile(r"\bTHE EMPLOYMENT SITUATION\s*[—–-]\s*([A-Z]+ [0-9]{4})\b")
ISSUE = re.compile(r"\bUSDL-[0-9]{2}-[0-9]+\b")
EMBARGO = re.compile(
    r"\b([0-9]{1,2}:[0-9]{2}) (a\.m\.|p\.m\.) \(ET\) \w+, (\w+ [0-9]{1,2}, [0-9]{4})\b"
)
ATTEMPT = re.compile(r"[0-9]{8}T[0-9]{12}Z\.json")
UNREADABLE = (OSError, ValueError, KeyError, TypeError, OverflowError, PyPdfError)


def now_utc():
    return datetime.now(UTC)


def stamp(value):
    return utc(datetime.fromisoformat(value))


def index_document(body):
    page = BeautifulSoup(body, "html.parser")
    urls = {
        urljoin(INDEX, link["href"])
        for link in page.find_all("a", href=True)
        if link.get_text(" ", strip=True) == "Employment Situation"
    }
    if len(urls) != 1:
        raise ValueError("DOL index must identify one Employment Situation document")
    (url,) = urls
    parts = urlsplit(url)
    match = DOCUMENT.fullmatch(parts.path)
    if (
        parts.scheme != "https"
        or parts.netloc != "www.dol.gov"
        or parts.query
        or parts.fragment
        or not match
    ):
        raise ValueError("DOL index links outside the expected public document path")
    return url, datetime.strptime(match[1], "%m%d%Y").date()


def header(text):
    flattened = " ".join(text.split())
    title, issue, embargo = (
        TITLE.search(flattened),
        ISSUE.search(flattened),
        EMBARGO.search(flattened),
    )
    if not (title and issue and embargo):
        raise ValueError("BLS document title, issue ID, or embargo clock is absent")
    time = f"{embargo[1]} {embargo[2].replace('.', '')} {embargo[3]}"
    published = datetime.strptime(time, "%I:%M %p %B %d, %Y").replace(tzinfo=NEW_YORK)
    month = datetime.strptime(title[1], "%B %Y").date()
    return month, published, issue[0]


def pdf_header(body):
    if not body.startswith(b"%PDF-"):
        raise ValueError("DOL response is not a PDF document")
    reader = PdfReader(BytesIO(body), strict=True)
    if not reader.pages:
        raise ValueError("DOL PDF has no first page")
    return header(reader.pages[0].extract_text())


def request(url):
    started = now_utc()
    response, failure = None, None
    try:
        response = requests.get(url, timeout=(4, 8), allow_redirects=False)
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
    requested, received = stamp(record["requested_at_utc"]), stamp(record["received_at_utc"])
    if record["url"] != url or requested > received:
        raise ValueError("DOL response request or receipt provenance disagrees")
    if cutoff < received:
        return None, received
    body = base64.b64decode(record["body"], validate=True)
    if record["body_sha256"] != sha256(body).hexdigest():
        raise ValueError("DOL response body checksum mismatch")
    return body, received


def eligible_request(linked, timestamp):
    return linked < RELEASE or (linked == RELEASE and timestamp >= anchor(RELEASE))


def capture(directory):
    catalog = request(INDEX)
    document = None
    if catalog["http_status"] == 200 and catalog["error"] is None:
        body = base64.b64decode(catalog["body"], validate=True)
        try:
            url, linked = index_document(body)
        except ValueError:
            pass
        else:
            if eligible_request(linked, stamp(catalog["received_at_utc"])):
                document = request(url)
    requested = stamp(catalog["requested_at_utc"])
    path = safe_path(directory / f"{requested:%Y%m%dT%H%M%S%fZ}.json")
    publish(path, {"index": catalog, "pdf": document})
    return path


def replay(raw, cutoff, *, attempt_requested=None):
    record = json.loads(raw)
    catalog, document = record["index"], record["pdf"]
    if attempt_requested is not None and stamp(catalog["requested_at_utc"]) != attempt_requested:
        raise ValueError("DOL attempt name and index request time disagree")
    body, index_received = verify_response(catalog, INDEX, cutoff)
    if body is None:
        return None
    evidence = {
        "attempt_sha256": sha256(raw).hexdigest(),
        "index_received_at_utc": index_received.isoformat(),
        "index_body_sha256": catalog["body_sha256"],
    }
    if catalog["http_status"] != 200 or catalog["error"] is not None:
        return {**evidence, "status": "index_unavailable", "http_status": catalog["http_status"]}
    url, linked = index_document(body)
    evidence = {**evidence, "linked_release_date_et": str(linked)}
    if not eligible_request(linked, index_received):
        return {**evidence, "status": "linked_document_outside_observation"}
    if document is None:
        return {**evidence, "status": "copy_not_observed"}
    requested = stamp(document["requested_at_utc"])
    if requested < index_received or not eligible_request(linked, requested):
        raise ValueError("DOL PDF request must follow the visible link and release clock")
    body, received = verify_response(document, url, cutoff)
    if body is None:
        return {**evidence, "status": "copy_not_observed"}
    evidence["copy_received_at_utc"] = received.isoformat()
    if document["http_status"] != 200 or document["error"] is not None:
        return {**evidence, "status": "copy_unavailable", "http_status": document["http_status"]}
    month, embargo, issue = pdf_header(body)
    if linked != embargo.date() or month >= linked.replace(day=1):
        raise ValueError("DOL link date and BLS PDF identity disagree")
    if linked == RELEASE and (utc(embargo) != anchor(RELEASE) or month != SERIES_MONTH):
        raise ValueError("DOL PDF does not match the scheduled study release")
    return {
        **evidence,
        "status": "target_copy_observed" if linked == RELEASE else "previous_copy_observed",
        "reference_month": str(month),
        "embargo_at_utc": utc(embargo).isoformat(),
        "issue_id": issue,
        "pdf_body_sha256": document["body_sha256"],
    }


def audit(directory, cutoff):
    cutoff = utc(cutoff)
    observations, invalid = [], []
    for path in sorted(safe_path(directory).glob("*.json")):
        if not ATTEMPT.fullmatch(path.name):
            continue
        requested = datetime.strptime(path.stem, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=UTC)
        if requested > cutoff:
            continue
        try:
            raw = safe_path(path).read_bytes()
            evidence = replay(raw, cutoff, attempt_requested=requested)
        except UNREADABLE as error:
            invalid.append({"attempt": path.stem, "reason": str(error)})
        else:
            if evidence is not None:
                observations.append(evidence)
    target = [item for item in observations if item["status"] == "target_copy_observed"]
    return {
        "as_of_utc": cutoff.isoformat(),
        "scheduled_release_at_utc": anchor(RELEASE).isoformat(),
        "source": "dol_post_release_copy",
        "first_target_copy": min(
            target, key=lambda item: item["copy_received_at_utc"], default=None
        ),
        "observations": observations,
        "invalid_attempts": invalid,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "audit"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir() or (args.as_of and (args.mode == "capture" or args.as_of > now)):
            raise ValueError("Expected an archive root and an optional past cutoff for audit only")
        directory = safe_path(root / ARCHIVE / RELEASE.isoformat())
        if args.mode == "capture":
            if now.astimezone(NEW_YORK).date() != RELEASE:
                raise ValueError("DOL observation is scoped to the scheduled study date")
            capture(directory)
        report = audit(directory, args.as_of or now_utc())
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
