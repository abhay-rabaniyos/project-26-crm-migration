# Repository linkage — P00

Prepared 2026-12-21. Fields are marked PENDING where owner input was not supplied. No repository was pushed, created or published by P00.

| Linkage field | Value |
| --- | --- |
| Source code repository | `https://github.com/abhay-coder-infocreon/AA008-CRM-Data-Migration-Mapping-Intelligence` |
| Starting AA008 SHA | `6a70681e9390c8b7a0c9784db7b9ed798716dcb5` (pinned candidate from Set 01; tree `4548fbfe1b23427eb77a0a58df74aba830d8ec6b`) |
| Phase 2.3 regression reference SHA | `59efa996d47ada21d2348636c967cc1f780ae8ca` |
| Tested source SHA | `6a70681e9390c8b7a0c9784db7b9ed798716dcb5` |
| Local workspace HEAD before P00 evidence | `cf78e1d14b0a68a57a32fe0d0de911b37e407d2d` |
| P00 evidence/adoption commit (docs-only delta) | PENDING local commit at handoff; see `git log` / handoff message. Runtime code delta vs tested SHA: NONE. |
| Approved instructions repository URL + SHA | **PENDING** — no instructions repository URL/SHA supplied. Local supplied artifact hashes: `docs/phase-evidence/P00/source/instructions_sha256.txt` |
| Phase discussion link | **PENDING** — no GitHub discussion URL supplied |
| Approved decision IDs / resolutions | **PENDING** — DEC-01, DEC-11 and IG-09 disposition required; see `docs/Customer_Validation_Queue/P00_Business_Questions.md` |
| Owner / reviewer | **PENDING** |
| Approval record link | **PENDING** |
| Phase 3 disposition | **PENDING** — candidate includes unverified Phase 3 delta after Phase 2.3; not adopted as accepted evidence |
| Base evidence folder | `docs/phase-evidence/P00/` |
| Repomix | `docs/phase-evidence/P00/repomix/repomix-output.xml` (SHA-256 `324916d0657f519343c91ca9314dfce1bea5e2caba5e36cd878598be04ae2b17`) |
| Phase post URL recorded in gap register | `NOT_PROVIDED_PENDING` |

Original source reference from Set 01: `https://github.com/abhay-coder-infocreon/AA008-CRM-Data-Migration-Mapping-Intelligence/commit/59efa996d47ada21d2348636c967cc1f780ae8ca`

## Repository linkage — P01-W01

Prepared 2026-12-25. Committed and pushed by owner instruction on 2026-12-25.
Fields are marked PENDING or NOT_SUPPLIED where owner input was not supplied.

