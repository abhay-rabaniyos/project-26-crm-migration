from datetime import datetime, timezone
from typing import Any, Literal, TypedDict
from uuid import uuid4

from langgraph.graph import END, START, StateGraph

from app.models.schemas import (
    AgentOutput,
    AuditRecord,
    ControlledLLMExplanation,
    ControlledLLMTrace,
    MappingRecommendation,
    MigrationRequest,
    MigrationResult,
    RoutingDecision,
    SchemaDefinition,
    SchemaProfile,
    TransformationStep,
    ValidationResults,
)
from app.services.llm_service import ControlledLLMService
from app.services.agents.decision_agent import decide
from app.services.agents.field_mapper import map_fields
from app.services.agents.schema_analyzer import analyze_schemas
from app.services.agents.transformation_planner import plan_transformations
from app.services.agents.validator import validate_mappings

AUDIT_LOG: list[AuditRecord] = []


class MigrationGraphState(TypedDict, total=False):
    request: MigrationRequest
    workflow_id: str
    source_schema: SchemaDefinition
    destination_schema: SchemaDefinition
    schema_profile: SchemaProfile
    mapping_candidates: list[MappingRecommendation]
    transformation_plan: list[TransformationStep]
    validation_results: ValidationResults
    agent_outputs: list[AgentOutput]
    final_recommendation: dict[str, Any]
    explanation: str
    audit_reference: str
    errors: list[str]
    triggered_rules: list[str]
    status: Literal["READY", "REVIEW_REQUIRED", "BLOCKED"]
    score: float
    summary: str
    graph_trace: list[str]
    audit_record: AuditRecord
    route: RoutingDecision
    llm_trace: ControlledLLMTrace
    llm_explanation: ControlledLLMExplanation


def _trace_node(state: MigrationGraphState, node_name: str) -> list[str]:
    return [*state.get("graph_trace", []), node_name]


def _append_agent_output(
    state: MigrationGraphState, output: AgentOutput
) -> list[AgentOutput]:
    return [*state.get("agent_outputs", []), output]


def _build_context(state: MigrationGraphState) -> dict[str, Any]:
    request = state["request"]
    return {
        "workflow_id": str(uuid4()),
        "source_schema": request.source_schema,
        "destination_schema": request.destination_schema,
        "agent_outputs": [],
        "errors": [],
        "graph_trace": ["context_builder"],
    }


def _analyze_schema(state: MigrationGraphState) -> dict[str, Any]:
    request = state["request"]
    profile = analyze_schemas(request)
    source_field_count = sum(len(table.columns) for table in request.source_schema.tables)
    destination_field_count = sum(
        len(table.columns) for table in request.destination_schema.tables
    )
    sample_row_count = sum(len(rows) for rows in request.sample_rows.values())
    output = AgentOutput(
        agent="Schema Analyzer Agent",
        summary=(
            f"Profiled {profile.source_field_count} source fields "
            f"across {profile.source_table_count} tables."
        ),
        evidence_count=len(profile.fields),
        details=[
            (
                f"Source schema '{request.source_schema.name}': "
                f"{profile.source_table_count} tables, "
                f"{profile.source_field_count} fields, "
                f"{profile.source_relationship_count} declared relationships."
            ),
            (
                f"Destination schema '{request.destination_schema.name}': "
                f"{profile.destination_table_count} tables, "
                f"{profile.destination_field_count} fields, "
                f"{profile.destination_relationship_count} declared relationships."
            ),
            (
                "Sample profiling found values for "
                f"{sum(field.sample_count > 0 for field in profile.fields)} "
                "source fields."
            ),
        ],
        responsibility=(
            "Profiles source and destination fields, types, constraints, relationships, "
            "and supplied source sample values."
        ),
        input_summary=[
            f"source_schema: {len(request.source_schema.tables)} tables, {source_field_count} fields.",
            f"destination_schema: {len(request.destination_schema.tables)} tables, {destination_field_count} fields.",
            f"sample_rows: {sample_row_count} rows across {len(request.sample_rows)} tables.",
        ],
        context_updates=["schema_profile", "agent_outputs"],
        output_artifact="schema_profile",
    )
    return {
        "schema_profile": profile,
        "agent_outputs": _append_agent_output(state, output),
        "graph_trace": _trace_node(state, "schema_analyzer"),
    }


