# P01 Business / Owner Questions (W01–W04)

Project 26 · P01 · prepared 2026-12-25; reconciled at P01 completion.
All questions remain **OPEN**. No customer policy is inferred and no real
customer data is used. P01 completes only the local synthetic foundation and
the minimum role-first workspace; these questions do not block local synthetic
validation.

The owner-approved P01 development policy remains applicable:
`APP_ENV=development` + `DEV_SYNTHETIC_IDENTITY_ENABLED=true` enables the
`synthetic_demo` legacy view and the `X-Synthetic-User-Subject` header. This is
a development fixture mechanism only, never production authentication.

| CQ-ID | Phase | Requirement / decision | Question / evidence | Owner | Authorized fallback or NONE | Impact / dependent gate | Disposition |
| --- | --- | --- | --- | --- | --- | --- | --- |
| CQ-P01-01 | P01 | R01-01; Set 03 security guardrail; DEC-02 | Which production identity provider, session policy and tenant-selection policy are approved? P01 implements only explicitly enabled development-only synthetic identity (`X-Synthetic-User-Subject`) that fails closed outside `APP_ENV=development`. Evidence: `docs/DATABASE_SETUP.md`, `docs/phase-evidence/P01/P01_COMPLETION_REPORT.md`, `backend/tests/test_w01_legacy_boundary.py`, `backend/tests/test_p01_isolation.py`. | Product owner / security-data owner | **NONE** for production authentication; development-only synthetic identity for local P01 validation | Blocks any shared, staging, production or real-data deployment; does not block local synthetic P01. Tracked as GAP-P01-02. | OPEN |
| CQ-P01-02 | P01 | R01-01; D3 decision | Confirm that legacy anonymous AA008 endpoints (`/api/scenarios`, `/api/migrations/analyze`, `/api/audit`) may remain available only in local development with `APP_MODE=synthetic_demo`, and are disabled in enterprise/production modes. P01 disables them by default, isolates enterprise project evidence from `AUDIT_LOG`, and exposes the accepted advisory demo separately in the workspace. Evidence: `backend/tests/test_w01_legacy_boundary.py`, `backend/tests/test_w04_advisory_integration.py`, `docs/phase-evidence/P01/ui/10_legacy_advisory_preserved.png`. | Product owner | Disabled outside explicit development; enterprise project evidence isolated from legacy `AUDIT_LOG` | Enterprise deployment must not expose anonymous legacy data; local demo remains available only when explicitly enabled | OPEN |
| CQ-P01-03 | P01 | R01-01; project identity | Should `projects.external_id` uniqueness be exact and case-sensitive per tenant, or normalized (trim/case-fold) by business policy? P01 enforces unique `(tenant_id, external_id)` and rejects blank values; duplicate external IDs are allowed across tenants. Evidence: `backend/app/db/migrations/0001_tenant_membership_project_foundation.sql`, `backend/tests/test_w01_migrations.py`. | Product owner | Exact case-sensitive match per tenant | Affects duplicate-detection policy when two projects differ only by case or whitespace | OPEN |
| CQ-P01-04 | P01 | R01-01; identity scope | How should a user with active memberships in multiple tenants select a tenant? P01 fails closed with `403 TENANT_SELECTION_REQUIRED` rather than inferring a tenant from a caller-supplied header. Evidence: `backend/app/identity/development.py`, `backend/tests/test_w01_projects_api.py`, `backend/tests/test_p01_isolation.py`; related gap GAP-P01-04. | Product owner | Fail closed; no cross-tenant ambiguity accepted | Multi-tenant users cannot use scoped endpoints until an approved selection flow exists | OPEN |
