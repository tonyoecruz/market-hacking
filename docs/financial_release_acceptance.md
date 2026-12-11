# SCOPE3 Financial Release Acceptance — draft

No production change authorized by this document. Financial PR stays draft until the gates below have real evidence.

## CI and release integrity
- Financial gate depends on ranking, persistence, CVM role/checkpoint isolation and recovery shadow jobs. Security gate remains mandatory. Require both contexts on main and strict up-to-date PR policy; verify via effective rules API. Require post-merge CI before Render deploy.
- Record exact PR head, base, CI run IDs and source retrieval dates. Never merge an untested head or bypass a failing gate.
- Financial recovery output is a shadow preview only. Original financial data and public rankings remain unchanged. DRE/DRA/DMPL and individual DRE may be related statements, not independent external attestations.
- For each recovered issuer, require review of the original filings and notes, attribution meaning, scope, dates and versions. Nonzero original attribution conflicts have priority. Individual DRE corroboration is supporting evidence only; missing/mismatched evidence remains review.
- For capital validation require exact issuer, date, capital type, share species/class, quantity scale and security identity. Do not equate closing issued shares with weighted-average EPS shares. FRE metadata date is not necessarily effective capital date.
- Corporate-action candidates from IPE topic metadata require review of actual document and effective date, exact security ID, confirmed terms, revisions/cancellations and coverage. No split factor derived from share-count changes. No public adjusted history until verified.

## Database and operational controls
- Owner completes MFA and authenticated Data Health Center check; confirm alert delivery and strict GitHub rules.
- Verify production backup, encrypted off-site copy, independent restore, app/Auth/Storage scope, RPO/RTO. No real backup in public repo or Actions artifacts.
- Validate actual backend identity, direct/session connection, TLS certificate verification, effective grants including inherited roles, and capacity. Existing application startup DDL must not be silently disabled. Keep separate credentials for migration, collector and reader; no fallback.
- Apply CVM-only staging, runtime roles, and checkpoint candidates in reviewed order with transaction and bounded lock timeout. Confirm catalog, RLS, ACL, publication constraints and zero rows before enabling collection.
- Keep master, initial-update and each new CVM collector flag off on first financial deployment. Preserve existing approved data and legacy behavior; separately document any legacy configuration changes.
- Validate HTTP health/readiness, authenticated and anonymous boundaries, database and logs. Activate one collector at a time with checkpoint and resource checks; inspect private data and failure recovery before another activation.
- No disabling old collectors, exposing recovered data, adjusting public ranking, or forced rollback without explicit verified replacement and change record. Stop on any unmet gate. Use last known secure release if rollback is needed; do not restore vulnerable legacy admin code.

## Additional evidence gates — 2026-12-11
- IPE document topic confirmation is not event approval. Store protocol/version, issuer, official URL, retrieval time, PDF hash, page and reviewed effective date/terms. Check latest revisions and cancellations and map exact security identity. A document may match multiple categories. Keep bonus issues separate until their specific terms and accounting treatment are reviewed. No automatic approval from text keywords.
- EPS diagnostics compare reported basic EPS to closing outstanding shares only as a proxy. Require weighted-average share denominator, attributable income, currency, class rights, period and restatement evidence before definitive EPS validation. Do not derive share scale from EPS. Single-species capital is not proof of a single security class.
- Historical price/share adjustment requires explicit reviewed event terms, verified interval coverage and exact rational ratios. Do not apply split factors to dividend-adjusted or already-adjusted source prices; verify source conventions and avoid double adjustment. Keep raw data immutable and store lineage separately.
- Prioritize zero-attribution recovery candidates corroborated by individual DRE, then conflicting nonzero attributions; review issuer notes and original source pages. No automatic publication.
- Acceptance checklist is a blocking manual release record, not evidence that production controls are already satisfied. The PR stays draft; no database migration or deployment until verified owner MFA, backup/restore and required rules.
