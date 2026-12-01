# IEX Huber quote validation v1

Registered December 1, 2026 before collection or scoring on the
IEX validation period. Test the frozen fit with SHA-256
`027f5fc407a0cc91f61116f90455c87d93ee7e0df4a3ac7fc93e4f028d9e46a4`.
The validation period is January 30 through May 29, 2026 inclusive,
the existing v0 calendar reservation. Its SIP outcomes were previously
examined. This is a chronological out-of-sample evaluation of the IEX
fit, with a calendar already used for a different feed.

Use only raw IEX XLF and SPY bars inside that reservation. The first
session supplies context. For each subsequent full session, require the
preceding session close and all first 30 completed minutes, with positive
volume for both symbols. Score the original ten features using the
stored IEX scaling and coefficients. Select strictly positive forecasts.
Collect XLF IEX quotes for every bar-eligible date at 10:02 a.m. and
3:55 p.m. ET. Require the first eligible quote at each 250 ms mark under
the same 750 ms wait. Record all bar and quote exclusions and the number
of selected dates before checking the later quote.

Compare selected dates that have both quotes with unconditional
one-share entry on all dates with both quotes and with holding cash.
Apply the original 2 and 5 bps adverse slippage per side and sell fee.
Fewer than 20 covered selections is inconclusive. Otherwise require
strictly positive net and strictly higher net per selected date than
unconditional at both costs. Record the result once with checksums.
The evaluation is a historical quote benchmark. The SIP observer,
reserved holdout and broker workflows are outside scope.
[Original quote comparison gate](../../../reports/v1-forward-huber-quote.md)
