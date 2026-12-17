# Strategy IA research protocol

Goal: positive excess over matched CDI after realistic costs, not a guaranteed return.

## Frozen candidates 2026-12-17
- Current v1 factor engine retained, explicitly preliminary. Never overwrite its observed losses.
- V2 relative-strength policy: six-month return above matched trailing CDI, positive three-month return, rank by excess / six monthly returns' standard deviation, minimum liquidity R$500k, equal 10% slots up to ten, unallocated gross CDI proxy.
- V2 defensive variant: same signals, but no risk allocation when fewer than half of covered assets pass.
- Both use prior-month signals, entry at subsequent month end, estimated round-trip cost 20bp of risk allocation per month. Missing coverage or selected return is blocked. Not an investable cash yield guarantee.
- All three BR categories tested. No candidate approved. ETF universe restricted to domestic equity ETFs; fewer than ten covered in some months.

## Evidence and gate
The Nov 2025 to Nov 2026 interval has already been examined; do not call any retest on it out-of-sample. A new genuinely unseen chronological interval or prospectively frozen forward test is required. Independent verification of total returns (cash distributions, splits, currency, identity, reporting availability, delisted assets, trading calendar) is a prerequisite. Use actual costs, tax treatment where applicable, and matched investable cash comparator. Require positive excess net of costs and report drawdown, win rate, turnover, and stability across market regimes. Do not select a champion by maximizing an already-observed 12-month result. A fully cash-only simulation matching gross CDI is not outperformance. No automatic trade or portfolio changes.

## FII measurement
315/319 covered FII series had raw close equal to adjusted close throughout the observed monthly sample; 279 had recorded payments. Original model rankings are retained for a separate sensitivity using raw closes plus recorded ex-date income, not a verified total-return engine. Missing or non-income events and incompatible pairs block the interval. Fixed cash is not reinvested; monthly rebalanced income credited at month end.

Research: Moskowitz, Ooi & Pedersen (2012), Time Series Momentum, Journal of Financial Economics 104, 228–250. This is inspiration for a hypothesis, not proof of BR FII or stock outperformance.
