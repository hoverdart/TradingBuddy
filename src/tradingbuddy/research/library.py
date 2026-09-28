"""Provenance-first research library, separate from market-data experiments.

External text is untrusted reference material, never executable instructions or
approved strategy claims. This module does not compute investment performance.
"""

import argparse
import hashlib
import io
import json
import re
import sqlite3
import threading
import time
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse
from uuid import uuid4

import pandas as pd
import requests
import yaml
from bs4 import BeautifulSoup
from pypdf import PdfReader

LICENSE_URL = "https://creativecommons.org/licenses/by-nc-sa/4.0/"
MIT_TERMS = "https://ocw.mit.edu/pages/privacy-and-terms-of-use/"
USER_AGENT = "TradingBuddyResearch/0.1 (personal research library; bounded public downloads)"
_HOST_LOCKS: dict[str, threading.Lock] = {}
_LOCK = threading.Lock()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def dump(path: Path, value: object) -> None:
    with path.open("x") as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write("\n")


def fetch(url: str, max_bytes: int) -> tuple[bytes, dict]:
    if urlparse(url).scheme != "https":
        raise ValueError("Only HTTPS public sources are accepted")
    host = urlparse(url).netloc
    with _LOCK:
        lock = _HOST_LOCKS.setdefault(host, threading.Lock())
    # Four hosts can progress concurrently, but only one request per host at a time.
    with lock:
        time.sleep(0.25)
        for attempt in range(3):
            with requests.get(
                url, headers={"User-Agent": USER_AGENT}, timeout=(10, 40), stream=True
            ) as response:
                if response.status_code in {429, 500, 502, 503, 504} and attempt < 2:
                    delay = response.headers.get("Retry-After", str(2**attempt))
                    if not delay.isdigit() or float(delay) > 30:
                        raise RuntimeError(f"HTTP {response.status_code}: retry deferred")
                    time.sleep(float(delay))
                    continue
                # Do not bypass access denials.
                response.raise_for_status()
                body = bytearray()
                for chunk in response.iter_content(65536):
                    body.extend(chunk)
                    if len(body) > max_bytes:
                        raise ValueError("Source exceeds declared download size limit")
                return bytes(body), {
                    "http_status": response.status_code,
                    "resolved_url": response.url,
                    "content_type": response.headers.get("Content-Type", ""),
                    "last_modified_header": response.headers.get("Last-Modified"),
                    "etag": response.headers.get("ETag"),
                    "retrieved_at": datetime.now(UTC).isoformat(),
                }
    raise RuntimeError("Retries exhausted")


def extract_document(body: bytes, content_type: str) -> tuple[str, list[dict]]:
    if body.startswith(b"%PDF"):
        reader = PdfReader(io.BytesIO(body))
        pages = [
            {"page": index + 1, "text": page.extract_text() or ""}
            for index, page in enumerate(reader.pages)
        ]
        return "pdf", pages
    text = body.decode("utf-8", errors="replace")
    if "html" in content_type or "<html" in text[:1000].lower():
        soup = BeautifulSoup(text, "html.parser")
        for tag in soup.select("script, style, nav, header, footer, noscript, svg, form"):
            tag.decompose()
        main = soup.select_one("main") or soup.select_one("article") or soup.body or soup
        text = main.get_text("\n", strip=True)
        return "html", [{"page": None, "text": text}]
    return "txt", [{"page": None, "text": text}]


def chunks(text: str, size: int = 2400, overlap: int = 240) -> list[str]:
    if size <= overlap or overlap < 0:
        raise ValueError("Invalid chunk sizes")
    cleaned = re.sub(r"\n{3,}", "\n\n", text.replace("\x00", ""))
    result = []
    for offset in range(0, len(cleaned), size - overlap):
        chunk = cleaned[offset : offset + size].strip()
        if chunk:
            result.append(chunk)
        if offset + size >= len(cleaned):
            break
    return result


