import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ApiRequestError,
  AcquisitionJob,
  ConnectionHealth,
  ConnectionRecord,
  ConnectorCapabilities,
  DiscoverResponse,
  SnapshotDetail,
  SnapshotPreview,
  SnapshotSummary,
  cancelAcquisition,
  createAcquisition,
  createConnection,
  discoverConnection,
  getAcquisition,
  getConnectorCapabilities,
  getSnapshotDetail,
  getSnapshotPreview,
  listConnections,
  listSnapshots,
  runAcquisition,
  testConnection,
} from './projectApi';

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

type Props = {
  subject: string;
  projectId: string;
  canManage: boolean;
  projectActive: boolean;
};

function ConnectionWorkspace({ subject, projectId, canManage, projectActive }: Props) {
  const [capabilities, setCapabilities] = useState<ConnectorCapabilities | null>(null);
  const [connections, setConnections] = useState<ConnectionRecord[]>([]);
  const [snapshots, setSnapshots] = useState<SnapshotSummary[]>([]);
  const [selectedConnectionId, setSelectedConnectionId] = useState('');
  const [health, setHealth] = useState<ConnectionHealth | null>(null);
  const [discovered, setDiscovered] = useState<DiscoverResponse | null>(null);
  const [job, setJob] = useState<AcquisitionJob | null>(null);
  const [snapshotDetail, setSnapshotDetail] = useState<SnapshotDetail | null>(null);
  const [preview, setPreview] = useState<SnapshotPreview | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState('');
  const [loading, setLoading] = useState(true);

  const [showCreate, setShowCreate] = useState(false);
  const [newName, setNewName] = useState('');
  const [newType, setNewType] = useState<'CSV' | 'XLSX' | 'POSTGRESQL'>('CSV');
  const [newDirection, setNewDirection] = useState<'SOURCE' | 'DESTINATION'>('SOURCE');
  const [newFixture, setNewFixture] = useState('synthetic_accounts_p02.csv');
  const [newHost, setNewHost] = useState('127.0.0.1');
  const [newPort, setNewPort] = useState('5432');
  const [newDatabase, setNewDatabase] = useState('');
  const [newUsername, setNewUsername] = useState('');
  const [newSslmode, setNewSslmode] = useState('prefer');
  const [newSecretRef, setNewSecretRef] = useState('');
  const [worksheet, setWorksheet] = useState('Accounts');
  const [objectsText, setObjectsText] = useState('');

  const pollRef = useRef<number | null>(null);

  const stopPolling = useCallback(() => {
    if (pollRef.current !== null) {
      window.clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }, []);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [capabilityResult, connectionList, snapshotList] = await Promise.all([
        getConnectorCapabilities(subject),
        listConnections(subject, projectId),
        listSnapshots(subject, projectId),
      ]);
      setCapabilities(capabilityResult);
      setConnections(connectionList.items);
      setSnapshots(snapshotList.items);
      setSelectedConnectionId((current) => {
        if (current && connectionList.items.some((item) => item.id === current)) {
          return current;
        }
        return connectionList.items[0]?.id ?? '';
      });
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setLoading(false);
    }
  }, [subject, projectId]);

  useEffect(() => {
    stopPolling();
    setHealth(null);
    setDiscovered(null);
    setJob(null);
    setSnapshotDetail(null);
    setPreview(null);
    setShowCreate(false);
    setNotice('');
    void refresh();
    return () => stopPolling();
  }, [refresh, stopPolling]);

  const selectedConnection =
    connections.find((item) => item.id === selectedConnectionId) ?? null;
  const connectionSnapshots = snapshots.filter(
    (item) => !selectedConnectionId || item.connection_id === selectedConnectionId,
  );

  const submitCreate = async () => {
    const name = newName.trim();
    if (!name) {
      setError('A connection name is required.');
      return;
    }
    setBusy('create');
    setError('');
    setNotice('');
    try {
      const config =
        newType === 'POSTGRESQL'
          ? {
              host: newHost.trim(),
              port: Number(newPort),
              database: newDatabase.trim(),
              username: newUsername.trim(),
              sslmode: newSslmode,
            }
          : { fixture: newFixture.trim() };
      const created = await createConnection(subject, projectId, {
        name,
        connector_type: newType,
        direction: newDirection,
        config,
        secret_ref: newType === 'POSTGRESQL' ? newSecretRef.trim() : null,
      });
      setNotice(`Connection ${created.name} registered. Secrets are referenced, not stored.`);
      setNewName('');
      setNewSecretRef('');
      setShowCreate(false);
      await refresh();
      setSelectedConnectionId(created.id);
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy('');
    }
  };

  const runTest = async () => {
    if (!selectedConnection) return;
    setBusy('test');
    setError('');
    setNotice('');
    setHealth(null);
    try {
      const result = await testConnection(subject, projectId, selectedConnection.id);
      setHealth(result);
      setNotice(`Health check passed for ${selectedConnection.name} (read-only).`);
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy('');
    }
  };

  const runDiscover = async () => {
    if (!selectedConnection) return;
    setBusy('discover');
    setError('');
    setNotice('');
    setDiscovered(null);
    try {
      const options =
        selectedConnection.connector_type === 'XLSX' ? { worksheet } : {};
      const result = await discoverConnection(subject, projectId, selectedConnection.id, options);
      setDiscovered(result);
      setNotice(
        `Schema discovered: ${result.discovered_object_count} object(s), schema hash ${shortHash(result.schema_hash)}.`,
      );
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy('');
    }
  };

  const startAcquisition = async () => {
    if (!selectedConnection) return;
    setBusy('acquire');
    setError('');
    setNotice('');
    setJob(null);
    setPreview(null);
    setSnapshotDetail(null);
    stopPolling();
    try {
      const options: Record<string, unknown> = {};
      if (selectedConnection.connector_type === 'XLSX') {
        options.worksheet = worksheet.trim();
      }
      if (selectedConnection.connector_type === 'POSTGRESQL' && objectsText.trim()) {
        options.objects = objectsText
          .split(',')
          .map((item) => item.trim())
          .filter(Boolean);
      }
      const created = await createAcquisition(subject, projectId, selectedConnection.id, options);
      setJob(created);
      pollRef.current = window.setInterval(async () => {
        try {
          const latest = await getAcquisition(subject, projectId, created.id);
          setJob(latest);
        } catch {
          // The run response updates the final job state.
        }
      }, 300);
      try {
        const finished = await runAcquisition(subject, projectId, created.id);
        stopPolling();
        setJob(finished);
        if (finished.status === 'CANCELLED') {
          setNotice('Acquisition cancelled at a safe chunk boundary. No snapshot was registered.');
        } else if (finished.status === 'COMPLETED') {
          setNotice(
            `Snapshot registered with ${finished.progress_processed} row(s).`,
          );
          await refresh();
          if (finished.snapshot_id) {
            const detail = await getSnapshotDetail(subject, projectId, finished.snapshot_id);
            setSnapshotDetail(detail);
          }
        }
      } catch (cause) {
        stopPolling();
        setError(messageOf(cause));
        try {
          setJob(await getAcquisition(subject, projectId, created.id));
        } catch {
          // Keep the sanitized error banner.
        }
      }
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy('');
    }
  };

  const cancelRunning = async () => {
    if (!job) return;
    try {
      const result = await cancelAcquisition(subject, projectId, job.id);
      setJob(result);
    } catch (cause) {
      setError(messageOf(cause));
    }
  };

  const openSnapshot = async (snapshot: SnapshotSummary) => {
    setError('');
    try {
      const [detail, previewResult] = await Promise.all([
        getSnapshotDetail(subject, projectId, snapshot.id),
        getSnapshotPreview(subject, projectId, snapshot.id, snapshot.selected_objects[0] ?? null),
      ]);
      setSnapshotDetail(detail);
      setPreview(previewResult);
    } catch (cause) {
      setError(messageOf(cause));
    }
  };

  const activeCapability = capabilities?.connector_types[newType];

  return (
    <div className="p01-stack">
      <section className="p01-card">
        <div className="p01-card-heading">
          <div>
            <span className="eyebrow">P02 CONNECTOR WORKSPACE</span>
            <h2>Read-only connections and snapshots</h2>
          </div>
          <span className="p01-muted">
            No external writes · Secrets by environment reference
          </span>
        </div>
        <p className="p01-copy">
          Source and destination inspection stay read-only. CSV, XLSX and PostgreSQL
          connectors expose only supported capabilities; unsupported capabilities fail closed.
        </p>
        {capabilities && (
          <div className="p01-badge-row" data-testid="capability-registry">
            {Object.entries(capabilities.connector_types).map(([type, entry]) => (
              <span className="p01-role-badge" key={type}>
                {type}: {Array.isArray(entry.supported_capabilities)
                  ? entry.supported_capabilities.join(', ')
                  : Object.entries(entry.supported_capabilities)
                      .map(([direction, caps]) => `${direction} [${caps.join(', ')}]`)
                      .join(' | ')}
              </span>
            ))}
          </div>
        )}
        <div className="p01-info-note">
          Denied in P02: write, execute_sql, network_scan, continuous_sync. Limits: max rows{' '}
          {capabilities?.limits.max_rows ?? 100000}, max file bytes{' '}
          {capabilities?.limits.max_file_bytes ?? 52428800}.
        </div>
      </section>

      {error && (
        <div className="error-banner" role="alert" data-testid="connections-error">
          <strong>Connector action failed.</strong> {error}
        </div>
      )}
      {notice && (
        <div className="success-banner" role="status" data-testid="connections-notice">
          {notice}
        </div>
      )}

      <section className="p01-card">
        <div className="p01-card-heading">
          <div>
            <span className="eyebrow">CONNECTIONS</span>
            <h2>
              Project connections <span className="count-pill">{connections.length}</span>
            </h2>
          </div>
          {canManage && projectActive ? (
            <button
              data-testid="new-connection-button"
              className="p01-secondary-button"
              onClick={() => setShowCreate((value) => !value)}
            >
              {showCreate ? 'Cancel' : '+ New connection'}
            </button>
          ) : (
            <span className="p01-muted">
              {projectActive
                ? 'Read-only view. Only an ANALYST with an ANALYST project grant can configure connections.'
                : 'Archived project: new connections are blocked.'}
            </span>
          )}
        </div>

        {showCreate && canManage && projectActive && (
          <div className="p01-form-block" data-testid="connection-create-form">
            <div className="p01-action-row">
              <label className="p01-field">
                <span className="field-label">Name</span>
                <input
                  data-testid="connection-name"
                  className="text-input"
                  value={newName}
                  onChange={(event) => setNewName(event.target.value)}
                  placeholder="Synthetic accounts source"
                />
              </label>
              <label className="p01-field">
                <span className="field-label">Connector type</span>
                <select
                  data-testid="connection-type"
                  className="select-input"
                  value={newType}
                  onChange={(event) =>
                    setNewType(event.target.value as 'CSV' | 'XLSX' | 'POSTGRESQL')
                  }
                >
                  <option value="CSV">CSV</option>
                  <option value="XLSX">XLSX</option>
                  <option value="POSTGRESQL">POSTGRESQL</option>
                </select>
              </label>
              <label className="p01-field">
                <span className="field-label">Direction</span>
                <select
                  data-testid="connection-direction"
                  className="select-input"
                  value={newDirection}
                  onChange={(event) =>
                    setNewDirection(event.target.value as 'SOURCE' | 'DESTINATION')
                  }
                >
                  <option value="SOURCE">SOURCE</option>
                  <option value="DESTINATION">DESTINATION</option>
                </select>
              </label>
            </div>
            {newType === 'POSTGRESQL' ? (
              <div className="p01-action-row">
                <label className="p01-field">
                  <span className="field-label">Approved host</span>
                  <input
                    data-testid="connection-host"
                    className="text-input"
                    value={newHost}
                    onChange={(event) => setNewHost(event.target.value)}
                  />
                </label>
                <label className="p01-field">
                  <span className="field-label">Port</span>
                  <input
                    data-testid="connection-port"
                    className="text-input"
                    value={newPort}
                    onChange={(event) => setNewPort(event.target.value)}
                  />
                </label>
                <label className="p01-field">
                  <span className="field-label">Database</span>
                  <input
                    data-testid="connection-database"
                    className="text-input"
                    value={newDatabase}
                    onChange={(event) => setNewDatabase(event.target.value)}
                  />
                </label>
                <label className="p01-field">
                  <span className="field-label">Read-only username</span>
                  <input
                    data-testid="connection-username"
                    className="text-input"
                    value={newUsername}
                    onChange={(event) => setNewUsername(event.target.value)}
                  />
                </label>
                <label className="p01-field">
                  <span className="field-label">sslmode</span>
                  <select
                    data-testid="connection-sslmode"
                    className="select-input"
                    value={newSslmode}
                    onChange={(event) => setNewSslmode(event.target.value)}
                  >
                    <option value="prefer">prefer</option>
                    <option value="require">require</option>
                    <option value="verify-full">verify-full</option>
                    <option value="disable">disable (local synthetic only)</option>
                  </select>
                </label>
                <label className="p01-field">
                  <span className="field-label">Secret reference (env:NAME)</span>
                  <input
                    data-testid="connection-secret-ref"
                    className="text-input"
                    value={newSecretRef}
                    onChange={(event) => setNewSecretRef(event.target.value)}
                    placeholder="env:P02_SECRET_SOURCE"
                  />
                </label>
              </div>
            ) : (
              <div className="p01-action-row">
                <label className="p01-field">
                  <span className="field-label">Synthetic fixture name</span>
                  <input
                    data-testid="connection-fixture"
                    className="text-input"
                    value={newFixture}
                    onChange={(event) => setNewFixture(event.target.value)}
                    placeholder="synthetic_accounts_p02.csv"
                  />
                </label>
              </div>
            )}
            {activeCapability && (
              <p className="p01-muted">
                {activeCapability.notes}
              </p>
            )}
            <button
              data-testid="create-connection-button"
              className="p01-primary-button"
              disabled={Boolean(busy)}
              onClick={submitCreate}
            >
              {busy === 'create' ? 'Registering…' : 'Register connection'}
            </button>
          </div>
        )}

        {loading && connections.length === 0 ? (
          <div className="empty-inline" data-testid="connections-loading">
            Loading connections…
          </div>
        ) : connections.length === 0 ? (
          <div className="empty-inline" data-testid="connections-empty">
            No connections are registered for this project.
          </div>
        ) : (
          <div className="p01-list">
            {connections.map((connection) => (
              <article
                key={connection.id}
                data-testid={`connection-card-${connection.id}`}
                className={`p01-item ${selectedConnectionId === connection.id ? 'active' : ''}`}
              >
                <div className="p01-item-top">
                  <strong>{connection.name}</strong>
                  <span className="p01-badge-row">
                    <span className="p01-role-badge">{connection.connector_type}</span>
                    <span className="p01-role-badge">{connection.direction}</span>
                    <span className="status-pill active">{connection.status}</span>
                  </span>
                </div>
                <div className="p01-meta-row">
                  <span>
                    Endpoint:{' '}
                    <strong>
                      {connection.connector_type === 'POSTGRESQL'
                        ? `${connection.config.host}:${connection.config.port}/${connection.config.database}`
                        : `fixture:${connection.config.fixture}`}
                    </strong>
                  </span>
                  <span>
                    Credential reference:{' '}
                    <strong>{connection.secret_ref ?? 'not required'}</strong>
                  </span>
                </div>
                <div className="p01-button-row">
                  <button
                    className="p01-secondary-button"
                    data-testid={`select-connection-${connection.id}`}
                    onClick={() => {
                      setSelectedConnectionId(connection.id);
                      setHealth(null);
                      setDiscovered(null);
                      setJob(null);
                      setPreview(null);
                      setSnapshotDetail(null);
                    }}
                  >
                    Select
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      {selectedConnection && (
        <section className="p01-card" data-testid="connection-actions">
          <div className="p01-card-heading">
            <div>
              <span className="eyebrow">CONNECTION ACTIONS</span>
              <h2>{selectedConnection.name}</h2>
            </div>
            <span className="p01-muted">
              {selectedConnection.connector_type} · {selectedConnection.direction}
            </span>
          </div>
          {selectedConnection.connector_type === 'XLSX' && (
            <label className="p01-field">
              <span className="field-label">Worksheet (exactly one)</span>
              <input
                data-testid="worksheet-input"
                className="text-input"
                value={worksheet}
                onChange={(event) => setWorksheet(event.target.value)}
                placeholder="Accounts"
              />
            </label>
          )}
          {selectedConnection.connector_type === 'POSTGRESQL' &&
            selectedConnection.direction === 'SOURCE' && (
              <label className="p01-field">
                <span className="field-label">Discovered objects (comma separated, optional)</span>
                <input
                  data-testid="objects-input"
                  className="text-input"
                  value={objectsText}
                  onChange={(event) => setObjectsText(event.target.value)}
                  placeholder="public.accounts, public.contacts"
                />
              </label>
            )}
          {canManage && projectActive ? (
            <div className="p01-button-row">
              <button
                data-testid="test-connection-button"
                className="p01-secondary-button"
                disabled={Boolean(busy) || job?.status === 'RUNNING'}
                onClick={runTest}
              >
                {busy === 'test' ? 'Testing…' : 'Test connection'}
              </button>
              <button
                data-testid="discover-connection-button"
                className="p01-secondary-button"
                disabled={Boolean(busy) || job?.status === 'RUNNING'}
                onClick={runDiscover}
              >
                {busy === 'discover' ? 'Discovering…' : 'Discover schema'}
              </button>
              {selectedConnection.direction === 'SOURCE' && (
                <button
                  data-testid="acquire-snapshot-button"
                  className="p01-primary-button"
                  disabled={Boolean(busy) || job?.status === 'RUNNING'}
                  onClick={startAcquisition}
                >
                  {busy === 'acquire' ? 'Acquiring…' : 'Acquire snapshot'}
                </button>
              )}
              {job && (job.status === 'RUNNING' || job.status === 'PENDING') && (
                <button
                  data-testid="cancel-acquisition-button"
                  className="p01-danger-button"
                  onClick={cancelRunning}
                >
                  {job.cancel_requested ? 'Cancelling…' : 'Cancel acquisition'}
                </button>
              )}
            </div>
          ) : (
            <div className="p01-muted-note">
              Read-only view. Connection tests, discovery and snapshot acquisition require an ANALYST
              membership with an ANALYST project grant on an active project.
            </div>
          )}

          {job && (
            <div className="p01-info-note" data-testid="acquisition-progress">
              <strong>Acquisition {job.status}</strong> · processed {job.progress_processed}
              {job.progress_total > 0 ? ` of ${job.progress_total}` : ''} rows
              {job.error_code ? ` · ${job.error_code}: ${job.error_message ?? ''}` : ''}
            </div>
          )}
          {health && (
            <div className="p01-info-note" data-testid="connection-health">
              <strong>{health.status}</strong> · {health.endpoint_label} · read_only=
              {String(health.read_only)} · TLS: {health.tls_mode}
              {health.worksheets?.length ? ` · worksheets: ${health.worksheets.join(', ')}` : ''}
              <div>{health.detail}</div>
            </div>
          )}
          {discovered && (
            <div className="p01-info-note" data-testid="discovered-schema">
              <strong>Discovered {discovered.discovered_object_count} object(s)</strong> · schema
              hash <code>{discovered.schema_hash}</code>
              {discovered.objects.map((item) => (
                <div key={item.name}>
                  <strong>{item.name}</strong>: {item.columns.map((column) => `${column.name} ${column.type}`).join(', ')}
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      <section className="p01-card">
        <div className="p01-card-heading">
          <div>
            <span className="eyebrow">IMMUTABLE SNAPSHOTS</span>
            <h2>
              Snapshot history <span className="count-pill">{connectionSnapshots.length}</span>
            </h2>
          </div>
          <span className="p01-muted">Changed input creates a new version</span>
        </div>
        {connectionSnapshots.length === 0 ? (
          <div className="empty-inline" data-testid="snapshots-empty">
            No snapshots are registered for this connection.
          </div>
        ) : (
          <div className="p01-list">
            {connectionSnapshots.map((snapshot) => (
              <article
                key={snapshot.id}
                className="p01-item"
                data-testid={`snapshot-card-${snapshot.version}`}
              >
                <div className="p01-item-top">
                  <strong data-testid="snapshot-version">Version {snapshot.version}</strong>
                  <span className="p01-muted">{formatDate(snapshot.captured_at)}</span>
                </div>
                <div className="p01-meta-row">
                  <span>{snapshot.connector_type}</span>
                  <span>Rows: <strong>{snapshot.row_count}</strong></span>
                  <span>Objects: <strong>{snapshot.selected_objects.join(', ')}</strong></span>
                </div>
                <div className="p01-hash-line">
                  <span>Content SHA-256</span>
                  <code data-testid="snapshot-content-hash">{snapshot.content_hash}</code>
                  <span>Schema SHA-256</span>
                  <code>{snapshot.schema_hash}</code>
                  <span>Manifest SHA-256</span>
                  <code>{snapshot.manifest_sha256}</code>
                </div>
                <div className="p01-button-row">
                  <button
                    className="p01-secondary-button"
                    data-testid={`preview-snapshot-${snapshot.version}`}
                    onClick={() => openSnapshot(snapshot)}
                  >
                    View sanitized preview
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
        {preview && (
          <div className="p01-info-note" data-testid="snapshot-preview">
            <strong>Sanitized preview</strong> · snapshot v{preview.version} · object{' '}
            {preview.object} · {preview.preview_row_count} preview row(s)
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
                      <td key={column}>{String(row[column] ?? '')}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
            {snapshotDetail && (
              <div className="p01-muted">
                Consistency: {String(snapshotDetail.manifest.consistency.isolation ?? 'n/a')} ·
                Manifest hash verified by stored record
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
}

export default ConnectionWorkspace;