def _map_fields(state: MigrationGraphState) -> dict[str, Any]:
    request = state["request"]
    candidates = map_fields(request)
    source_field_count = sum(len(table.columns) for table in request.source_schema.tables)
    destination_field_count = sum(
        len(table.columns) for table in request.destination_schema.tables
    )
    output = AgentOutput(
        agent="Field Mapping Agent",
        summary=f"Evaluated {len(candidates)} destination field mappings.",
        evidence_count=sum(bool(mapping.evidence) for mapping in candidates),
        details=[
            (
                f"{mapping.source_field or 'No source field'} → {mapping.target_field}: "
                f"{mapping.status} ({mapping.confidence:.0%} confidence). "
                f"{' '.join(mapping.evidence)}"
            )
            for mapping in candidates
        ],
        responsibility=(
            "Matches candidate source and target fields by normalized name and configured "
            "aliases, then assigns deterministic mapping status and confidence."
        ),
        input_summary=[
            f"source_schema + destination_schema: {source_field_count} source fields and {destination_field_count} target fields.",
            f"aliases: {len(request.aliases)} configured target field(s).",
        ],
        context_updates=["mapping_candidates", "agent_outputs"],
        output_artifact="mapping_candidates",
    )
    return {
        "mapping_candidates": candidates,
        "agent_outputs": _append_agent_output(state, output),
        "graph_trace": _trace_node(state, "field_mapper"),
    }


def _plan_transformations(state: MigrationGraphState) -> dict[str, Any]:
    request = state["request"]
    mappings = state["mapping_candidates"]
    plan = plan_transformations(request, mappings)
    source_field_count = sum(len(table.columns) for table in request.source_schema.tables)
    destination_field_count = sum(
        len(table.columns) for table in request.destination_schema.tables
    )
    sample_row_count = sum(len(rows) for rows in request.sample_rows.values())
    output = AgentOutput(
        agent="Transformation Agent",
        summary=f"Prepared {len(plan)} explicit transformation steps.",
        evidence_count=len(plan),
        details=[
            (
                f"{step.operation}: {step.source_field or 'configured destination default'} "
                f"→ {step.target_field}. {step.reason}"
                + (
                    f" Sample values: {', '.join(map(str, step.sample_evidence))}."
                    if step.sample_evidence
                    else ""
                )
                + (
                    f" Expected sample output: {', '.join(map(str, step.sample_outputs))}."
                    if step.preview_available
                    else f" {step.preview_note}"
                    if step.preview_note
                    else ""
                )
            )
            for step in plan
        ]
        or ["No conversions, defaults, or normalizations were required by the configured rules."],
        responsibility=(
            "Plans deterministic conversions, configured defaults, and sample-evidenced "
            "normalizations, with previews only for supplied sample values."
        ),
        input_summary=[
            f"source_schema + destination_schema: {source_field_count} source fields and {destination_field_count} target fields.",
            f"mapping_candidates: {len(mappings)} target fields ({sum(mapping.status == 'TRANSFORM' for mapping in mappings)} conversions and {sum(mapping.status == 'DEFAULT' for mapping in mappings)} defaults).",
            f"sample_rows: {sample_row_count} rows available for transformation previews.",
        ],
        context_updates=["transformation_plan", "agent_outputs"],
        output_artifact="transformation_plan",
    )
    return {
        "transformation_plan": plan,
        "agent_outputs": _append_agent_output(state, output),
        "graph_trace": _trace_node(state, "transformation_planner"),
    }


def _validate_mappings(state: MigrationGraphState) -> dict[str, Any]:
    request = state["request"]
    mappings = state["mapping_candidates"]
    plan = state["transformation_plan"]
    validation = validate_mappings(request, mappings, plan)
    output = AgentOutput(
        agent="Validation Agent",
        summary=(
            f"Required coverage {validation.required_coverage:.0%}; "
            f"{len(validation.issues)} validation issue(s)."
        ),
        evidence_count=len(validation.issues),
        details=[
            (
                f"Required fields: {validation.required_targets_covered} "
                f"of {validation.required_targets} covered."
            ),
            (
                "Destination relationships: "
                f"{validation.relationship_count - validation.relationship_conflicts} "
                f"of {validation.relationship_count} verified."
            ),
            *[
                f"{issue.severity.upper()} — {issue.message}"
                for issue in validation.issues
            ],
        ]
        if validation.issues
        else [
            f"All {validation.required_targets} required target fields are covered.",
            (
                f"All {validation.relationship_count} destination relationships "
                "were verified against source metadata."
            ),
        ],
        responsibility=(
            "Checks required target coverage, sample conversion results, and destination "
            "relationship preservation against source metadata."
        ),
        input_summary=[
            f"mapping_candidates: {len(mappings)} target field mappings.",
            f"transformation_plan: {len(plan)} planned step(s).",
            f"destination constraints: {validation.required_targets} required fields and {validation.relationship_count} relationships.",
        ],
        context_updates=["validation_results", "agent_outputs"],
        output_artifact="validation_results",
    )
    return {
        "validation_results": validation,
        "agent_outputs": _append_agent_output(state, output),
        "graph_trace": _trace_node(state, "validator"),
    }


