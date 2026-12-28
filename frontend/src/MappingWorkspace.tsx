import { useCallback, useEffect, useState } from 'react';
import MappingReviewPanel from './MappingReviewPanel';
import {
  ApiRequestError,
  MappingDisposition,
  MappingDispositionInput,
  MappingField,
  MappingSet,
  MappingVersion,
  SchemaSnapshot,
  createMappingVersion,
  generateMappingSet,
  getMappingVersion,
  listMappingSets,
  listSchemaSnapshots,
} from './projectApi';

type Props = {
  subject: string;
  projectId: string;
  canManage: boolean;
  canReview: boolean;
  projectActive: boolean;
};

type EditRow = {
  disposition: MappingDisposition;
  source_field: string;
  reason: string;
  default_value: string;
  transform: string;
  lookup: string;
};

const DISPOSITIONS: MappingDisposition[] = [
  'AUTO_DIRECT',
  'REVIEW_REQUIRED',
  'UNMAPPED',
  'IGNORE_WITH_REASON',
  'DEFAULT',
  'TRANSFORM',
  'LOOKUP',
];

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

function rowsFromVersion(version: MappingVersion): Record<string, EditRow> {
  const rows: Record<string, EditRow> = {};
  for (const field of version.fields) {
    rows[field.target_field] = {
      disposition: field.disposition,
      source_field: field.source_field ?? '',
      reason: field.reason ?? '',
      default_value: field.default_value === null || field.default_value === undefined ? '' : formatValue(field.default_value),
      transform:
        field.transform === null || field.transform === undefined
          ? ''
          : typeof field.transform === 'string'
            ? field.transform
            : formatValue(field.transform),
      lookup:
        field.lookup === null || field.lookup === undefined
          ? ''
          : typeof field.lookup === 'string'
            ? field.lookup
            : formatValue(field.lookup),
    };
  }
  return rows;
}

