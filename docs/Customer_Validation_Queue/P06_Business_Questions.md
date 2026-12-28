# P06 customer and owner questions

These questions are recorded, not answered. No customer policy is invented.
The authorized fallback for every open item is: hold unresolved references,
block unsupported cycles, do not merge rows, and perform no execution or
destination write.

| ID | Question | Why it matters | Authorized fallback until answered | Status |
| --- | --- | --- | --- | --- |
| CQ-P06-01 | For each source object, which columns are the customer-approved business key and which alternate or natural keys may trigger ambiguity holds? | Competing natural keys hold rows; a customer may consider some keys non-authoritative. | Only declared registry keys and alternates are used; no implicit key is guessed; competing keys hold affected rows. | OPEN |
| CQ-P06-02 | Which circular reference strategies are approved for customer target schemas beyond nullable self-reference deferral? | Multi-entity cycles currently block the plan forever. | Default `REJECT`; only `DEFER_NULLABLE_SELF_REFERENCE` is accepted for a single-entity self-reference with a declared nullable target column. | OPEN |
| CQ-P06-03 | For an orphan child reference, may the customer choose reject, defer as a review exception, or corrective source action, and who resolves it? | Holding is safe but a business disposition may be required. | Hold the plan `BLOCKED_UNRESOLVED`, queue `ORPHAN_REFERENCE` with row evidence, and do not silently null or invent a parent. | OPEN |
| CQ-P06-04 | How should two source rows with the same business key be resolved: keep both rows held for review, or pick a customer rule? | Repeated keys resolve to one target identity while rows stay separate; selection is a business policy. | Keep every row as an immutable entry with a stable shared target identity; do not merge rows or auto-select a survivor. | OPEN |
| CQ-P06-05 | Which identity and dependency exception evidence must be retained and for how long? | Audit retention is not defined in P06 scope. | Immutable append-only registry, entry, plan and exception rows; no export route exists. | OPEN |
| CQ-P06-06 | Must registry and dependency plan creation remain API-only for analysts, or are UI creation forms required before customer use? | UI currently reads persisted evidence only. | Scoped API creation by ANALYST with active grant; reviewer and other grants read only; Dependencies screen shows evidence. | OPEN |
