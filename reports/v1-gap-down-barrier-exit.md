# Gap-down recovery with symmetric exit barriers

Register before computing this variant. Keep the previously registered
XLF gap-down and small-gap controls, one-share resting entries, and fixed
cap. Change only the exit. Use symmetric 0.50% barriers around the modeled
entry price, reusing the earlier absolute gap magnitude. Starting after
the fill is available, check every completed minute close. The first
close at or beyond either barrier schedules a sell on the strictly later
execution minute, with the same adverse low, spread, slippage and fees.
The latest decision is 15:53 and latest exit bar ends 15:55, even when
neither barrier triggers. A missing, late, or zero-volume bar before exit
makes the path unresolved and prevents promotion.

Compare against the original exit on the same fills and against the
small-gap control with identical barriers. Require positive net and a
higher net per fill than the control on both research splits. This is a
conditional one-share follow-up on examined data. Neither reserved window
is in scope.

## Results

| Split | Gap-down fills | Original net | Barrier net | Targets / stops / scheduled |
|---|---:|---:|---:|---:|
| Exploration | 37 | −$0.81 | −$3.71 | 13 / 18 / 6 |
| Validation | 15 | +$2.48 | −$0.68 | 7 / 5 / 3 |

All candidate and control exits resolved. The barrier version retained
a per-fill advantage over the small-gap control, but reduced net on
both candidate splits and turned validation negative. It fails the
positive-net gate. The script and per-fill exit evidence are in
`data/v1-gap-down-barrier-exit/`.
