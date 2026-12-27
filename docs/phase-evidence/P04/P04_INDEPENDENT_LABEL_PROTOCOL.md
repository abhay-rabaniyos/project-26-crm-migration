# P04 Independent Label Authoring Protocol

Status: **PREPARED — NOT EXECUTED**. Approved for preparation under DEC-07 /
GAP-P04-04. No independent golden labels exist yet. The existing
`backend/fixtures/p04/golden_labels.json` stays `PROVISIONAL_NOT_INDEPENDENT`
and is regression evidence only. This protocol does not invent reviewer
identity, approval, labels or results.

## 1. Purpose and scope

Define how independent expected mapping labels for V04-03 / R04-03 are authored,
reviewed, frozen and evaluated on synthetic CRM and academic datasets. The
protocol covers label authoring and freeze only. It does not approve a coverage
percentage. The zero wrong-auto-accept requirement is retained for frozen
release fixtures.

## 2. Roles

| Role | Responsibility |
| --- | --- |
| Protocol owner | Product owner keeps the approved protocol, label version and freeze record. |
| Fixture author | Developer prepares synthetic source and target schemas and the review packet. The developer does not author expected labels. |
| Independent reviewer | Person who did not write the mapping engine or fixture. Authors and approves expected labels. Identity recorded with name, role and date. |
| Freeze recorder | Records label version, SHA-256 manifest and freeze timestamp after independent approval. |

## 3. Fixtures

Two separate sets are required per domain (CRM and academic):

1. **Development fixtures** — may be used during engineering work. Labels here
   are not golden evidence.
2. **Held-out evaluation fixtures** — not used during engine tuning. Labels are
   frozen before scoring.

Each set uses synthetic data only. It must include explicit scenarios for:

- ambiguous or tied candidates (collision);
- incompatible destination types (for example text to date);
- missing source fields (unmapped);
- misleading aliases where an exact name exists elsewhere;
- entity evidence mismatch;
- approved alias matches and entity identifier references;
- explicit `DEFAULT`, `TRANSFORM` and `LOOKUP` dispositions where applicable.

Each fixture package records: domain, fixture set (development or held-out),
source object and column names, target object and column names, normalized
types, nullability, primary keys and the scenario tag per field.

## 4. Label format

Each expected label record has:

- `label_version` (for example `p04-labels-v1`);
- `domain` (`crm` or `academic`);
- `fixture_set` (`development` or `held_out`);
- `target_field`;
- `expected_source_field` or `null`;
- `expected_disposition` from the approved vocabulary (`AUTO_DIRECT`,
  `REVIEW_REQUIRED`, `UNMAPPED`, `IGNORE_WITH_REASON`, `DEFAULT`, `TRANSFORM`,
  `LOOKUP`);
- `scenario_tag`;
- `reviewer_note`.

A label is a pair `(source_field, target_field)` for auto-accept evaluation.
Required destination fields come from the frozen target schema, not from engine
output.

## 5. Authoring and conflict resolution

1. Fixture author supplies schema metadata and the scenario list without engine
   output.
2. Independent reviewer assigns expected labels from schema evidence and the
   approved rules only.
3. Any disagreement between reviewer and developer is recorded with both
   positions, the decision, the decider and the date. Unresolved disagreement
   keeps the field out of the frozen label set and marks it review-only.
4. Labels are approved by the independent reviewer. Developer approval never
   substitutes for independent approval.

## 6. Freeze record

Before a held-out set is scored, the freeze record must contain:

- label version, domain and fixture set;
- approved label file path;
- SHA-256 of each fixture and label file;
- list of files and SHA-256 in `P04_LABEL_FREEZE_MANIFEST.csv` (or equivalent);
- reviewer identity, approval date and freeze timestamp (UTC);
- conflict resolution log (including "none" when no conflict);
- explicit statement that labels were frozen before engine scoring.

After freeze, labels are immutable. A change creates a new label version and a
new freeze record.

## 7. Evaluation method and denominators

Metrics are computed by an evaluation helper independent of the mapping engine:

| Metric | Numerator | Denominator |
| --- | --- | --- |
| Required fields | number of declared required destination fields | — |
| Auto accepted | fields with disposition `AUTO_DIRECT` and valid candidate | — |
| Correct auto accept | auto-accepted pairs present in frozen labels | auto accepted |
| Wrong auto accept | auto-accepted pairs absent from frozen labels | auto accepted; also reported as absolute count (must be 0) |
| Precision | correct auto accept count | auto accepted count |
| Recall | correct proposed pairs (fields with a source candidate matching frozen labels) | frozen label pairs |
| Coverage | auto-accepted required fields | required fields |
| Manual review count | fields with disposition `REVIEW_REQUIRED` | — |

Each metric states its denominator in the result file. No automatic coverage
percentage is approved. Any coverage acceptance threshold needs a separate
owner decision. Development-set results stay regression evidence. Held-out
frozen-set results become V04-03 evidence only after freeze and independent
review.

## 8. Current state

| Item | State |
| --- | --- |
| Protocol | PREPARED |
| Dev and held-out synthetic fixtures | Not yet authored under this protocol |
| Independent reviewer named | NOT_PROVIDED |
| Frozen label version and manifest | NOT_RUN |
| Independent evaluation (V04-03) | NOT_RUN / BLOCKED |
| Provisional labels | Regression evidence only |
| Coverage threshold | Not approved |
| Zero wrong auto-accept for frozen release fixtures | Required |

Do not treat this document as evidence that labels exist, were reviewed or were
frozen.
