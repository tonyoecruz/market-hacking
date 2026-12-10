# BRAPI Market Data Engine (private research)

## Source policy (verified 2026-12-10)

Current provider FAQ states 1,000 requests per subscription cycle, 1 ticker per individual request, 1 concurrent request and approximately 30-minute stock data updates on Free. Older pages show 15,000; use the lower current limit. The renewal date is account-specific. Check dashboard/billing and all other uses of the account before enabling. No paid subscription, multi-ticker individual requests, token sharing, credential rotation to bypass limits, or public redistribution. Terms updated 2026-12-09 restrict redistribution and public proxies. See https://brapi.dev/faq/como-a-api-e-calculada, https://brapi.dev/faq/tem-algum-limite and https://brapi.dev/legal/terms-of-use.

The documented public /api/quote/list returns up to 2,000 assets without a token or explicit limit. Its request time is NOT an individual quote time. Supported categories stock/unit/FII/ETF/BDR. List volume is provider volume, not validated BRL financial liquidity. Snapshot may omit assets; reaching 2,000 is not proof of full universe. Individual quote uses existing token through Authorization header, checks currency, symbol, positive price, explicit timezone and nonfuture provider timestamp. Timestamp is provider-reported, not independent proof of actual exchange time; no ISIN verification from this endpoint. Separate cache columns prevent bulk data overwriting timestamped quotes. No public data writes.

## Schedule and cost controls

- BRAPI_MARKET_ENGINE_ENABLED defaults false; when true the scheduler replaces (not supplements) the existing BRAPI pilot. The existing shared market-cycle lock serializes calls.
- One HTTP request per scheduled cycle, durable reservation before request. Minimum 5-minute reservation interval; scheduled hourly in normal configuration, not a guarantee on free Render (sleep/restarts). 25 attempts per rolling 24 hours, 800 per rolling 31 days, including failures. These are local caps, not actual provider usage or a confirmed billing balance. At hourly cadence, normally <=744 calls in 31 days; no token means bulk list only. All list requests are counted locally even if provider excludes them. Other clients, previous pilot calls and CI demos are not counted. Check quota and reserve headroom before activation.
- Bulk list eligible every 4 hours, priority symbols PETR4/VALE3/ITUB4/WEGE3/MXRF11/BOVA11 eligible every 12 hours, others every 72 hours; oldest attempts and volume used for ordering. TTL is minimum refresh interval, not a freshness SLA. The free quota cannot provide timestamped intraday data for the entire market.
- 429/401/403 pause globally for at least 24 hours (or longer Retry-After). Network or invalid response pause at least 15 minutes. Last good quote preserved; older or conflicting same-timestamp values rejected. Reserved attempt counts even if process crashes. No automatic retry inside HTTP client.
- Private RLS tables, invoker health view; no public API exposure. Apply database/sql/brapi_market_data.sql only after isolated validation, confirm all writer paths and storage usage. Future: quota dashboard reconciliation, retention, verified identity and production scheduling. Never label list prices live or substitute listed volume for financial liquidity.

## Test scope

Synthetic tests for budget, cache, prioritization, errors and DB permissions; one public list capability probe in CI without token, prints only aggregate counts. No account token used in new CI. Existing authenticated pilot was inspected separately via read-only Supabase query. Full production rollout, licensing and current quota are pending.