def _decide_migration(state: MigrationGraphState) -> dict[str, Any]:
    mappings = state["mapping_candidates"]
    validation = state["validation_results"]
    status, score, summary, rules = decide(mappings, validation)
    recommendation = {"status": status, "score": score, "summary": summary}
    conversion_failures = [
        issue
        for issue in validation.issues
        if issue.code == "SAMPLE_CONVERSION_FAILED"
    ]
    blocking_conversion_failures = [
        issue for issue in conversion_failures if issue.severity == "error"
    ]
    if validation.required_coverage < 1:
        decision_reason = (
            "Blocked because sample conversion failed for required target field(s): "
            + ", ".join(
                issue.target_fields[0]
                for issue in blocking_conversion_failures
                if issue.target_fields
            )
            + ". Correct the source values before migration."
            if blocking_conversion_failures
            else "Blocked because at least one required target field has no safe mapping or default."
        )
    elif conversion_failures:
        decision_reason = (
            "Human review is required because sample conversion failed for optional target "
            "field(s): "
            + ", ".join(
                issue.target_fields[0]
                for issue in conversion_failures
                if issue.target_fields
            )
            + ". Confirm or correct those source values."
        )
    elif status == "REVIEW_REQUIRED":
        decision_reason = (
            "Human review is required because a relationship is not verified or a field "
            "mapping is ambiguous/unsafe."
        )
    else:
        decision_reason = (
            "No required-field gaps, unresolved relationships, or unsafe mappings were found."
        )
    output = AgentOutput(
        agent="Migration Decision Agent",
        summary=f"{status}: {summary}",
        evidence_count=len(mappings) + len(validation.issues),
        details=[
            decision_reason,
            (
                f"Decision inputs: {validation.required_targets_covered}/"
                f"{validation.required_targets} required fields covered; "
                f"{validation.relationship_conflicts} relationship conflict(s); "
                f"{sum(issue.code == 'SAMPLE_CONVERSION_FAILED' for issue in validation.issues)} "
                "sample conversion failure(s); "
                f"{sum(mapping.status == 'REVIEW' for mapping in mappings)} "
                "field mapping(s) marked for review."
            ),
            f"Overall mapping confidence: {score:.0%}.",
        ],
        responsibility=(
            "Applies deterministic decision precedence to mapping and validation results, "
            "then returns a migration recommendation and average mapping confidence."
        ),
        input_summary=[
            f"mapping_candidates: {len(mappings)} target fields.",
            f"validation_results: {validation.required_targets_covered}/{validation.required_targets} required fields covered; {validation.relationship_conflicts} relationship conflict(s); {len(validation.issues)} issue(s).",
        ],
        context_updates=["final_recommendation", "agent_outputs"],
        output_artifact="final_recommendation",
    )
    return {
        "status": status,
        "score": score,
        "summary": summary,
        "triggered_rules": rules,
        "final_recommendation": recommendation,
        "agent_outputs": _append_agent_output(state, output),
        "graph_trace": _trace_node(state, "decision_agent"),
    }


def _select_migration_route(
    state: MigrationGraphState,
) -> Literal["ready_continue", "human_review", "blocked_resolution"]:
    status = state["status"]
    if status == "READY":
        return "ready_continue"
    if status == "REVIEW_REQUIRED":
        return "human_review"
    if status == "BLOCKED":
        return "blocked_resolution"
    raise ValueError(f"Unsupported migration status for routing: {status}")


def _record_route(
    state: MigrationGraphState,
    route_name: Literal[
        "READY_CONTINUE",
        "HUMAN_REVIEW",
        "REQUIRED_FIELD_RESOLUTION",
    ],
    condition_name: Literal["READY", "REVIEW_REQUIRED", "BLOCKED"],
    destination_node: str,
    outcome: str,
) -> dict[str, Any]:
    validation = state["validation_results"]
    route = RoutingDecision(
        route_name=route_name,
        condition_name=condition_name,
        state_fields=["status"],
        deterministic_test=f'status == "{condition_name}"',
        destination_node=destination_node,
        outcome=outcome,
        evidence=[
            f"Decision status: {state['status']}.",
            (
                f"Required-field coverage: "
                f"{validation.required_targets_covered}/{validation.required_targets}."
            ),
            f"Validation issues: {len(validation.issues)}.",
        ],
    )
    return {
        "route": route,
        "graph_trace": _trace_node(state, destination_node),
    }