| Linkage field | Value |
| --- | --- |
| Authorization discussion reference | Owner instruction message for Project 26, P01-W01 implementation, dated 2026-12-25 (local thread; no GitHub discussion URL supplied): P01 Initial Assessment ACCEPTED; P01 Implementation AUTHORIZED WITH BOUNDED CONDITIONS; W01–W04 authorized in published sequence; W01 only requested. |
| Accepted P00 phase-specific Repomix used as evidence | `docs/phase-evidence/P00/repomix/repomix-output.xml` (SHA-256 `324916d0657f519343c91ca9314dfce1bea5e2caba5e36cd878598be04ae2b17`) |
| Authorized application baseline | `6a70681e9390c8b7a0c9784db7b9ed798716dcb5` |
| P01 starting revision | `309b67f6dfa6f4ff5d802d1cf3a514e60c0602ea` (local `main` HEAD before W01 edits) |
| Target repository | `https://github.com/FDE-Projects-Infocreon/Project-26---Enterprise-Data-Migration-Transformation-Intelligence-Platform` (`fde` remote) |
| W01 tested revision | Working tree based on `309b67f6dfa6f4ff5d802d1cf3a514e60c0602ea`; committed unchanged as `2ba9cbb4f8363f8ad383df2405bcb662642904dd` |
| W01 exact tested commit | `2ba9cbb4f8363f8ad383df2405bcb662642904dd`; full backend suite re-executed on a clean git archive of this commit with real PostgreSQL: 63 passed, exit 0 (`docs/phase-evidence/P01/logs/pytest-p01-full-at-tested-commit.log`) |
| W01 commit / push | `2ba9cbb4f8363f8ad383df2405bcb662642904dd` on `main`; push `309b67f..2ba9cbb`; remote `main` verified at the same SHA |
| W01 evidence-only commit | `1a78058aa56a5a0986967c8c6e76a619fb2cb076`; docs/evidence only, runtime/test diff empty (`docs/phase-evidence/P01/logs/source-reconciliation.log`) |
| W01 commit comparison link | `https://github.com/FDE-Projects-Infocreon/Project-26---Enterprise-Data-Migration-Transformation-Intelligence-Platform/compare/309b67f6dfa6f4ff5d802d1cf3a514e60c0602ea...2ba9cbb4f8363f8ad383df2405bcb662642904dd` (repository is PRIVATE; owner will publish it or add the reviewer) |
| W01 tested-commit Repomix | `docs/phase-evidence/P01/repomix/repomix-output.xml`; SHA-256 `1a5584ac4bc0e800491700d54a868b265e53b4c70bb5ed3271a9954367c053ff`; 64 files included of 135 tracked at `2ba9cbb`; coverage manifest `docs/phase-evidence/P01/repomix/P01_REPOMIX_MANIFEST.csv` |
| Public application / evidence repository URL | **PENDING** — the FDE Project 26 repository is private; the connected account has write permission only and cannot change visibility or add collaborators |
| W01 review response | `docs/phase-evidence/P01/P01_REVIEW_RESPONSE.md` |
| Approved instructions repository URL + SHA | **NOT_SUPPLIED** — local supplied artifacts hashed in `docs/phase-evidence/P01/source/instructions_sha256.txt` |
| Phase discussion link | **NOT_SUPPLIED** — local owner instruction message recorded above |
| Owner / reviewer | **PENDING** owner review and approval |
| Base evidence folder | `docs/phase-evidence/P01/` |
| W01 report | `docs/phase-evidence/P01/P01_W01_REPORT.md` |
| W01 progress comment | `docs/phase-evidence/P01/P01_W01_GITHUB_COMMENT.md` |
| Database setup | `docs/DATABASE_SETUP.md` |
| Customer questions | `docs/Customer_Validation_Queue/P01_Business_Questions.md` |

## Repository linkage — P01-W02..W04 (backend only)

Prepared 2026-12-25. Backend implementation for the remaining P01 work items;
no frontend change. Commit/push status is recorded in git history and the handoff
message.

| Linkage field | Value |
| --- | --- |
| Scope | P01-W02 (R01-02), P01-W03 (R01-03), P01-W04 (R01-04) backend only |
| Starting revision | `8aef23eab4752d1199a297007191b1e6e9bbaef7` |
| Target repository | `https://github.com/FDE-Projects-Infocreon/Project-26---Enterprise-Data-Migration-Transformation-Intelligence-Platform` (`fde` remote) |
| Migration | `backend/app/db/migrations/0002_project_workflow_approval_audit.sql` |
| Full suite | `docs/phase-evidence/P01/logs/pytest-p01-w02-w04-full.log` — 81 passed, real PostgreSQL, exit 0 |
| Migration log | `docs/phase-evidence/P01/logs/migration-cli-0002.log` — both migrations applied then skipped, exit 0 |
| Validation results | `docs/phase-evidence/P01/validation/P01_W02_W04_VALIDATION_RESULTS.csv` |
| Report | `docs/phase-evidence/P01/P01_W02_W04_REPORT.md` |
| Database setup | `docs/DATABASE_SETUP.md` |
| Repository accessibility | Published to public personal repository after owner direction |
| Owner / reviewer | **PENDING** owner review and approval |

## Repository linkage — P01 consolidated completion (W01–W04 + workspace)

Prepared 2026-12-25. Owner directed publication to the public personal
application and evidence repositories and confirmed governing discussion #2.

