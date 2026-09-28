import json

import pytest

from tradingbuddy.research.library import (
    acquire,
    chunks,
    extract_document,
    make_index,
    normalize_dataset,
    search_library,
)


def source(policy="fulltext"):
    return dict(
        id="test",
        title="Synthetic document",
        url="https://example.org/test",
        category="test",
        kind="document",
        storage_policy=policy,
        rights="Synthetic fixture",
        rights_basis_url="https://example.org/license",
    )


def test_chunk_boundaries_and_no_empty_tail():
    assert chunks("abcdefghij", size=5, overlap=1) == ["abcde", "efghi", "ij"]
    assert chunks("", size=5, overlap=1) == []
    with pytest.raises(ValueError):
        chunks("test", size=5, overlap=5)


def test_html_extraction_removes_active_content():
    body = (
        b"<html><nav>ignore</nav><main><h1>Trading basics</h1>"
        b"<script>bad()</script><p>Useful text.</p></main></html>"
    )
    extension, pages = extract_document(body, "text/html")
    assert extension == "html"
    assert "Useful text." in pages[0]["text"]
    assert "bad()" not in pages[0]["text"] and "ignore" not in pages[0]["text"]


def test_fred_preserves_missing_values_without_availability_invention():
    s = {**source("dataset"), "series_id": "TEST"}
    frame, info = normalize_dataset(
        b"observation_date,TEST\n2020-01-01,1.0\n2020-01-02,.\n", "fred_csv", s
    )
    assert info["rows"] == 2 and info["missing_values"] == 1
    assert frame.available_at.isna().all()
    assert set(frame.vintage_status) == {"latest_revised_snapshot_not_point_in_time"}
    with pytest.raises(ValueError):
        normalize_dataset(b"<html>not data</html>", "fred_csv", s)


def test_directory_footer_is_preserved_in_metadata():
    body = b"Symbol|Security Name\nTEST|Example\nFile Creation Time: 09282026|\n"
    frame, info = normalize_dataset(body, "pipe_table", source("dataset"))
    assert len(frame) == 1 and info["vendor_creation_footer"]
    assert info["point_in_time_membership"] is False


def test_link_only_does_not_fetch(tmp_path, monkeypatch):
    def forbidden(*args):
        pytest.fail("link-only reference must not be downloaded")

    monkeypatch.setattr("tradingbuddy.research.library.fetch", forbidden)
    result = acquire(source("link_only"), tmp_path, 1000)
    assert result["status"] == "reference_only"
    assert not result["training_eligible"]


def test_archive_and_search_keep_provenance(tmp_path, monkeypatch):
    import tradingbuddy.research.library as module

    body = (
        b"<main><h1>Synthetic execution fixture</h1><p>"
        + b"A market order differs from a limit order. " * 20
        + b"</p></main>"
    )
    monkeypatch.setattr(
        module,
        "fetch",
        lambda url, size: (
            body,
            {"content_type": "text/html", "retrieved_at": "2026-09-28T00:00:00Z"},
        ),
    )
    result = acquire(source(), tmp_path, 10000)
    assert result["status"] == "downloaded_document"
    assert (tmp_path / result["raw_path"]).read_bytes() == body
    summary = make_index(tmp_path, [result], [])
    assert summary["counts"] == {"downloaded_document": 1}
    found = search_library(tmp_path, '"market order"')
    assert found and found[0]["source_url"] == source()["url"]
    assert (
        json.loads((tmp_path / "items/test/manifest.json").read_text())["review_status"]
        == "not_human_reviewed"
    )


def test_failed_fetch_is_not_counted_as_content(tmp_path, monkeypatch):
    def blocked(*args):
        raise RuntimeError("HTTP 403")

    monkeypatch.setattr("tradingbuddy.research.library.fetch", blocked)
    record = acquire(source(), tmp_path, 1000)
    assert record["status"] == "failed" and "403" in record["error"]
    assert record["retrieved_at"] is None


def test_research_search_rejects_holdout(tmp_path):
    with pytest.raises(ValueError, match="holdout"):
        search_library(tmp_path / "data/holdout", "query")
    alias = tmp_path / "alias"
    target = tmp_path / "data/holdout"
    target.mkdir(parents=True)
    alias.symlink_to(target)
    with pytest.raises(ValueError, match="holdout"):
        search_library(alias, "query")


def test_review_prefers_successful_snapshot_and_keeps_source_files(tmp_path, monkeypatch):
    import tradingbuddy.research.library as module

    root = tmp_path / "data/research_library"
    first, second = root / "batch1", root / "batch2"
    first.mkdir(parents=True)
    second.mkdir()
    body = (
        b"<main>" + b"Synthetic document on limit orders and market mechanics. " * 20 + b"</main>"
    )
    monkeypatch.setattr(module, "fetch", lambda url, size: (body, {"content_type": "text/html"}))
    success = acquire(source(), first, 10000)
    make_index(first, [success], [])
    failure = {**source(), "status": "failed", "error": "timeout"}
    make_index(second, [failure], [])
    before = (first / "catalog.json").read_bytes()
    review = module.build_review(root)
    catalog = json.loads((review / "catalog.json").read_text())
    assert len(catalog) == 1 and catalog[0]["status"] == "downloaded_document"
    assert (review / catalog[0]["raw_path"]).read_bytes() == body
    assert search_library(review, "mechanics")
    assert (first / "catalog.json").read_bytes() == before


def test_acquisition_rejects_path_escape(tmp_path):
    with pytest.raises(ValueError, match="identifier"):
        acquire({**source(), "id": "../../holdout"}, tmp_path, 100)
