# P02 Decision Dispositions and Documentation Provenance

Prepared 2026-12-26 from the owner authorization posted under the current P02
discussion (Project 26 — P01 Final Review, Closure and P02 Execution
Authorization). This file records the approved baseline, documentation
provenance and decision dispositions required before P02 implementation.

## 1. Accepted baseline references

| Item | Accepted reference |
| --- | --- |
| Application repository | https://github.com/abhay-rabaniyos/project-26-crm-migration |
| Evidence repository | https://github.com/abhay-rabaniyos/project-26-review-evidence |
| Previous tested P01 implementation | `4b86535edd1ab49f658f64d6d65ba7332925d967` |
| Final P01 tested implementation | `0cb1818f4f9776ee24d38a1d30ff340d926ab9e4` |
| P01 evidence repository revision | `a55d5d0686e90d8376d347d61b1859ce67f66ee4` |
| Approved P02 starting revision | `baed47914d3949c967bd693f8dd0393105b83cc9` |
| Governing documentation baseline | Project 26 EDMTIP v1.0.1 — Sets 01–05 |
| Governing phase discussion | Current P02 discussion and the owner authorization |

P02 started from `baed47914d3949c967bd693f8dd0393105b83cc9`. The local `main`
HEAD matched this revision before the first P02 edit.

## 2. Governing instructions provenance

The owner approved an alternative provenance mechanism for P02 because an
independently verified instructions repository SHA is unavailable. This file
records:

| Provenance item | P02 record |
| --- | --- |
| Exact supplied document version | Project 26 EDMTIP v1.0.1 (Revision Manifest v1.0.1; Requirement Coverage Report v1.0.1) |
| Supplied filenames / folders | `Project_26_EDMTIP_Revision_Manifest_v1.0.1.md`; `Project_26_EDMTIP_Requirement_Coverage_Report_v1.0.1.csv`; `Project_26_EDMTIP_Interactive_Application_Simulation_v1.1.html`; `Project_26_EDMTIP_Set01_Product_Bible_v1.0.1`; `Project_26_EDMTIP_Set02_Feeder_Documents_v1.0.1`; `Project_26_EDMTIP_Set03_Engineering_Guardrails_v1.0.1`; `Project_26_EDMTIP_Set04_Execution_Validation_v1.0.1`; P02 phase post and owner authorization in the current P02 discussion |
| SHA-256 of governing documentation archives | Recorded in `source/instructions_sha256.txt`: set `SHA256SUMS` files for Set01 `45fd2b51...`, Set02 `92ccede3...`, Set03 `78a57ba4...`, Set04 `713417a9...`; revision manifest `9b212590...`; coverage report `83f3c59b...`; simulation HTML `6bab280e...` |
| P02-specific documents read | `Phase_Feeders/P02_Feeder.md` (`00e5516d...`); `03_Connector_and_Execution_Safety.md` (`4d522757...`); `Set03/01_Invariants_and_Safety.md` (`7f3b105d...`); `Set03/03_Security_Data_and_Operations.md` (`969fd7da...`); `Set04/Phase_Validation/P02_Validation.md` (`17f52609...`) |
| Discussion reference | Current P02 discussion and owner authorization; the owner post supersedes the earlier proposed status of the P02 phase post |
| Instructions repository SHA | NOT_AVAILABLE — no repository revision invented; not a blocker under the approved bounded authorization |

## 3. Approved decision dispositions