| Linkage field | Value |
| --- | --- |
| Public application repository | `https://github.com/abhay-rabaniyos/project-26-crm-migration` |
| Public evidence repository | `https://github.com/abhay-rabaniyos/project-26-review-evidence` |
| Branch | `main` |
| Accepted AA008 baseline | `6a70681e9390c8b7a0c9784db7b9ed798716dcb5` |
| P01 starting commit | `309b67f6dfa6f4ff5d802d1cf3a514e60c0602ea` |
| W01 tested commit | `2ba9cbb4f8363f8ad383df2405bcb662642904dd` |
| Previous backend-only tested commit | `9948fb2f41713a500e2f1a8ff59b17b18d70be67` |
| Exact final tested implementation commit | `4b86535edd1ab49f658f64d6d65ba7332925d967` |
| Final tested source comparison | `https://github.com/abhay-rabaniyos/project-26-crm-migration/compare/309b67f6dfa6f4ff5d802d1cf3a514e60c0602ea...4b86535edd1ab49f658f64d6d65ba7332925d967` |
| Application main / evidence-only commit | Docs/evidence-only commit after `4b86535`; exact SHA recorded in final GitHub completion comment and verified after push |
| Evidence repository commit | Exact SHA recorded in final GitHub completion comment after push |
| Governing phase discussion | #2 |
| Migrations | `0001_tenant_membership_project_foundation.sql`, `0002_project_workflow_approval_audit.sql`, `0003_authorization_integrity_guards.sql` |
| Backend full suite | `docs/phase-evidence/P01/logs/pytest-p01-completion-full.log` — 95 passed, 1 nonblocking deprecation warning, exit 0 at tested commit |
| P00 regression | `docs/phase-evidence/P01/logs/pytest-p00-regression-final.log` — 33 passed, exit 0 |
| Frontend build | `docs/phase-evidence/P01/logs/frontend-build-p01-completion.log` — passed, exit 0 |
| Actual API restart | `docs/phase-evidence/P01/validation/P01_RESTART_VALIDATION.json`; clean 0001-0003, repeat SKIPPED, 10 tables / 77 constraints / 7 triggers, fresh process retained evidence |
| Role workspace UI | `frontend/src/ProjectWorkspace.tsx`; 10 screenshots in `docs/phase-evidence/P01/ui/`; 9-step walkthrough pass with 0 JS console errors |
| Repomix | `docs/phase-evidence/P01/repomix/repomix-output.xml`; SHA-256 `7b24015220026727cb6922fe6b0526c3abaa11baa00e45eb395769f5b7ea562c`; 477,287 bytes; 81 included of 166 tracked; `.env.example` security-excluded with separately reviewable placeholder SHA-256 `1343e443be690c1d30140a161a7a1ca4ef99a75903c8bd82fce5eb5204422da2` |
| Validation results | `docs/phase-evidence/P01/validation/P01_COMPLETION_VALIDATION_RESULTS.csv`; V01-01 PARTIAL, V01-02..04 PASS |
| P00 scenario reconciliation | `docs/phase-evidence/P01/validation/P01_P00_SCENARIO_RECONCILIATION.csv`; 3 seeds + 6 fixtures = 9 PASS |
| Completion report | `docs/phase-evidence/P01/P01_COMPLETION_REPORT.md` |
| Gap register | `docs/gap-analysis/GAP_REGISTER.csv`; GAP-P01-05..11 closed, GAP-P01-01..04 and 12..14 retained with dispositions |
| Customer validation queue | `docs/Customer_Validation_Queue/P01_Business_Questions.md`; CQ-P01-01..04 remain OPEN |
| Repository accessibility | Public application and evidence repositories |
| Owner / reviewer | **PENDING** independent review; no owner acceptance claimed |

## Repository linkage — P01 submission-workflow correction

Prepared 2026-12-26. Adds the explicit draft submission-for-review lifecycle
(`DRAFT -> IN_REVIEW -> APPROVED or REJECTED`) under P01-W02 authorization.

