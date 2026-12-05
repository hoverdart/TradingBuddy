"""Read weekly averages from a dated Federal Reserve H.4.1 release."""

from datetime import datetime

from bs4 import BeautifulSoup

BOARD = "https://www.federalreserve.gov/releases/h41/"
SERIES = {
    "WRESBAL": "Reserve balances with Federal Reserve Banks",
    "WTREGEN": "U.S. Treasury, General Account",
}


def release_url(day):
    return f"{BOARD}{day:%Y%m%d}/"


def board_week(body, released):
    page = BeautifulSoup(body, "html.parser")
    label = page.select_one(".dates")
    text = " ".join(label.get_text(" ", strip=True).split()) if label is not None else ""
    if not text.startswith("Release Date: "):
        raise ValueError(f"Missing date in H.4.1 release document for {released}")
    dated = datetime.strptime(text.removeprefix("Release Date: "), "%B %d, %Y").date()
    if dated != released:
        raise ValueError(f"H.4.1 document disagrees with the requested release date {released}")

    selected = []
    for table in page.select("table"):
        head = table.thead
        if head is None or not head.get_text(" ", strip=True).startswith(
            "Reserve Bank credit, related items, and reserve balances of depository institutions"
        ):
            continue
        average = next(
            (
                cell
                for cell in head.select("td[id], th[id]")
                if cell.get_text(" ", strip=True).startswith("Week ended ")
            ),
            None,
        )
        if average is None or "Averages of daily figures" not in head.get_text(" ", strip=True):
            raise ValueError(f"Missing H.4.1 weekly-average column on {released}")
        rows = {}
        for row in table.select("tbody tr"):
            cells = row.find_all(["th", "td"], recursive=False)
            if not cells or cells[0].get_text(" ", strip=True) not in SERIES.values():
                continue
            label = cells[0].get_text(" ", strip=True)
            values = [cell for cell in cells[1:] if average["id"] in cell.get("header", "").split()]
            if len(values) != 1 or label in rows:
                raise ValueError(f"Ambiguous H.4.1 weekly value on {released}: {label}")
            rows[label] = int(values[0].get_text(" ", strip=True).replace(",", ""))
        if rows:
            reference = datetime.strptime(
                average.get_text(" ", strip=True).removeprefix("Week ended "), "%b %d, %Y"
            ).date()
            selected.append((reference, rows))

    if len(selected) != 1:
        raise ValueError(f"H.4.1 balances must come from one Table 1 weekly column on {released}")
    ((reference, rows),) = selected
    if rows.keys() != set(SERIES.values()) or reference.weekday() != 2 or not reference < released:
        raise ValueError(f"Incomplete H.4.1 pair or invalid reference week on {released}")
    return reference, {series: rows[label] for series, label in SERIES.items()}
