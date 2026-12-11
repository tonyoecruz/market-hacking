# Dividend Yield Engine — private delivery contract

## Sources and limits

- CVM monthly FII structured reports: raw reported monthly yield, not cash payments. Keep separate from event history and from TTM yield. See https://dados.cvm.gov.br/dataset/fii-doc-inf_mensal.
- B3 UP2DATA corporate events: authorized delivery required. No scraping of the public B3 data hub. See https://www.b3.com.br/pt_br/market-data-e-indices/servicos-de-dados/up2data/dados-disponiveis/.
- BRAPI demo probe: read-only sample of PETR4 and MXRF11, without credentials; no persistence. Full coverage and commercial/redistribution rights require separate verification. FII payment dates may be monthly report dates; rates may be adjusted. See https://brapi.dev/docs/acoes/dividendos and https://brapi.dev/docs/fiis/dividendos.

## Normalized delivery

A trusted adapter must deliver a JSON array of full asset snapshots and a JSON manifest with filename (basename) and sha256 of delivery bytes. No source-specific commercial event adapter or remote delivery channel is active. The source name and verification flags are **attestations by the adapter**, not independent proof of licensing, completeness, payment or share adjustments. The payload retains the events for review; provider must retain documentary evidence and stable distinct event IDs. No manual values may be marked verified without evidence.

Snapshot keys: provider, source (B3_AUTHORIZED / LICENSED_PROVIDER / VERIFIED_ISSUER), delivery_id, ticker, isin, asset_type (stocks / fiis), as_of (ISO date), currency (BRL), coverage_start, coverage_end, coverage_complete, identity_verified, corporate_actions_verified, events. Event keys: event_id, isin, currency, type (DIVIDEND / JCP / RENDIMENTO / AMORTIZATION / OTHER), status (PAID / ANNOUNCED / CANCELLED / UNVERIFIED), payment_date, ex_date, payment_date_verified, gross_amount, amount_on_current_share_basis, share_basis_verified. Dates are ISO strings; amounts decimal strings. Extra documentary source fields are retained.

Gross TTM yield = eligible cash paid in (as_of minus one calendar year, as_of] on the as-of share basis / matching unadjusted B3 closing price. No net tax estimate; no amortization; no merging providers or classes. Only true zero with attested complete coverage and valid price. Unknown status/coverage/basis yields NULL. Quote from private B3 history only. Same immutable delivery may recalculate when quote arrives; correction of events requires a new delivery ID. No automatic selection of conflicting providers or versions for publication. No claims of future income.

## Operation (disabled by default)

DIVIDEND_FILE_INTAKE_ENABLED=false; DIVIDEND_AUTHORIZED_MANIFEST_PATH must reference a trusted delivery.
CVM_FII_YIELD_HISTORY_ENABLED=false; weekly official monthly history refresh, prior/current years, attempt at most once per day. Missing current-year archive fails closed. Tables and views in private schema; run database/sql/dividend_yield_engine.sql after B3 staging DDL and verify privileges in an isolated environment first.

CI uses synthetic event fixtures plus real CVM monthly reports, not production credentials. Before production: verify actual authorized payment source and evidence, identify duplicate economic events across provider IDs, define revision precedence, evaluate storage retention and new-year availability, verify corporate-action factors and payment status, audit full scheduler and B3 price coverage. Public publication is blocked.