| Linkage field | Value |
| --- | --- |
| Previous tested commit | `4b86535edd1ab49f658f64d6d65ba7332925d967` |
| **Exact tested correction commit** | `0cb1818f4f9776ee24d38a1d30ff340d926ab9e4` |
| Source comparison | https://github.com/abhay-rabaniyos/project-26-crm-migration/compare/4b86535edd1ab49f658f64d6d65ba7332925d967...0cb1818f4f9776ee24d38a1d30ff340d926ab9e4 |
| New migration | `backend/app/db/migrations/0004_mapping_submission_review_workflow.sql` |
| New endpoint | `POST /api/v1/projects/{project_id}/mapping-drafts/{draft_id}/submit` (author-only ANALYST) |
| Backend full suite | `docs/phase-evidence/P01/logs/pytest-p01-completion-full.log` — 97 passed, 1 warning, exit 0 |
| P00 regression | `docs/phase-evidence/P01/logs/pytest-p00-regression-final.log` — 33 passed, exit 0 |
| Frontend build | `docs/phase-evidence/P01/logs/frontend-build-p01-completion.log` — passed, exit 0 |
| Actual API restart | `docs/phase-evidence/P01/validation/P01_RESTART_VALIDATION.json`; clean 0001-0004, repeat SKIPPED, 10 tables / 77 constraints / 8 triggers, draft submitted before approval retained |
| Role workspace UI | 10 recaptured screenshots in `docs/phase-evidence/P01/ui/`; 9-step walkthrough PASS with UI submission and 0 JS console errors |
| Repomix | `docs/phase-evidence/P01/repomix/repomix-output.xml`; SHA-256 `07972d3130548b9316442316176df5a7415e55ba4eaf64d29533a6cb865571cb`; 507,423 bytes; 82 included of 191 tracked; `.env.example` security-excluded with separately reviewable placeholder SHA-256 `1343e443be690c1d30140a161a7a1ca4ef99a75903c8bd82fce5eb5204422da2` |
| Evidence manifest | `docs/phase-evidence/P01/P01_EVIDENCE_MANIFEST.csv`; 52 entries |
| Owner / reviewer | **PENDING** independent review; no owner acceptance claimed; P02 not authorized |

## Repository linkage — P02 connector contracts and snapshot acquisition

Prepared 2026-12-26 under the owner P02 authorization.

| Linkage field | Value |
| --- | --- |
| Approved P02 starting revision | `baed47914d3949c967bd693f8dd0393105b83cc9` |
| Exact P02 tested implementation commit | `d6c5e2ef674584df9b7bcd71161ba09e271be9df` |
| Source comparison | https://github.com/abhay-rabaniyos/project-26-crm-migration/compare/baed47914d3949c967bd693f8dd0393105b83cc9...d6c5e2ef674584df9b7bcd71161ba09e271be9df |
| Public application repository | `https://github.com/abhay-rabaniyos/project-26-crm-migration` |
| Public evidence repository | `https://github.com/abhay-rabaniyos/project-26-review-evidence` |
| New migration | `backend/app/db/migrations/0005_connector_snapshots.sql` |
| Schema after 0005 | 13 tables, 113 constraints, 13 triggers |
| Backend full suite | `docs/phase-evidence/P02/logs/pytest-p02-full.log` — 108 passed, 1 warning, exit 0 |
| P00 regression | `docs/phase-evidence/P02/logs/pytest-p00-regression.log` — 33 passed, exit 0 |
| Frontend build | `docs/phase-evidence/P02/logs/frontend-build-p02.log` — passed, exit 0 |
| Connector, restart and DB permission validation | `docs/phase-evidence/P02/validation/P02_CONNECTOR_VALIDATION.json` — 27/27 checks passed |
| Browser walkthrough | `docs/phase-evidence/P02/ui/P02_UI_WALKTHROUGH.json` — 6 steps PASS, 6 screenshots, 0 JS console errors |
| Repomix | `docs/phase-evidence/P02/repomix/repomix-output.xml`; SHA-256 `85844499d3886de27713892a185a84db63481afe4d69ff5427717d8b2843df40`; 734,913 bytes; 96 included of 225 tracked |
| Evidence manifest | `docs/phase-evidence/P02/P02_EVIDENCE_MANIFEST.csv`; `SHA256SUMS` |
| Completion report | `docs/phase-evidence/P02/P02_COMPLETION_REPORT.md` |
| Decisions and provenance | `docs/phase-evidence/P02/P02_DECISION_DISPOSITIONS_AND_PROVENANCE.md` |
| Validation results | `docs/phase-evidence/P02/validation/P02_VALIDATION_RESULTS.csv` |
| Gap register | `docs/gap-analysis/GAP_REGISTER.csv` (P02 rows) |
| Customer validation queue | `docs/Customer_Validation_Queue/P02_Business_Questions.md` |
| Owner / reviewer | **PENDING** independent owner review; P02 acceptance not claimed; no P03 work authorized |

