"""Compare the identity and multiplicity of original provider quote records."""

QUOTE_FIELDS = ("bp", "ap", "bs", "as", "bx", "ax", "z")


def quote_key(event, row):
    conditions = row.get("c")
    if conditions is not None and (
        not isinstance(conditions, list) or not all(isinstance(item, str) for item in conditions)
    ):
        raise ValueError("Unexpected quote conditions")
    return (
        event,
        *(row.get(field) for field in QUOTE_FIELDS),
        tuple(conditions) if conditions is not None else None,
    )


def compare_quote_records(stream, historical):
    stream_only = stream - historical
    historical_only = historical - stream
    conflicting_events = {key[0] for key in stream_only} & {key[0] for key in historical_only}
    return {
        "exact_matches": (stream & historical).total(),
        "stream_only": stream_only.total(),
        "historical_only": historical_only.total(),
        "timestamps_with_unmatched_quotes_in_both_sources": len(conflicting_events),
    }
