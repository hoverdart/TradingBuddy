# Forward decision-bid execution comparison

Register before the first forward session. After both frozen
126-session results publish, evaluate the same combined and
signed-volume signals on the same dates. Collect raw XLF SIP
quotes from 09:59 to 10:00 ET on their signal dates. Use the last
quote with an event timestamp at least 250 ms before decision and
no more than 750 ms older than that cutoff. Conflicting latest
prices or sizes, invalid quotes or stale observations cause a
skip. This is a historical observation-delay assumption.

On quote-eligible signals, compare original-cap replay with
entries capped at the lesser of the original cap and the
displayed bid rounded down to cents. Size both variants using
the original cap and their respective account states. Use
the unaltered trade-through, stop, fees, rate and risk rules.
Reproduce the frozen originals before computing either paired
comparison. Report coverage, closed dates, net, budget overruns,
and any terminal state. The results describe an execution
sensitivity alongside the registered forward evaluation.