## Repository linkage — P03 schema discovery and profiling

Prepared 2026-12-26 under the owner P03 authorization posted with the P02 closure review.

| Linkage field | Value |
| --- | --- |
| Approved P03 starting revision | `65f27c05f6998beaafeeaddf7993f632622d9e7c` |
| Exact P03 tested implementation commit | `89c4aecbb0934858039fb1c82a218e681d59d458` |
| Source comparison | https://github.com/abhay-rabaniyos/project-26-crm-migration/compare/65f27c05f6998beaafeeaddf7993f632622d9e7c...89c4aecbb0934858039fb1c82a218e681d59d458 |
| Public application repository | `https://github.com/abhay-rabaniyos/project-26-crm-migration` |
| Public evidence repository | `https://github.com/abhay-rabaniyos/project-26-review-evidence` |
| New migration | `backend/app/db/migrations/0006_p03_discovery_profiling.sql` |
| Schema after 0006 | 19 tables, 171 constraints, 23 triggers |
| Backend full suite | `docs/phase-evidence/P03/logs/pytest-p03-full.log` — 115 passed, 1 warning, exit 0 |
| P00 regression | `docs/phase-evidence/P03/logs/pytest-p00-regression.log` — 33 passed, exit 0 |
| Frontend build | `docs/phase-evidence/P03/logs/frontend-build-p03.log` — passed, exit 0 |
| Discovery, drift, masking and RF-P02-03 validation | `docs/phase-evidence/P03/validation/P03_DISCOVERY_VALIDATION.json` — 19/19 checks passed |
| Browser walkthrough | `docs/phase-evidence/P03/ui/P03_UI_WALKTHROUGH.json` — 5 steps PASS, 5 screenshots, 0 JS console errors |
| Repomix | `docs/phase-evidence/P03/repomix/repomix-output.xml`; SHA-256 `918643fa1512bc5dfcf2367d24aa4e680c5d132a170d3b123d947b2defe60830`; 951,630 bytes; 109 included of 253 tracked |
| Evidence manifest | `docs/phase-evidence/P03/P03_EVIDENCE_MANIFEST.csv`; `SHA256SUMS` |
| Completion report | `docs/phase-evidence/P03/P03_COMPLETION_REPORT.md` |
| Decisions and provenance | `docs/phase-evidence/P03/P03_DECISION_DISPOSITIONS_AND_PROVENANCE.md` |
| Validation results | `docs/phase-evidence/P03/validation/P03_VALIDATION_RESULTS.csv` |
| Gap register | `docs/gap-analysis/GAP_REGISTER.csv` (P03 rows; RF-P02-01..04 canonicalized) |
| Customer validation queue | `docs/Customer_Validation_Queue/P03_Business_Questions.md` |
| Owner / reviewer | **PENDING** independent owner review; P03 acceptance not claimed; no P04 work authorized |

## Repository linkage — P04 deterministic entity and field mapping

Prepared 2026-12-27 under the owner P04 authorization and updated for the
bounded correction submission (RF-P04-01..05).

