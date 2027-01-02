import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ApiRequestError,
  SnapshotSummary,
  MappingSet,
  listMappingSets,
  listSnapshots,
} from './projectApi';
import {
  TransformationException,
  TransformationRun,
  createTransformationRun,
  getTransformationRun,
  listTransformationExceptions,
  listTransformationRuns,
} from './assessmentApi';

type Props = {
  subject: string;
  projectId: string;
  canManage: boolean;
  projectActive: boolean;
};

type VersionOption = {
  id: string;
  label: string;
  mappingSetId: string;
  version: number;
  artifactSha: string;
  sourceSchemaSnapshotId: string;
  targetSchemaSnapshotId: string;
  stale: boolean;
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

function dispositionClass(value: string): string {
  if (value === 'TRANSFORMED') return 'ok';
  if (value === 'HELD') return 'caution';
  if (value === 'REJECTED') return 'danger';
  return 'neutral';
}

function TransformationWorkspace({ subject, projectId, canManage, projectActive }: Props) {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState('');
  const [runs, setRuns] = useState<TransformationRun[]>([]);
  const [versions, setVersions] = useState<VersionOption[]>([]);
  const [snapshots, setSnapshots] = useState<SnapshotSummary[]>([]);
  const [selectedRunId, setSelectedRunId] = useState('');
  const [runDetail, setRunDetail] = useState<TransformationRun | null>(null);
  const [exceptions, setExceptions] = useState<TransformationException[]>([]);
  const [mappingVersionId, setMappingVersionId] = useState('');
  const [sourceSnapshotId, setSourceSnapshotId] = useState('');
  const [sourceObject, setSourceObject] = useState('');

  const writable = canManage && projectActive;

  const refresh = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [runList, setList, snapshotList] = await Promise.all([
        listTransformationRuns(subject, projectId),
        listMappingSets(subject, projectId),
        listSnapshots(subject, projectId),
      ]);
      const options: VersionOption[] = [];
      setList.items.forEach((set: MappingSet) => {
        set.versions.forEach((version) => {
          options.push({
            id: version.id,
            mappingSetId: set.id,
            version: version.version,
            artifactSha: version.artifact_sha256,
            sourceSchemaSnapshotId: version.source_schema_snapshot_id,
            targetSchemaSnapshotId: version.target_schema_snapshot_id,
            stale: version.stale,
            label: `Mapping version ${version.version}${version.stale ? ' (stale input)' : ''} · ${set.versions.length} version(s) in this mapping · saved ${formatDate(version.created_at)}`
          });
        });
      });
      setVersions(options);
      setSnapshots(snapshotList.items);
      setRuns(runList.items);
      setMappingVersionId((current) =>
        current && options.some((item) => item.id === current) ? current : options[0]?.id ?? '',
      );
      setSourceSnapshotId((current) =>
        current && snapshotList.items.some((item) => item.id === current && item.direction === 'SOURCE')
          ? current
          : snapshotList.items.find((item) => item.direction === 'SOURCE')?.id ?? '',
      );
      setSelectedRunId((current) =>
        current && runList.items.some((item) => item.id === current)
          ? current
          : runList.items[0]?.id ?? '',
      );
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setLoading(false);
    }
  }, [subject, projectId]);

  useEffect(() => {
    setRunDetail(null);
    setExceptions([]);
    setSourceObject('');
    void refresh();
  }, [refresh]);

  useEffect(() => {
    let cancelled = false;
    if (!selectedRunId) {
      setRunDetail(null);
      setExceptions([]);
      return;
    }
    setBusy('detail');
    Promise.all([
      getTransformationRun(subject, projectId, selectedRunId),
      listTransformationExceptions(subject, projectId, selectedRunId),
    ])
      .then(([detail, exceptionList]) => {
        if (cancelled) return;
        setRunDetail(detail);
        setExceptions(exceptionList.items);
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
  }, [subject, projectId, selectedRunId]);

  const sourceSnapshots = useMemo(
    () => snapshots.filter((item) => item.direction === 'SOURCE'),
    [snapshots],
  );
  const selectedSnapshot = snapshots.find((item) => item.id === sourceSnapshotId) ?? null;
  const selectedVersion = versions.find((item) => item.id === mappingVersionId) ?? null;
  const objectOptions = selectedSnapshot?.selected_objects ?? [];

  const runPreview = async () => {
    if (!writable) return;
    if (!selectedVersion || !selectedSnapshot) {
      setError('Choose a mapping version and a SOURCE snapshot before running the preview.');
      return;
    }
    setBusy('create');
    setError('');
    setNotice('');
    try {
      const created = await createTransformationRun(subject, projectId, {
        mapping_version_id: selectedVersion.id,
        source_snapshot_id: selectedSnapshot.id,
        source_object: sourceObject || null,
      });
      setNotice(
        `Transformation preview ${shortHash(created.id)} recorded. Rows are in this immutable run; create a new run to test changes.`,
      );
      await refresh();
      setSelectedRunId(created.id);
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy('');
    }
  };

  const summary = runDetail?.summary ?? null;
  const rows = runDetail?.artifact?.rows ?? [];

  return (
    <div className="p01-stack" data-testid="transformation-workspace">
      <section className="p01-card">
        <div className="p01-card-heading">
          <div>
            <span className="eyebrow">QUALITY &amp; TRANSFORMATION</span>
            <h2>Run a transformation preview and inspect row dispositions</h2>
          </div>
          <span className="p01-muted">
            Deterministic preview · No execution code · No destination write
          </span>
        </div>
        <p className="p01-copy">
          Pick the exact mapping version and source snapshot. Every selected source row gets one
          outcome: transformed, held, rejected or excluded. A transformed row passed the rules.
          A held row needs a manual check. A rejected row failed a rule. Runs are immutable; the
          preview never writes to a destination.
        </p>
        {writable ? (
          <div className="p02-form-grid" data-testid="transformation-form">
            <label className="p01-field">
              <span className="field-label">Mapping version</span>
              <select
                data-testid="transformation-mapping-select"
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
                data-testid="transformation-snapshot-select"
                className="select-input"
                value={sourceSnapshotId}
                onChange={(event) => {
                  setSourceSnapshotId(event.target.value);
                  setSourceObject('');
                }}
              >
                {sourceSnapshots.length === 0 && <option value="">No SOURCE snapshot exists</option>}
                {sourceSnapshots.map((snapshot) => (
                  <option key={snapshot.id} value={snapshot.id}>
                    Snapshot v{snapshot.version} · {snapshot.row_count} rows ·{' '}
                    {snapshot.selected_objects.join(', ') || 'no objects'} ·{' '}
                    {formatDate(snapshot.captured_at)}
                  </option>
                ))}
              </select>
              {selectedSnapshot && (
                <span className="cell-note">
                  Content {shortHash(selectedSnapshot.content_hash)} · manifest{' '}
                  {shortHash(selectedSnapshot.manifest_sha256)}
                </span>
              )}
            </label>
            <label className="p01-field">
              <span className="field-label">Source object (optional)</span>
              <select
                data-testid="transformation-object-select"
                className="select-input"
                value={sourceObject}
                onChange={(event) => setSourceObject(event.target.value)}
              >
                <option value="">All objects in the snapshot</option>
                {objectOptions.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            <button
              data-testid="transformation-run-button"
              className="p01-primary-button"
              disabled={Boolean(busy) || !selectedVersion || !selectedSnapshot}
              onClick={runPreview}
            >
              {busy === 'create' ? 'Running preview…' : 'Run transformation preview'}
            </button>
          </div>
        ) : (
          <div className="p01-muted-note" data-testid="transformation-readonly-note">
            {projectActive
              ? 'Read-only view. Only an ANALYST with an ANALYST project grant can create a transformation run.'
              : 'Archived project: new transformation runs are blocked. Existing evidence stays readable.'}
          </div>
        )}
      </section>

      {error && (
        <div className="error-banner" role="alert" data-testid="transformation-error">
          <strong>Transformation action failed.</strong> {error}
        </div>
      )}
      {notice && (
        <div className="success-banner" role="status" data-testid="transformation-notice">
          {notice}
        </div>
      )}

      {loading && runs.length === 0 ? (
        <div className="p01-state" data-testid="transformation-loading">
          Loading transformation evidence…
        </div>
      ) : (
        <>
          <section className="p01-card" data-testid="transformation-history">
            <div className="p01-card-heading">
              <div>
                <span className="eyebrow">RUN HISTORY</span>
                <h2>
                  Transformation preview runs <span className="count-pill">{runs.length}</span>
                </h2>
              </div>
              <span className="p01-muted">Immutable runs · server caps shown as returned</span>
            </div>
            {runs.length === 0 ? (
              <div className="empty-inline" data-testid="transformation-empty">
                No transformation preview exists for this project yet.
              </div>
            ) : (
              <>
                <div className="p01-action-row">
                  <label className="p01-field">
                    <span className="field-label">Transformation run</span>
                    <select
                      data-testid="transformation-run-select"
                      className="select-input"
                      value={selectedRunId}
                      onChange={(event) => setSelectedRunId(event.target.value)}
                    >
                      {runs.map((run) => (
                        <option key={run.id} value={run.id}>
                          {formatDate(run.created_at)} · {run.summary.source_row_count} rows ·{' '}
                          {run.summary.transformed_count} transformed · {run.summary.held_count} held ·{' '}
                          {run.summary.rejected_count} rejected
                        </option>
                      ))}
                    </select>
                  </label>
                  {busy === 'detail' && <span className="p01-muted">Loading run evidence…</span>}
                </div>

                {runDetail && summary && (
                  <>
                    <div className="assess-metric-row" data-testid="transformation-summary">
                      <div className="assess-metric">
                        <span>Selected source rows</span>
                        <strong>{summary.source_row_count}</strong>
                      </div>
                      <div className="assess-metric ok">
                        <span>Transformed</span>
                        <strong data-testid="transformation-transformed">{summary.transformed_count}</strong>
                      </div>
                      <div className="assess-metric caution">
                        <span>Held</span>
                        <strong data-testid="transformation-held">{summary.held_count}</strong>
                      </div>
                      <div className="assess-metric danger">
                        <span>Rejected</span>
                        <strong data-testid="transformation-rejected">{summary.rejected_count}</strong>
                      </div>
                      <div className="assess-metric neutral">
                        <span>Excluded</span>
                        <strong data-testid="transformation-excluded">{summary.excluded_count}</strong>
                      </div>
                      <div className="assess-metric">
                        <span>Errors</span>
                        <strong>{summary.error_count}</strong>
                      </div>
                    </div>
                    <p className="p01-muted-note">
                      These are preview totals for this run only. A simulation package keeps its own
                      separate row accounting. A completed preview is not a ready package.
                    </p>
                    <details className="p01-audit-row">
                      <summary>
                        <span>
                          <strong>Run provenance and versions</strong>
                          <small>
                            Run {shortHash(runDetail.id)} · {formatDate(runDetail.created_at)}
                          </small>
                        </span>
                        <span className="p01-muted">Version details</span>
                      </summary>
                      <div>
                        <p>Run ID: <code>{runDetail.id}</code></p>
                        <p>Mapping version: <code>{runDetail.mapping_version_id}</code></p>
                        <p>Source snapshot: <code>{runDetail.source_snapshot_id}</code></p>
                        <p>Status: <code>{runDetail.status}</code></p>
                        <p>Engine: <code>{runDetail.engine_version}</code> · Rules: <code>{runDetail.rules_version}</code></p>
                        <p>Artifact SHA-256: <code>{runDetail.artifact_sha256}</code></p>
                        <p>No destination write: <code>{String(runDetail.artifact?.no_destination_write ?? true)}</code></p>
                      </div>
                    </details>

                    <h3>Row dispositions (masked evidence)</h3>
                    <p className="p01-muted">
                      Raw destination values are not shown here. Only source location, disposition,
                      reason codes and row hash are listed.
                    </p>
                    {rows.length === 0 ? (
                      <div className="empty-inline">This run has no row records.</div>
                    ) : (
                      <div className="discovery-table-scroll">
                        <table className="p01-preview-table" data-testid="transformation-rows">
                          <thead>
                            <tr>
                              <th>Source object</th>
                              <th>Row</th>
                              <th>Target object</th>
                              <th>Disposition</th>
                              <th>Reason codes</th>
                              <th>Row hash</th>
                            </tr>
                          </thead>
                          <tbody>
                            {rows.slice(0, 200).map((row, index) => (
                              <tr key={`${row.source_object}-${row.source_row_index}-${index}`}>
                                <td>{row.source_object ?? '—'}</td>
                                <td>{row.source_row_index ?? '—'}</td>
                                <td>{row.target_object ?? '—'}</td>
                                <td>
                                  <span className={`assess-pill ${dispositionClass(row.disposition)}`}>
                                    {row.disposition}
                                  </span>
                                </td>
                                <td>{row.reason_codes.length > 0 ? row.reason_codes.join(', ') : '—'}</td>
                                <td>
                                  <code>{shortHash(row.row_hash)}</code>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                    {rows.length > 200 && (
                      <p className="p01-muted">
                        Showing the first 200 of {rows.length} returned rows. The server response is
                        capped; this list is not a full export.
                      </p>
                    )}
                  </>
                )}
              </>
            )}
          </section>

          {runDetail && (
            <section className="p01-card" data-testid="transformation-exception-centre">
              <div className="p01-card-heading">
                <div>
                  <span className="eyebrow">EXCEPTIONS</span>
                  <h2>
                    Rows that need attention <span className="count-pill">{exceptions.length}</span>
                  </h2>
                  <p className="p01-copy">
                    Held, rejected and excluded rows from this preview run. A blocking row must be
                    fixed or proposed for exclusion before a simulation can pass readiness.
                  </p>
                </div>
                <span className="p01-muted">Server exception records for this run</span>
              </div>
              {exceptions.length === 0 ? (
                <div className="empty-inline" data-testid="transformation-exceptions-empty">
                  No held, rejected or excluded row is recorded for this run.
                </div>
              ) : (
                <div className="discovery-table-scroll">
                  <table className="p01-preview-table" data-testid="transformation-exceptions">
                    <thead>
                      <tr>
                        <th>Type</th>
                        <th>Blocking</th>
                        <th>Entity</th>
                        <th>Source object</th>
                        <th>Row</th>
                        <th>Reason codes</th>
                      </tr>
                    </thead>
                    <tbody>
                      {exceptions.slice(0, 200).map((item) => (
                        <tr key={item.id}>
                          <td>
                            <span className={`assess-pill ${dispositionClass(item.exception_type)}`}>
                              {item.exception_type}
                            </span>
                          </td>
                          <td>{item.blocking ? 'yes' : 'no'}</td>
                          <td>{item.entity ?? '—'}</td>
                          <td>{item.source_object ?? '—'}</td>
                          <td>{item.source_row_index ?? '—'}</td>
                          <td>
                            {Array.isArray((item.detail as { reason_codes?: unknown }).reason_codes)
                              ? ((item.detail as { reason_codes: string[] }).reason_codes.join(', ') || '—')
                              : '—'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          )}
        </>
      )}
    </div>
  );
}

export default TransformationWorkspace;
