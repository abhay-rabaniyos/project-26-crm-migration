import { useCallback, useEffect, useState } from 'react';
import {
  ApiRequestError,
  MaskedPreview,
  ProfileResult,
  SchemaDiff,
  SchemaSnapshot,
  StaleMarker,
  compareSchemaSnapshots,
  getMaskedPreview,
  listConnections,
  listProfiles,
  listSchemaDiffs,
  listSchemaSnapshots,
  listSnapshots,
  listStaleMarkers,
  normalizeConnectionSchema,
  normalizeSnapshotSchema,
  profileSnapshot,
} from './projectApi';

type Props = {
  subject: string;
  projectId: string;
  canManage: boolean;
  projectActive: boolean;
};

type ConnectionOption = {
  id: string;
  name: string;
  connector_type: string;
  direction: string;
};

type SnapshotOption = {
  id: string;
  version: number;
  connector_type: string;
  selected_objects: string[];
  row_count: number;
};

function messageOf(cause: unknown): string {
  if (cause instanceof ApiRequestError) {
    return cause.correlationId
      ? `${cause.message} (${cause.code}; correlation ${cause.correlationId})`
      : `${cause.message} (${cause.code})`;
  }
  return cause instanceof Error ? cause.message : 'Unexpected error.';
}

function shortHash(value: string): string {
  return value.length > 18 ? `${value.slice(0, 12)}…${value.slice(-6)}` : value;
}

function formatDate(value: string): string {
  return new Date(value).toLocaleString();
}

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return '—';
  return typeof value === 'string' ? value : JSON.stringify(value);
}

