import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ApiRequestError,
  MappingSet,
  RelationshipPlanListResponse,
  SnapshotSummary,
  listMappingSets,
  listSnapshots,
  listRelationshipPlans,
} from './projectApi';
import {
  SimulationExport,
  SimulationReadiness,
  SimulationRun,
  createSimulation,
  createSimulationExport,
  getSimulation,
  getSimulationExport,
  getSimulationReadiness,
  listSimulationExports,
  listSimulations,
  recordExclusionApproval,
  recordSimulationSignoff,
} from './assessmentApi';

type Props = {
  subject: string;
  projectId: string;
  canManage: boolean;
  canReview: boolean;
  projectActive: boolean;
};

type VersionOption = {
  id: string;
  label: string;
  sourceSchemaSnapshotId: string;
  targetSchemaSnapshotId: string;
};

type ExclusionDraft = {
  source_object: string;
  source_row_index: string;
  reason: string;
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

function readinessLabel(status: string): string {
  if (status === 'READY_FOR_APPROVAL') return 'Ready for reviewer signoff (assessment only)';
  if (status === 'BLOCKED') return 'Blocked — resolve the listed blockers';
  return status.replace(/_/g, ' ');
}

function readinessClass(status: string): string {
  return status === 'READY_FOR_APPROVAL' ? 'ok' : 'danger';
}

function SimulationWorkspace({ subject, projectId, canManage, canReview, projectActive }: Props) {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState('');
  const [simulations, setSimulations] = useState<SimulationRun[]>([]);
  const [versions, setVersions] = useState<VersionOption[]>([]);
  const [snapshots, setSnapshots] = useState<SnapshotSummary[]>([]);
  const [plans, setPlans] = useState<RelationshipPlanListResponse['items']>([]);
  const [selectedId, setSelectedId] = useState('');
  const [detail, setDetail] = useState<SimulationRun | null>(null);
  const [readiness, setReadiness] = useState<SimulationReadiness | null>(null);
  const [exports, setExports] = useState<SimulationExport[]>([]);
  const [selectedExport, setSelectedExport] = useState<SimulationExport | null>(null);
  const [mappingVersionId, setMappingVersionId] = useState('');
  const [sourceSnapshotId, setSourceSnapshotId] = useState('');
  const [planId, setPlanId] = useState('');
  const [exclusionDrafts, setExclusionDrafts] = useState<ExclusionDraft[]>([]);
  const [decisionReason, setDecisionReason] = useState('');

  const writable = canManage && projectActive;
  const reviewerActive = canReview && projectActive;

  const refreshList = useCallback(async () => {
    const [simList, setList, snapshotList, planList] = await Promise.all([
      listSimulations(subject, projectId),
      listMappingSets(subject, projectId),
      listSnapshots(subject, projectId),
      listRelationshipPlans(subject, projectId),
    ]);
    const options: VersionOption[] = [];
    setList.items.forEach((set: MappingSet) => {
      set.versions.forEach((version) => {
        options.push({
          id: version.id,
          sourceSchemaSnapshotId: version.source_schema_snapshot_id,
          targetSchemaSnapshotId: version.target_schema_snapshot_id,
          label: `Mapping v${version.version} · ${shortHash(version.artifact_sha256)}${version.stale ? ' · stale' : ''}`,
        });
      });
    });
    setVersions(options);
    setSnapshots(snapshotList.items);
    setPlans(planList.items);
    setSimulations(simList.items);
    setMappingVersionId((current) =>
      current && options.some((item) => item.id === current) ? current : options[0]?.id ?? '',
    );
    setSourceSnapshotId((current) =>
      current && snapshotList.items.some((item) => item.id === current && item.direction === 'SOURCE')
        ? current
        : snapshotList.items.find((item) => item.direction === 'SOURCE')?.id ?? '',
    );
    setPlanId((current) =>
      current && planList.items.some((item) => item.id === current)
        ? current
        : planList.items[0]?.id ?? '',
    );
    setSelectedId((current) =>
      current && simList.items.some((item) => item.id === current)
        ? current
        : simList.items[0]?.id ?? '',
    );
  }, [subject, projectId]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError('');
    setNotice('');
    setDetail(null);
    setReadiness(null);
    setExports([]);
    setSelectedExport(null);
    setDecisionReason('');
    refreshList()
      .catch((cause) => {
        if (!cancelled) setError(messageOf(cause));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [refreshList]);

  const loadSelected = useCallback(
    async (simulationId: string) => {
      if (!simulationId) {
        setDetail(null);
        setReadiness(null);
        setExports([]);
        setSelectedExport(null);
        return;
      }
      const [simDetail, runtime] = await Promise.all([
        getSimulation(subject, projectId, simulationId),
        getSimulationReadiness(subject, projectId, simulationId),
      ]);
      setDetail(simDetail);
      setReadiness(runtime);
      if (canReview) {
        try {
          const exportList = await listSimulationExports(subject, projectId, simulationId);
          setExports(exportList.items);
        } catch (cause) {
          setExports([]);
          setError(messageOf(cause));
        }
      } else {
        setExports([]);
      }
    },
    [subject, projectId, canReview],
  );

  useEffect(() => {
    let cancelled = false;
    setSelectedExport(null);
    if (!selectedId) {
      setDetail(null);
      setReadiness(null);
      setExports([]);
      return;
    }
    setBusy('selected');
    loadSelected(selectedId)
      .then(() => {
        if (cancelled) return;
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
  }, [selectedId, loadSelected]);

  const sourceSnapshots = useMemo(
    () => snapshots.filter((item) => item.direction === 'SOURCE'),
    [snapshots],
  );
  const selectedVersion = versions.find((item) => item.id === mappingVersionId) ?? null;
  const selectedSnapshot = snapshots.find((item) => item.id === sourceSnapshotId) ?? null;
  const selectedPlan = plans.find((item) => item.id === planId) ?? null;

  const addExclusionRow = () => {
    setExclusionDrafts((current) => [
      ...current,
      { source_object: selectedSnapshot?.selected_objects[0] ?? '', source_row_index: '', reason: '' },
    ]);
  };

  const updateExclusionRow = (index: number, patch: Partial<ExclusionDraft>) => {
    setExclusionDrafts((current) =>
      current.map((row, rowIndex) => (rowIndex === index ? { ...row, ...patch } : row)),
    );
  };

  const removeExclusionRow = (index: number) => {
    setExclusionDrafts((current) => current.filter((_, rowIndex) => rowIndex !== index));
  };

  const createDryRun = async () => {
    if (!writable) return;
    if (!selectedVersion || !selectedSnapshot || !selectedPlan) {
      setError('Choose a mapping version, a SOURCE snapshot and a relationship plan before creating a simulation.');
      return;
    }
    const excluded: Array<{ source_object: string; source_row_index: number; reason: string }> = [];
    for (const [index, row] of exclusionDrafts.entries()) {
      const rowIndex = Number(row.source_row_index);
      if (!row.source_object.trim() || !Number.isInteger(rowIndex) || rowIndex < 0) {
        setError(`Exclusion ${index + 1}: enter a source object and a non-negative integer row index.`);
        return;
      }
      if (!row.reason.trim()) {
        setError(`Exclusion ${index + 1}: enter a reason.`);
        return;
      }
      excluded.push({
        source_object: row.source_object.trim(),
        source_row_index: rowIndex,
        reason: row.reason.trim(),
      });
    }
    setBusy('create');
    setError('');
    setNotice('');
    try {
      const created = await createSimulation(subject, projectId, {
        mapping_version_id: selectedVersion.id,
        source_snapshot_id: selectedSnapshot.id,
        source_schema_snapshot_id: selectedVersion.sourceSchemaSnapshotId,
        target_schema_snapshot_id: selectedVersion.targetSchemaSnapshotId,
        relationship_plan_id: selectedPlan.id,
        excluded_rows: excluded,
      });
      setExclusionDrafts([]);
      setNotice(
        `Zero-write simulation ${shortHash(created.id)} created. Readiness below is the current server result.`,
      );
      await refreshList();
      setSelectedId(created.id);
      await loadSelected(created.id);
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy('');
    }
  };

  const refreshReadiness = async () => {
    if (!selectedId) return;
    setBusy('readiness');
    setError('');
    try {
      await loadSelected(selectedId);
      setNotice('Readiness refreshed from the server.');
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy('');
    }
  };

  const submitExclusionDecision = async (decision: 'APPROVED' | 'RETURNED') => {
    if (!detail || !readiness || !reviewerActive) return;
    const reason = decisionReason.trim();
    if (!reason) {
      setError('Add a reason before recording the exclusion decision.');
      return;
    }
    setBusy('exclusion');
    setError('');
    setNotice('');
    try {
      await recordExclusionApproval(subject, projectId, detail.id, {
        decision,
        reason,
        expected_package_sha256: readiness.package_sha256,
        expected_exclusion_set_sha256: readiness.exclusion_approval.exclusion_set_sha256,
      });
      setDecisionReason('');
      setNotice(`Exclusion decision ${decision} recorded for the exact package and exclusion set.`);
      await loadSelected(detail.id);
    } catch (cause) {
      setError(messageOf(cause));
      try {
        await loadSelected(detail.id);
      } catch {
        // The original error is more useful than a reload error here.
      }
    } finally {
      setBusy('');
    }
  };

  const submitSignoff = async (decision: 'APPROVED' | 'RETURNED') => {
    if (!detail || !readiness || !reviewerActive) return;
    const reason = decisionReason.trim();
    if (!reason) {
      setError('Add a signoff reason before recording the decision.');
      return;
    }
    setBusy('signoff');
    setError('');
    setNotice('');
    try {
      // Re-fetch readiness immediately before the protected action.
      const latest = await getSimulationReadiness(subject, projectId, detail.id);
      setReadiness(latest);
      if (decision === 'APPROVED' && latest.status !== 'READY_FOR_APPROVAL') {
        setError('The current readiness is BLOCKED. Approval cannot be recorded.');
        return;
      }
      await recordSimulationSignoff(subject, projectId, detail.id, {
        decision,
        reason,
        expected_package_sha256: latest.package_sha256,
      });
      setDecisionReason('');
      setNotice(`Signoff decision ${decision} recorded against package ${shortHash(latest.package_sha256)}.`);
      await loadSelected(detail.id);
    } catch (cause) {
      setError(messageOf(cause));
      try {
        await loadSelected(detail.id);
      } catch {
        // Keep the original error visible.
      }
    } finally {
      setBusy('');
    }
  };

  const createExport = async () => {
    if (!detail || !readiness || !reviewerActive) return;
    setBusy('export');
    setError('');
    setNotice('');
    try {
      const latest = await getSimulationReadiness(subject, projectId, detail.id);
      setReadiness(latest);
      const created = await createSimulationExport(subject, projectId, detail.id, {
        expected_package_sha256: latest.package_sha256,
      });
      setNotice(
        `Export ${shortHash(created.id)} recorded with ${created.row_count} rows and export SHA ${shortHash(created.export_sha256)}. This is an evidence package, not execution permission.`,
      );
      await loadSelected(detail.id);
      setSelectedExport(created);
    } catch (cause) {
      setError(messageOf(cause));
      try {
        await loadSelected(detail.id);
      } catch {
        // Keep the original error visible.
      }
    } finally {
      setBusy('');
    }
  };

  const openExport = async (exportId: string) => {
    if (!detail) return;
    setBusy('export-detail');
    setError('');
    try {
      const record = await getSimulationExport(subject, projectId, detail.id, exportId);
      setSelectedExport(record);
    } catch (cause) {
      setError(messageOf(cause));
      setSelectedExport(null);
    } finally {
      setBusy('');
    }
  };

  const saveExportFile = () => {
    if (!selectedExport) return;
    const payload = JSON.stringify(selectedExport, null, 2);
    const blob = new Blob([payload], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `simulation-export-${selectedExport.id}.json`;
    anchor.click();
    URL.revokeObjectURL(url);
  };

  const accounting = detail?.accounting ?? {};
  const exclusionState = readiness?.exclusion_approval ?? detail?.exclusion_approval ?? null;
  const signoffState = readiness?.signoff ?? detail?.signoff ?? null;
  const existingSignoff = signoffState?.signoff ?? null;
  const canApproveExclusion =
    reviewerActive &&
    exclusionState !== null &&
    exclusionState.required &&
    exclusionState.status === 'NOT_SUBMITTED' &&
    !exclusionState.approval;
  const canDecideSignoff = reviewerActive && !existingSignoff;
  const readyNow = readiness?.status === 'READY_FOR_APPROVAL';
  const signoffValid = Boolean(signoffState?.valid);
  const maskedRows = detail?.masked_row_evidence ?? [];

  return (
    <div className="p01-stack" data-testid="simulation-workspace">
      <section className="p01-card">
        <div className="p01-card-heading">
          <div>
            <span className="eyebrow">SIMULATION &amp; REVIEW</span>
            <h2>Zero-write simulation, readiness, signoff and restricted export</h2>
          </div>
          <span className="p01-muted">
            Local synthetic assessment mode · No destination write · No execution route exists
          </span>
        </div>
        <div className="p01-info-note">
          A simulation package is an assessment artifact. Readiness, exclusion approval, signoff and
          export are separate decisions bound to the exact package digest. None of them authorizes a
          migration or a destination write, and no button on this screen executes a migration.
        </div>
        {writable ? (
          <div data-testid="simulation-form">
            <div className="p02-form-grid">
              <label className="p01-field">
                <span className="field-label">Mapping version</span>
                <select
                  data-testid="simulation-mapping-select"
                  className="select-input"
                  value={mappingVersionId}
                  onChange={(event) => setMappingVersionId(event.target.value)}
                >
                  {versions.length === 0 && <option value="">No mapping version exists</option>}
                  {versions.map((version) => (
                    <option key={version.id} value={version.id}>
                      {version.label}
                    </option>
                  ))}
                </select>
                {selectedVersion && (
                  <span className="cell-note">
                    Source schema {shortHash(selectedVersion.sourceSchemaSnapshotId)} · target schema{' '}
                    {shortHash(selectedVersion.targetSchemaSnapshotId)}
                  </span>
                )}
              </label>
              <label className="p01-field">
                <span className="field-label">SOURCE snapshot</span>
                <select
                  data-testid="simulation-snapshot-select"
                  className="select-input"
                  value={sourceSnapshotId}
                  onChange={(event) => setSourceSnapshotId(event.target.value)}
                >
                  {sourceSnapshots.length === 0 && <option value="">No SOURCE snapshot exists</option>}
                  {sourceSnapshots.map((snapshot) => (
                    <option key={snapshot.id} value={snapshot.id}>
                      v{snapshot.version} · {snapshot.row_count} rows · {formatDate(snapshot.captured_at)}
                    </option>
                  ))}
                </select>
              </label>
              <label className="p01-field">
                <span className="field-label">Relationship plan</span>
                <select
                  data-testid="simulation-plan-select"
                  className="select-input"
                  value={planId}
                  onChange={(event) => setPlanId(event.target.value)}
                >
                  {plans.length === 0 && <option value="">No relationship plan exists</option>}
                  {plans.map((plan) => (
                    <option key={plan.id} value={plan.id}>
                      {plan.status} · {formatDate(plan.created_at)} · {shortHash(plan.artifact_sha256)}
                    </option>
                  ))}
                </select>
                {selectedPlan && (
                  <span className="cell-note">
                    Orphans <strong>{selectedPlan.summary.orphan_count}</strong> · exceptions{' '}
                    <strong>{selectedPlan.summary.exception_count}</strong>
                  </span>
                )}
              </label>
            </div>

            <fieldset className="assess-fieldset">
              <legend className="field-label">Proposed exclusions (optional, reviewer approval required)</legend>
              <p className="p01-muted">
                Proposed exclusions stay blocked until an independent reviewer approves the exact rows
                and reasons. Add only rows you intend to exclude, with a clear reason.
              </p>
              {exclusionDrafts.map((row, index) => (
                <div className="assess-exclusion-row" key={index}>
                  <label className="p01-field">
                    <span className="field-label">Source object</span>
                    <select
                      className="select-input"
                      data-testid={`exclusion-object-${index}`}
                      value={row.source_object}
                      onChange={(event) => updateExclusionRow(index, { source_object: event.target.value })}
                    >
                      <option value="">Choose object</option>
                      {(selectedSnapshot?.selected_objects ?? []).map((name) => (
                        <option key={name} value={name}>
                          {name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="p01-field">
                    <span className="field-label">Row index</span>
                    <input
                      className="text-input"
                      data-testid={`exclusion-row-${index}`}
                      inputMode="numeric"
                      value={row.source_row_index}
                      onChange={(event) => updateExclusionRow(index, { source_row_index: event.target.value })}
                      placeholder="0"
                    />
                  </label>
                  <label className="p01-field assess-grow">
                    <span className="field-label">Reason</span>
                    <input
                      className="text-input"
                      data-testid={`exclusion-reason-${index}`}
                      value={row.reason}
                      onChange={(event) => updateExclusionRow(index, { reason: event.target.value })}
                      placeholder="Why this row should be excluded"
                    />
                  </label>
                  <button
                    type="button"
                    className="p01-secondary-button"
                    onClick={() => removeExclusionRow(index)}
                  >
                    Remove
                  </button>
                </div>
              ))}
              <div className="p01-button-row">
                <button
                  type="button"
                  className="p01-secondary-button"
                  data-testid="add-exclusion-button"
                  onClick={addExclusionRow}
                >
                  + Add proposed exclusion
                </button>
                <button
                  type="button"
                  className="p01-primary-button"
                  data-testid="simulation-create-button"
                  disabled={Boolean(busy) || !selectedVersion || !selectedSnapshot || !selectedPlan}
                  onClick={createDryRun}
                >
                  {busy === 'create' ? 'Creating simulation…' : 'Create zero-write simulation'}
                </button>
              </div>
            </fieldset>
          </div>
        ) : (
          <div className="p01-muted-note" data-testid="simulation-readonly-note">
            {projectActive
              ? 'Read-only view. Only an ANALYST with an ANALYST project grant can create a zero-write simulation.'
              : 'Archived project: new simulations are blocked. Existing evidence stays readable.'}
          </div>
        )}
      </section>

      {error && (
        <div className="error-banner" role="alert" data-testid="simulation-error">
          <strong>Simulation action failed.</strong> {error}
        </div>
      )}
      {notice && (
        <div className="success-banner" role="status" data-testid="simulation-notice">
          {notice}
        </div>
      )}

      {loading && simulations.length === 0 ? (
        <div className="p01-state" data-testid="simulation-loading">
          Loading simulation evidence…
        </div>
      ) : (
        <>
          <section className="p01-card" data-testid="simulation-list-card">
            <div className="p01-card-heading">
              <div>
                <span className="eyebrow">SIMULATION PACKAGES</span>
                <h2>
                  Zero-write simulation runs <span className="count-pill">{simulations.length}</span>
                </h2>
              </div>
              <span className="p01-muted">Immutable packages · previous packages stay readable</span>
            </div>
            {simulations.length === 0 ? (
              <div className="empty-inline" data-testid="simulation-empty">
                No zero-write simulation exists for this project yet.
              </div>
            ) : (
              <div className="p01-action-row">
                <label className="p01-field">
                  <span className="field-label">Simulation package</span>
                  <select
                    data-testid="simulation-select"
                    className="select-input"
                    value={selectedId}
                    onChange={(event) => setSelectedId(event.target.value)}
                  >
                    {simulations.map((item) => (
                      <option key={item.id} value={item.id}>
                        {formatDate(item.created_at)} · {shortHash(item.package_sha256)} ·{' '}
                        {item.summary && typeof item.summary === 'object'
                          ? Object.keys(item.summary).length > 0
                            ? 'summary recorded'
                            : 'no summary'
                          : 'no summary'}
                      </option>
                    ))}
                  </select>
                </label>
                <button
                  className="p01-secondary-button"
                  data-testid="refresh-readiness-button"
                  disabled={Boolean(busy) || !selectedId}
                  onClick={refreshReadiness}
                >
                  {busy === 'readiness' || busy === 'selected' ? 'Refreshing…' : 'Refresh readiness'}
                </button>
              </div>
            )}
          </section>

          {detail && readiness && (
            <>
              <section className="p01-card" data-testid="simulation-readiness-card">
                <div className="p01-card-heading">
                  <div>
                    <span className="eyebrow">CURRENT READINESS</span>
                    <h2>Server readiness for this exact package</h2>
                  </div>
                  <span
                    className={`assess-pill ${readinessClass(readiness.status)}`}
                    data-testid="simulation-status"
                  >
                    {readiness.status === 'READY_FOR_APPROVAL' ? '✓ ' : '✕ '}
                    {readinessLabel(readiness.status)}
                  </span>
                </div>
                <p className="p01-copy">{readiness.note}</p>
                {readiness.stale && (
                  <div className="p01-info-note" data-testid="simulation-stale-note">
                    A bound input changed after this package was created. Readiness is recalculated
                    from the current inputs. Create a new simulation for the new inputs; old packages
                    stay read-only evidence.
                  </div>
                )}
                {detail.stored_status && detail.stored_status !== readiness.status && (
                  <div className="p01-info-note">
                    Stored status at creation: <code>{detail.stored_status}</code>. Current server
                    readiness is <code>{readiness.status}</code>.
                  </div>
                )}

                <div className="p01-hash-line">
                  <span>Package SHA-256</span>
                  <code data-testid="simulation-package-sha">{readiness.package_sha256}</code>
                  <span>Package integrity</span>
                  <code>{readiness.package_integrity_ok ? 'verified by server' : 'MISMATCH'}</code>
                </div>

                {readiness.blockers.length === 0 ? (
                  <div className="success-note" data-testid="simulation-no-blockers">
                    No blocker is reported by the server for this exact package. This is still not
                    migration authorization.
                  </div>
                ) : (
                  <>
                    <h3>
                      Blockers <span className="count-pill">{readiness.blockers.length}</span>
                    </h3>
                    <ul className="assess-blocker-list" data-testid="simulation-blockers">
                      {readiness.blockers.map((blocker, index) => (
                        <li key={`${blocker.code}-${index}`}>
                          <strong>{blocker.code}</strong>
                          <span>{blocker.message}</span>
                        </li>
                      ))}
                    </ul>
                  </>
                )}

                <details className="p01-audit-row">
                  <summary>
                    <span>
                      <strong>Bound inputs and provenance</strong>
                      <small>
                        Simulation {shortHash(detail.id)} · created {formatDate(detail.created_at)}
                      </small>
                    </span>
                    <span className="p01-muted">Version details</span>
                  </summary>
                  <div>
                    <p>Simulation ID: <code>{detail.id}</code></p>
                    <p>Mapping version: <code>{detail.mapping_version_id}</code></p>
                    <p>Mapping artifact SHA: <code>{detail.mapping_artifact_sha256}</code></p>
                    <p>Source snapshot: <code>{detail.source_snapshot_id}</code> (v{detail.source_snapshot_version})</p>
                    <p>Source schema snapshot: <code>{detail.source_schema_snapshot_id}</code></p>
                    <p>Target schema snapshot: <code>{detail.target_schema_snapshot_id}</code></p>
                    <p>Relationship plan: <code>{detail.relationship_plan_id}</code></p>
                    <p>Transformation run: <code>{detail.transformation_run_id}</code></p>
                    <p>Engine: <code>{detail.engine_version}</code> · Rules: <code>{detail.rules_version}</code></p>
                    <p>Migration execution authorized: <code>{String(detail.migration_execution_authorized)}</code></p>
                  </div>
                </details>
              </section>

              <section className="p01-card" data-testid="simulation-accounting-card">
                <div className="p01-card-heading">
                  <div>
                    <span className="eyebrow">INDEPENDENT ROW ACCOUNTING</span>
                    <h2>Selected = transformed + held + rejected + excluded</h2>
                  </div>
                  <span
                    className={`assess-pill ${accounting.reconciled ? 'ok' : 'danger'}`}
                    data-testid="simulation-reconciled"
                  >
                    {accounting.reconciled ? '✓ accounts reconcile' : '✕ accounting mismatch'}
                  </span>
                </div>
                <div className="assess-metric-row">
                  <div className="assess-metric">
                    <span>Selected source rows</span>
                    <strong data-testid="accounting-selected">{accounting.selected_source_rows ?? '—'}</strong>
                  </div>
                  <div className="assess-metric ok">
                    <span>Transformed</span>
                    <strong data-testid="accounting-transformed">{accounting.transformed ?? '—'}</strong>
                  </div>
                  <div className="assess-metric caution">
                    <span>Held</span>
                    <strong data-testid="accounting-held">{accounting.held ?? '—'}</strong>
                  </div>
                  <div className="assess-metric danger">
                    <span>Rejected</span>
                    <strong data-testid="accounting-rejected">{accounting.rejected ?? '—'}</strong>
                  </div>
                  <div className="assess-metric neutral">
                    <span>Excluded</span>
                    <strong data-testid="accounting-excluded">{accounting.excluded ?? '—'}</strong>
                  </div>
                  <div className="assess-metric">
                    <span>Unexplained rows</span>
                    <strong data-testid="accounting-unexplained">{accounting.unexplained_rows ?? '—'}</strong>
                  </div>
                </div>
                <p className="p01-muted">
                  These values come from the server package accounting. Only transformed rows are
                  eligible for an export package; held, rejected and excluded rows never enter an
                  export. This is P08 independent accounting, separate from the P07 run totals.
                </p>
                {accounting.by_source_object && Object.keys(accounting.by_source_object).length > 0 && (
                  <div className="discovery-table-scroll">
                    <table className="p01-preview-table">
                      <thead>
                        <tr>
                          <th>Source object</th>
                          <th>Selected</th>
                          <th>Transformed</th>
                          <th>Held</th>
                          <th>Rejected</th>
                          <th>Excluded</th>
                          <th>Unexplained</th>
                        </tr>
                      </thead>
                      <tbody>
                        {Object.entries(accounting.by_source_object).map(([name, bucket]) => (
                          <tr key={name}>
                            <td>{name}</td>
                            <td>{bucket.selected}</td>
                            <td>{bucket.transformed}</td>
                            <td>{bucket.held}</td>
                            <td>{bucket.rejected}</td>
                            <td>{bucket.excluded}</td>
                            <td>{bucket.unexplained}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>

              <section className="p01-card" data-testid="simulation-exclusions-card">
                <div className="p01-card-heading">
                  <div>
                    <span className="eyebrow">EXCLUSION APPROVAL</span>
                    <h2>Proposed exclusions and independent reviewer decision</h2>
                  </div>
                  <span
                    className={`assess-pill ${
                      exclusionState?.status === 'APPROVED_VALID'
                        ? 'ok'
                        : exclusionState?.status === 'NOT_SUBMITTED'
                          ? 'neutral'
                          : 'danger'
                    }`}
                    data-testid="exclusion-approval-status"
                  >
                    {exclusionState?.required
                      ? exclusionState.status.replace(/_/g, ' ')
                      : 'No exclusions proposed'}
                  </span>
                </div>
                {!exclusionState?.required ? (
                  <div className="empty-inline">This simulation proposes no row exclusions.</div>
                ) : (
                  <>
                    <div className="p01-hash-line">
                      <span>Exclusion set SHA-256</span>
                      <code data-testid="exclusion-set-sha">{exclusionState.exclusion_set_sha256}</code>
                    </div>
                    <div className="discovery-table-scroll">
                      <table className="p01-preview-table" data-testid="simulation-exclusions-table">
                        <thead>
                          <tr>
                            <th>Source object</th>
                            <th>Row index</th>
                            <th>Proposed reason</th>
                          </tr>
                        </thead>
                        <tbody>
                          {exclusionState.exclusions.map((row, index) => (
                            <tr key={`${row.source_object}-${row.source_row_index}-${index}`}>
                              <td>{row.source_object}</td>
                              <td>{row.source_row_index}</td>
                              <td>{row.reason}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    {exclusionState.approval && (
                      <div className="p01-info-note" data-testid="exclusion-approval-record">
                        Latest decision: <strong>{exclusionState.approval.decision}</strong> · reason{' '}
                        <strong>{exclusionState.approval.reason}</strong> · reviewer{' '}
                        <code>{shortHash(exclusionState.approval.reviewer_user_id)}</code> ·{' '}
                        {formatDate(exclusionState.approval.created_at)}
                        {exclusionState.stale_reasons.length > 0 && (
                          <> · stale reasons: <code>{exclusionState.stale_reasons.join(', ')}</code></>
                        )}
                        . One decision is allowed per simulation. For a returned set, create a new
                        simulation; the old decision stays immutable.
                      </div>
                    )}
                    {canApproveExclusion ? (
                      <div className="p01-review-box" data-testid="exclusion-review-form">
                        <label className="field-label" htmlFor="exclusion-decision-reason">
                          Reviewer reason for the exclusion decision
                        </label>
                        <input
                          id="exclusion-decision-reason"
                          data-testid="exclusion-decision-reason"
                          className="text-input"
                          value={decisionReason}
                          onChange={(event) => setDecisionReason(event.target.value)}
                          placeholder="Record the evidence you checked for the exact rows and reasons"
                        />
                        <div className="p01-button-row">
                          <button
                            className="p01-primary-button"
                            data-testid="approve-exclusions-button"
                            disabled={Boolean(busy) || !decisionReason.trim()}
                            onClick={() => submitExclusionDecision('APPROVED')}
                          >
                            {busy === 'exclusion' ? 'Saving…' : 'Approve proposed exclusions'}
                          </button>
                          <button
                            className="p01-secondary-button"
                            data-testid="return-exclusions-button"
                            disabled={Boolean(busy) || !decisionReason.trim()}
                            onClick={() => submitExclusionDecision('RETURNED')}
                          >
                            Return proposed exclusions
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div className="p01-muted-note" data-testid="exclusion-review-readonly">
                        {exclusionState.approval
                          ? 'The exclusion decision for this simulation is recorded and immutable.'
                          : 'Only an independent REVIEWER with a REVIEWER project grant can decide proposed exclusions.'}
                      </div>
                    )}
                  </>
                )}
              </section>

              <section className="p01-card" data-testid="simulation-signoff-card">
                <div className="p01-card-heading">
                  <div>
                    <span className="eyebrow">INDEPENDENT SIGNOFF</span>
                    <h2>Reviewer signoff bound to the exact package digest</h2>
                  </div>
                  <span
                    className={`assess-pill ${
                      signoffState?.signoff_status === 'SIGNED_OFF_VALID'
                        ? 'ok'
                        : existingSignoff
                          ? 'danger'
                          : 'neutral'
                    }`}
                    data-testid="signoff-status"
                  >
                    {(signoffState?.signoff_status ?? 'NOT_SIGNED_OFF').replace(/_/g, ' ')}
                  </span>
                </div>
                {existingSignoff ? (
                  <div className="p01-hash-line" data-testid="signoff-record">
                    <span>Decision</span>
                    <code>{existingSignoff.decision}</code>
                    <span>Reason</span>
                    <code>{existingSignoff.reason ?? '—'}</code>
                    <span>Package SHA-256</span>
                    <code>{existingSignoff.package_sha256}</code>
                    <span>Reviewer user</span>
                    <code>{shortHash(existingSignoff.reviewer_user_id)}</code>
                    {existingSignoff.stale_reasons.length > 0 && (
                      <>
                        <span>Stale reasons</span>
                        <code>{existingSignoff.stale_reasons.join(', ')}</code>
                      </>
                    )}
                  </div>
                ) : (
                  <p className="p01-muted">
                    No signoff is recorded for this package yet. Approval requires current server
                    readiness READY_FOR_APPROVAL and the exact package digest.
                  </p>
                )}
                {canDecideSignoff ? (
                  <div className="p01-review-box" data-testid="signoff-form">
                    <label className="field-label" htmlFor="signoff-reason">
                      Reviewer signoff reason
                    </label>
                    <input
                      id="signoff-reason"
                      data-testid="signoff-reason"
                      className="text-input"
                      value={decisionReason}
                      onChange={(event) => setDecisionReason(event.target.value)}
                      placeholder="Record the evidence you checked for this exact package"
                    />
                    <div className="p01-button-row">
                      <button
                        className="p01-primary-button"
                        data-testid="approve-signoff-button"
                        disabled={Boolean(busy) || !decisionReason.trim() || !readyNow}
                        onClick={() => submitSignoff('APPROVED')}
                      >
                        {busy === 'signoff' ? 'Saving…' : 'Approve and sign off package'}
                      </button>
                      <button
                        className="p01-secondary-button"
                        data-testid="return-signoff-button"
                        disabled={Boolean(busy) || !decisionReason.trim()}
                        onClick={() => submitSignoff('RETURNED')}
                      >
                        Return package
                      </button>
                    </div>
                    {!readyNow && (
                      <p className="p01-muted" data-testid="signoff-approved-disabled-reason">
                        Approval is disabled because current readiness is not READY_FOR_APPROVAL.
                      </p>
                    )}
                  </div>
                ) : (
                  <div className="p01-muted-note">
                    {existingSignoff
                      ? 'A signoff exists for this package. Create a new simulation for any change.'
                      : 'Only an independent REVIEWER with a REVIEWER project grant can sign off. Read-only for other roles.'}
                  </div>
                )}
              </section>

              <section className="p01-card" data-testid="simulation-evidence-card">
                <div className="p01-card-heading">
                  <div>
                    <span className="eyebrow">MASKED EVIDENCE</span>
                    <h2>Masked row evidence, manifest and known limitations</h2>
                  </div>
                  <span className="p01-muted">Server-masked evidence · no raw customer values</span>
                </div>
                {maskedRows.length === 0 ? (
                  <div className="empty-inline">No masked row evidence is recorded in this package.</div>
                ) : (
                  <details className="p01-audit-row" data-testid="masked-evidence">
                    <summary>
                      <span>
                        <strong>Masked row evidence rows</strong>
                        <small>{maskedRows.length} row record(s) returned by the server</small>
                      </span>
                      <span className="p01-muted">Expand</span>
                    </summary>
                    <div>
                      <pre>{JSON.stringify(maskedRows.slice(0, 50), null, 2)}</pre>
                      {maskedRows.length > 50 && (
                        <p className="p01-muted">Showing the first 50 returned rows.</p>
                      )}
                    </div>
                  </details>
                )}
                <details className="p01-audit-row">
                  <summary>
                    <span>
                      <strong>Package manifest</strong>
                      <small>Manifest recorded with this immutable package</small>
                    </span>
                    <span className="p01-muted">Expand</span>
                  </summary>
                  <div>
                    <pre>{JSON.stringify(detail.manifest, null, 2)}</pre>
                  </div>
                </details>
                <h3>Known limitations</h3>
                <ul className="assess-limitations" data-testid="known-limitations">
                  {(detail.known_limitations ?? []).map((item, index) => (
                    <li key={index}>{item}</li>
                  ))}
                </ul>
                <p className="p01-muted" data-testid="zero-write-note">
                  Zero-write flag from package:{' '}
                  <code>{String((detail.zero_write as { destination_write_performed?: unknown })?.destination_write_performed ?? 'no destination write')}</code>
                  . This screen has no execution control and no API execution route exists.
                </p>
              </section>

              <section className="p01-card" data-testid="simulation-export-card">
                <div className="p01-card-heading">
                  <div>
                    <span className="eyebrow">RESTRICTED EXPORT</span>
                    <h2>Reviewer-only export evidence package</h2>
                  </div>
                  <span className="p01-muted">Evidence-only JSON · not migration execution</span>
                </div>
                {!canReview ? (
                  <div className="p01-muted-note" data-testid="export-restricted-note">
                    Export creation, listing and retrieval are restricted to an independent REVIEWER
                    with an active project grant. Other roles do not see export controls or export
                    records.
                  </div>
                ) : (
                  <>
                    <div className="p01-button-row">
                      <button
                        className="p01-primary-button"
                        data-testid="create-export-button"
                        disabled={Boolean(busy) || !readyNow || !signoffValid}
                        onClick={createExport}
                      >
                        {busy === 'export' ? 'Creating export…' : 'Create export package'}
                      </button>
                    </div>
                    {(!readyNow || !signoffValid) && (
                      <p className="p01-muted" data-testid="export-disabled-reason">
                        Export creation is enabled only when current readiness is READY_FOR_APPROVAL
                        and a valid signoff exists for this exact package.
                      </p>
                    )}
                    {exports.length === 0 ? (
                      <div className="empty-inline" data-testid="export-empty">
                        No export has been recorded for this simulation.
                      </div>
                    ) : (
                      <div className="discovery-table-scroll">
                        <table className="p01-preview-table" data-testid="export-list">
                          <thead>
                            <tr>
                              <th>Created</th>
                              <th>Rows</th>
                              <th>Export SHA-256</th>
                              <th>Package SHA-256</th>
                              <th>Open</th>
                            </tr>
                          </thead>
                          <tbody>
                            {exports.map((item) => (
                              <tr key={item.id}>
                                <td>{formatDate(item.created_at)}</td>
                                <td>{item.row_count}</td>
                                <td>
                                  <code>{shortHash(item.export_sha256)}</code>
                                </td>
                                <td>
                                  <code>{shortHash(item.package_sha256)}</code>
                                </td>
                                <td>
                                  <button
                                    className="p01-secondary-button"
                                    data-testid={`open-export-${item.id}`}
                                    disabled={Boolean(busy)}
                                    onClick={() => openExport(item.id)}
                                  >
                                    View
                                  </button>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                    {selectedExport && (
                      <div className="assess-export-detail" data-testid="export-detail">
                        <div className="p01-info-note">
                          Historical export evidence recorded for package{' '}
                          <code>{shortHash(selectedExport.package_sha256)}</code>. It is not current
                          migration authorization and is not valid for the migration execution
                          boundary.
                        </div>
                        <div className="p01-hash-line">
                          <span>Export ID</span>
                          <code>{selectedExport.id}</code>
                          <span>Export SHA-256</span>
                          <code data-testid="export-detail-sha">{selectedExport.export_sha256}</code>
                          <span>Row count</span>
                          <code>{selectedExport.row_count}</code>
                        </div>
                        <details className="p01-audit-row">
                          <summary>
                            <span>
                              <strong>Export manifest</strong>
                              <small>Recorded manifest for this export</small>
                            </span>
                            <span className="p01-muted">Expand</span>
                          </summary>
                          <div>
                            <pre>{JSON.stringify(selectedExport.export_manifest, null, 2)}</pre>
                          </div>
                        </details>
                        <button
                          className="p01-secondary-button"
                          data-testid="save-export-file"
                          onClick={saveExportFile}
                        >
                          Save returned export JSON locally (synthetic evidence)
                        </button>
                      </div>
                    )}
                  </>
                )}
              </section>
            </>
          )}

          {!detail && simulations.length > 0 && busy === 'selected' && (
            <div className="p01-state">Loading selected simulation evidence…</div>
          )}
        </>
      )}
    </div>
  );
}

export default SimulationWorkspace;
