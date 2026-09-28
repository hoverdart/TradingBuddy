# Implementation source inventory

Reviewed September 28, 2026. These are technical sources, not trading claims;
`claims.yaml` remains empty. Recheck API behavior and entitlements before future
network collections; a documentation review does not establish account access.

- [Alpaca historical bars](https://docs.alpaca.markets/us/reference/stockbars):
  explicit feed/adjustment, inclusive bounds, symbol mapping, page tokens.
- [Alpaca historical quotes](https://docs.alpaca.markets/us/reference/stockquotes-1):
  feed selection and pagination. Quote entitlement is checked independently.
- [Alpaca corporate actions](https://docs.alpaca.markets/us/reference/corporateactions-1):
  `/v1/corporate-actions`, `process_date` query bounds, incomplete records and
  delayed availability. A missing action is not proof of no pending changes.
- [NYSE holidays and trading hours](https://www.nyse.com/trade/hours-calendars):
  regular session and 2026 holiday/early-close examples used by calendar tests.
- Installed `alpaca-py==0.44.0` source was inspected for corporate-action response
  models. The SDK model union does not include all currently documented action
  types. Direct read-only HTTP captures original pages and preserves each action
  as JSON instead of passing it through that narrower union. This is a deliberate
  transport choice; the SDK version is still recorded in each manifest.

The repository's TradingBuddy v1.1 and FinanceBuddy §4.2.1 remain the project
specifications. Broader financial, tax, strategy, and broker-account claims from
those documents were not revalidated or used to implement trading behavior.
