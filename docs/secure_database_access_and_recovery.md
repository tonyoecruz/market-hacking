# Secure database access and recovery — release candidate

Status: isolated validation only. No production DDL, credentials, backup data or collector activation in this branch.

## Roles and migration order

1. Record the current production commit, database size and migration inventory. Verify effective backend current_user/session_user using an authenticated internal diagnostic returning only role names, not DATABASE_URL. Remove the diagnostic after verification.
2. Create and verify an encrypted off-site production backup before changing database objects. Preserve migration inventory, schema, application data and relevant roles; inventory managed Auth/Storage separately, including Storage objects (not included in database dump).
3. Apply the separately tested CVM private staging candidate in a single controlled transaction; validate ownership, RLS, ACLs and publication constraints. Do not enable collectors.
4. Apply cvm_runtime_roles_candidate.sql only after checking existing role names, memberships, grants (including PUBLIC grants), and schema privileges. Group roles are NOLOGIN, NOBYPASSRLS. Create unique non-owner login principals separately with only the intended memberships, never put passwords in Git. Confirm role-level grants and inherited privileges from the actual login, not only SET ROLE under postgres.
5. Separate the application startup DDL from runtime. The current init_database performs create_all and ALTER TABLE; design explicit migration runner and tested startup schema verification first. Do not rotate or restrict the current production DATABASE_URL before all application routes and scheduler paths are tested.
6. Introduce a separate collector connection (e.g. CVM_DATABASE_URL) only after integration tests. The collector scheduler's settings/checkpoint writes need a separately reviewed narrow interface; do not grant blanket access to public.system_settings. Use distinct reader credentials for read-only analytics. Administrative auth/session state is not accessible to either CVM role.
7. Keep the financial PR draft until required CI, backup, MFA, strict branch protection, role integration and recovery are verified. Activate one collector at a time after a resource budget check. No public publication.

## Production backup and recovery (owner-operated, no new paid service)

Use a trusted workstation with PostgreSQL 17 client tools, a private encrypted local destination, and a session/direct connection that supports pg_dump. Use a local protected libpq service/password file or interactive password prompt; never paste a database URL or passwords into ChatGPT, GitHub, logs or shell history. Follow https://supabase.com/docs/guides/platform/backups and the current Supabase CLI backup/restore instructions for managed schemas and roles. Inventory Storage objects and external configuration separately. Do not use the public repository or GitHub Actions artifacts for any production backup.

Example for app-owned schemas only, with a preconfigured libpq service named scope3-backup:
```sh
umask 077
set -e
pg_dump --dbname=service=scope3-backup --format=custom --no-owner --no-privileges --schema=public --schema=scope3_market_internal --file=scope3-app.dump
pg_restore --list scope3-app.dump > scope3-app.inventory
gpg --symmetric --cipher-algo AES256 --output scope3-app.dump.gpg scope3-app.dump
gpg --decrypt scope3-app.dump.gpg | sha256sum
sha256sum scope3-app.dump
```
Compare hashes; keep an encrypted copy off-device and protect/remove plaintext according to workstation security policy. The app-only example excludes roles, grants, managed auth data, storage metadata and storage objects: it is not a complete Supabase disaster-recovery backup. Use the documented complete export of roles/schema/data and separate storage backup as applicable. Do not restore directly into production. Restore into an isolated compatible local Supabase/PostgreSQL environment, with no production network or secrets, reapply reviewed grants/policies and verify counts, checksums, schema, login flows and financial data. Document RPO/RTO from measured execution. If any step fails, stop; keep current release and restore only through a separately reviewed incident procedure. Never blindly drop production schemas.

## Acceptance gates

- Backup encrypted, integrity checked and successfully restored in isolation.
- Actual backend/collector/reader login role matrix and inherited grants verified; no elevated role, RLS bypass, admin-state read, unrelated writes or DDL from collector.
- Production migration inventory and actual post-migration catalog match reviewed candidate.
- No source exceptions silently converted into publishable values.