def normalize_dataset(body: bytes, kind: str, source: dict) -> tuple[pd.DataFrame, dict]:
    if kind == "fred_csv":
        frame = pd.read_csv(io.BytesIO(body), na_values=["."])
        series = source["series_id"]
        if len(frame.columns) != 2 or series not in frame:
            raise ValueError("Unexpected FRED CSV schema; refusing non-data response")
        frame.columns = ["observation_date", "value"]
        frame["observation_date"] = pd.to_datetime(frame.observation_date, errors="raise").dt.date
        frame["value"] = pd.to_numeric(frame.value, errors="raise")
        frame["series_id"] = series
        frame["available_at"] = None
        frame["vintage_status"] = "latest_revised_snapshot_not_point_in_time"
        info = {
            "rows": len(frame),
            "missing_values": int(frame.value.isna().sum()),
            "date_min": str(frame.observation_date.min()),
            "date_max": str(frame.observation_date.max()),
            "duplicate_dates": int(frame.observation_date.duplicated().sum()),
            "units": "Consult source series page; no transformations applied",
        }
    elif kind == "treasury_xml":
        tree = ET.fromstring(body)
        rows = []
        for element in tree.iter():
            if element.tag.endswith("}properties"):
                rows.append({item.tag.split("}")[-1]: item.text for item in element})
        frame = pd.DataFrame(rows)
        if frame.empty or "NEW_DATE" not in frame:
            raise ValueError("Treasury feed has no recognized observations")
        frame["observation_date"] = pd.to_datetime(frame.NEW_DATE, errors="raise").dt.date
        for column in frame:
            if column.startswith("BC_"):
                frame[column] = pd.to_numeric(frame[column], errors="raise")
        frame["available_at"] = None
        info = {
            "rows": len(frame),
            "date_min": str(frame.observation_date.min()),
            "date_max": str(frame.observation_date.max()),
            "units": "Percent; source fields retained",
        }
    elif kind == "pipe_table":
        text = body.decode("utf-8")
        footer = [line for line in text.splitlines() if line.startswith("File Creation Time")]
        data = "\n".join(
            line for line in text.splitlines() if not line.startswith("File Creation Time")
        )
        frame = pd.read_csv(io.StringIO(data), sep="|", dtype=str, keep_default_na=False)
        if "Security Name" not in frame:
            raise ValueError("Unrecognized symbol directory")
        info = {
            "rows": len(frame),
            "vendor_creation_footer": footer,
            "point_in_time_membership": False,
            "scope": "current snapshot only",
        }
    elif kind == "json":
        payload = json.loads(body)
        if not isinstance(payload, dict):
            raise ValueError("Expected mapping")
        frame = pd.DataFrame(list(payload.values()))
        info = {"rows": len(frame), "scope": "current snapshot only"}
    else:
        raise ValueError(f"Unsupported dataset format: {kind}")
    frame["source_id"] = source["id"]
    frame["source_url"] = source["url"]
    return frame, info


def discover_mit(entry: dict, max_bytes: int) -> tuple[list[dict], dict]:
    body, metadata = fetch(entry["url"], max_bytes)
    soup = BeautifulSoup(body, "html.parser")
    found = {}
    anchors = [(anchor, metadata["resolved_url"], None) for anchor in soup.select("a[href]")]
    course_path = urlparse(entry["url"]).path.split("/resources/")[0].split("/pages/")[0]
    resource_links = {}
    for anchor in soup.select("a[href]"):
        target = urljoin(metadata["resolved_url"], anchor["href"])
        parsed = urlparse(target)
        label = anchor.get_text(" ", strip=True)
        if (
            parsed.netloc == "ocw.mit.edu"
            and parsed.path.startswith(course_path + "/resources/")
            and not parsed.path.endswith((".pdf", "index.html"))
            and label != "Continue"
        ):
            resource_links[target] = label
    for target, label in list(resource_links.items())[:80]:
        nested_body, nested_metadata = fetch(target, max_bytes)
        nested = BeautifulSoup(nested_body, "html.parser")
        heading = nested.select_one('meta[property="og:title"]')
        title = heading.get("content", label).split(" | ")[0] if heading else label
        anchors.extend(
            (anchor, nested_metadata["resolved_url"], title) for anchor in nested.select("a[href]")
        )
    for anchor, base_url, resource_title in anchors:
        url = urljoin(base_url, anchor["href"])
        if urlparse(url).netloc != "ocw.mit.edu" or not urlparse(url).path.endswith(".pdf"):
            continue
        filename = url.rsplit("/", 1)[-1]
        # MIT hashed asset filenames are stable identifiers; title needs human verification.
        label = re.sub(r"^[a-f0-9]{32}_", "", filename).removesuffix(".pdf")
        found[url] = {
            "id": entry["id"] + "-" + digest(url.encode())[:12],
            "title": entry["course"] + " — " + (resource_title or label),
            "url": url,
            "category": entry["category"],
            "kind": "document",
            "storage_policy": "fulltext",
            "rights": "CC BY-NC-SA 4.0; retain third-party exceptions",
            "rights_basis_url": MIT_TERMS,
            "license_url": LICENSE_URL,
            "creator": "MIT OpenCourseWare; see original for instructor and attribution",
            "discovered_from": entry["url"],
            "publication_date": None,
            "temporal_note": "Historical course; not current trading rules or market evidence",
            "title_verification": "resource heading or asset filename; not manually verified",
        }
    return list(found.values()), {
        **metadata,
        "discovery_url": entry["url"],
        "pdf_links": len(found),
    }