function MappingWorkspace({ subject, projectId, canManage, canReview, projectActive }: Props) {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState('');
  const [schemas, setSchemas] = useState<SchemaSnapshot[]>([]);
  const [sets, setSets] = useState<MappingSet[]>([]);
  const [sourceSchemaId, setSourceSchemaId] = useState('');
  const [targetSchemaId, setTargetSchemaId] = useState('');
  const [selectedSetId, setSelectedSetId] = useState('');
  const [selectedVersionId, setSelectedVersionId] = useState('');
  const [version, setVersion] = useState<MappingVersion | null>(null);
  const [editRows, setEditRows] = useState<Record<string, EditRow>>({});
  const [expandedField, setExpandedField] = useState('');
  const [showEvidence, setShowEvidence] = useState(false);

  const writable = canManage && projectActive;

  const refresh = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [schemaList, setList] = await Promise.all([
        listSchemaSnapshots(subject, projectId),
        listMappingSets(subject, projectId),
      ]);
      setSchemas(schemaList.items);
      setSets(setList.items);
      const sourceOptions = schemaList.items.filter((item) => item.direction === 'SOURCE');
      const targetOptions = schemaList.items.filter((item) => item.direction === 'DESTINATION');
      setSourceSchemaId((current) =>
        current && sourceOptions.some((item) => item.id === current)
          ? current
          : sourceOptions[0]?.id ?? '',
      );
      setTargetSchemaId((current) =>
        current && targetOptions.some((item) => item.id === current)
          ? current
          : targetOptions[0]?.id ?? '',
      );
      setSelectedSetId((current) => {
        if (current && setList.items.some((item) => item.id === current)) {
          return current;
        }
        return setList.items[0]?.id ?? '';
      });
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setLoading(false);
    }
  }, [subject, projectId]);

  useEffect(() => {
    setVersion(null);
    setEditRows({});
    setExpandedField('');
    setNotice('');
    void refresh();
  }, [refresh]);

  const selectedSet = sets.find((item) => item.id === selectedSetId) ?? null;

  useEffect(() => {
    if (!selectedSet) {
      setSelectedVersionId('');
      setVersion(null);
      return;
    }
    setSelectedVersionId((current) =>
      current && selectedSet.versions.some((item) => item.id === current)
        ? current
        : selectedSet.versions[selectedSet.versions.length - 1]?.id ?? '',
    );
  }, [selectedSet]);

  const loadVersion = useCallback(
    async (versionId: string) => {
      if (!versionId) {
        setVersion(null);
        return;
      }
      setBusy('load-version');
      setError('');
      try {
        const loaded = await getMappingVersion(subject, projectId, versionId);
        setVersion(loaded);
        setEditRows(rowsFromVersion(loaded));
        setExpandedField('');
      } catch (cause) {
        setError(messageOf(cause));
      } finally {
        setBusy('');
      }
    },
    [subject, projectId],
  );

  useEffect(() => {
    if (selectedVersionId) {
      void loadVersion(selectedVersionId);
    } else {
      setVersion(null);
      setEditRows({});
    }
  }, [selectedVersionId, loadVersion]);

  const runGenerate = async () => {
    if (!writable || !sourceSchemaId || !targetSchemaId) return;
    setBusy('generate');
    setError('');
    setNotice('');
    try {
      const created = await generateMappingSet(subject, projectId, {
        source_schema_snapshot_id: sourceSchemaId,
        target_schema_snapshot_id: targetSchemaId,
      });
      setNotice(
        `Mapping version 1 created: ${created.fields.length} destination field(s), required coverage ${created.coverage.required_covered}/${created.coverage.required_fields}. Artifact ${shortHash(created.artifact_sha256)}.`,
      );
      const setList = await listMappingSets(subject, projectId);
      setSets(setList.items);
      setSelectedSetId(created.mapping_set_id);
      setSelectedVersionId(created.id);
      await loadVersion(created.id);
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy('');
    }
  };

  const updateRow = (targetField: string, patch: Partial<EditRow>) => {
    setEditRows((current) => ({
      ...current,
      [targetField]: { ...current[targetField], ...patch },
    }));
  };

  const saveVersion = async () => {
    if (!writable || !selectedSet || !version) return;
    setBusy('save');
    setError('');
    setNotice('');
    const dispositions: MappingDispositionInput[] = version.fields.map((field) => {
      const row = editRows[field.target_field];
      const item: MappingDispositionInput = {
        target_field: field.target_field,
        disposition: row.disposition,
        source_field: row.source_field.trim() ? row.source_field.trim() : null,
      };
      if (row.reason.trim()) item.reason = row.reason.trim();
      if (row.disposition === 'DEFAULT') item.default_value = row.default_value;
      if (row.disposition === 'TRANSFORM') item.transform = row.transform.trim();
      if (row.disposition === 'LOOKUP') item.lookup = row.lookup.trim();
      return item;
    });
    try {
      const created = await createMappingVersion(
        subject,
        projectId,
        selectedSet.id,
        version.id,
        dispositions,
      );
      setNotice(
        `Version ${created.version} saved as a new immutable draft. Parent version ${created.parent_version_id ? shortHash(created.parent_version_id) : '—'}. Required coverage ${created.coverage.required_covered}/${created.coverage.required_fields}. Artifact ${shortHash(created.artifact_sha256)}.`,
      );
      const setList = await listMappingSets(subject, projectId);
      setSets(setList.items);
      setSelectedSetId(created.mapping_set_id);
      setSelectedVersionId(created.id);
      await loadVersion(created.id);
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy('');
    }
  };

  const sourceSchemas = schemas.filter((item) => item.direction === 'SOURCE');
  const targetSchemas = schemas.filter((item) => item.direction === 'DESTINATION');
  const fields: MappingField[] = version?.fields ?? [];
  const coverage = version?.coverage ?? null;

  return (
    <div className="p01-stack" data-testid="mapping-workspace">
      <section className="p01-card">
        <div className="p01-card-heading">
          <div>
            <span className="eyebrow">P04 MAPPING STUDIO</span>
            <h2>Deterministic entity and field mapping</h2>
          </div>
          <span className="p01-muted">
            Rules {version?.rules_version ?? 'p04-rules-v1'} · Score rank only · No AI approval · No destination write
          </span>
        </div>
        <p className="p01-copy">
          Candidates come from exact typed names, approved aliases, entity evidence and type
          compatibility. Collisions, misleading aliases and incompatible types become
          REVIEW_REQUIRED. Every destination field gets one explicit disposition. Edits create a
          new immutable version and never inherit an approval.
        </p>
      </section>

      {error && (
        <div className="error-banner" role="alert" data-testid="mapping-error">
          <strong>Mapping action failed.</strong> {error}
        </div>
      )}
      {notice && (
        <div className="success-banner" role="status" data-testid="mapping-notice">
          {notice}
        </div>
      )}

      {loading && schemas.length === 0 && sets.length === 0 ? (
        <div className="p01-state" data-testid="mapping-loading">
          Loading mapping evidence…
        </div>
      ) : (
        <>
          <section className="p01-card">
            <div className="p01-card-heading">
              <div>
                <span className="eyebrow">SOURCE AND DESTINATION SCHEMAS</span>
                <h2>Generate deterministic candidates</h2>
              </div>
              <span className="p01-muted">
                {sourceSchemas.length} source schema(s) · {targetSchemas.length} destination schema(s)
              </span>
            </div>
            {sourceSchemas.length === 0 || targetSchemas.length === 0 ? (
              <div className="empty-inline" data-testid="mapping-empty">
                A normalized SOURCE schema snapshot and a normalized DESTINATION schema snapshot are
                required. Create them in Connections and Discovery first.
              </div>
            ) : (
              <div className="p01-action-row">
                <label className="p01-field">
                  <span className="field-label">Source schema snapshot</span>
                  <select
                    data-testid="source-schema-select"
                    className="select-input"
                    value={sourceSchemaId}
                    onChange={(event) => setSourceSchemaId(event.target.value)}
                  >
                    {sourceSchemas.map((schema) => (
                      <option key={schema.id} value={schema.id}>
                        {schema.connector_type} · {shortHash(schema.schema_hash)} ·{' '}
                        {schema.normalized_schema.objects.map((object) => object.name).join(', ')}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="p01-field">
                  <span className="field-label">Destination schema snapshot</span>
                  <select
                    data-testid="target-schema-select"
                    className="select-input"
                    value={targetSchemaId}
                    onChange={(event) => setTargetSchemaId(event.target.value)}
                  >
                    {targetSchemas.map((schema) => (
                      <option key={schema.id} value={schema.id}>
                        {schema.connector_type} · {shortHash(schema.schema_hash)} ·{' '}
                        {schema.normalized_schema.objects.map((object) => object.name).join(', ')}
                      </option>
                    ))}
                  </select>
                </label>
                {writable ? (
                  <button
                    data-testid="generate-mapping-button"
                    className="p01-primary-button"
                    disabled={Boolean(busy) || !sourceSchemaId || !targetSchemaId}
                    onClick={runGenerate}
                  >
                    {busy === 'generate' ? 'Generating…' : 'Generate candidates'}
                  </button>
                ) : (
                  <span className="p01-muted" data-testid="mapping-readonly-note">
                    Read-only view. Only an ANALYST with an active project grant can generate or
                    edit mapping drafts.
                  </span>
                )}
              </div>
            )}
            {sets.length > 0 && (
              <div className="p01-action-row">
                <label className="p01-field">
                  <span className="field-label">Mapping draft</span>
                  <select
                    data-testid="mapping-set-select"
                    className="select-input"
                    value={selectedSetId}
                    onChange={(event) => setSelectedSetId(event.target.value)}
                  >
                    {sets.map((item) => (
                      <option key={item.id} value={item.id}>
                        {shortHash(item.id)} · {item.versions.length} version(s) ·{' '}
                        {formatDate(item.created_at)}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="p01-field">
                  <span className="field-label">Version</span>
                  <select
                    data-testid="mapping-version-select"
                    className="select-input"
                    value={selectedVersionId}
                    onChange={(event) => setSelectedVersionId(event.target.value)}
                  >
                    {(selectedSet?.versions ?? []).map((item) => (
                      <option key={item.id} value={item.id}>
                        v{item.version} · {shortHash(item.artifact_sha256)} ·{' '}
                        {item.coverage.required_covered}/{item.coverage.required_fields} required
                      </option>
                    ))}
                  </select>
                </label>
                {version && (
                  <span className="p01-muted">
                    Selected version: <strong>v{version.version}</strong> · Artifact{' '}
                    <code data-testid="mapping-version-hash">{version.artifact_sha256}</code>
                  </span>
                )}
              </div>
            )}
            {version?.stale && (
              <div className="p01-info-note" data-testid="mapping-stale-warning">
                <strong>Schema drift warning:</strong> {version.stale_markers.length} stale
                marker(s) apply to the bound schema snapshots. Prior mappings stay readable but
                should be reviewed before later phases.
              </div>
            )}
          </section>

          {version && coverage && (
            <>
              <section className="p01-card" data-testid="mapping-coverage">
                <div className="p01-card-heading">
                  <div>
                    <span className="eyebrow">COVERAGE DASHBOARD</span>
                    <h2>
                      Version {version.version} readiness evidence
                    </h2>
                  </div>
                  <span className="p01-muted">
                    Rules {version.rules_version} · Score {version.score_version} · Approval
                    inherited: {String(version.approval_inherited)}
                  </span>
                </div>
                <div className="p01-meta-row">
                  <span>
                    Required covered:{' '}
                    <strong data-testid="coverage-required-value">
                      {coverage.required_covered} of {coverage.required_fields}
                    </strong>
                  </span>
                  <span>
                    Required coverage:{' '}
                    <strong data-testid="coverage-rate-value">
                      {coverage.required_coverage === null
                        ? 'N/A'
                        : `${Math.round(coverage.required_coverage * 1000) / 10}%`}
                    </strong>
                  </span>
                  <span>
                    Auto accepted: <strong data-testid="coverage-auto-value">{coverage.auto_accepted}</strong>
                  </span>
                  <span>
                    Review required:{' '}
                    <strong data-testid="coverage-review-value">{coverage.review_required}</strong>
                  </span>
                  <span>
                    Target fields: <strong>{coverage.target_fields}</strong>
                  </span>
                  <span>
                    Every field has explicit disposition:{' '}
                    <strong>{String(coverage.every_field_has_explicit_disposition)}</strong>
                  </span>
                </div>
                <div className="p01-hash-line">
                  <span>Source schema hash</span>
                  <code>{version.source_schema_hash}</code>
                  <span>Target schema hash</span>
                  <code>{version.target_schema_hash}</code>
                </div>
                <div className="discovery-table-scroll">
                  <table className="p01-preview-table">
                    <thead>
                      <tr>
                        <th>Destination object</th>
                        <th>Required fields</th>
                        <th>Required covered</th>
                        <th>Review required</th>
                        <th>Dispositions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {Object.entries(coverage.per_object).map(([objectName, item]) => (
                        <tr key={objectName}>
                          <td>{objectName}</td>
                          <td>{item.required_fields}</td>
                          <td>{item.required_covered}</td>
                          <td>{item.review_required}</td>
                          <td>
                            {Object.entries(item.dispositions)
                              .map(([key, value]) => `${key}: ${value}`)
                              .join(' · ')}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {coverage.uncovered_required_fields.length > 0 && (
                  <div className="p01-info-note" data-testid="uncovered-required">
                    <strong>Uncovered required fields:</strong>{' '}
                    {coverage.uncovered_required_fields.join(', ')}
                  </div>
                )}
              </section>

              <section className="p01-card" data-testid="mapping-fields">
                <div className="p01-card-heading">
                  <div>
                    <span className="eyebrow">FIELD MAPPING</span>
                    <h2>
                      Destination fields and dispositions{' '}
                      <span className="count-pill">{fields.length}</span>
                    </h2>
                  </div>
                  <span className="p01-muted">
                    Explicit disposition required · Evidence drawer per field
                  </span>
                </div>
                <div className="p01-action-row">
                  <label className="p01-field discovery-checkbox-label">
                    <input
                      type="checkbox"
                      data-testid="edit-dispositions-checkbox"
                      checked={showEvidence}
                      disabled={!writable || Boolean(busy)}
                      onChange={(event) => {
                        setShowEvidence(event.target.checked);
                        if (event.target.checked) {
                          setEditRows(rowsFromVersion(version));
                        }
                      }}
                    />
                    <span>Edit dispositions (saving creates a new version)</span>
                  </label>
                  {writable && showEvidence && (
                    <button
                      data-testid="save-version-button"
                      className="p01-primary-button"
                      disabled={Boolean(busy)}
                      onClick={saveVersion}
                    >
                      {busy === 'save' ? 'Saving…' : 'Save as new version'}
                    </button>
                  )}
                  {!writable && (
                    <span className="p01-muted">
                      Read-only: dispositions are visible but cannot be edited.
                    </span>
                  )}
                </div>
                <div className="discovery-table-scroll">
                  <table className="p01-preview-table">
                    <thead>
                      <tr>
                        <th>Destination field</th>
                        <th>Required</th>
                        <th>Status</th>
                        <th>Source field</th>
                        <th>Type</th>
                        <th>Score (rank)</th>
                        <th>Reason codes</th>
                        <th>Evidence</th>
                      </tr>
                    </thead>
                    <tbody>
                      {fields.map((field, index) => {
                        const row = editRows[field.target_field];
                        const editing = showEvidence && writable && row;
                        const expanded = expandedField === field.target_field;
                        return (
                          <tr key={field.target_field} data-testid={`mapping-field-${index}`}>
                            <td>
                              <strong>{field.target_field}</strong>
                            </td>
                            <td>{field.target_required ? 'yes' : 'no'}</td>
                            <td>
                              {editing ? (
                                <select
                                  className="select-input"
                                  data-testid={`disposition-select-${index}`}
                                  value={row.disposition}
                                  onChange={(event) =>
                                    updateRow(field.target_field, {
                                      disposition: event.target.value as MappingDisposition,
                                    })
                                  }
                                >
                                  {DISPOSITIONS.map((item) => (
                                    <option key={item} value={item}>
                                      {item}
                                    </option>
                                  ))}
                                </select>
                              ) : (
                                <span
                                  className={`status-pill ${
                                    field.disposition === 'AUTO_DIRECT'
                                      ? 'active'
                                      : field.disposition === 'REVIEW_REQUIRED' ||
                                          field.disposition === 'UNMAPPED'
                                        ? 'review-required'
                                        : 'active'
                                  }`}
                                  data-testid={`disposition-value-${index}`}
                                >
                                  {field.disposition}
                                </span>
                              )}
                            </td>
                            <td>
                              {editing ? (
                                <input
                                  className="text-input"
                                  data-testid={`source-input-${index}`}
                                  value={row.source_field}
                                  placeholder="source_object.column"
                                  onChange={(event) =>
                                    updateRow(field.target_field, {
                                      source_field: event.target.value,
                                    })
                                  }
                                />
                              ) : (
                                <code>{field.source_field ?? '—'}</code>
                              )}
                            </td>
                            <td>
                              {field.source_type ?? '—'} → {field.target_type ?? '—'}
                            </td>
                            <td>
                              {field.score} <span className="p01-muted">({field.score_version})</span>
                            </td>
                            <td>{field.reason_codes.join(', ')}</td>
                            <td>
                              <button
                                className="p01-secondary-button"
                                data-testid={`evidence-toggle-${index}`}
                                onClick={() =>
                                  setExpandedField(expanded ? '' : field.target_field)
                                }
                              >
                                {expanded ? 'Hide' : 'Evidence'}
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>

                {fields.map((field, index) => {
                  const row = editRows[field.target_field];
                  const editing = showEvidence && writable && row;
                  if (expandedField !== field.target_field) return null;
                  return (
                    <div
                      key={`drawer-${field.target_field}`}
                      className="p01-info-note"
                      data-testid={`evidence-drawer-${index}`}
                    >
                      <strong>Evidence drawer · {field.target_field}</strong>
                      <div className="p01-meta-row">
                        <span>
                          Rule: <strong>{String(field.evidence.rule ?? 'none')}</strong>
                        </span>
                        <span>
                          Alias: <strong>{String(field.evidence.alias ?? 'none')}</strong>
                        </span>
                        <span>
                          Type compatible: <strong>{String(field.evidence.type_compatible ?? 'n/a')}</strong>
                        </span>
                        <span>
                          Entity evidence: <strong>{String(field.evidence.entity_evidence ?? 'n/a')}</strong>
                        </span>
                        <span>
                          Candidates: <strong>{String(field.evidence.candidate_count ?? 0)}</strong>
                        </span>
                      </div>
                      <div>{String(field.evidence.note ?? '')}</div>
                      {field.review_reasons.length > 0 && (
                        <div>
                          <strong>Review reasons:</strong> {field.review_reasons.join(', ')}
                        </div>
                      )}
                      <div className="discovery-table-scroll">
                        <table className="p01-preview-table">
                          <thead>
                            <tr>
                              <th>Score component</th>
                              <th>Satisfied</th>
                              <th>Points</th>
                              <th>Note</th>
                            </tr>
                          </thead>
                          <tbody>
                            {field.score_components.map((component) => (
                              <tr key={component.component}>
                                <td>{component.component}</td>
                                <td>{String(component.satisfied)}</td>
                                <td>
                                  {component.points} / {component.max_points}
                                </td>
                                <td>{component.note}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      {field.candidates.length > 0 && (
                        <div className="discovery-table-scroll">
                          <table className="p01-preview-table">
                            <thead>
                              <tr>
                                <th>Candidate source field</th>
                                <th>Rule</th>
                                <th>Alias</th>
                                <th>Type compatible</th>
                                <th>Entity evidence</th>
                                <th>Blocking reasons</th>
                                <th>Score</th>
                              </tr>
                            </thead>
                            <tbody>
                              {field.candidates.map((candidate) => (
                                <tr key={candidate.source_field}>
                                  <td>
                                    <code>{candidate.source_field}</code>
                                  </td>
                                  <td>{candidate.rule}</td>
                                  <td>{candidate.alias}</td>
                                  <td>{String(candidate.type_compatible)}</td>
                                  <td>{String(candidate.entity_evidence)}</td>
                                  <td>{candidate.blocking_reasons.join(', ') || 'none'}</td>
                                  <td>{candidate.score}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      )}
                    </div>
                  );
                })}

                {showEvidence && writable && (
                  <div
                    className="p01-info-note"
                    data-testid="mapping-edit-parameters"
                  >
                    <strong>Disposition parameters</strong>
                    <p className="p01-muted">
                      Fill only the fields required by the selected disposition. Validation is
                      enforced by the backend; saving always creates a new version.
                    </p>
                    {fields.map((field, index) => {
                      const row = editRows[field.target_field];
                      if (!row) return null;
                      const needsReason =
                        row.disposition === 'IGNORE_WITH_REASON' ||
                        row.disposition === 'REVIEW_REQUIRED' ||
                        row.disposition === 'TRANSFORM' ||
                        row.disposition === 'DEFAULT' ||
                        row.disposition === 'LOOKUP';
                      return (
                        <div
                          key={`params-${field.target_field}`}
                          className="p01-action-row"
                          data-testid={`disposition-params-${index}`}
                        >
                          <strong>{field.target_field}</strong>
                          {needsReason && (
                            <label className="p01-field">
                              <span className="field-label">
                                Reason (required for IGNORE_WITH_REASON)
                              </span>
                              <input
                                className="text-input"
                                data-testid={`reason-input-${index}`}
                                value={row.reason}
                                onChange={(event) =>
                                  updateRow(field.target_field, { reason: event.target.value })
                                }
                              />
                            </label>
                          )}
                          {row.disposition === 'DEFAULT' && (
                            <label className="p01-field">
                              <span className="field-label">Default value (DEFAULT)</span>
                              <input
                                className="text-input"
                                data-testid={`default-input-${index}`}
                                value={row.default_value}
                                onChange={(event) =>
                                  updateRow(field.target_field, {
                                    default_value: event.target.value,
                                  })
                                }
                              />
                            </label>
                          )}
                          {row.disposition === 'TRANSFORM' && (
                            <label className="p01-field">
                              <span className="field-label">Transform (TRANSFORM)</span>
                              <input
                                className="text-input"
                                data-testid={`transform-input-${index}`}
                                value={row.transform}
                                placeholder="approved operation reference"
                                onChange={(event) =>
                                  updateRow(field.target_field, { transform: event.target.value })
                                }
                              />
                            </label>
                          )}
                          {row.disposition === 'LOOKUP' && (
                            <label className="p01-field">
                              <span className="field-label">Lookup (LOOKUP)</span>
                              <input
                                className="text-input"
                                data-testid={`lookup-input-${index}`}
                                value={row.lookup}
                                onChange={(event) =>
                                  updateRow(field.target_field, { lookup: event.target.value })
                                }
                              />
                            </label>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </section>

              <MappingReviewPanel
                subject={subject}
                projectId={projectId}
                versionId={version.id}
                canManage={canManage}
                canReview={canReview}
                projectActive={projectActive}
              />
            </>
          )}
        </>
      )}
    </div>
  );
}

export default MappingWorkspace;