def _ready_continue(state: MigrationGraphState) -> dict[str, Any]:
    return _record_route(
        state,
        route_name="READY_CONTINUE",
        condition_name="READY",
        destination_node="ready_continue",
        outcome="Proceed with the deterministic mapping recommendation after transformation review.",
    )


def _human_review(state: MigrationGraphState) -> dict[str, Any]:
    return _record_route(
        state,
        route_name="HUMAN_REVIEW",
        condition_name="REVIEW_REQUIRED",
        destination_node="human_review",
        outcome="Keep the mappings advisory and require human review before migration.",
    )


def _blocked_resolution(state: MigrationGraphState) -> dict[str, Any]:
    return _record_route(
        state,
        route_name="REQUIRED_FIELD_RESOLUTION",
        condition_name="BLOCKED",
        destination_node="blocked_resolution",
        outcome="Do not proceed; resolve required-field or required-conversion failures first.",
    )


def get_llm_service() -> ControlledLLMService:
    return ControlledLLMService()


def _controlled_llm(state: MigrationGraphState) -> dict[str, Any]:
    mappings = state["mapping_candidates"]
    validation = state["validation_results"]
    evidence = {
        "status": state["status"],
        "score": f"{state['score']:.0%}",
        "required_coverage": f"{validation.required_coverage:.0%}",
        "relationship_conflicts": validation.relationship_conflicts,
        "route_name": state["route"].route_name,
        "mapping_counts": {
            "direct": sum(item.status == "DIRECT_MAP" for item in mappings),
            "transform": sum(item.status == "TRANSFORM" for item in mappings),
            "default": sum(item.status == "DEFAULT" for item in mappings),
            "review": sum(item.status == "REVIEW" for item in mappings),
            "unmapped": sum(item.status == "UNMAPPED" for item in mappings),
        },
        "validation_issue_codes": [issue.code for issue in validation.issues],
    }
    llm_output, llm_trace = get_llm_service().enhance(evidence)
    explanation = ControlledLLMExplanation(
        summary=llm_output.summary,
        reasons=llm_output.reasons,
        confidence_note=llm_output.confidence_note,
    )
    trace = ControlledLLMTrace(
        llm_used=llm_trace.llm_used,
        provider=llm_trace.provider,
        model=llm_trace.model,
        status=llm_trace.status,
        fallback_used=llm_trace.fallback_used,
        validation_status=llm_trace.validation_status,
    )
    return {
        "llm_explanation": explanation,
        "llm_trace": trace,
        "graph_trace": _trace_node(state, "controlled_llm"),
    }


