# P06 completion report — identity, relationship and dependency intelligence

Status: implementation and developer validation complete. This report does not
claim reviewer acceptance and does not authorize P07.

| Item | Reference |
| --- | --- |
| Accepted P05 starting baseline | `93ea167a140084e248ef0be088f575fd1ecfaf6b` (P05 correction evidence commit) |
| Preserved accepted P05 tested implementation | `075e8363e8c8cc4ae5fad97c309a46a4427a857f` |
| P06 tested commit | `bf32447a5128f4c76ec8d5a330aef2aa7a4ef9e7` |
| Source repository | https://github.com/abhay-rabaniyos/project-26-crm-migration |
| Approved instructions repository SHA | NOT_PROVIDED by the owner; no value is invented |
| P06 discussion URL | NOT_PROVIDED by the owner; no value is invented |
| Governing feeder checksum | `P06_Feeder.md` SHA-256 `131d4cdf325fd5a6a366ddef31501630cf3aab6f97e7a518f74cd6d7eaff03a8` |
| Governing validation checksum | `P06_Validation.md` SHA-256 `8f46bb369da4c2e952537264aa45d89c7d8c41c2895651783f1cec00aeacbe7d` |

## Scope implemented

- P06-W01 / R06-01: project-scoped identity registries with typed canonical
  key parts (`text`, `integer`, `numeric`, `date`, `boolean`). Source keys are
  namespaced by tenant, project, source connection, snapshot, entity and
  object. Repeated keys resolve to one deterministic target identity key while
  every source row stays as its own immutable entry. Missing or invalid key
  parts, target-key collisions and competing alternate/natural keys hold the
  affected entries without merging rows.
- P06-W02 / R06-02: deterministic relationship plans from a mapping version and
  project-scoped identity registries. Edges come only from declared target
  foreign keys; each edge keeps provenance (schema snapshot, schema hash,
  constraint, declared columns and referenced table). Kahn topological sort
  produces a deterministic alphabetical parent-before-child order. Child
  references resolve through the mapping artifact child foreign-key bindings
  and scoped identity registries. Orphans and unresolved children hold the
  plan as `BLOCKED_UNRESOLVED`; no guessed foreign key, silent null or
  duplicate relation exists.
- P06-W03 / R06-03: `identity_exceptions` queue records held identities,
  orphans, competing natural keys and unsupported cycles with affected entity,
  parent, source object, row index, reference hash and evidence. Self and
  circular references are blocked under default `REJECT`. The only accepted
  cycle strategy is `DEFER_NULLABLE_SELF_REFERENCE`, limited to a single-entity
  self-reference with a declared nullable target column. Multi-entity cycles
  remain blocked.
- P06-W04 / R06-04: every query scopes by `tenant_id` and `project_id`.
  Cross-project and cross-tenant registry/plan/exception IDs return 404/403.
  Cross-project registry references in a plan and cross-source registries are
  denied. Only an ANALYST with an active project grant creates registries or
  plans; any project grant reads. Database triggers make registries, entries,
  plans and exceptions immutable and active-project bound. The Dependencies
  screen calls only project-scoped API routes.
- Frontend: new `Dependencies` tab (`DependenciesWorkspace.tsx`) shows identity
  registry evidence, ordered plan explorer, declared edges with provenance,
  resolved relationships and the identity exception queue. Reviewer and other
  read grants see a read-only view. Analyst creates through the scoped API; no
  automatic merge, AI write or destination write exists.

## Files changed

| Area | Path |
| --- | --- |
| Migration | `backend/app/db/migrations/0010_p06_identity_dependencies.sql` |
| Identity key engine | `backend/app/identity/keys.py` |
| Dependency planner | `backend/app/identity/dependencies.py` |
| Service | `backend/app/services/identity.py` |
| API routes | `backend/app/routes/identity_routes.py`, `backend/app/main.py` |
| Tests | `backend/tests/test_p06_identity.py`, `backend/tests/test_w01_migrations.py` |
| Frontend | `frontend/src/DependenciesWorkspace.tsx`, `frontend/src/ProjectWorkspace.tsx`, `frontend/src/projectApi.ts`, `frontend/src/styles.css` |
| Evidence | `docs/phase-evidence/P06/`, `docs/Customer_Validation_Queue/P06_Business_Questions.md`, `docs/gap-analysis/GAP_REGISTER.csv`, `README.md` |

## Requirement and validation disposition (developer-reported)

| Requirement | Validation | Result | Evidence |
| --- | --- | --- | --- |
| R06-01 scoped typed identity mapping | V06-01 | PASS | `test_v06_01_canonicalization_types_and_collision_unit`, `test_v06_01_registry_namespace_repeated_composite_and_conflicts` |
| R06-02 relationship order and orphan rejection | V06-02 | PASS | `test_v06_02_parent_before_child_deterministic_order_and_orphan_rejection` |
| R06-03 orphans, conflicts, cycles | V06-03 | PASS | `test_v06_03_self_and_circular_cycles_block_or_use_validated_strategy`, `test_v06_03_competing_natural_key_held_without_merge` |
| R06-04 tenant and project isolation | V06-04 | PASS | `test_v06_04_cross_scope_denial_roles_immutability_and_colliding_keys` |

## Commands and recorded results

Environment: Windows 11, Git Bash, Python 3.12.10, Node 20.20.0,
PostgreSQL 16.16 `postgres:16-alpine` from Compose, real local database,
`APP_ENV=development`, `APP_MODE=enterprise`.

