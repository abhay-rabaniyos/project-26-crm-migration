# P07 customer and owner questions

These questions are recorded, not answered. No customer policy is invented.
The authorized fallback for every open item is: hold uncertain cases,
retain explicit invalid-conversion evidence, and perform no destination write.

| ID | Question | Why it matters | Authorized fallback until answered | Status |
| --- | --- | --- | --- | --- |
| CQ-P07-01 | What numeric precision, scale and rounding policy are approved for each destination numeric column? | Decimal parsing currently uses floating-point values and rounding. | Hold unsupported numeric conversions; retain explicit invalid-conversion evidence. | OPEN |
| CQ-P07-02 | How are locale, date format and timezone interpretation determined for source values? | Date and timestamp conversion depends on customer conventions. | Use declared ISO parsing where supported; hold ambiguous values. | OPEN |
| CQ-P07-03 | What are the approved null and default-value semantics for each destination field? | Defaults are supplied through mapping configuration. | Only explicit configured defaults are applied; null otherwise. | OPEN |
| CQ-P07-04 | Which lookup definitions and enum value mappings are customer-approved? | Lookup definitions can be supplied independently of the mapping version. | Hold ambiguous or unconfigured lookups. | OPEN |
| CQ-P07-05 | Which source rows or records may be excluded, and who authorizes the exclusion? | Excluded rows require a reason. | Retain explicit exclusion reason and evidence; no silent omission. | OPEN |
| CQ-P07-06 | Which destination-specific constraints and composite uniqueness rules must be validated? | Composite uniqueness and exact precision are partially implemented. | Validate supported declared constraints; hold unsupported semantics. | OPEN |
| CQ-P07-07 | How long must transformation evidence, source values and transformed values be retained and exported? | Transformation artifacts retain field-level evidence. | Synthetic development only; masking and retention remain open. | OPEN |
```