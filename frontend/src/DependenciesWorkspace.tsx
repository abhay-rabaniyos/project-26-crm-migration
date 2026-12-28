import { useCallback, useEffect, useState } from 'react';
import {
  ApiRequestError,
  IdentityException,
  IdentityKeyPart,
  IdentityRegistry,
  IdentityRegistryDetail,
  RelationshipPlan,
  getIdentityRegistry,
  getRelationshipPlan,
  listIdentityExceptions,
  listIdentityRegistries,
  listRelationshipPlans,
} from './projectApi';

type Props = {
  subject: string;
  projectId: string;
  canManage: boolean;
  projectActive: boolean;
};

function messageOf(cause: unknown): string {
  if (cause instanceof ApiRequestError) {
    return cause.correlationId
      ? `${cause.message} (${cause.code}; correlation ${cause.correlationId})`
      : `${cause.message} (${cause.code})`;
  }
  return cause instanceof Error ? cause.message : 'Unexpected error.';
}

function shortHash(value: string | null | undefined): string {
  if (!value) return '—';
  return value.length > 18 ? `${value.slice(0, 12)}…${value.slice(-6)}` : value;
}

function formatDate(value: string): string {
  return new Date(value).toLocaleString();
}

function formatParts(parts: IdentityKeyPart[] | null | undefined): string {
  if (!parts || parts.length === 0) return '—';
  return parts
    .map((part) => `${part.column ?? part.source_column ?? part.target_column ?? 'value'}:${part.type}=${part.value ?? ''}`)
    .join(' · ');
}