```bash
cd backend
set -a; source ../.env; set +a
P01_TEST_DATABASE_URL="$DATABASE_URL" ../.venv/Scripts/python.exe -m pytest -q
# 142 passed, 1 nonblocking Starlette/AnyIO deprecation warning, exit 0
# Log: docs/phase-evidence/P06/logs/p06-backend-full-suite.log
```

```bash
../.venv/Scripts/python.exe -m app.db.migrate
# existing local database: 0001-0009 skipped, 0010_p06_identity_dependencies applied, exit 0
```

```bash
cd ../frontend && npm run build
# TypeScript tsc and Vite 8.4.1 production build succeeded, exit 0
```

```bash
cd backend
PLAYWRIGHT_CORE='<temp>/pw-p03/node_modules/playwright-core' \
  ../.venv/Scripts/python.exe ../docs/phase-evidence/P06/scripts/p06_ui_validation.py
# isolated database migrated 0001-0010, synthetic seed, 5 walkthrough steps PASS,
# 5 screenshots, 0 JavaScript page errors, exit 0
# Log: docs/phase-evidence/P06/logs/p06-ui-walkthrough.log
```

Clean-database migration from `0001` to `0010` and repeat migration are covered
by `backend/tests/test_w01_migrations.py`, which passed in the full run.

## Negative, bypass and failure paths exercised

- Repeated source key resolves to one target identity; rows are all retained.
- Competing alternate/natural key holds every involved entry without merge.
- Missing and invalid typed key parts hold the entry.
- Target-key collision across two keys holds the collision without merge.
- Direct UPDATE/DELETE of registry, entry, plan and exception rows rejected by
  database immutability triggers.
- Cross-project and cross-tenant registry/plan/exception reads denied;
  cross-project registry reference and cross-source registry denied.
- REVIEWER and OPERATOR creation denied with `ROLE_NOT_ALLOWED`; reviewer read
  allowed.
- Orphan child reference holds the plan `BLOCKED_UNRESOLVED` with
  `ORPHAN_REFERENCE`; no silent null relation.
- Self-reference and multi-entity cycles block under default `REJECT`;
  nullable self-reference deferral accepted only with the validated strategy;
  non-nullable self-reference deferral rejected.
- Colliding keys across two projects produce distinct scoped target identities.
- UI error state shows error code and correlation ID when evidence API returns
  500; reviewer view hides analyst controls; keyboard focus and selection work.

## UI evidence

Local seeded scenario (`docs/phase-evidence/P06/scripts/p06_ui_seed.py`):
three account rows (two share key `A01`; `A02` shares the name `Northwind
Demo`), three contact rows (C03 references missing `A99`), one declared target
foreign key `people_organization_fk`, three registries and one relationship
plan (`BLOCKED_UNRESOLVED`).

| Screenshot | What it shows |
| --- | --- |
| `docs/phase-evidence/P06/ui/01_analyst_ordered_plan_and_provenance.png` | Analyst view: contacts registry, `BLOCKED_UNRESOLVED` plan, ordered entities `organizations` then `people`, declared edge with provenance, two resolved relations, exception queue with orphan and competing keys. |
| `docs/phase-evidence/P06/ui/02_analyst_competing_keys_and_exception_queue.png` | Ambiguous alternate-key registry: 3 held entries with `COMPETING_NATURAL_KEY` and the queued exceptions. |
| `docs/phase-evidence/P06/ui/03_analyst_repeated_key_rows_preserved.png` | Clean accounts registry: 3 rows, 3 resolved, 1 repeated key, 2 distinct target identities. |
| `docs/phase-evidence/P06/ui/04_reviewer_readonly_dependencies.png` | Reviewer read-only view; analyst note hidden; keyboard registry selection changed the selected registry; plan hash matches API. |
| `docs/phase-evidence/P06/ui/05_dependency_error_state.png` | Simulated 500 error banner with code `SIMULATED_UI_ERROR` and correlation ID. |

`docs/phase-evidence/P06/ui/P06_UI_WALKTHROUGH.json` records steps, API/UI
parity values, zero console page errors and the expected simulated 500 and
favicon entries. The screenshots were visually inspected for layout and content.

## Sanitized Repomix

Generated for tested commit `bf32447a5128f4c76ec8d5a330aef2aa7a4ef9e7` with
`npx --no-install repomix` version 1.14.0 (local tool version differs from
P05's 1.19.0):

- Included files: 127 of 358 tracked files.
- Size: 1,430,972 bytes.
- SHA-256: `44cf8c699a6ef898a0ecbab550137a169c46a5341fc8f8d093bf0a132d1135f1`.
- Manifest and summary: `docs/phase-evidence/P06/repomix/P06_REPOMIX_MANIFEST.csv`,
  `docs/phase-evidence/P06/repomix/P06_REPOMIX_SUMMARY.json`.
- No path in Repomix is missing from the tested commit; no included path is
  missing from the manifest. Independent reviewer verification remains
  NOT_VERIFIED.

## Known limitations

- Identity keys support the five approved scalar types only; other types are
  rejected as invalid key value types.
- Relationship plans cover synthetic source rows and synthetic target schemas;
  no live CRM connector or destination write exists.
- Cycle handling supports only `REJECT` and `DEFER_NULLABLE_SELF_REFERENCE`;
  other strategies are not authorized or implemented (CQ-P06-02).
- Registry and plan creation use scoped API calls; the Dependencies screen has
  no create forms yet (GAP-P06-01).
- List endpoints return full registry entries and plan artifacts; pagination
  and artifact-only list summaries are deferred to performance qualification
  (GAP-P06-02).
- UI keyboard evidence covers focus and arrow selection only; a full
  accessibility audit is NOT_RUN.
- The exact governing instructions repository SHA, discussion URL and decision
  IDs remain NOT_PROVIDED by the owner.