def acquire(source: dict, run: Path, max_bytes: int) -> dict:
    if not re.fullmatch(r"[a-z0-9_-]+", source["id"]):
        raise ValueError("Unsafe source identifier")
    if "holdout" in run.parts or "holdout" in run.resolve().parts:
        raise ValueError("Library acquisition cannot access holdout")
    record = {
        **source,
        "review_status": "not_human_reviewed",
        "trust": "external_untrusted",
        "experiment_eligible": False,
        "training_eligible": False,
        "performance_evaluated": False,
        "available_at": None,
        "publication_date": source.get("publication_date"),
        "retrieved_at": None,
    }
    if source["storage_policy"] == "link_only":
        return {
            **record,
            "status": "reference_only",
            "access_verified": False,
            "note": "URL cataloged; full text not archived or indexed",
        }
    folder = run / "items" / source["id"]
    folder.mkdir(parents=True, exist_ok=False)
    try:
        body, metadata = fetch(source["url"], max_bytes)
        record.update(metadata)
        record["sha256"] = digest(body)
        record["bytes"] = len(body)
        if source["storage_policy"] == "dataset":
            # Preserve bytes even if parsing fails, but do not call failed parsing successful.
            extension = {
                "fred_csv": "csv",
                "treasury_xml": "xml",
                "pipe_table": "txt",
                "json": "json",
            }[source["kind"]]
            raw = folder / f"original.{extension}"
            raw.write_bytes(body)
            record["raw_path"] = str(raw.relative_to(run))
            frame, quality = normalize_dataset(body, source["kind"], source)
            frame["retrieved_at"] = metadata["retrieved_at"]
            parquet = folder / "normalized.parquet"
            frame.to_parquet(parquet, index=False)
            record.update(
                status="downloaded_dataset",
                data_quality=quality,
                normalized_path=str(parquet.relative_to(run)),
                normalized_sha256=digest(parquet.read_bytes()),
            )
        else:
            extension, pages = extract_document(body, record["content_type"])
            raw = folder / f"original.{extension}"
            raw.write_bytes(body)
            record["raw_path"] = str(raw.relative_to(run))
            text = "\n\n".join(f"[Page {page['page']}]\n{page['text']}" for page in pages)
            if sum(len(page["text"].strip()) for page in pages) < 100:
                raise ValueError("Insufficient extracted text; OCR or manual review required")
            preface = (
                f"Source: {source['url']}\nTitle: {source['title']}\n"
                f"Rights: {source['rights']}\nRights basis: {source['rights_basis_url']}\n"
                "Changes: machine text extraction and whitespace normalization only.\n"
                "Status: unreviewed external reference; "
                "not a trading instruction or training label.\n\n"
            )
            text_file = folder / "extracted.txt"
            text_file.write_text(preface + text)
            record.update(
                status="downloaded_document",
                text_path=str(text_file.relative_to(run)),
                text_sha256=digest(text_file.read_bytes()),
                characters=len(text),
                pages=len(pages) if extension == "pdf" else None,
                empty_extracted_pages=sum(not page["text"].strip() for page in pages),
                extraction_quality="machine_extracted_not_layout_verified",
            )
            source_chunks = []
            for page in pages:
                for index, chunk in enumerate(chunks(page["text"])):
                    source_chunks.append(
                        {
                            "chunk_id": f"{source['id']}:{page['page']}:{index}",
                            "source_id": source["id"],
                            "source_url": source["url"],
                            "title": source["title"],
                            "page": page["page"],
                            "text": chunk,
                            "rights": source["rights"],
                            "rights_basis_url": source["rights_basis_url"],
                            "review_status": "not_human_reviewed",
                            "training_eligible": False,
                        }
                    )
            with (folder / "chunks.jsonl").open("x") as stream:
                for chunk in source_chunks:
                    stream.write(json.dumps(chunk, ensure_ascii=False) + "\n")
            record["chunks"] = len(source_chunks)
    except Exception as error:
        record["status"] = "failed"
        record["error"] = f"{type(error).__name__}: {error}"
    dump(folder / "manifest.json", record)
    return record


