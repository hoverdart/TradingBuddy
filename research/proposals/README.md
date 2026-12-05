# Research proposals

[C19 FDIC margin and the XLF opening](c19-fdic-margin-opening-v1.json)
is a source-feasibility draft. It names the hypothesis and comparator,
keeps the open protocol questions explicit, and binds all 24 FDIC
receipts used to review the eight quarterly editions.

The reviewer checks the exact proposal bytes with OpenSSH against the
operator's selected principal and allowed-signers file. It then
re-extracts the signed claims from the bound HTTP receipts. The local
source cutoff is inclusive. The report withholds edition facts if a
required copy was missing or arrived later. For each verifiable edition,
the report checks whether the dated press release and briefing were
received by the first NYSE opening after the publisher's date. The
overview has its own role and any discrepancy stays in the report.
The proposal date is the author's stated date. The local HTTP receipt
is the evidence clock for this review.

Sign a private copy of the draft with an authorized research key using
the `tradingbuddy-research-proposal-v1` namespace. Keep the key outside
the repository and choose the trusted principal independently of the
proposal. OpenSSH documents the namespace and allowed-signers format.
[OpenSSH signing and verification](https://man.openbsd.org/ssh-keygen.1)

```sh
ssh-keygen -Y sign -f "$proposal_signing_key" \
  -n tradingbuddy-research-proposal-v1 "$private_proposal_copy"

uv run python scripts/review_fdic_margin_proposal.py "$private_proposal_copy" \
  --signature "$private_proposal_copy.sig" \
  --allowed-signers "$trusted_research_signers" \
  --principal "$trusted_research_principal" \
  --as-of 2026-12-05T20:04:55.069896Z --retain
```

The default root is the private TradingBuddy forward archive. `--root`
selects another archive with the documented FDIC receipts. `--retain`
writes an immutable receipt under
`data/quarantine/research-proposal-reviews-v1/` in that archive. A
missing or late source, an unresolved contradiction in the dated
material, and a proposal claim contradicted by its sources appear in the
review output. Changed proposal or evidence bytes fail verification.

The resulting receipt records authorship verification and source
feasibility. Experiment registration and approval follow the existing
phase gates.

## Collect a future FDIC release

The Q4 2026 observer writes private, versioned HTTP receipts under
`data/quarantine/opening-fdic-margins-v1/prospective/`. The scheduled
window runs from February 1 through April 7, 2027. Inspect the
observations at a point in time with the status command.

```sh
uv run python scripts/observe_opening_fdic_margins.py status
```

The local publication marker binds the archived attempt and defines
when it became usable. `--as-of` applies that inclusive cutoff. If the
press release and briefing arrive on separate polls, the reader can
combine compatible receipts for the linked edition. It withholds an
opening when the dated sources disagree at the opening. The `preflight`
command writes to a separate archive branch and checks both the prior
edition and the target URL.