function DependenciesWorkspace({ subject, projectId, canManage, projectActive }: Props) {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [registries, setRegistries] = useState<IdentityRegistry[]>([]);
  const [plans, setPlans] = useState<RelationshipPlan[]>([]);
  const [exceptions, setExceptions] = useState<IdentityException[]>([]);
  const [selectedRegistryId, setSelectedRegistryId] = useState('');
  const [registryDetail, setRegistryDetail] = useState<IdentityRegistryDetail | null>(null);
  const [selectedPlanId, setSelectedPlanId] = useState('');
  const [plan, setPlan] = useState<RelationshipPlan | null>(null);
  const [busy, setBusy] = useState('');

  const writable = canManage && projectActive;

  const refresh = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [registryList, planList, exceptionList] = await Promise.all([
        listIdentityRegistries(subject, projectId),
        listRelationshipPlans(subject, projectId),
        listIdentityExceptions(subject, projectId),
      ]);
      setRegistries(registryList.items);
      setPlans(planList.items);
      setExceptions(exceptionList.items);
      setSelectedRegistryId((current) =>
        current && registryList.items.some((item) => item.id === current)
          ? current
          : registryList.items[0]?.id ?? '',
      );
      setSelectedPlanId((current) =>
        current && planList.items.some((item) => item.id === current)
          ? current
          : planList.items[0]?.id ?? '',
      );
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setLoading(false);
    }
  }, [subject, projectId]);

  useEffect(() => {
    setRegistryDetail(null);
    setPlan(null);
    void refresh();
  }, [refresh]);

  useEffect(() => {
    let cancelled = false;
    if (!selectedRegistryId) {
      setRegistryDetail(null);
      return;
    }
    setBusy('registry');
    getIdentityRegistry(subject, projectId, selectedRegistryId)
      .then((detail) => {
        if (!cancelled) setRegistryDetail(detail);
      })
      .catch((cause) => {
        if (!cancelled) setError(messageOf(cause));
      })
      .finally(() => {
        if (!cancelled) setBusy('');
      });
    return () => {
      cancelled = true;
    };
  }, [subject, projectId, selectedRegistryId]);

  useEffect(() => {
    let cancelled = false;
    if (!selectedPlanId) {
      setPlan(null);
      return;
    }
    setBusy('plan');
    getRelationshipPlan(subject, projectId, selectedPlanId)
      .then((detail) => {
        if (!cancelled) setPlan(detail);
      })
      .catch((cause) => {
        if (!cancelled) setError(messageOf(cause));
      })
      .finally(() => {
        if (!cancelled) setBusy('');
      });
    return () => {
      cancelled = true;
    };
  }, [subject, projectId, selectedPlanId]);

  const artifact = plan?.artifact ?? null;
  const summary = plan?.summary ?? null;

  return (
    <div className="p01-stack" data-testid="dependencies-workspace">
      <section className="p01-card">
        <div className="p01-card-heading">
          <div>
            <span className="eyebrow">P06 IDENTITY AND DEPENDENCY INTELLIGENCE</span>
            <h2>Dependency explorer, identity exception queue and ordered plan</h2>
          </div>
          <span className="p01-muted">
            Declared keys and declared relationships only · No guessed foreign keys · No automatic merge · No destination write
          </span>
        </div>
        <p className="p01-copy">
          Source keys are namespaced by tenant, project, source connection, snapshot and entity.
          Repeated keys resolve to one target identity without merging rows. Orphans, competing
          natural keys and unsupported cycles stay explicit in the exception queue. Cycle deferral
          applies only to an explicitly validated nullable self-reference strategy.
        </p>
        {writable ? (
          <p className="p01-muted" data-testid="dependency-analyst-note">
            Analyst view: create identity registries and relationship plans through the scoped API.
            This screen shows the persisted project evidence.
          </p>
        ) : (
          <p className="p01-muted" data-testid="dependency-readonly-note">
            Read-only view. Only an ANALYST with an active project grant can create identity
            registries or dependency plans.
          </p>
        )}
      </section>

      {error && (
        <div className="error-banner" role="alert" data-testid="dependency-error">
          <strong>Dependency action failed.</strong> {error}
        </div>
      )}

      {loading && registries.length === 0 && plans.length === 0 ? (
        <div className="p01-state" data-testid="dependency-loading">
          Loading dependency evidence…
        </div>
      ) : registries.length === 0 && plans.length === 0 ? (
        <section className="p01-card">
          <div className="empty-inline" data-testid="dependency-empty">
            No identity registry or relationship plan exists for this project yet. Create a source
            snapshot with retained rows, then build an identity registry and a dependency plan.
          </div>
        </section>
      ) : (
        <>
          <section className="p01-card" data-testid="dependency-registries">
            <div className="p01-card-heading">
              <div>
                <span className="eyebrow">IDENTITY REGISTRIES</span>
                <h2>Scoped source identity and target-key evidence</h2>
              </div>
              <span className="p01-muted">{registries.length} registry version(s)</span>
            </div>
            {registries.length === 0 ? (
              <div className="empty-inline">No identity registry exists for this project.</div>
            ) : (
              <>
                <div className="p01-action-row">
                  <label className="p01-field">
                    <span className="field-label">Identity registry</span>
                    <select
                      data-testid="identity-registry-select"
                      className="select-input"
                      value={selectedRegistryId}
                      onChange={(event) => setSelectedRegistryId(event.target.value)}
                    >
                      {registries.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.source_object} → {item.target_entity} · {item.summary.resolved} resolved ·{' '}
                          {item.summary.held} held · {shortHash(item.artifact_sha256)}
                        </option>
                      ))}
                    </select>
                  </label>
                  {registryDetail && (
                    <span className="p01-muted" data-testid="identity-registry-summary">
                      Rows <strong>{registryDetail.summary.rows}</strong> · Resolved{' '}
                      <strong>{registryDetail.summary.resolved}</strong> · Held{' '}
                      <strong>{registryDetail.summary.held}</strong> · Repeated keys{' '}
                      <strong>{registryDetail.summary.repeated_key_count}</strong> · Distinct target
                      identities <strong>{registryDetail.summary.distinct_target_identities}</strong>
                    </span>
                  )}
                </div>
                {registryDetail && (
                  <>
                    <div className="p01-hash-line">
                      <span>Namespace</span>
                      <code data-testid="identity-registry-namespace">{registryDetail.entries[0]?.namespace_key ?? '—'}</code>
                    </div>
                    <div className="p01-hash-line">
                      <span>Engine</span>
                      <code>{registryDetail.engine_version}</code>
                      <span>Artifact</span>
                      <code data-testid="identity-registry-hash">{registryDetail.artifact_sha256}</code>
                    </div>
                    <div className="p01-meta-row">
                      <span>
                        Key definition:{' '}
                        <strong>
                          {registryDetail.key_definition
                            .map((part) => `${part.source_column}→${part.target_column}:${part.type}`)
                            .join(', ')}
                        </strong>
                      </span>
                      <span>
                        Automatic merge:{' '}
                        <strong>{String(registryDetail.no_automatic_merge)}</strong>
                      </span>
                    </div>
                    <div className="discovery-table-scroll">
                      <table className="p01-preview-table" data-testid="identity-registry-entries">
                        <thead>
                          <tr>
                            <th>Row</th>
                            <th>Source key (canonical typed)</th>
                            <th>Target key (canonical typed)</th>
                            <th>Target identity key</th>
                            <th>Status</th>
                            <th>Exception</th>
                          </tr>
                        </thead>
                        <tbody>
                          {registryDetail.entries.map((entry) => (
                            <tr key={entry.id} data-testid={`identity-entry-${entry.source_row_index}`}>
                              <td>{entry.source_row_index}</td>
                              <td>
                                <code>{formatParts(entry.source_key_parts)}</code>
                              </td>
                              <td>
                                <code>{formatParts(entry.target_key_parts)}</code>
                              </td>
                              <td>
                                <code>{shortHash(entry.target_identity_key)}</code>
                              </td>
                              <td>
                                <span
                                  className={`status-pill ${
                                    entry.status === 'RESOLVED' ? 'active' : 'review-required'
                                  }`}
                                >
                                  {entry.status}
                                </span>
                              </td>
                              <td>{entry.exception_type ?? '—'}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </>
                )}
              </>
            )}
          </section>

          <section className="p01-card" data-testid="dependency-explorer">
            <div className="p01-card-heading">
              <div>
                <span className="eyebrow">DEPENDENCY EXPLORER</span>
                <h2>Deterministic parent-before-child ordered plan</h2>
              </div>
              <span className="p01-muted">{plans.length} plan version(s)</span>
            </div>
            {plans.length === 0 ? (
              <div className="empty-inline">No relationship plan exists for this project.</div>
            ) : (
              <>
                <div className="p01-action-row">
                  <label className="p01-field">
                    <span className="field-label">Relationship plan</span>
                    <select
                      data-testid="dependency-plan-select"
                      className="select-input"
                      value={selectedPlanId}
                      onChange={(event) => setSelectedPlanId(event.target.value)}
                    >
                      {plans.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.status} · {item.cycle_strategy} · {formatDate(item.created_at)} ·{' '}
                          {shortHash(item.artifact_sha256)}
                        </option>
                      ))}
                    </select>
                  </label>
                  {plan && (
                    <span
                      className={`status-pill ${
                        plan.status === 'ORDERED_PLAN_READY' ? 'active' : 'review-required'
                      }`}
                      data-testid="dependency-status"
                    >
                      {plan.status}
                    </span>
                  )}
                  {plan && (
                    <span className="p01-muted">
                      Planner <strong>{plan.planner_version}</strong> · Strategy{' '}
                      <strong>{plan.cycle_strategy}</strong> · Artifact{' '}
                      <code data-testid="dependency-plan-hash">{plan.artifact_sha256}</code>
                    </span>
                  )}
                  {busy === 'plan' && <span className="p01-muted">Loading plan evidence…</span>}
                </div>

                {plan && artifact && summary && (
                  <>
                    <div className="p01-meta-row">
                      <span>
                        Entities: <strong>{summary.entity_count}</strong>
                      </span>
                      <span>
                        Declared relationships: <strong>{summary.edge_count}</strong>
                      </span>
                      <span>
                        Resolved relations: <strong>{summary.relation_resolved_count}</strong>
                      </span>
                      <span>
                        Orphans: <strong data-testid="dependency-orphan-count">{summary.orphan_count}</strong>
                      </span>
                      <span>
                        Exceptions: <strong data-testid="dependency-exception-count">{summary.exception_count}</strong>
                      </span>
                      <span>
                        Deferred cycles: <strong>{summary.deferred_cycle_count}</strong>
                      </span>
                      <span>
                        Blocked cycles: <strong>{summary.blocked_cycle_count}</strong>
                      </span>
                    </div>
                    <div className="p01-hash-line">
                      <span>Mapping artifact</span>
                      <code>{artifact.mapping_artifact_sha256}</code>
                      <span>Target schema</span>
                      <code>{artifact.target_schema_hash}</code>
                    </div>

                    <h3>Ordered entities (parents before children)</h3>
                    <ol className="p01-ordered-list" data-testid="dependency-ordered-entities">
                      {artifact.ordered_entities.map((entity, index) => (
                        <li key={entity} data-testid={`ordered-entity-${index}`}>
                          <strong>{entity}</strong>
                        </li>
                      ))}
                    </ol>
                    {artifact.unordered_entities.length > 0 && (
                      <div className="p01-info-note" data-testid="dependency-unordered">
                        <strong>Unordered / blocked entities:</strong>{' '}
                        {artifact.unordered_entities.join(', ')}
                      </div>
                    )}

                    <h3>Declared relationship edges with provenance</h3>
                    {artifact.edges.length === 0 ? (
                      <div className="empty-inline">
                        The target schema declares no foreign key relationships.
                      </div>
                    ) : (
                      <div className="discovery-table-scroll">
                        <table className="p01-preview-table" data-testid="dependency-edge-rows">
                          <thead>
                            <tr>
                              <th>Constraint</th>
                              <th>Parent</th>
                              <th>Parent columns</th>
                              <th>Child</th>
                              <th>Child columns</th>
                              <th>Status</th>
                              <th>Provenance</th>
                            </tr>
                          </thead>
                          <tbody>
                            {artifact.edges.map((edge) => (
                              <tr key={edge.edge_id} data-testid={`dependency-edge-${edge.edge_id}`}>
                                <td>
                                  <strong>{edge.constraint_name}</strong>
                                </td>
                                <td>{edge.parent_entity}</td>
                                <td>
                                  <code>{edge.parent_columns.join(', ')}</code>
                                </td>
                                <td>{edge.child_entity}</td>
                                <td>
                                  <code>{edge.child_columns.join(', ')}</code>
                                </td>
                                <td>
                                  <span
                                    className={`status-pill ${
                                      edge.status === 'DECLARED' || edge.status === 'DEFERRED_VALIDATED_STRATEGY'
                                        ? 'active'
                                        : 'review-required'
                                    }`}
                                  >
                                    {edge.status}
                                  </span>
                                </td>
                                <td>
                                  {edge.provenance.evidence_source} · schema{' '}
                                  <code>{shortHash(edge.provenance.target_schema_hash)}</code>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}

                    {artifact.deferred_cycles.length > 0 && (
                      <div className="p01-info-note" data-testid="dependency-deferred-cycles">
                        <strong>Validated deferred cycles:</strong>{' '}
                        {artifact.deferred_cycles
                          .map(
                            (cycle) =>
                              `${cycle.entity} (${cycle.constraint_name}, strategy ${cycle.strategy}, nullable ${JSON.stringify(cycle.evidence.nullable_columns)})`,
                          )
                          .join(' · ')}
                      </div>
                    )}
                    {artifact.blocked_cycles.length > 0 && (
                      <div className="p01-info-note" data-testid="dependency-blocked-cycles">
                        <strong>Blocked cycles:</strong>{' '}
                        {artifact.blocked_cycles
                          .map(
                            (cycle) =>
                              `${cycle.entities.join(' ↔ ')} (${cycle.reasons.join(', ')})`,
                          )
                          .join(' · ')}
                      </div>
                    )}

                    <h3>Resolved child references</h3>
                    {artifact.relations.length === 0 ? (
                      <div className="empty-inline">No child reference was resolved for this plan.</div>
                    ) : (
                      <div className="discovery-table-scroll">
                        <table className="p01-preview-table" data-testid="dependency-relations">
                          <thead>
                            <tr>
                              <th>Child entity</th>
                              <th>Row</th>
                              <th>Child identity</th>
                              <th>Parent entity</th>
                              <th>Parent identity</th>
                              <th>Reference key</th>
                              <th>Status</th>
                            </tr>
                          </thead>
                          <tbody>
                            {artifact.relations.map((relation, index) => (
                              <tr key={`${relation.edge_id}-${relation.child_row_index}`} data-testid={`dependency-relation-${index}`}>
                                <td>{relation.child_entity}</td>
                                <td>{relation.child_row_index}</td>
                                <td>
                                  <code>{shortHash(relation.child_identity_key)}</code>
                                </td>
                                <td>{relation.parent_entity}</td>
                                <td>
                                  <code>{shortHash(relation.parent_identity_key)}</code>
                                </td>
                                <td>
                                  <code>{formatParts(relation.reference_key_parts)}</code>
                                </td>
                                <td>{relation.status}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </>
                )}
              </>
            )}
          </section>

          <section className="p01-card" data-testid="dependency-exception-queue">
            <div className="p01-card-heading">
              <div>
                <span className="eyebrow">IDENTITY EXCEPTION QUEUE</span>
                <h2>Held identities, orphans, ambiguities and blocked cycles</h2>
              </div>
              <span className="p01-muted">{exceptions.length} exception(s)</span>
            </div>
            {exceptions.length === 0 ? (
              <div className="empty-inline" data-testid="dependency-exceptions-empty">
                No identity exception is queued for this project.
              </div>
            ) : (
              <div className="discovery-table-scroll">
                <table className="p01-preview-table" data-testid="dependency-exceptions">
                  <thead>
                    <tr>
                      <th>Exception</th>
                      <th>Blocking</th>
                      <th>Entity</th>
                      <th>Parent</th>
                      <th>Source object</th>
                      <th>Row</th>
                      <th>Reference hash</th>
                      <th>Source</th>
                    </tr>
                  </thead>
                  <tbody>
                    {exceptions.map((item) => (
                      <tr key={item.id} data-testid={`dependency-exception-${item.exception_type}`}>
                        <td>
                          <strong>{item.exception_type}</strong>
                        </td>
                        <td>{item.blocking ? 'yes' : 'no'}</td>
                        <td>{item.entity ?? '—'}</td>
                        <td>{item.parent_entity ?? '—'}</td>
                        <td>{item.source_object ?? '—'}</td>
                        <td>{item.source_row_index ?? '—'}</td>
                        <td>
                          <code>{shortHash(item.reference_key_sha256)}</code>
                        </td>
                        <td>
                          {item.source_type} · <code>{shortHash(item.source_id)}</code>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}

export default DependenciesWorkspace;