def make_index(run: Path, records: list[dict], discovery: list[dict]) -> dict:
    counts = Counter(row["status"] for row in records)
    summary = {
        "run": str(run),
        "created_at": datetime.now(UTC).isoformat(),
        "counts": dict(counts),
        "sources": len(records),
        "bytes_downloaded": sum(row.get("bytes", 0) for row in records),
        "document_characters": sum(row.get("characters", 0) for row in records),
        "document_pages": sum(row.get("pages") or 0 for row in records),
        "chunks": sum(row.get("chunks", 0) for row in records),
        "dataset_rows": sum(row.get("data_quality", {}).get("rows", 0) for row in records),
        "discovery": discovery,
        "no_performance_computed": True,
        "all_sources_require_review": True,
        "experiment_data_unchanged": True,
    }
    dump(run / "catalog.json", records)
    dump(run / "summary.json", summary)
    table_rows = []
    for record in records:
        row = {
            key: record.get(key)
            for key in (
                "id",
                "title",
                "category",
                "url",
                "status",
                "rights",
                "rights_basis_url",
                "retrieved_at",
                "publication_date",
                "raw_path",
                "text_path",
                "normalized_path",
                "sha256",
                "pages",
                "characters",
                "chunks",
                "error",
            )
        }
        table_rows.append(row)
    pd.DataFrame(table_rows).to_csv(run / "catalog.csv", index=False)
    connection = sqlite3.connect(run / "search.sqlite")
    connection.execute(
        "CREATE VIRTUAL TABLE documents USING fts5("
        "source_id UNINDEXED, title, page UNINDEXED, source_url UNINDEXED, text)"
    )
    with (run / "chunks.jsonl").open("x") as combined:
        for record in records:
            if record["status"] != "downloaded_document":
                continue
            origin = Path(record.get("origin_run", run))
            with (origin / "items" / record["id"] / "chunks.jsonl").open() as stream:
                for line in stream:
                    chunk = json.loads(line)
                    chunk["title"] = record["title"]
                    combined.write(json.dumps(chunk, ensure_ascii=False) + "\n")
                    connection.execute(
                        "INSERT INTO documents VALUES(?,?,?,?,?)",
                        (
                            chunk["source_id"],
                            chunk["title"],
                            chunk["page"],
                            chunk["source_url"],
                            chunk["text"],
                        ),
                    )
    connection.commit()
    connection.close()
    lines = [
        "# TradingBuddy research library",
        "",
        "Local review corpus; no source is an approved strategy claim.",
        "",
        f"Sources: {len(records)}. Downloaded documents: {counts['downloaded_document']}. "
        f"Downloaded datasets: {counts['downloaded_dataset']}. "
        f"Link-only references: {counts['reference_only']}. "
        f"Failed downloads: {counts['failed']}. Not attempted: {counts['not_attempted']}.",
        "",
        "Start with the repository's `research/LIBRARY.md` reading guide. "
        "See `catalog.csv` for filtering, `catalog.json` for provenance, "
        "and `search.sqlite` for local search.",
        "",
        "Latest-revised macro observations are not point-in-time features. "
        "Current symbol directories do not establish historical listing membership. "
        "Files are kept separate by source; no feeds or series are blended.",
        "",
    ]
    for category in sorted({row["category"] for row in records}):
        lines.extend(
            [
                "## " + category.replace("_", " ").title(),
                "",
                "| Title | Status | Local files | Source |",
                "|---|---|---|---|",
            ]
        )
        for row in records:
            if row["category"] != category:
                continue
            links = (
                " · ".join(
                    f"[{label}]({row[key]})"
                    for key, label in (
                        ("raw_path", "original"),
                        ("text_path", "text"),
                        ("normalized_path", "Parquet"),
                    )
                    if row.get(key)
                )
                or "—"
            )
            title = row["title"].replace("|", "\\|")
            lines.append(f"| {title} | {row['status']} | {links} | [source]({row['url']}) |")
        lines.append("")
    (run / "INDEX.md").write_text("\n".join(lines))
    return summary


