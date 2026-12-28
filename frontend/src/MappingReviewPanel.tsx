import { useCallback, useEffect, useState } from 'react';
import {
  ApiRequestError,
  ApprovalState,
  SemanticRun,
  decideSemanticSuggestion,
  getApprovalState,
  listSemanticRuns,
  recordMappingApproval,
  requestSemanticSuggestions,
} from './projectApi';

type Props = {
  subject: string;
  projectId: string;
  versionId: string;
  canManage: boolean;
  canReview: boolean;
  projectActive: boolean;
};

type SuggestionDecision = 'ADOPTED' | 'REJECTED' | 'RETURNED';

function messageOf(cause: unknown): string {
  if (cause instanceof ApiRequestError) {
    return cause.correlationId
      ? `${cause.message} (${cause.code}; correlation ${cause.correlationId})`
      : `${cause.message} (${cause.code})`;
  }
  return cause instanceof Error ? cause.message : 'Unexpected error.';
}

function shortHash(value: string | null): string {
  if (!value) return '—';
  return value.length > 18 ? `${value.slice(0, 12)}…${value.slice(-6)}` : value;
}

function formatDate(value: string): string {
  return new Date(value).toLocaleString();
}

function MappingReviewPanel({
  subject,
  projectId,
  versionId,
  canManage,
  canReview,
  projectActive,
}: Props) {
  const [runs, setRuns] = useState<SemanticRun[]>([]);
  const [approval, setApproval] = useState<ApprovalState | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [approvalReason, setApprovalReason] = useState('');
  const [suggestionReasons, setSuggestionReasons] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    if (!versionId) {
      setRuns([]);
      setApproval(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError('');
    try {
      const [runResponse, state] = await Promise.all([
        listSemanticRuns(subject, projectId, versionId),
        getApprovalState(subject, projectId, versionId),
      ]);
      setRuns(runResponse.items);
      setApproval(state);
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setLoading(false);
    }
  }, [subject, projectId, versionId]);

  useEffect(() => {
    setNotice('');
    void load();
  }, [load]);

  const runSuggestions = async () => {
    if (!canManage || !projectActive) return;
    setBusy('semantic');
    setError('');
    setNotice('');
    try {
      const run = await requestSemanticSuggestions(subject, projectId, versionId);
      setNotice(
        `Provider run recorded: ${run.status} · validation ${run.validation_status} · fallback ${String(
          run.fallback_used,
        )} · ${run.suggestion_count} proposal(s). Suggestions are advisory only.`,
      );
      await load();
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy('');
    }
  };

  const decideSuggestion = async (suggestionId: string, decision: SuggestionDecision) => {
    if (!canReview || !projectActive) return;
    const reason = (suggestionReasons[suggestionId] ?? '').trim();
    setBusy(`suggestion-${suggestionId}`);
    setError('');
    setNotice('');
    try {
      await decideSemanticSuggestion(subject, projectId, suggestionId, { decision, reason });
      setNotice(`Suggestion marked ${decision}. The authoritative mapping is unchanged.`);
      await load();
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy('');
    }
  };

  const decideApproval = async (decision: 'APPROVED' | 'RETURNED') => {
    if (!canReview || !approval || !projectActive) return;
    setBusy(`approval-${decision}`);
    setError('');
    setNotice('');
    try {
      const state = await recordMappingApproval(subject, projectId, versionId, {
        decision,
        reason: approvalReason.trim(),
        expected_artifact_sha256: approval.artifact_sha256,
      });
      setNotice(
        `Decision recorded: ${decision}. Approval state is ${state.approval_status}. Approval grants no execution or destination write.`,
      );
      setApprovalReason('');
      await load();
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy('');
    }
  };

  const proposed = runs.flatMap((run) =>
    run.suggestions.filter((suggestion) => suggestion.status === 'PROPOSED'),
  );

  return (
    <section className="p01-card" data-testid="mapping-review-panel">
      <div className="p01-card-heading">
        <div>
          <span className="eyebrow">P05 SEMANTIC REVIEW AND APPROVAL</span>
          <h2>AI proposals stay separate from the approved mapping</h2>
        </div>
        <span className="p01-muted">
          {approval
            ? `Approval state: ${approval.approval_status} · policy ${approval.policy_version}`
            : 'Approval state unavailable'}
        </span>
      </div>

      <p className="p01-copy">
        A provider suggestion is advisory evidence only. It never changes a disposition, score,
        coverage, approval or readiness. Deterministic rules stay authoritative.
      </p>

      {error && (
        <div className="error-banner" role="alert" data-testid="review-error">
          {error}
        </div>
      )}
      {notice && (
        <div className="success-banner" role="status" data-testid="review-notice">
          {notice}
        </div>
      )}

      {loading ? (
        <div className="p01-state" data-testid="review-loading">
          Loading review evidence…
        </div>
      ) : (
        <>
          <div className="p01-action-row">
            {canManage && projectActive ? (
              <button
                type="button"
                className="p01-primary-button"
                data-testid="request-semantic-suggestions"
                disabled={Boolean(busy)}
                onClick={runSuggestions}
              >
                {busy === 'semantic' ? 'Requesting…' : 'Request semantic suggestions'}
              </button>
            ) : (
              <span className="p01-muted" data-testid="semantic-readonly-note">
                Only an ANALYST author can request proposals. The provider is opt-in and disabled by
                default.
              </span>
            )}
            {!canReview && (
              <span className="p01-muted">
                Only a REVIEWER different from the author can decide proposals or approve this
                exact version.
              </span>
            )}
          </div>

          <h3>Provider trace</h3>
          {runs.length === 0 ? (
            <div className="empty-inline" data-testid="semantic-runs-empty">
              No provider run exists for this mapping version.
            </div>
          ) : (
            <div className="discovery-table-scroll">
              <table className="p01-preview-table" data-testid="semantic-run-table">
                <thead>
                  <tr>
                    <th>Provider / model</th>
                    <th>Status</th>
                    <th>Validation</th>
                    <th>Fallback</th>
                    <th>Duration</th>
                    <th>Proposals</th>
                    <th>Prompt hash</th>
                    <th>Recorded</th>
                  </tr>
                </thead>
                <tbody>
                  {runs.map((run) => (
                    <tr key={run.id}>
                      <td>
                        {run.provider} / {run.model}
                      </td>
                      <td>{run.status}</td>
                      <td>{run.validation_status}</td>
                      <td>{String(run.fallback_used)}</td>
                      <td>{run.duration_ms} ms</td>
                      <td>
                        {run.suggestion_count} proposed · {run.rejected_count} rejected
                      </td>
                      <td>
                        <code>{shortHash(run.prompt_sha256)}</code>
                      </td>
                      <td>{formatDate(run.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <h3>Proposals for human review</h3>
          {proposed.length === 0 ? (
            <div className="empty-inline" data-testid="semantic-suggestions-empty">
              No open proposal. Fallback keeps unresolved fields deterministic.
            </div>
          ) : (
            <div className="discovery-table-scroll">
              <table className="p01-preview-table" data-testid="semantic-suggestion-table">
                <thead>
                  <tr>
                    <th>Target field</th>
                    <th>Proposed source</th>
                    <th>Transform</th>
                    <th>Reason</th>
                    <th>Reviewer decision</th>
                  </tr>
                </thead>
                <tbody>
                  {proposed.map((suggestion) => (
                    <tr key={suggestion.id}>
                      <td>
                        <code>{suggestion.target_field}</code>
                      </td>
                      <td>
                        <code>{suggestion.source_field}</code>
                      </td>
                      <td>{suggestion.transform ?? '—'}</td>
                      <td>{suggestion.reason}</td>
                      <td>
                        {canReview && projectActive ? (
                          <div className="p01-action-row">
                            <label className="p01-field">
                              <span className="field-label">Decision reason</span>
                              <input
                                className="text-input"
                                data-testid={`suggestion-reason-${suggestion.id}`}
                                value={suggestionReasons[suggestion.id] ?? ''}
                                onChange={(event) =>
                                  setSuggestionReasons((current) => ({
                                    ...current,
                                    [suggestion.id]: event.target.value,
                                  }))
                                }
                              />
                            </label>
                            <button
                              type="button"
                              className="p01-secondary-button"
                              data-testid={`suggestion-adopt-${suggestion.id}`}
                              disabled={Boolean(busy)}
                              onClick={() => decideSuggestion(suggestion.id, 'ADOPTED')}
                            >
                              Adopt
                            </button>
                            <button
                              type="button"
                              className="p01-secondary-button"
                              data-testid={`suggestion-return-${suggestion.id}`}
                              disabled={Boolean(busy)}
                              onClick={() => decideSuggestion(suggestion.id, 'RETURNED')}
                            >
                              Return
                            </button>
                            <button
                              type="button"
                              className="p01-secondary-button"
                              data-testid={`suggestion-reject-${suggestion.id}`}
                              disabled={Boolean(busy)}
                              onClick={() => decideSuggestion(suggestion.id, 'REJECTED')}
                            >
                              Reject
                            </button>
                          </div>
                        ) : (
                          <span className="p01-muted">Awaiting an independent reviewer.</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <h3>Approval snapshot and history</h3>
          {approval && (
            <>
              <div className="p01-meta-row" data-testid="approval-state">
                <span>
                  Status: <strong>{approval.approval_status}</strong>
                </span>
                <span>
                  Exact version: <strong>v{approval.version}</strong>
                </span>
                <span>
                  Latest version: <strong>{String(approval.is_latest_version)}</strong>
                </span>
                <span>
                  Artifact: <code data-testid="approval-artifact-hash">{shortHash(approval.artifact_sha256)}</code>
                </span>
                <span>
                  Approvable now: <strong>{String(approval.can_approve)}</strong>
                </span>
              </div>
              {approval.approval_status === 'APPROVED_STALE' && (
                <div className="error-banner" role="alert" data-testid="approval-stale">
                  <strong>Approval is stale.</strong> Reasons:{' '}
                  {approval.stale_reasons.join(', ') || 'none recorded'}. A new independent
                  decision is required.
                </div>
              )}
              {approval.unresolved_required_fields.length > 0 && (
                <div className="p01-info-note" data-testid="approval-unresolved">
                  <strong>Required unresolved items block approval:</strong>{' '}
                  {approval.unresolved_required_fields.join(', ')}
                </div>
              )}
              <div className="p01-hash-line">
                <span>Source schema hash</span>
                <code>{shortHash(approval.current_approval?.source_schema_hash ?? null)}</code>
                <span>Target schema hash</span>
                <code>{shortHash(approval.current_approval?.target_schema_hash ?? null)}</code>
              </div>
              {canReview && projectActive ? (
                <div className="p01-action-row">
                  <label className="p01-field">
                    <span className="field-label">Approval or return reason (required)</span>
                    <input
                      className="text-input"
                      data-testid="approval-reason"
                      value={approvalReason}
                      maxLength={500}
                      onChange={(event) => setApprovalReason(event.target.value)}
                    />
                  </label>
                  <button
                    type="button"
                    className="p01-primary-button"
                    data-testid="approval-approve-button"
                    disabled={Boolean(busy) || !approval.can_approve}
                    onClick={() => decideApproval('APPROVED')}
                  >
                    {busy === 'approval-APPROVED' ? 'Recording…' : 'Approve exact version'}
                  </button>
                  <button
                    type="button"
                    className="p01-secondary-button"
                    data-testid="approval-return-button"
                    disabled={Boolean(busy)}
                    onClick={() => decideApproval('RETURNED')}
                  >
                    Return for revision
                  </button>
                </div>
              ) : (
                <span className="p01-muted" data-testid="approval-readonly-note">
                  Approval requires a REVIEWER grant and a reviewer different from the author.
                </span>
              )}
              {approval.history.length === 0 ? (
                <div className="empty-inline" data-testid="approval-history-empty">
                  No approval or return decision exists for this version.
                </div>
              ) : (
                <div className="discovery-table-scroll">
                  <table className="p01-preview-table" data-testid="approval-history-table">
                    <thead>
                      <tr>
                        <th>Decision</th>
                        <th>Version</th>
                        <th>Artifact hash</th>
                        <th>Policy</th>
                        <th>Valid now</th>
                        <th>Stale reasons</th>
                        <th>Reason</th>
                        <th>Recorded</th>
                      </tr>
                    </thead>
                    <tbody>
                      {approval.history.map((item) => (
                        <tr key={item.id}>
                          <td>{item.decision}</td>
                          <td>v{item.mapping_version}</td>
                          <td>
                            <code>{shortHash(item.artifact_sha256)}</code>
                          </td>
                          <td>{item.policy_version}</td>
                          <td>{String(item.valid)}</td>
                          <td>{item.stale_reasons.join(', ') || 'none'}</td>
                          <td>{item.reason}</td>
                          <td>{formatDate(item.created_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <p className="p01-muted" data-testid="approval-note">
                {approval.note}
              </p>
            </>
          )}
        </>
      )}
    </section>
  );
}

export default MappingReviewPanel;
