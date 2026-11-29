"""Human-readable collection reports; financial-performance reporting is absent."""

from typing import Any


def display(value: Any) -> str:
    if value is None:
        return "unknown"
    if isinstance(value, float):
        return f"{value:.6g}"
    return str(value).replace("|", "\\|").replace("\n", " ")


def collection_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Collection report",
        "",
        f"Status: {report['status']}",
        "",
        "Collection and quality statistics only. No strategy or performance analysis.",
        "",
        "## Entitlements",
        "",
        display(report.get("entitlements", "not evaluated")),
        "",
        "## Bar coverage and quality",
        "",
        "| Symbol/feed/adjustment | Records | Present/expected | Missing | Quality pass |",
        "|---|---:|---:|---:|---|",
    ]
    for key, quality in report.get("quality", {}).items():
        if "coverage_fraction" not in quality:
            continue
        values = [
            key,
            quality["record_count"],
            f"{quality['present_minutes']}/{quality['expected_minutes']}",
            quality["missing_minutes"],
            quality["quality_pass"],
        ]
        lines.append("| " + " | ".join(display(value) for value in values) + " |")
    lines.extend(
        [
            "",
            "Detailed gaps, quote quality, adjustment and split checks "
            "are in collection_report.json.",
            "",
            "## Instrument screen",
            "",
            "| Symbol | Price | Spread bps | Research coverage | IEX missing | "
            "Listing/structure | Quality | Quote sample | Median daily dollar volume | Result |",
            "|---|---:|---:|---:|---:|---|---|---|---:|---|",
        ]
    )
    screen = report.get("screen", {})
    for row in screen.get("rows", []):
        values = [
            row.get(key)
            for key in (
                "symbol",
                "latest_price",
                "median_spread_bps",
                "research_coverage_fraction",
                "iex_missing_fraction",
                "listing_verified",
                "quality_pass",
                "quote_sample_complete",
                "median_daily_dollar_volume",
                "status",
            )
        ]
        lines.append("| " + " | ".join(display(value) for value in values) + " |")
    lines.extend(
        [
            "",
            f"Tie-break: {display(screen.get('tie_break'))}; "
            f"exact tie: {display(screen.get('exact_tie_break'))}.",
            f"Ranking: {display(screen.get('ranking'))}.",
            f"Proposed symbol: {display(screen.get('proposed_symbol'))}.",
            "",
            "## Provisional date splits",
            "",
        ]
    )
    splits = report.get("proposed_splits", {})
    for name, bounds in splits.get("periods", {}).items():
        lines.append(
            f"- {name}: {bounds['start']} through {bounds['end']} "
            f"({bounds['sessions']} common sessions)."
        )
    if not splits.get("periods"):
        lines.append("Not evaluated or insufficient common coverage.")
    lines.extend(["", "## Limitations and deviations", ""])
    lines.extend(f"- {display(item)}" for item in report.get("limitations", []))
    if report.get("failure"):
        lines.append(f"- Collection stopped: {display(report['failure'])}")
    lines.extend(
        [
            "",
            "Symbol and split approval is still required. Experiment selections are unchanged; "
            "holdout files have not been relocated.",
            "",
        ]
    )
    return "\n".join(lines)


def replay_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Offline replay",
        "",
        f"Split: {report.get('split', 'synthetic')}",
        f"Sampled spread: {report['spread_bps']} bps",
        f"Fixed-window data cost sensitivity: ${report['infrastructure_sensitivity_usd']}",
        "",
        "| Arm | Hypothesis | Profit stop | Slippage bps/side | Buy fills | Sell fills | "
        "Closed exposure seconds | Fees ($) | Net change ($) | After data cost ($) | Status |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for row in report["scenarios"]:
        label = (
            "unresolved position"
            if row["unresolved_position"]
            else "halted"
            if row["halted"]
            else "completed"
        )
        values = (
            row["arm"],
            row["hypothesis"] or "shared",
            row["profit_stop"],
            f"{row['slippage_bps_per_side']}" + (" (primary)" if row["primary"] else ""),
            row["buy_fills"],
            row["sell_fills"],
            row["closed_position_seconds"],
            row["regulatory_fees"],
            row["net_change_usd"],
            row["net_change_after_fixed_window_data_cost_usd"],
            label,
        )
        lines.append("| " + " | ".join(display(value) for value in values) + " |")
    return "\n".join([*lines, ""])
