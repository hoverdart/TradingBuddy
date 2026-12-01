# IEX Huber quote fit v1

Registered December 1, 2026 before fitting. The IEX stream is available
to the account. On the original 2022–2024 training calendar, 199 full
sessions have both symbols' opening inputs, and 187 also have XLF
quotes at both of the original 250 ms marks. This registration uses
those 187 historical examples by the predeclared coverage rule.

Use raw IEX XLF and SPY bars only. Fit the original ten opening
features in XLF-then-SPY order, with the original 10:00 a.m. ET decision
clock and inputs available at the completed minute. The label uses
the separate IEX archive's XLF ask at the 10:02 a.m. mark and bid at
the 3:55 p.m. mark, under the original 250 ms selection and 750 ms
maximum wait. Apply the original 2 bps per-side stress and one-share
sell fee. Use training-only scaling, ridge penalty 10, an unpenalized
intercept and the original Huber transition from the ridge residuals.
All input and label dates must come from the historical training archive.
Inspect model weights and provenance only. [Original recipe](../../../reports/v1-earlier-calendar-quote-target.md#robust-earlier-only-fit)

The fit receipt binds the input checksums, protocol and fitter.
The IEX candidate remains an offline quote-model fit. An independent
validation comparison requires a separate registered run. The
registered SIP study, broker workflow and holdout are outside scope.
