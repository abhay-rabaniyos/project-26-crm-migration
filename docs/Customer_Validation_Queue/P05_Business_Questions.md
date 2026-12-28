# P05 customer and owner questions

These questions are recorded, not answered. No customer policy is invented.
The stable fallback for every open item is: external provider disabled,
deterministic unresolved state retained, and no execution or destination write.

| ID | Question | Why it matters | Authorized fallback until answered | Status |
| --- | --- | --- | --- | --- |
| CQ-P05-01 | Is an external AI provider approved at all, and which provider, region, data-processing terms and model may receive schema metadata? | Sending metadata outside the environment needs explicit permission. | Provider disabled by default. Only the controlled synthetic provider and test doubles are used. | OPEN |
| CQ-P05-02 | Which metadata classes may be sent (entity and field labels, declared types, constraints, candidate IDs)? Are customer-specific field names considered confidential? | Minimized metadata is still customer-derived. | Metadata-only allowlist; no raw rows, IDs, credentials or free text. | OPEN |
| CQ-P05-03 | Who is authorized to approve a mapping version, what independence rule applies, and what reason text is required? | Maker-checker policy is a business decision. | REVIEWER grant, reviewer different from author, reason required, unresolved required fields block approval. | OPEN |
| CQ-P05-04 | How long must provider traces, suggestion decisions and approval history be retained and exported? | Audit retention is not defined in P05 scope. | Immutable append-only storage; no export route exists. | OPEN |
| CQ-P05-05 | Must an adopted suggestion be re-typed manually by the author, or may the system pre-fill a new draft version from an approved proposal? | Adoption currently requires an explicit new mapping version. | Manual re-edit only; suggestions never change the mapping. | OPEN |
| CQ-P05-06 | Does approval imply migration readiness for the customer? | Approval is not execution authority. | Approval is bound to one version and grants no execution or destination write. | OPEN |
