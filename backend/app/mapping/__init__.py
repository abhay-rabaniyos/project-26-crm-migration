"""P04 deterministic entity and field mapping contracts.

Pure, versioned and deterministic. No LLM call, no destination access and no
raw row values are used: inputs are normalized schema metadata only.
"""

from app.mapping.engine import (
    ENGINE_VERSION,
    RULES_VERSION,
    SCORE_VERSION,
    apply_dispositions,
    build_mapping_artifact,
    compute_coverage,
    mapping_artifact_hash,
    validate_dispositions,
)

__all__ = [
    "ENGINE_VERSION",
    "RULES_VERSION",
    "SCORE_VERSION",
    "apply_dispositions",
    "build_mapping_artifact",
    "compute_coverage",
    "mapping_artifact_hash",
    "validate_dispositions",
]
