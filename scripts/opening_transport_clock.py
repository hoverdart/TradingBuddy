"""Retain the existing WebSocket keepalive evidence on its connection clock."""

from datetime import UTC, datetime, timedelta

from public_http_receipt import stamp
from websockets.asyncio.client import ClientConnection


class KeepaliveConnection(ClientConnection):
    keepalive_samples: list[dict] | None = None

    async def ping(self, data=None):
        samples = self.keepalive_samples
        if samples is None:
            return await super().ping(data)

        sample = {"ping_started_at_utc": datetime.now(UTC).isoformat()}
        samples.append(sample)
        response = await super().ping(data)

        def retain_reply(reply):
            if not reply.cancelled() and reply.exception() is None:
                sample.update(
                    pong_observed_at_utc=datetime.now(UTC).isoformat(),
                    round_trip_ns=round(reply.result() * 1_000_000_000),
                )

        response.add_done_callback(retain_reply)
        return response


def transport_prefix(epochs, cutoff):
    prefix = []
    for epoch in epochs:
        subscription = epoch["subscription_at_utc"]
        if stamp(subscription) > cutoff:
            continue
        samples = []
        for item in epoch["samples"]:
            ping = item["ping_started_at_utc"]
            if stamp(ping) >= cutoff:
                continue
            pong = item.get("pong_observed_at_utc")
            samples.append(
                item.copy() if pong and stamp(pong) < cutoff else {"ping_started_at_utc": ping}
            )
        prefix.append({"subscription_at_utc": subscription, "samples": samples})
    return prefix


def transport_at_cutoff(epochs, subscription_clocks, active_subscription, cutoff):
    clocks = [stamp(epoch["subscription_at_utc"]) for epoch in epochs]
    if clocks != subscription_clocks or transport_prefix(epochs, cutoff) != epochs:
        raise ValueError("H1 keepalive evidence disagrees with its subscription or cutoff")
    for epoch, subscription in zip(epochs, clocks, strict=True):
        previous = subscription
        for sample in epoch["samples"]:
            started = stamp(sample["ping_started_at_utc"])
            if started < previous:
                raise ValueError("H1 keepalive probes are out of connection order")
            previous = started
            if "pong_observed_at_utc" in sample:
                pong = stamp(sample["pong_observed_at_utc"])
                rtt = sample["round_trip_ns"]
                if pong < started or type(rtt) is not int or rtt < 0:
                    raise ValueError("H1 keepalive response clock or round trip is invalid")
                previous = pong
    if active_subscription is None:
        return {"status": "no_active_subscription"}

    index_from_end = clocks[::-1].index(stamp(active_subscription))
    samples = epochs[-1 - index_from_end]["samples"]
    if not samples:
        return {"status": "awaiting_sample", "subscription_at_utc": active_subscription}
    latest = samples[-1]
    reply = next((item for item in reversed(samples) if "pong_observed_at_utc" in item), None)
    result = {
        "status": "reply_observed" if reply is latest else "ping_pending",
        "subscription_at_utc": active_subscription,
        "last_ping_started_at_utc": latest["ping_started_at_utc"],
    }
    if reply is not None:
        age = cutoff - stamp(reply["pong_observed_at_utc"])
        result.update(last_reply=reply, last_reply_age_us=age // timedelta(microseconds=1))
    return result