def _explain_and_audit(state: MigrationGraphState) -> dict[str, Any]:
    mappings = state["mapping_candidates"]
    validation = state["validation_results"]
    status = state["status"]
    score = state["score"]
    summary = state["summary"]
    request = state["request"]
    route = state["route"]
    graph_trace = _trace_node(state, "explanation_audit")
    explanation = (
        f"{summary} The deterministic workflow evaluated {len(mappings)} "
        f"target fields: {sum(item.status == 'DIRECT_MAP' for item in mappings)} "
        f"direct, {sum(item.status == 'TRANSFORM' for item in mappings)} "
        f"requiring transformation, {sum(item.status == 'DEFAULT' for item in mappings)} "
        f"using defaults, {sum(item.status == 'REVIEW' for item in mappings)} "
        f"for review, and {sum(item.status == 'UNMAPPED' for item in mappings)} "
        f"optional unmapped. Required-field coverage is "
        f"{validation.required_coverage:.0%}; "
        f"{validation.relationship_conflicts} destination relationship(s) "
        "could not be verified against source metadata."
    )
    conversion_failures = [
        issue
        for issue in validation.issues
        if issue.code == "SAMPLE_CONVERSION_FAILED"
    ]
    if conversion_failures:
        explanation += " Sample conversion findings: " + " ".join(
            issue.message for issue in conversion_failures
        )
    explanation += (
        f" Selected route: {route.route_name}. "
        f"Condition {route.condition_name} matched because "
        f"{route.deterministic_test}. "
        f"Destination: {route.destination_node}. {route.outcome}"
    )
    llm_explanation = state["llm_explanation"]
    llm_trace = state["llm_trace"]
    explanation += (
        f" Controlled LLM enhancement: {llm_explanation.summary} "
        + " ".join(llm_explanation.reasons)
        + f" {llm_explanation.confidence_note} "
        + (
            "This is a validated LLM presentation of the deterministic evidence."
            if llm_trace.llm_used
            else "This presentation used the deterministic fallback; no LLM facts were added."
        )
    )
    executed_at = datetime.now(timezone.utc).isoformat()
    audit = AuditRecord(
        audit_reference=f"AUD-{uuid4().hex[:12].upper()}",
        workflow_id=state["workflow_id"],
        executed_at=executed_at,
        agent_sequence=[output.agent for output in state["agent_outputs"]],
        agent_outputs=state["agent_outputs"],
        triggered_rules=state["triggered_rules"],
        final_status=status,
        final_recommendation=state["final_recommendation"],
        source_schema_name=request.source_schema.name,
        destination_schema_name=request.destination_schema.name,
        mapping_count=len(mappings),
        mappings=mappings,
        transformation_plan=state["transformation_plan"],
        schema_profile=state["schema_profile"],
        validation=validation,
        explanation=explanation,
        errors=state["errors"],
        graph_trace=graph_trace,
        route=route,
        llm_trace=state["llm_trace"],
        llm_explanation=state["llm_explanation"],
    )
    return {
        "explanation": explanation,
        "audit_reference": audit.audit_reference,
        "audit_record": audit,
        "graph_trace": graph_trace,
    }


def build_migration_graph():
    graph = StateGraph(MigrationGraphState)
    graph.add_node("context_builder", _build_context)
    graph.add_node("schema_analyzer", _analyze_schema)
    graph.add_node("field_mapper", _map_fields)
    graph.add_node("transformation_planner", _plan_transformations)
    graph.add_node("validator", _validate_mappings)
    graph.add_node("decision_agent", _decide_migration)
    graph.add_node("ready_continue", _ready_continue)
    graph.add_node("human_review", _human_review)
    graph.add_node("blocked_resolution", _blocked_resolution)
    graph.add_node("controlled_llm", _controlled_llm)
    graph.add_node("explanation_audit", _explain_and_audit)

    graph.add_edge(START, "context_builder")
    graph.add_edge("context_builder", "schema_analyzer")
    graph.add_edge("schema_analyzer", "field_mapper")
    graph.add_edge("field_mapper", "transformation_planner")
    graph.add_edge("transformation_planner", "validator")
    graph.add_edge("validator", "decision_agent")
    graph.add_conditional_edges(
        "decision_agent",
        _select_migration_route,
        {
            "ready_continue": "ready_continue",
            "human_review": "human_review",
            "blocked_resolution": "blocked_resolution",
        },
    )
    graph.add_edge("ready_continue", "controlled_llm")
    graph.add_edge("human_review", "controlled_llm")
    graph.add_edge("blocked_resolution", "controlled_llm")
    graph.add_edge("controlled_llm", "explanation_audit")
    graph.add_edge("explanation_audit", END)
    return graph.compile()


migration_graph = build_migration_graph()


def run_migration(
    request: MigrationRequest,
    *,
    record_legacy_audit: bool = True,
) -> MigrationResult:
    """Run the accepted deterministic five-agent workflow.

    record_legacy_audit keeps the inherited in-memory AUDIT_LOG side effect for
    the explicitly enabled development-only synthetic demo. Enterprise callers
    pass False so enterprise workflow information never enters the legacy
    audit list.
    """
    state = migration_graph.invoke({"request": request})
    audit = state["audit_record"]
    if record_legacy_audit:
        AUDIT_LOG.insert(0, audit)
        del AUDIT_LOG[100:]

    return MigrationResult(
        workflow_id=state["workflow_id"],
        status=state["status"],
        score=state["score"],
        summary=state["summary"],
        mappings=state["mapping_candidates"],
        transformation_plan=state["transformation_plan"],
        validation=state["validation_results"],
        schema_profile=state["schema_profile"],
        agent_outputs=state["agent_outputs"],
        agent_sequence=audit.agent_sequence,
        triggered_rules=state["triggered_rules"],
        explanation=state["explanation"],
        audit_reference=state["audit_reference"],
        errors=state["errors"],
        graph_trace=state["graph_trace"],
        route=state["route"],
        llm_trace=state["llm_trace"],
        llm_explanation=state["llm_explanation"],
    )
