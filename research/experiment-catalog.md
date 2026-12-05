# Experiment catalog

The catalog connects research leads, proposal drafts, registered
protocols, reports, and retained experiment artifacts. It also lists the
scenario grids carried by submitted copies of the approved replay
reports. Use the catalog to locate the original evidence for a trial.

```sh
uv run python scripts/catalog_research_experiments.py
```

The command reads Markdown reports under `reports/`, formal protocols
under `research/registrations/`, and proposal drafts under
`research/proposals/`. It checks repository file hashes when a
registration supplies a binding file. A `protocol_only` row has a
protocol and no repository `bindings.json`. The separate IEX registry
audit checks the archived IEX fit and validation receipts.
[Formal registry audit](../scripts/audit_research_registry.py)

The local archive defaults to the checkout's `data/` directory. The
catalog inventories top-level JSON files in its `v1-*` folders with
exact SHA-256 hashes. A report can link by matching the archive name or
by mentioning the folder in its text. The saved opening-variant audit
adds its included and excluded memberships. Those names come from the
retained audit. Archived scores and trade rows stay in their source
files.

Use one `--replay` argument per approved report. Each file belongs
under the selected archive root. The command checks its approval
bindings and full scenario matrix, then records only scenario
identities, split, and source hashes. Deep fill and source verification
is available through the separate replay command.
[Replay verification](../reports/phase-2-replay-protocol-draft.md#approval-and-verification)

```sh
uv run python scripts/catalog_research_experiments.py \
  --replay data/quarantine/phase2-replay-evidence-v3-20261205T153354199664Z/exploration/replay.json \
  --replay data/quarantine/phase2-replay-evidence-v3-20261205T153354199664Z/validation/replay.json
```

Use `--archive-root` for another local evidence archive. A clean
checkout still lists reports, protocols, proposals, and leads, with
the local archive marked absent. Coverage is bounded by the documents,
archive folders and replay reports supplied to the command. Attempts
that were never documented or archived remain unknown.

## Browser export

Add `--format html` and redirect the output to a private local file.
Open it in a browser to search by report title, archive ID, or
hypothesis and filter by record type or opening-audit membership.
Reports and archives link to each other. Each record shows the source
hashes available in the catalog. File links use the local checkout and
archive paths from the export, so regenerate the HTML if those paths
move.

```sh
uv run python scripts/catalog_research_experiments.py \
  --replay data/quarantine/phase2-replay-evidence-v3-20261205T153354199664Z/exploration/replay.json \
  --replay data/quarantine/phase2-replay-evidence-v3-20261205T153354199664Z/validation/replay.json \
  --format html > /path/to/private/experiment-catalog.html
```
