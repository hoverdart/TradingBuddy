"""Independent arithmetic checks on publisher observations only."""

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from .journal import digest, latest, put

CHECKS = {
    "C26": "Compare each published weekly change with the advance count less the "
    "revised prior count.",
    "C29": "Reproduce monthly CPI changes from adjacent BLS indexes, rounded to one decimal.",
    "C19": "Compare the direction of the reported margin change with its sign in basis points.",
}


def validate(lead, fields):
    if not fields:
        return "insufficient"
    by_label = {}
    for f in fields:
        label = f["label"].lower().split(" (week ending")[0]
        if label in by_label or not f.get("citations"):
            return "insufficient"
        by_label[label] = f["citations"]

    def value(label):
        return by_label[label][0]["value"]

    try:
        if lead == "C26":
            for series in ("initial claims ", "continuing claims "):
                delta = int(value(series + "advance")) - int(value(series + "previous revised"))
                if delta != int(value(series + "published weekly change")):
                    return "conflict"
        elif lead == "C19":
            delta = Decimal(str(value("quarter-over-quarter change (basis points)")))
            direction = value("quarter-over-quarter direction")
            expected = "increased" if delta > 0 else "decreased" if delta < 0 else "unchanged"
            if direction != expected:
                return "conflict"
        elif lead == "C29":
            month = date.fromisoformat(fields[0]["edition"] + "-01")
            previous = (month - timedelta(days=1)).strftime("%Y-%m")
            for series in ("core cpi", "core goods", "core services"):
                reproduced = False
                for citation in by_label[series + " monthly change (%)"]:
                    inputs = citation.get("inputs")
                    if not inputs:
                        continue
                    start = Decimal(inputs["beginning_index"])
                    end = Decimal(inputs["ending_index"])
                    if inputs["beginning_month"] != previous or min(start, end) <= 0:
                        return "conflict"
                    if series == "core cpi" and "core cpi index level" in by_label:
                        if end != Decimal(str(value("core cpi index level"))):
                            return "conflict"
                    change = (end - start) * 100 / start
                    if change.quantize(Decimal(".1"), rounding=ROUND_HALF_UP) != Decimal(
                        str(citation["value"])
                    ):
                        return "conflict"
                    reproduced = True
                if not reproduced:
                    return "insufficient"
        else:
            return "insufficient"
    except (InvalidOperation, KeyError, ValueError, TypeError):
        return "insufficient"
    return "verified"


def log_check(c, lead, fields, status):
    check = CHECKS[lead]
    key = digest([lead, check, [(f["name"], f["semantic"]) for f in fields], status])
    existing = latest(c, "check", key)
    if existing:
        return existing["id"]
    return put(
        c,
        "check",
        key,
        lead + " · Source consistency",
        check,
        status,
        parents=[f["id"] for f in fields],
        lead=lead,
    )


def claims_summary(fields):
    """Render comparisons from the verified release, retaining distinct reference weeks."""
    lines = []
    for series in ("Initial claims", "Continuing claims"):
        change = next(f for f in fields if f["label"].startswith(series + " published weekly"))
        amount = int(change["citations"][0]["value"])
        _, _, period = change["label"].partition(" (week ending ")
        movement = (
            f"rose by {amount:,}"
            if amount > 0
            else f"fell by {-amount:,}"
            if amount < 0
            else "were unchanged"
        )
        when = " in the week ending " + period.rstrip(")") if period else ""
        lines.append(f"{series} {movement}{when}.")
    return " ".join(lines)


def observation(lead, fields):
    if lead == "C26":
        return claims_summary(fields)
    if lead == "C29":
        chosen = [f for f in fields if " monthly change" in f["label"]]
    else:
        chosen = fields
    return ", ".join(f["summary"].replace(" · ", " ") for f in chosen) + "."
