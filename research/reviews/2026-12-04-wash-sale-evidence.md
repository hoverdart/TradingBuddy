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
