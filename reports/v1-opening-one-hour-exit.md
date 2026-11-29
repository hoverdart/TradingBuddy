# Opening model with a one-hour holding limit

Register before replay. Keep the original opening decisions, cap,
entry expiry, sizing, costs, and protective stop. Apply the existing
trend experiment's 60-minute holding convention to these models:
make the exit decision 58 minutes after the entry becomes visible,
then use the existing two-minute execution delay. Use an earlier
protective, risk, or session exit if triggered. Run the same
exploration, validation, later and 2018–2020 historical accounts
with frozen signals, reproducing each original account first.

Report modeled net, aggregate exposure minutes, closed trades and
losses exceeding the entry budget. This is a historical sensitivity,
outside the registered forward protocol.

| Window and model | Original net | One-hour net | Minutes, original / one-hour | Losses over budget, original / one-hour |
|---|---:|---:|---:|---:|
| Exploration, combined | +$0.12 | −$4.39 | 1,541 / 380 | 0 / 0 |
| Exploration, signed volume | +$4.86 | −$0.75 | 1,894 / 440 | 0 / 0 |
| Validation, both | +$1.82 | +$1.26 | 353 / 60 | 0 / 0 |
| Later, both | +$5.18 | −$1.62 | 1,169 / 288 | 1 / 0 |
| 2018–2020, combined | −$10.14 | −$10.26 | 4,399 / 966 | 3 / 1 |
| 2018–2020, signed volume | −$10.39 | −$9.60 | 3,694 / 846 | 3 / 1 |

The eight baselines matched exactly. All amended trades closed
within 60 minutes. Closed-trade counts and terminal states matched
the baseline. The holding limit reduced time in positions and
budget overruns in the later and earliest windows, but turned
the exploration and later gains into losses.

Reproduce with
`uv run --no-sync python data/v1-opening-structure-risk-audit/one_hour_exit.py`.
