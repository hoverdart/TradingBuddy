# Offline wash-sale evidence for a single account

The accounting plan calls for flagging purchases within 30 days on
either side of a loss disposition. Section 1091 uses an inclusive
window and covers substantially identical acquisitions. IRS Publication
550 describes matching purchases in acquisition order when the quantities
differ. The offline review records potential replacement-share evidence
for a single account and stable instrument ID. [26 U.S.C. § 1091](https://uscode.house.gov/us/usc/119-136/t26/s1091/),
[IRS Publication 550](https://www.irs.gov/publications/p550)

The review uses the New York trade date for the window and the UTC
receipt time for visibility. A disposition enters the review after the
fill, original lot and supplied loss classification are all available.
Each purchase enters at its own receipt. Shares explicitly disposed of
from the identified source lot are removed from that lot's review count.
Repeating the same receipt leaves the flag unchanged. Conflicting lot
evidence stops the check. [Core review](../../src/buddycore/wash_sale_review.py)

The rehearsal used accepted offline postings for an original purchase,
a sale and a replacement purchase. At the independently supplied loss
classification's receipt time, it flagged the two replacement shares.
At the previous cutoff, the disposition was unavailable to the review.
Other synthetic checks covered the calendar dates at both 30-day
boundaries, a partly sold original lot and a loss classification that
remained unknown. [Review tests](../../tests/test_wash_sale_review.py)

The absence of flags carries separate evidence. The window first closes
at the next New York midnight after day 30. A receipt confirming full
purchase history for the same account and instrument can then establish
coverage of the sampled window. Final tax-lot matching, cost-basis
adjustment, other accounts and substantially identical instruments
identified outside this ledger remain separate accounting requirements.

## Overlapping disposition windows

Treasury Regulation § 1.1091-1 orders loss dispositions from earliest
to latest, uses acquisition order for replacement shares, and excludes
from reuse any share already applied to an earlier loss. If the order
of dispositions on the same day is unknown, original acquisition order
determines which goes first. [26 C.F.R. § 1.1091-1(b)–(e)](https://www.ecfr.gov/current/title-26/section-1.1091-1)

The batch rehearsal applies that order to separately reviewed ranges
of shares in each purchase lot. Explicit ranges matter when two sales
have different sets of eligible shares in the same purchase. In the
eight-share synthetic lot, the earlier disposition used two shares.
The later disposition had a four-share eligible range containing those
same two shares. It received the two unused eligible shares and left
two sale shares unmatched. Unused shares outside that reviewed range
supplied no additional match. [Quantity matcher](../../src/buddycore/wash_sale_matching.py),
[Batch tests](../../tests/test_wash_sale_matching.py)

The matcher requires covered purchase windows, visible loss
classifications and a review of each flagged acquisition before it
projects the supplied batch. An unresolved acquisition order or
unavailable eligibility receipt leaves the batch open. The result
records quantities and lot identities for that supplied batch. The
complete taxpayer-wide disposition history, cross-account eligibility
and cost-basis adjustments remain future accounting work.

## Flags from the frozen Phase 2 fills

The source verifier can project the screen at an explicit UTC cutoff
from either approved Phase 2 split. Each scenario has an independent
simulated account. The original purchase is linked by the verified exit
record. The screen compares that purchase's original fill cost and
fees with the sale proceeds after fees. It retains sale and purchase
identifiers for review and exposes each purchase only after its fill
availability time.

Coverage refers to completed New York dates in the verified simulated
session range. A loss near the beginning of the split or near a halt
can lack part of its purchase history. A still-open 30-day window stays
open at the requested cutoff. Candidate flags leave eligibility,
adjusted basis and purchases in other accounts for separate evidence.
[IRS Publication 550](https://www.irs.gov/publications/p550) · [Replay screen](../../src/tradingbuddy/research/replay_wash_sale_evidence.py)

```sh
uv run python scripts/evaluate_replay.py validation \
  --verify-evidence /path/to/replay.json --verify-sources \
  --wash-sale-as-of 2026-05-30T04:00:00Z
```

The receipt includes the complete saved-report verification. Only the
`wash_sale_flags` section is projected to the requested cutoff.
