# P08 customer and owner questions

These questions are recorded, not answered. No customer policy is invented.
Unknown or unresolved policy holds or blocks readiness; no destination write
and no migration execution is authorized.

| ID | Question | Why it matters | Authorized fallback until answered | Status |
| --- | --- | --- | --- | --- |
| CQ-P08-01 | What numeric precision, scale and rounding policy is approved for each destination numeric column? | P08 readiness must not treat imprecise decimal scenarios as qualified. | Hold or block affected numeric scenarios; retain GAP-P07-02; NONE approved for exact decimal policy. | OPEN |
| CQ-P08-02 | How are locale, date format and timezone interpretation determined for source values? | Simulation date/time conversion depends on customer conventions. | Parse declared ISO values only; hold ambiguous values; readiness blocks invalid rows. | OPEN |
| CQ-P08-03 | What are the approved null and default-value semantics for each destination field? | Defaults affect destination-shaped staging rows. | Apply only explicit configured defaults; null otherwise; no silent default invention. | OPEN |
| CQ-P08-04 | Which lookup definitions and enum mappings are customer-approved? | Lookup results change staged values and readiness. | Hold or block unresolved lookups; only explicitly configured mappings apply. | OPEN |
| CQ-P08-05 | Which source rows may be excluded, and who authorizes each exclusion? | Excluded rows must be explicit and accounted; no silent omission. | Require explicit exclusion reason; invalid rows without approved exclusion block readiness. | OPEN |
| CQ-P08-06 | Which destination-specific constraints and composite uniqueness rules must be validated? | Unsupported constraints may pass row validation. | Validate declared keys/FKs through P06 plan; hold/block unsupported constraints; GAP-P07-05 remains open. | OPEN |
| CQ-P08-07 | How long must simulation and export evidence, source values and transformed values be retained and who may view them? | P08 retains masked row evidence and export packages. | Synthetic development only; masked reviewer evidence; no real customer data or external exposure. | OPEN |
| CQ-P08-08 | What export package format, delivery channel, retention/purge and archival policy is approved? | P08 currently returns an API JSON evidence package with checksums. | API JSON evidence package only; no external distribution; no customer-data export. | OPEN |
| CQ-P08-09 | Who approves a READY_FOR_APPROVAL simulation package and must signoff be independent from the author and from mapping approval? | P08 uses independent REVIEWER signoff bound to exact package SHA. | Independent reviewer only; author cannot sign off; readiness and signoff never authorize execution. | OPEN |