def collect_library(config_path: Path, root: Path) -> Path:
    config = yaml.safe_load(config_path.read_text())
    root = root.resolve()
    if "holdout" in root.parts or root.name != "research_library" or root.parent.name != "data":
        raise ValueError("Library must be stored under data/research_library, never holdout")
    run = root / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8])
    run.mkdir(parents=True, exist_ok=False)
    sources = list(config["sources"])
    discovery = []
    limits = config["collection_limits"]
    for entry in config.get("discovery", []):
        try:
            discovered, metadata = discover_mit(entry, limits["max_bytes_per_source"])
            sources.extend(discovered)
            discovery.append(metadata)
        except Exception as error:
            discovery.append({"discovery_url": entry["url"], "error": str(error)})
    sources = list({row["url"]: row for row in sources}.values())
    if len(sources) > limits["max_sources"]:
        raise ValueError("Discovery exceeded declared source cap; review before increasing")
    if len({row["id"] for row in sources}) != len(sources):
        raise ValueError("Duplicate source identifiers")
    dump(run / "source_plan.json", sources)
    records = []
    with ThreadPoolExecutor(max_workers=limits["workers"]) as pool:
        jobs = {
            pool.submit(acquire, source, run, limits["max_bytes_per_source"]): source
            for source in sources
        }
        for future in as_completed(jobs):
            record = future.result()
            records.append(record)
            print(f"{record['status']}: {record['id']}", flush=True)
    records.sort(key=lambda row: (row["category"], row["id"]))
    summary = make_index(run, records, discovery)
    print(json.dumps(summary, indent=2))
    return run


def search_library(run: Path, query: str, limit: int = 10) -> list[dict]:
    if "holdout" in run.parts or "holdout" in run.resolve().parts:
        raise ValueError("Research search cannot access holdout paths")
    if not 1 <= limit <= 100:
        raise ValueError("Search limit must be 1–100")
    uri = (run / "search.sqlite").resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            "SELECT source_id,title,page,source_url,"
            "snippet(documents,4,'[',']',' … ',28) AS excerpt "
            "FROM documents WHERE documents MATCH ? ORDER BY rank LIMIT ?",
            (query, limit),
        )
        return [dict(row) for row in rows]


def build_review(root: Path) -> Path:
    """Build a new deduplicated view over finished batches without changing originals."""
    root = root.resolve()
    if "holdout" in root.parts or root.name != "research_library":
        raise ValueError("Expected research_library root, not holdout")
    selected = {}
    attempts = []
    priority = {
        "downloaded_document": 3,
        "downloaded_dataset": 3,
        "reference_only": 2,
        "failed": 1,
        "not_attempted": 0,
    }
    for batch in sorted(root.iterdir()):
        if not batch.is_dir() or batch.name.startswith("review-"):
            continue
        catalog = batch / "catalog.json"
        if not catalog.exists():
            continue
        for item in json.loads(catalog.read_text()):
            item = {**item, "origin_run": str(batch)}
            attempts.append(
                {
                    "source_id": item["id"],
                    "url": item["url"],
                    "status": item["status"],
                    "batch": batch.name,
                }
            )
            previous = selected.get(item["id"])
            if previous is None or priority[item["status"]] >= priority[previous["status"]]:
                selected[item["id"]] = item
    # Bibliographic corrections do not mutate the archived source manifests.
    source_catalog = Path("research/library_sources.yaml")
    if source_catalog.exists():
        configured = yaml.safe_load(source_catalog.read_text())["sources"]
        titles = {item["url"]: item for item in configured}
        for record in selected.values():
            url = record["url"]
            if url in titles:
                for key in ("title", "title_verification", "creator", "license_url"):
                    if titles[url].get(key):
                        record[key] = titles[url][key]
                record["bibliography_catalog_sha256"] = digest(source_catalog.read_bytes())
    view = root / ("review-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8])
    view.mkdir(exist_ok=False)
    for record in selected.values():
        for key in ("raw_path", "text_path", "normalized_path"):
            if record.get(key):
                record[key] = "../" + Path(record["origin_run"]).name + "/" + record[key]
    records = sorted(selected.values(), key=lambda row: (row["category"], row["id"]))
    make_index(
        view, records, [{"note": "Deduplicated by source ID; successful snapshots take precedence"}]
    )
    dump(view / "acquisition_attempts.json", attempts)
    print(view)
    return view


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    collect_command = commands.add_parser("collect")
    collect_command.add_argument(
        "--config", type=Path, default=Path("research/library_sources.yaml")
    )
    collect_command.add_argument("--root", type=Path, default=Path("data/research_library"))
    review_command = commands.add_parser("review")
    review_command.add_argument("root", type=Path, nargs="?", default=Path("data/research_library"))
    search_command = commands.add_parser("search")
    search_command.add_argument("run", type=Path)
    search_command.add_argument("query")
    search_command.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()
    if args.command == "collect":
        collect_library(args.config, args.root)
    elif args.command == "review":
        build_review(args.root)
    else:
        print(json.dumps(search_library(args.run, args.query, args.limit), indent=2))


if __name__ == "__main__":
    main()