| Decision | Owner disposition | P02 implementation record |
| --- | --- | --- |
| DEC-02 | Retain Python/FastAPI, React/TypeScript and PostgreSQL stack; worker implementation deferred until required by an approved phase. | Stack unchanged. No new runtime dependency. No worker process added. In-request chunked ingestion with cancellation only; worker isolation remains GAP-P01-03 / GAP-P02-02. |
| DEC-03 | Approved: CSV, XLSX and PostgreSQL read-only connectors for V1. | `CSV`, `XLSX` and `POSTGRESQL` connector types implemented; capability registry denies other connector technologies and future write capabilities. |
| DEC-04 | Approved: source and destination inspection remain read-only; no migration execution or external destination writes in P02. | PostgreSQL destination connections support health and catalog discovery only. Destination snapshot returns `409 CAPABILITY_NOT_SUPPORTED`. No migration execution or write route exists. |
| DEC-06 | Customer-specific residency, retention, backup and recovery decisions remain open; local synthetic development authorized. | Only local synthetic fixtures and isolated synthetic PostgreSQL databases are used. Customer questions recorded in `docs/Customer_Validation_Queue/P02_Business_Questions.md`; no customer data or production connectivity. |
| DEC-08 | Approve workload targets 100,000 records, 10 tables and five concurrent projects as provisional engineering qualification targets, not production commitments. | Default limits: `P02_MAX_ROWS=100000` per object, `P02_MAX_TABLES=10` selected PostgreSQL tables per snapshot, `P02_MAX_FILE_BYTES=52428800`. Targets are engineering limits and not customer SLAs. Five concurrent projects were not load-tested in P02; recorded as provisional target only. |
| DEC-12 | Separate production activation approval remains mandatory; no customer or production deployment authorized. | No customer/production deployment, production identity or production connectivity was implemented or claimed. |

Other unresolved decisions remain open and block only dependent operations.

## 4. Authorized connectivity and data-handling conditions

| Area | Authorized condition | P02 evidence |
| --- | --- | --- |
| Source database | Local or isolated synthetic PostgreSQL test database | Validation script creates isolated source DB with synthetic rows; tests use isolated databases per run |
| Destination database | Separate local or isolated synthetic PostgreSQL test database | Separate destination DB created; rows verified unchanged |
| File acquisition | Synthetic CSV and XLSX fixtures | `backend/fixtures/p02/synthetic_accounts_p02.csv` and `.xlsx`; temp fixtures in tests |
| XLSX processing | One explicitly selected worksheet; no formula evaluation | Worksheet required; formula cells rejected; shared/inline strings read as inert text |
| Database access | Dedicated read-only database accounts | Dedicated role with `SELECT` only; DML/DDL denied by PostgreSQL |
| Connection configuration | Explicitly approved local/test endpoints | Allowlist `P02_APPROVED_ENDPOINTS`; private/loopback allowed only with explicit `P02_ALLOW_PRIVATE_ENDPOINTS=true` for local synthetic development |
| Credentials | Secret references only; no plaintext in source, API, logs or evidence | `env:NAME` reference only; plaintext secret keys rejected; secret values scrubbed/redacted |
| Network boundaries | Deny by default; permit only explicitly configured test endpoints | Empty allowlist denies all; metadata/link-local blocked even if listed; DNS resolution validated |
| File acquisition limits | Follow existing connector contract and provisional fixture limits | 50 MB file, 100,000 rows, 200 columns, 4,096 cell chars, zip entry/uncompressed/ratio limits; all env-overridable for tests |
| Customer data | Not authorized | None used |
| Production connectivity | Not authorized | None configured or tested |
| External source/destination mutation | Prohibited | Read-only role; session read-only; source/destination records unchanged |
| Live AI provider expansion | Not authorized | No LLM calls added; existing controlled LLM boundary unchanged |
| Cloud deployment | Not authorized under this phase | No deployment change |

Internal application database writes for connection registration, snapshot
metadata, acquisition jobs, audit events and other approved P02 application
state are implemented in migration `0005_connector_snapshots.sql`. Connected
source and destination databases are never modified.

Unresolved customer-specific connectivity, data handling, residency, retention
and recovery requirements are recorded in `docs/Customer_Validation_Queue/P02_Business_Questions.md`
with the authorized synthetic-development fallback. Actual customer connectivity
is not a prerequisite for P02.