function DiscoveryWorkspace({ subject, projectId, canManage, projectActive }: Props) {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState('');
  const [connections, setConnections] = useState<ConnectionOption[]>([]);
  const [snapshots, setSnapshots] = useState<SnapshotOption[]>([]);
  const [schemas, setSchemas] = useState<SchemaSnapshot[]>([]);
  const [profiles, setProfiles] = useState<ProfileResult[]>([]);
  const [diffs, setDiffs] = useState<SchemaDiff[]>([]);
  const [markers, setMarkers] = useState<StaleMarker[]>([]);
  const [selectedConnectionId, setSelectedConnectionId] = useState('');
  const [worksheet, setWorksheet] = useState('Accounts');
  const [selectedSnapshotId, setSelectedSnapshotId] = useState('');
  const [selectedObject, setSelectedObject] = useState('');
  const [sampleRows, setSampleRows] = useState('');
  const [unmaskRequested, setUnmaskRequested] = useState(false);
  const [preview, setPreview] = useState<MaskedPreview | null>(null);
  const [baseSchemaId, setBaseSchemaId] = useState('');
  const [targetSchemaId, setTargetSchemaId] = useState('');
  const [expandedDiffId, setExpandedDiffId] = useState('');

  const canUnmask = canManage && projectActive;

  const refresh = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [connectionList, snapshotList, schemaList, profileList, diffList, markerList] =
        await Promise.all([
          listConnections(subject, projectId),
          listSnapshots(subject, projectId),
          listSchemaSnapshots(subject, projectId),
          listProfiles(subject, projectId),
          listSchemaDiffs(subject, projectId),
          listStaleMarkers(subject, projectId),
        ]);
      setConnections(connectionList.items);
      setSnapshots(snapshotList.items);
      setSchemas(schemaList.items);
      setProfiles(profileList.items);
      setDiffs(diffList.items);
      setMarkers(markerList.items);
      setSelectedConnectionId((current) =>
        current && connectionList.items.some((item) => item.id === current)
          ? current
          : connectionList.items[0]?.id ?? '',
      );
      setSelectedSnapshotId((current) => {
        if (current && snapshotList.items.some((item) => item.id === current)) {
          return current;
        }
        return snapshotList.items[0]?.id ?? '';
      });
      setBaseSchemaId((current) =>
        current && schemaList.items.some((item) => item.id === current)
          ? current
          : schemaList.items[schemaList.items.length - 1]?.id ?? '',
      );
      setTargetSchemaId((current) =>
        current && schemaList.items.some((item) => item.id === current)
          ? current
          : schemaList.items[0]?.id ?? '',
      );
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setLoading(false);
    }
  }, [subject, projectId]);

  useEffect(() => {
    setPreview(null);
    setNotice('');
    setExpandedDiffId('');
    void refresh();
  }, [refresh]);

  const selectedSnapshot =
    snapshots.find((item) => item.id === selectedSnapshotId) ?? null;

  useEffect(() => {
    if (!selectedSnapshot) {
      setSelectedObject('');
      return;
    }
    setSelectedObject((current) =>
      current && selectedSnapshot.selected_objects.includes(current)
        ? current
        : selectedSnapshot.selected_objects[0] ?? '',
    );
    setPreview(null);
  }, [selectedSnapshot]);

  const runNormalizeConnection = async () => {
    if (!selectedConnectionId || !canManage || !projectActive) return;
    const connection = connections.find((item) => item.id === selectedConnectionId);
    if (!connection) return;
    setBusy('normalize-connection');
    setError('');
    setNotice('');
    try {
      const options =
        connection.connector_type === 'XLSX' ? { worksheet: worksheet.trim() } : {};
      const result = await normalizeConnectionSchema(
        subject,
        projectId,
        connection.id,
        options,
      );
      setNotice(
        `Schema normalized for ${connection.name}: ${result.normalized_schema.objects.length} object(s), hash ${shortHash(result.schema_hash)}.`,
      );
      await refresh();
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy('');
    }
  };

  const runNormalizeSnapshot = async () => {
    if (!selectedSnapshotId || !canManage || !projectActive) return;
    setBusy('normalize-snapshot');
    setError('');
    setNotice('');
    try {
      const result = await normalizeSnapshotSchema(subject, projectId, selectedSnapshotId);
      setNotice(
        `Snapshot schema normalized and linked: hash ${shortHash(result.schema_hash)}, ${result.normalized_schema.objects.length} object(s).`,
      );
      await refresh();
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy('');
    }
  };

  const runProfile = async () => {
    if (!selectedSnapshotId || !canManage || !projectActive) return;
    setBusy('profile');
    setError('');
    setNotice('');
    try {
      const options: Record<string, unknown> = {};
      if (sampleRows.trim()) {
        const parsed = Number(sampleRows);
        if (!Number.isInteger(parsed) || parsed < 1) {
          setError('Sample rows must be a positive whole number.');
          setBusy('');
          return;
        }
        options.sample_rows = parsed;
      }
      const result = await profileSnapshot(subject, projectId, selectedSnapshotId, {
        ...(selectedObject ? { object_name: selectedObject } : {}),
        options,
      });
      setNotice(
        `Profile ${result.profile_mode} for ${result.object_name}: ${result.evaluated_rows} of ${result.row_count} row(s), result hash ${shortHash(result.result_hash)}.`,
      );
      await refresh();
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy('');
    }
  };

  const loadPreview = async (unmask: boolean) => {
    if (!selectedSnapshotId) return;
    setBusy(unmask ? 'preview-unmask' : 'preview');
    setError('');
    setNotice('');
    try {
      const result = await getMaskedPreview(subject, projectId, selectedSnapshotId, {
        object_name: selectedObject || null,
        limit: 10,
        unmask,
      });
      setPreview(result);
      setNotice(
        unmask
          ? 'Unmasked preview loaded under ANALYST role control. Access recorded in audit.'
          : 'Masked preview loaded. Default display is masked; aggregates remain available in profiles.',
      );
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy('');
    }
  };

  const runCompare = async () => {
    if (!baseSchemaId || !targetSchemaId) {
      setError('Choose two schema snapshots to compare.');
      return;
    }
    setBusy('compare');
    setError('');
    setNotice('');
    try {
      const result = await compareSchemaSnapshots(subject, projectId, {
        base_schema_snapshot_id: baseSchemaId,
        target_schema_snapshot_id: targetSchemaId,
      });
      setNotice(
        result.material_drift
          ? `Material drift detected: ${result.stale_markers.length} dependent artifact stale marker(s).`
          : 'No material schema drift detected between the selected versions.',
      );
      setExpandedDiffId(result.id);
      await refresh();
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy('');
    }
  };

  return (
    <div className="p01-stack" data-testid="discovery-workspace">
      <section className="p01-card">
        <div className="p01-card-heading">
          <div>
            <span className="eyebrow">P03 DISCOVERY WORKSPACE</span>
            <h2>Schema discovery, profiling and drift evidence</h2>
          </div>
          <span className="p01-muted">
            Masked samples and aggregates by default · No mapping approval · No inferred FK enforcement
          </span>
        </div>
        <p className="p01-copy">
          Normalized schemas preserve native types and declared constraints. File sources keep
          explicit UNKNOWN constraints. Profiles label exact counts versus sampled estimates.
          Sensitive values are masked by default and never sent to an AI provider or written to logs.
        </p>
      </section>

      {error && (
        <div className="error-banner" role="alert" data-testid="discovery-error">
          <strong>Discovery action failed.</strong> {error}
        </div>
      )}
      {notice && (
        <div className="success-banner" role="status" data-testid="discovery-notice">
          {notice}
        </div>
      )}

      {loading && schemas.length === 0 ? (
        <div className="p01-state" data-testid="discovery-loading">
          Loading discovery evidence…
        </div>
      ) : (
        <>
          <section className="p01-card">
            <div className="p01-card-heading">
              <div>
                <span className="eyebrow">SNAPSHOTS AND SCHEMAS</span>
                <h2>Normalize schema evidence</h2>
              </div>
              <span className="p01-muted">
                {snapshots.length} snapshot(s) · {schemas.length} normalized schema(s)
              </span>
            </div>
            {snapshots.length === 0 && connections.length === 0 ? (
              <div className="empty-inline" data-testid="discovery-empty">
                No connections or snapshots exist for this project. Use Connections to register
                a read-only source and acquire a snapshot.
              </div>
            ) : (
              <>
                {connections.length > 0 && (
                  <div className="p01-action-row">
                    <label className="p01-field">
                      <span className="field-label">Connection (source or destination)</span>
                      <select
                        data-testid="discovery-connection-select"
                        className="select-input"
                        value={selectedConnectionId}
                        onChange={(event) => setSelectedConnectionId(event.target.value)}
                      >
                        {connections.map((item) => (
                          <option key={item.id} value={item.id}>
                            {item.name} · {item.connector_type} · {item.direction}
                          </option>
                        ))}
                      </select>
                    </label>
                    {connections.find((item) => item.id === selectedConnectionId)?.connector_type ===
                      'XLSX' && (
                      <label className="p01-field">
                        <span className="field-label">Worksheet</span>
                        <input
                          data-testid="discovery-worksheet-input"
                          className="text-input"
                          value={worksheet}
                          onChange={(event) => setWorksheet(event.target.value)}
                        />
                      </label>
                    )}
                    {canManage && projectActive ? (
                      <button
                        data-testid="normalize-connection-button"
                        className="p01-secondary-button"
                        disabled={Boolean(busy) || !selectedConnectionId}
                        onClick={runNormalizeConnection}
                      >
                        {busy === 'normalize-connection'
                          ? 'Normalizing…'
                          : 'Normalize connection schema'}
                      </button>
                    ) : (
                      <span className="p01-muted">
                        Read-only view. Only an ANALYST with an active project grant can normalize
                        or profile.
                      </span>
                    )}
                  </div>
                )}
                {snapshots.length > 0 && (
                  <div className="p01-action-row">
                    <label className="p01-field">
                      <span className="field-label">Snapshot</span>
                      <select
                        data-testid="discovery-snapshot-select"
                        className="select-input"
                        value={selectedSnapshotId}
                        onChange={(event) => setSelectedSnapshotId(event.target.value)}
                      >
                        {snapshots.map((item) => (
                          <option key={item.id} value={item.id}>
                            v{item.version} · {item.connector_type} · {item.row_count} row(s) ·{' '}
                            {item.selected_objects.join(', ')}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="p01-field">
                      <span className="field-label">Object</span>
                      <select
                        data-testid="discovery-object-select"
                        className="select-input"
                        value={selectedObject}
                        onChange={(event) => setSelectedObject(event.target.value)}
                      >
                        {(selectedSnapshot?.selected_objects ?? []).map((name) => (
                          <option key={name} value={name}>
                            {name}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="p01-field">
                      <span className="field-label">Optional sample rows</span>
                      <input
                        data-testid="discovery-sample-rows-input"
                        className="text-input"
                        type="number"
                        min={1}
                        value={sampleRows}
                        onChange={(event) => setSampleRows(event.target.value)}
                        placeholder="blank = exact"
                      />
                    </label>
                    {canManage && projectActive && (
                      <>
                        <button
                          data-testid="normalize-snapshot-button"
                          className="p01-secondary-button"
                          disabled={Boolean(busy) || !selectedSnapshotId}
                          onClick={runNormalizeSnapshot}
                        >
                          {busy === 'normalize-snapshot'
                            ? 'Normalizing…'
                            : 'Normalize snapshot schema'}
                        </button>
                        <button
                          data-testid="profile-button"
                          className="p01-primary-button"
                          disabled={Boolean(busy) || !selectedSnapshotId}
                          onClick={runProfile}
                        >
                          {busy === 'profile' ? 'Profiling…' : 'Run profile'}
                        </button>
                      </>
                    )}
                  </div>
                )}
              </>
            )}
          </section>

          <section className="p01-card" data-testid="schema-snapshots">
            <div className="p01-card-heading">
              <div>
                <span className="eyebrow">NORMALIZED SCHEMA REGISTRY</span>
                <h2>
                  Schema snapshots <span className="count-pill">{schemas.length}</span>
                </h2>
              </div>
              <span className="p01-muted">Unknown, declared and inferred metadata stay distinct</span>
            </div>
            {schemas.length === 0 ? (
              <div className="empty-inline" data-testid="schema-empty">
                No normalized schema snapshots yet.
              </div>
            ) : (
              <div className="p01-list">
                {schemas.map((schema) => (
                  <article
                    key={schema.id}
                    className="p01-item"
                    data-testid={`schema-card-${schema.id}`}
                  >
                    <div className="p01-item-top">
                      <strong>
                        {schema.connector_type} · {schema.direction}
                      </strong>
                      <span className="p01-muted">{formatDate(schema.created_at)}</span>
                    </div>
                    <div className="p01-meta-row">
                      <span>
                        Snapshot: <strong>{schema.snapshot_id ? shortHash(schema.snapshot_id) : 'live connection discovery'}</strong>
                      </span>
                      <span>
                        Registry: <strong>{schema.registry_version}</strong>
                      </span>
                      <span>
                        Schema hash: <code>{schema.schema_hash}</code>
                      </span>
                    </div>
                    {schema.normalized_schema.unknown_constraints.length > 0 && (
                      <div className="p01-info-note" data-testid="unknown-constraints-note">
                        <strong>Unknown constraints:</strong>
                        <ul>
                          {schema.normalized_schema.unknown_constraints.map((item) => (
                            <li key={item}>{item}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {schema.normalized_schema.unsupported_types.length > 0 && (
                      <div className="p01-info-note" data-testid="unsupported-types-note">
                        <strong>Unsupported native types (flagged, not coerced):</strong>
                        <ul>
                          {schema.normalized_schema.unsupported_types.map((item) => (
                            <li key={String(item.column)}>
                              {String(item.object)}.{String(item.column)}: {String(item.native_type)} —{' '}
                              {String(item.reason)}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {schema.normalized_schema.objects.map((object) => (
                      <div key={`${schema.id}-${object.name}`} className="discovery-object">
                        <div className="p01-meta-row">
                          <strong>{object.name}</strong>
                          <span>
                            Constraints: <strong>{object.constraint_status}</strong>
                          </span>
                          <span>
                            PK:{' '}
                            <strong>
                              {object.primary_key
                                ? object.primary_key.join(', ')
                                : object.primary_key_status}
                            </strong>
                          </span>
                        </div>
                        <div className="discovery-table-scroll">
                          <table className="p01-preview-table">
                            <thead>
                              <tr>
                                <th>Column</th>
                                <th>Native type</th>
                                <th>Normalized</th>
                                <th>Precision / length</th>
                                <th>Timezone</th>
                                <th>Nullable</th>
                                <th>Key evidence</th>
                              </tr>
                            </thead>
                            <tbody>
                              {object.columns.map((column) => (
                                <tr key={column.name}>
                                  <td>{column.name}</td>
                                  <td>
                                    {column.native_type}
                                    {column.unsupported_type && (
                                      <span className="p01-role-badge"> UNSUPPORTED</span>
                                    )}
                                  </td>
                                  <td>{column.normalized_type}</td>
                                  <td>
                                    {column.precision !== null || column.length !== null
                                      ? [
                                          column.precision !== null ? `p=${column.precision}` : '',
                                          column.scale !== null ? `s=${column.scale}` : '',
                                          column.length !== null ? `len=${column.length}` : '',
                                        ]
                                          .filter(Boolean)
                                          .join(' ')
                                      : '—'}
                                  </td>
                                  <td>
                                    {column.timezone === null
                                      ? '—'
                                      : column.timezone
                                        ? 'with time zone'
                                        : 'without time zone'}
                                  </td>
                                  <td>
                                    {column.nullable === null
                                      ? column.nullability_evidence
                                      : `${String(column.nullable)} (${column.nullability_evidence})`}
                                  </td>
                                  <td>
                                    {column.constraint_status}
                                    {column.primary_key ? ' · PK' : ''}
                                    {column.unique ? ' · UNIQUE' : ''}
                                    {column.foreign_key ? ' · FK' : ''}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    ))}
                  </article>
                ))}
              </div>
            )}
          </section>

          <section className="p01-card" data-testid="masked-preview-card">
            <div className="p01-card-heading">
              <div>
                <span className="eyebrow">MASKED SAMPLE PREVIEW</span>
                <h2>Default-masked preview and aggregates</h2>
              </div>
              <span className="p01-muted">Role-controlled unmask is audited</span>
            </div>
            <div className="p01-action-row">
              <button
                data-testid="masked-preview-button"
                className="p01-secondary-button"
                disabled={Boolean(busy) || !selectedSnapshotId}
                onClick={() => loadPreview(false)}
              >
                {busy === 'preview' ? 'Loading…' : 'Load masked preview'}
              </button>
              {canUnmask && (
                <>
                  <label className="p01-field discovery-checkbox-label">
                    <input
                      type="checkbox"
                      data-testid="unmask-checkbox"
                      checked={unmaskRequested}
                      onChange={(event) => setUnmaskRequested(event.target.checked)}
                    />
                    <span>Request unmasked values (ANALYST, audited)</span>
                  </label>
                  <button
                    data-testid="unmask-preview-button"
                    className="p01-danger-button"
                    disabled={Boolean(busy) || !selectedSnapshotId || !unmaskRequested}
                    onClick={() => loadPreview(true)}
                  >
                    {busy === 'preview-unmask' ? 'Loading…' : 'Load unmasked preview'}
                  </button>
                </>
              )}
            </div>
            <p className="p01-muted">
              Reviewers and other read-only roles always receive masked samples. Sensitive values
              are never written to audit metadata, logs, profiles or any AI provider request.
            </p>
            {preview && (
              <div className="p01-info-note" data-testid="masked-preview-result">
                <strong>
                  {preview.masking_applied ? 'Masked sample' : 'Unmasked (authorized ANALYST)'}
                </strong>{' '}
                · snapshot v{preview.version} · object {preview.object} · rows {preview.cursor + 1}–
                {preview.cursor + preview.rows.length} of {preview.total_rows} · source{' '}
                {preview.dataset_source}
                {preview.masking_applied && Object.keys(preview.masked_columns).length > 0 && (
                  <div className="p01-badge-row">
                    {Object.entries(preview.masked_columns).map(([column, rule]) => (
                      <span key={column} className="p01-role-badge">
                        {column}: {rule}
                      </span>
                    ))}
                  </div>
                )}
                <div className="discovery-table-scroll">
                  <table className="p01-preview-table">
                    <thead>
                      <tr>
                        {preview.columns.map((column) => (
                          <th key={column}>{column}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {preview.rows.map((row, index) => (
                        <tr key={index}>
                          {preview.columns.map((column) => (
                            <td key={column}>{formatValue(row[column])}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </section>

          <section className="p01-card" data-testid="profiles-list">
            <div className="p01-card-heading">
              <div>
                <span className="eyebrow">DETERMINISTIC PROFILES</span>
                <h2>
                  Quality evidence <span className="count-pill">{profiles.length}</span>
                </h2>
              </div>
              <span className="p01-muted">
                EXACT vs SAMPLED is always labelled · Inferred keys are never enforced
              </span>
            </div>
            {profiles.length === 0 ? (
              <div className="empty-inline" data-testid="profiles-empty">
                No profile results yet. Select a snapshot and run a profile.
              </div>
            ) : (
              <div className="p01-list">
                {profiles.map((item) => (
                  <article
                    key={item.id}
                    className="p01-item"
                    data-testid={`profile-card-${item.id}`}
                  >
                    <div className="p01-item-top">
                      <strong>
                        {item.object_name} ·{' '}
                        <span
                          className={`status-pill ${
                            item.profile_mode === 'EXACT' ? 'active' : 'review-required'
                          }`}
                          data-testid="profile-mode"
                        >
                          {item.profile_mode}
                          {item.profile_mode === 'SAMPLED' ? ' · SAMPLE ESTIMATE' : ''}
                        </span>
                      </strong>
                      <span className="p01-muted">{formatDate(item.created_at)}</span>
                    </div>
                    <div className="p01-meta-row">
                      <span>
                        Rows: <strong>{item.evaluated_rows} of {item.row_count}</strong>
                      </span>
                      <span>
                        Algorithm: <strong>{item.algorithm_version}</strong>
                      </span>
                      <span>
                        Result hash: <code data-testid="profile-result-hash">{item.result_hash}</code>
                      </span>
                    </div>
                    {item.result.warning && (
                      <div className="p01-info-note" data-testid="sample-warning">
                        <strong>Sample estimate:</strong> {item.result.warning}
                      </div>
                    )}
                    <div className="discovery-table-scroll">
                      <table className="p01-preview-table">
                        <thead>
                          <tr>
                            <th>Column</th>
                            <th>Type</th>
                            <th>Sensitive</th>
                            <th>Nulls / empty</th>
                            <th>Distinct / duplicates</th>
                            <th>Length</th>
                            <th>Range</th>
                            <th>Parseability</th>
                          </tr>
                        </thead>
                        <tbody>
                          {item.result.columns.map((column) => (
                            <tr key={column.name}>
                              <td>{column.name}</td>
                              <td>
                                {column.normalized_type}
                                {column.unsupported_type ? ' (unsupported)' : ''}
                              </td>
                              <td>
                                {column.sensitive ? column.sensitivity_rule ?? 'MASKED' : '—'}
                              </td>
                              <td>
                                {column.null_count} / {column.empty_string_count}
                                {column.count_scope === 'SAMPLE_ESTIMATE' ? ' (sample)' : ''}
                              </td>
                              <td>
                                {column.distinct_count} / {column.duplicate_value_count}
                              </td>
                              <td>
                                {column.length
                                  ? `${column.length.min}–${column.length.max} (avg ${column.length.avg})`
                                  : '—'}
                              </td>
                              <td>
                                {column.range_redacted
                                  ? 'REDACTED (sensitive)'
                                  : column.range
                                    ? `${column.range.min} … ${column.range.max}`
                                    : '—'}
                              </td>
                              <td>
                                {column.parseability
                                  ? `${column.parseability.target_type ?? 'none'}: ${column.parseability.parseable_count}/${column.parseability.evaluated_count}`
                                  : 'not applicable'}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    {item.result.inferred_keys.length > 0 && (
                      <div className="p01-info-note" data-testid="inferred-keys-note">
                        <strong>INFERRED candidate keys (not declared, not enforced):</strong>{' '}
                        {item.result.inferred_keys
                          .map((key) => key.columns.join(', '))
                          .join(' | ')}
                      </div>
                    )}
                  </article>
                ))}
              </div>
            )}
          </section>

          <section className="p01-card" data-testid="schema-diff-card">
            <div className="p01-card-heading">
              <div>
                <span className="eyebrow">SCHEMA DRIFT</span>
                <h2>Compare schema versions and stale readiness</h2>
              </div>
              <span className="p01-muted">Material drift marks dependent artifacts stale</span>
            </div>
            <div className="p01-action-row">
              <label className="p01-field">
                <span className="field-label">Base schema snapshot</span>
                <select
                  data-testid="base-schema-select"
                  className="select-input"
                  value={baseSchemaId}
                  onChange={(event) => setBaseSchemaId(event.target.value)}
                >
                  {schemas.map((schema) => (
                    <option key={schema.id} value={schema.id}>
                      {schema.connector_type} · {schema.direction} ·{' '}
                      {schema.snapshot_id ? `snapshot ${shortHash(schema.snapshot_id)}` : 'live'} ·{' '}
                      {shortHash(schema.schema_hash)}
                    </option>
                  ))}
                </select>
              </label>
              <label className="p01-field">
                <span className="field-label">Target schema snapshot</span>
                <select
                  data-testid="target-schema-select"
                  className="select-input"
                  value={targetSchemaId}
                  onChange={(event) => setTargetSchemaId(event.target.value)}
                >
                  {schemas.map((schema) => (
                    <option key={schema.id} value={schema.id}>
                      {schema.connector_type} · {schema.direction} ·{' '}
                      {schema.snapshot_id ? `snapshot ${shortHash(schema.snapshot_id)}` : 'live'} ·{' '}
                      {shortHash(schema.schema_hash)}
                    </option>
                  ))}
                </select>
              </label>
              {canManage && projectActive ? (
                <button
                  data-testid="compare-schema-button"
                  className="p01-primary-button"
                  disabled={Boolean(busy) || !baseSchemaId || !targetSchemaId}
                  onClick={runCompare}
                >
                  {busy === 'compare' ? 'Comparing…' : 'Compare versions'}
                </button>
              ) : (
                <span className="p01-muted">
                  Read-only view. Only an ANALYST on an active project can record a comparison.
                </span>
              )}
            </div>

            {markers.length > 0 && (
              <div className="p01-info-note" data-testid="stale-markers">
                <strong>Stale dependent artifacts:</strong>
                <ul>
                  {markers.map((marker) => (
                    <li key={marker.id}>
                      {marker.artifact_type} {shortHash(marker.artifact_id)} — {marker.stale_reason}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {diffs.length === 0 ? (
              <div className="empty-inline" data-testid="diffs-empty">
                No schema comparisons recorded yet.
              </div>
            ) : (
              <div className="p01-list">
                {diffs.map((diff) => {
                  const expanded = expandedDiffId ? expandedDiffId === diff.id : diffs.indexOf(diff) === 0;
                  return (
                    <article
                      key={diff.id}
                      className="p01-item"
                      data-testid={`diff-card-${diff.id}`}
                    >
                      <div className="p01-item-top">
                        <strong>
                          <span
                            className={`status-pill ${
                              diff.material_drift ? 'blocked' : 'active'
                            }`}
                            data-testid="diff-drift-label"
                          >
                            {diff.material_drift_label}
                          </span>{' '}
                          {diff.material_drift
                            ? `${diff.stale_markers.length} stale marker(s)`
                            : 'No dependent invalidation'}
                        </strong>
                        <span className="p01-muted">{formatDate(diff.created_at)}</span>
                      </div>
                      <div className="p01-hash-line">
                        <span>Base hash</span>
                        <code>{diff.base_schema_hash}</code>
                        <span>Target hash</span>
                        <code>{diff.target_schema_hash}</code>
                      </div>
                      <div className="p01-meta-row">
                        <span>
                          Added objects: <strong>{diff.diff.objects_added.join(', ') || 'none'}</strong>
                        </span>
                        <span>
                          Removed objects: <strong>{diff.diff.objects_removed.join(', ') || 'none'}</strong>
                        </span>
                        <span>
                          Categories: <strong>{diff.diff.drift_categories.join(', ') || 'none'}</strong>
                        </span>
                      </div>
                      {diff.diff.objects_changed.map((object) => (
                        <div key={object.object} className="p01-info-note">
                          <strong>{object.object}</strong>
                          {object.columns_added.length > 0 && (
                            <div>Columns added: {object.columns_added.join(', ')}</div>
                          )}
                          {object.columns_removed.length > 0 && (
                            <div>Columns removed: {object.columns_removed.join(', ')}</div>
                          )}
                          {object.columns_changed.map((change) => (
                            <div key={change.column}>
                              Changed {change.column}:{' '}
                              {Object.entries(change.changes)
                                .map(
                                  ([field, values]) =>
                                    `${field} ${formatValue(values.before)} → ${formatValue(values.after)}`,
                                )
                                .join('; ')}
                            </div>
                          ))}
                        </div>
                      ))}
                      <div className="p01-button-row">
                        <button
                          className="p01-secondary-button"
                          onClick={() =>
                            setExpandedDiffId(expanded ? '' : diff.id)
                          }
                        >
                          {expanded ? 'Hide evidence' : 'Show evidence'}
                        </button>
                      </div>
                      {expanded && diff.stale_markers.length > 0 && (
                        <div className="p01-info-note" data-testid="diff-stale-markers">
                          <strong>Dependent artifacts marked stale:</strong>
                          <ul>
                            {diff.stale_markers.map((marker) => (
                              <li key={marker.id}>
                                {marker.artifact_type} {marker.artifact_id} — {marker.stale_reason}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </article>
                  );
                })}
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}

export default DiscoveryWorkspace;