| Linkage field | Value |
| --- | --- |
| Approved P04 starting revision | `19a937e2b994c489159e12dd30bcdacbdbf42081` |
| Initial P04 tested implementation commit | `fd42abd297ca93fde95bdac9809feef69f447a1d` |
| Initial P04 evidence revision | `9ec3f498a1bd2286f4ad6bf5c3addbc147b929b3` |
| Corrected P04 tested implementation commit | `a103d5bd8459ad6a776eff0d29c1fb254416452f` |
| Corrected evidence revision | This evidence commit (record the SHA after commit; do not invent) |
| Previous-to-corrected comparison | https://github.com/abhay-rabaniyos/project-26-crm-migration/compare/fd42abd297ca93fde95bdac9809feef69f447a1d...a103d5bd8459ad6a776eff0d29c1fb254416452f |
| Public application repository | `https://github.com/abhay-rabaniyos/project-26-crm-migration` |
| Separate evidence repository | None supplied; evidence is in the same repository under `docs/phase-evidence/P04/` |
| New migration (unchanged) | `backend/app/db/migrations/0007_p04_mapping.sql` |
| Schema after 0007 | 21 tables, 202 constraints, 26 triggers |
| Backend full suite | `docs/phase-evidence/P04/logs/pytest-p04-full.log` — 126 passed, 1 warning, exit 0 |
| P00 regression | `docs/phase-evidence/P04/logs/pytest-p00-regression.log` — 33 passed, exit 0 |
| Frontend build | `docs/phase-evidence/P04/logs/frontend-build-p04.log` — passed, exit 0 |
| Mapping engine, API, DB and restart validation | `docs/phase-evidence/P04/validation/P04_MAPPING_VALIDATION.json` — 21/21 checks passed |
| Browser walkthrough | `docs/phase-evidence/P04/ui/P04_UI_WALKTHROUGH.json` — 6 steps PASS, 6 screenshots, 0 JS page errors |
| Repomix | `docs/phase-evidence/P04/repomix/repomix-output.xml`; SHA-256 `2ee69eb1e1457b011cbe94c087e3d5a048c3d497a77981a30c17d7a2bfe1d3e8`; 1,126,037 bytes; 117 included of 330 tracked at corrected tested commit |
| Evidence manifest | `docs/phase-evidence/P04/P04_EVIDENCE_MANIFEST.csv`; `SHA256SUMS` |
| Final correction submission | `docs/phase-evidence/P04/P04_FINAL_SUBMISSION.md` |
| Independent-label authoring protocol | `docs/phase-evidence/P04/P04_INDEPENDENT_LABEL_PROTOCOL.md` (prepared, not executed) |
| Completion report | `docs/phase-evidence/P04/P04_COMPLETION_REPORT.md` |
| Decisions and provenance | `docs/phase-evidence/P04/P04_DECISION_DISPOSITIONS_AND_PROVENANCE.md` |
| Validation results | `docs/phase-evidence/P04/validation/P04_VALIDATION_RESULTS.csv` |
| Gap register | `docs/gap-analysis/GAP_REGISTER.csv` (P04 rows `GAP-P04-01`..`GAP-P04-12`; RF-P04-01..05 at `GAP-P04-08`..`GAP-P04-12` corrected and closed; P03 review findings RF-P03-01..03 carried OPEN) |
| Customer validation queue | `docs/Customer_Validation_Queue/P04_Business_Questions.md` |
| Golden labels | `PROVISIONAL_NOT_INDEPENDENT` — independent frozen labels remain OPEN (`GAP-P04-04`, `CQ-P04-01`); protocol prepared, not executed |
| P04 discussion URL / instructions repository SHA | **NOT_PROVIDED_PENDING** — local v1.0.1 checksums in `docs/phase-evidence/P04/source/instructions_sha256.txt` |
| Push status | Local commits only; publication status recorded in handoff message |
| Owner / reviewer | **PENDING** bounded correction review; P04 acceptance not claimed; independent evaluation nonblocking and pending; no P05 work started |
