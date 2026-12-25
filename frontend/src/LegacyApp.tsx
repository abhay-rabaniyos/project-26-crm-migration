import { ChangeEvent, useEffect, useMemo, useState } from 'react';
import {
  analyzeMigration,
  AuditEntry,
  DemoScenario,
  getAudit,
  getScenarios,
  Mapping,
  MigrationRequest,
  MigrationResult,
  SchemaProfile,
  TransformationStep,
} from './api';

type Page = 'overview' | 'new-case' | 'result' | 'history' | 'advanced';
type CaseRecord = {
  id: string;
  caseName: string;
  createdAt: string;
  request: MigrationRequest;
  result: MigrationResult;
  reviewStatus: 'Pending' | 'Reviewed' | 'Accepted';
};

const STORAGE_KEY = 'crm-migration-recent-cases';

const statusClass = (status: string) => status.toLowerCase().replace(/_/g, '-');

function LegacyApp({ onOpenWorkspace }: { onOpenWorkspace: () => void }) {
  const [page, setPage] = useState<Page>('overview');
  const [scenarios, setScenarios] = useState<DemoScenario[]>([]);
  const [selectedScenario, setSelectedScenario] = useState('');
  const [caseName, setCaseName] = useState('');
  const [requestText, setRequestText] = useState('');
  const [request, setRequest] = useState<MigrationRequest | null>(null);
  const [inputValid, setInputValid] = useState(true);
  const [result, setResult] = useState<MigrationResult | null>(null);
  const [resultRequest, setResultRequest] = useState<MigrationRequest | null>(null);
  const [cases, setCases] = useState<CaseRecord[]>(loadCases);
  const [audit, setAudit] = useState<AuditEntry[]>([]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [reviewStatus, setReviewStatus] = useState<CaseRecord['reviewStatus']>('Pending');

  useEffect(() => {
    Promise.all([getScenarios(), getAudit()])
      .then(([scenarioItems, auditItems]) => {
        setScenarios(scenarioItems);
        setAudit(auditItems);
        const first = scenarioItems[0];
        if (first) {
          setSelectedScenario(first.id);
          setCaseName(`${first.name} case`);
          setRequest(first.request);
          setRequestText(JSON.stringify(first.request, null, 2));
        }
      })
      .catch((cause: Error) => setError(`Could not load workspace data: ${cause.message}`));
  }, []);

  useEffect(() => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(cases));
  }, [cases]);

  const navigate = (nextPage: Page) => {
    setPage(nextPage);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const chooseScenario = (id: string) => {
    const scenario = scenarios.find((item) => item.id === id);
    setSelectedScenario(id);
    setError('');
    if (!scenario) return;
    setCaseName(`${scenario.name} case`);
    setRequest(scenario.request);
    setRequestText(JSON.stringify(scenario.request, null, 2));
    setInputValid(true);
  };

  const updateJson = (value: string) => {
    setRequestText(value);
    try {
      setRequest(JSON.parse(value) as MigrationRequest);
      setInputValid(true);
      setError('');
    } catch {
      setInputValid(false);
      setError('Correct the JSON input before running the analysis.');
    }
  };

  const uploadJson = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    try {
      const parsed = JSON.parse(await file.text()) as MigrationRequest;
      if (!parsed.source_schema?.tables?.length || !parsed.destination_schema?.tables?.length) {
        throw new Error('JSON must include source_schema and destination_schema tables.');
      }
      setSelectedScenario('');
      setCaseName(file.name.replace(/\.json$/i, ''));
      setRequest(parsed);
      setRequestText(JSON.stringify(parsed, null, 2));
      setInputValid(true);
      setError('');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to read the selected JSON file.');
    } finally {
      event.target.value = '';
    }
  };

  const runAnalysis = async () => {
    if (!request || !inputValid || !caseName.trim()) {
      setError('Add a case name and valid schema input before running the analysis.');
      return;
    }
    setLoading(true);
    setError('');
    try {
      const analysis = await analyzeMigration(request);
      const record: CaseRecord = {
        id: analysis.workflow_id,
        caseName: caseName.trim(),
        createdAt: new Date().toISOString(),
        request,
        result: analysis,
        reviewStatus: 'Pending',
      };
      setResult(analysis);
      setResultRequest(request);
      setReviewStatus('Pending');
      setCases((current) => [record, ...current.filter((item) => item.id !== record.id)].slice(0, 12));
      setAudit(await getAudit());
      navigate('result');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Analysis failed.');
    } finally {
      setLoading(false);
    }
  };

  const openCase = (record: CaseRecord) => {
    setResult(record.result);
    setResultRequest(record.request);
    setReviewStatus(record.reviewStatus);
    setCaseName(record.caseName);
    navigate('result');
  };

  const updateReviewStatus = (nextStatus: CaseRecord['reviewStatus']) => {
    setReviewStatus(nextStatus);
    if (!result) return;
    setCases((current) =>
      current.map((item) => item.id === result.workflow_id ? { ...item, reviewStatus: nextStatus } : item),
    );
  };

  const selectedScenarioDetails = scenarios.find((item) => item.id === selectedScenario);

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <button className="brand" onClick={() => navigate('overview')} aria-label="Migration Intelligence home">
          <span className="brand-mark">MI</span>
          <span><strong>Migration</strong><small>Intelligence</small></span>
        </button>
        <nav aria-label="Primary navigation">
          <p className="nav-label">WORKSPACE</p>
          <NavButton active={page === 'overview'} icon="⌂" label="Overview" onClick={() => navigate('overview')} />
          <NavButton active={page === 'new-case'} icon="+" label="New mapping case" onClick={() => navigate('new-case')} />
          <NavButton active={page === 'result'} icon="✓" label="Recommendation" disabled={!result} onClick={() => navigate('result')} />
          <NavButton active={page === 'history'} icon="↺" label="Recent cases" onClick={() => navigate('history')} />
          <p className="nav-label secondary-label">SUPPORT</p>
          <NavButton active={page === 'advanced'} icon="⌁" label="Advanced & Audit" onClick={() => navigate('advanced')} />
          <p className="nav-label secondary-label">LEGACY REFERENCE</p>
          <button className="nav-item" onClick={onOpenWorkspace}>
            <span>←</span>P01 project workspace
          </button>
        </nav>
        <div className="sidebar-footer">
          <span className="online-dot" /> AA008 advisory demo
          <small>Legacy in-memory reference view</small>
        </div>
      </aside>

      <main>
        <header className="topbar">
          <div>
            <span className="breadcrumb">CRM Migration</span>
            <strong>{pageTitle(page)}</strong>
          </div>
          <div className="top-status"><span className="online-dot" /> Analysis service available</div>
        </header>

        <div className="content">
          {error && <div className="error-banner" role="alert"><strong>Unable to continue.</strong> {error}</div>}

          {page === 'overview' && (
            <Overview
              cases={cases}
              onNewCase={() => navigate('new-case')}
              onOpenCase={openCase}
              onHistory={() => navigate('history')}
            />
          )}

          {page === 'new-case' && (
            <NewCase
              caseName={caseName}
              setCaseName={setCaseName}
              scenarios={scenarios}
              selectedScenario={selectedScenario}
              selectedScenarioDetails={selectedScenarioDetails}
              chooseScenario={chooseScenario}
              requestText={requestText}
              updateJson={updateJson}
              uploadJson={uploadJson}
              inputValid={inputValid}
              loading={loading}
              runAnalysis={runAnalysis}
            />
          )}

          {page === 'result' && result && resultRequest && (
            <ResultView
              caseName={caseName}
              request={resultRequest}
              result={result}
              reviewStatus={reviewStatus}
              updateReviewStatus={updateReviewStatus}
              onEdit={() => navigate('new-case')}
              onAdvanced={() => navigate('advanced')}
            />
          )}

          {page === 'history' && (
            <History cases={cases} onOpenCase={openCase} onNewCase={() => navigate('new-case')} />
          )}

          {page === 'advanced' && (
            <AdvancedView result={result} audit={audit} onNewCase={() => navigate('new-case')} />
          )}

          {page === 'result' && !result && <NoResult onNewCase={() => navigate('new-case')} />}
          <footer>CRM Data Migration Mapping Intelligence · No production migration writes</footer>
        </div>
      </main>
    </div>
  );
}

function NavButton({
  active,
  icon,
  label,
  disabled,
  onClick,
}: {
  active: boolean;
  icon: string;
  label: string;
  disabled?: boolean;
  onClick: () => void;
}) {
  return (
    <button className={`nav-item ${active ? 'active' : ''}`} disabled={disabled} onClick={onClick}>
      <span>{icon}</span>{label}
    </button>
  );
}

function Overview({
  cases,
  onNewCase,
  onOpenCase,
  onHistory,
}: {
  cases: CaseRecord[];
  onNewCase: () => void;
  onOpenCase: (record: CaseRecord) => void;
  onHistory: () => void;
}) {
  const readyCount = cases.filter((item) => item.result.status === 'READY').length;
  const reviewCount = cases.filter((item) => item.result.status !== 'READY').length;
  return (
    <>
      <section className="hero">
        <div>
          <span className="eyebrow">DATA OPERATIONS · CRM MIGRATION</span>
          <h1>Plan safer CRM migrations with clear, evidence-based mappings.</h1>
          <p>Submit source and target schemas, review the recommended field plan, and resolve any risks before migration.</p>
          <button className="primary-button" onClick={onNewCase}>Start a mapping case <span>→</span></button>
        </div>
        <div className="hero-panel">
          <span className="hero-icon">⇄</span>
          <strong>Business workflow</strong>
          <ol>
            <li><b>1</b><span>Provide schema context</span></li>
            <li><b>2</b><span>Review the recommendation</span></li>
            <li><b>3</b><span>Resolve or accept the plan</span></li>
          </ol>
        </div>
      </section>

      <section className="metric-grid" aria-label="Workspace summary">
        <MetricCard label="RECENT CASES" value={String(cases.length)} foot="Stored on this device" />
        <MetricCard label="READY FOR ACTION" value={String(readyCount)} foot="No blocking issues" />
        <MetricCard label="NEEDS REVIEW" value={String(reviewCount)} foot="Review or resolve before use" />
      </section>

      <section className="section-block">
        <div className="section-heading">
          <div><span className="eyebrow">CONTINUE WORK</span><h2>Recent mapping cases</h2></div>
          {cases.length > 0 && <button className="text-button" onClick={onHistory}>View all cases →</button>}
        </div>
        {cases.length ? <div className="case-grid">{cases.slice(0, 3).map((item) => (
          <CaseCard key={item.id} record={item} onOpen={() => onOpenCase(item)} />
        ))}</div> : <EmptyPanel title="No mapping cases yet" copy="Start your first case with a sample scenario or upload schema JSON." action="Create a case" onAction={onNewCase} />}
      </section>
    </>
  );
}

function NewCase({
  caseName,
  setCaseName,
  scenarios,
  selectedScenario,
  selectedScenarioDetails,
  chooseScenario,
  requestText,
  updateJson,
  uploadJson,
  inputValid,
  loading,
  runAnalysis,
}: {
  caseName: string;
  setCaseName: (value: string) => void;
  scenarios: DemoScenario[];
  selectedScenario: string;
  selectedScenarioDetails?: DemoScenario;
  chooseScenario: (id: string) => void;
  requestText: string;
  updateJson: (value: string) => void;
  uploadJson: (event: ChangeEvent<HTMLInputElement>) => void;
  inputValid: boolean;
  loading: boolean;
  runAnalysis: () => void;
}) {
  return (
    <>
      <PageHeading eyebrow="NEW MAPPING CASE" title="Provide the schemas to analyze" copy="Start with a representative scenario or upload your own schema JSON. The analysis does not write to CRM." />
      <section className="form-card">
        <div className="form-section">
          <div className="step-number">1</div>
          <div className="form-section-content">
            <h2>Identify this case</h2>
            <p>Use a name that helps your team recognize the migration.</p>
            <label className="field-label" htmlFor="case-name">Case name</label>
            <input id="case-name" className="text-input" value={caseName} onChange={(event) => setCaseName(event.target.value)} placeholder="e.g. Contacts to Unified CRM" />
          </div>
        </div>

        <div className="form-section">
          <div className="step-number">2</div>
          <div className="form-section-content">
            <h2>Choose source context</h2>
            <p>Select a sample to learn the workflow or upload schema JSON for your case.</p>
            <div className="choice-grid">
              <label>
                <span className="field-label">Scenario template</span>
                <select className="select-input" value={selectedScenario} onChange={(event) => chooseScenario(event.target.value)}>
                  <option value="">Custom JSON</option>
                  {scenarios.map((scenario) => <option key={scenario.id} value={scenario.id}>{scenario.name}</option>)}
                </select>
              </label>
              <label className="upload-zone">
                <input type="file" accept=".json,application/json" onChange={uploadJson} />
                <span className="upload-icon">↑</span>
                <strong>Upload schema JSON</strong>
                <small>Source, target, samples and aliases</small>
              </label>
            </div>
            {selectedScenarioDetails && <div className="scenario-note"><strong>{selectedScenarioDetails.name}</strong><span>{selectedScenarioDetails.description}</span></div>}
          </div>
        </div>

        <div className="form-section">
          <div className="step-number">3</div>
          <div className="form-section-content">
            <details className="json-details" open>
              <summary><span><strong>Review schema input</strong><small>JSON is validated before analysis</small></span><span className={`input-state ${inputValid ? 'valid' : 'invalid'}`}>{inputValid ? 'Valid format' : 'Needs correction'}</span></summary>
              <textarea aria-label="Migration request JSON" value={requestText} onChange={(event) => updateJson(event.target.value)} spellCheck={false} />
            </details>
          </div>
        </div>

        <div className="form-actions">
          <div><strong>Ready to analyze?</strong><span>The recommendation is deterministic and evidence-based.</span></div>
          <button className="primary-button" disabled={!inputValid || loading || !caseName.trim()} onClick={runAnalysis}>
            {loading ? <><span className="spinner" /> Analyzing schemas…</> : <>Generate recommendation <span>→</span></>}
          </button>
        </div>
      </section>
    </>
  );
}

function ResultView({
  caseName,
  request,
  result,
  reviewStatus,
  updateReviewStatus,
  onEdit,
  onAdvanced,
}: {
  caseName: string;
  request: MigrationRequest;
  result: MigrationResult;
  reviewStatus: CaseRecord['reviewStatus'];
  updateReviewStatus: (status: CaseRecord['reviewStatus']) => void;
  onEdit: () => void;
  onAdvanced: () => void;
}) {
  const reviewMappings = result.mappings.filter((mapping) => mapping.status === 'REVIEW' || mapping.status === 'UNMAPPED');
  const action = recommendationAction(result.status);
  const sourceFields = countFields(request.source_schema);
  const targetFields = countFields(request.destination_schema);

  return (
    <>
      <PageHeading eyebrow="MAPPING RECOMMENDATION" title={caseName || 'Migration recommendation'} copy={`${request.source_schema.name} → ${request.destination_schema.name} · ${sourceFields} source fields · ${targetFields} target fields`} />

      <section className={`recommendation-banner ${statusClass(result.status)}`}>
        <div className="recommendation-icon">{result.status === 'READY' ? '✓' : result.status === 'BLOCKED' ? '!' : '?'}</div>
        <div className="recommendation-copy">
          <span className="eyebrow">RECOMMENDED BUSINESS ACTION</span>
          <h2>{action.title}</h2>
          <p>{action.description}</p>
          <div className="recommendation-meta">
            <span><strong>{Math.round(result.score * 100)}%</strong> mapping confidence</span>
            <span><strong>{Math.round(result.validation.required_coverage * 100)}%</strong> required-field coverage</span>
            <span><strong>{result.validation.review_count}</strong> item(s) to review</span>
          </div>
        </div>
        <div className="recommendation-action">
          <span className={`status-pill ${statusClass(result.status)}`}>{businessStatus(result.status)}</span>
          {result.status === 'READY' && (
            <button className="primary-button" disabled={reviewStatus === 'Accepted'} onClick={() => updateReviewStatus('Accepted')}>
              {reviewStatus === 'Accepted' ? 'Recommendation accepted' : 'Accept recommendation'}
            </button>
          )}
          {result.status === 'REVIEW_REQUIRED' && (
            <button className="primary-button" disabled={reviewStatus === 'Reviewed'} onClick={() => updateReviewStatus('Reviewed')}>
              {reviewStatus === 'Reviewed' ? 'Review recorded' : 'Record review'}
            </button>
          )}
          {result.status === 'BLOCKED' && <button className="secondary-button" onClick={onEdit}>Resolve source fields</button>}
        </div>
      </section>

      {reviewStatus !== 'Pending' && <div className="success-banner"><strong>{reviewStatus === 'Accepted' ? 'Recommendation accepted.' : 'Review recorded.'}</strong> This decision is saved on this device for your recent case history.</div>}

      <section className="content-grid">
        <div className="main-column">
          <section className="panel">
            <SectionHeading eyebrow="FIELD PLAN" title="Recommended mappings" count={result.mappings.length} copy="Review the proposed source-to-target action and the evidence behind it." />
            <div className="table-wrap">
              <table>
                <thead><tr><th>Source field</th><th>Target field</th><th>Recommendation</th><th>Confidence</th></tr></thead>
                <tbody>{result.mappings.map((mapping) => <MappingRow key={mapping.target_field} mapping={mapping} />)}</tbody>
              </table>
            </div>
          </section>

          <section className="panel">
            <SectionHeading eyebrow="WHY" title="Evidence and reasoning" count={result.mappings.length} copy="Open each field to see the matching evidence and sample preview." />
            <div className="evidence-list">{result.mappings.map((mapping) => (
              <MappingEvidence key={mapping.target_field} mapping={mapping} profile={result.schema_profile} transformations={result.transformation_plan} />
            ))}</div>
          </section>
        </div>

        <aside className="side-column">
          <section className="panel action-panel">
            <span className="eyebrow">NEXT ACTION</span>
            <h2>{action.nextStep}</h2>
            <p>{action.guidance}</p>
            {result.status === 'BLOCKED' && reviewMappings.length > 0 && <ul>{reviewMappings.map((mapping) => <li key={mapping.target_field}><strong>{mapping.target_field}</strong><span>{mapping.status === 'REVIEW' ? 'Requires a source or valid default' : 'Optional target is not mapped'}</span></li>)}</ul>}
          </section>

          <section className="panel">
            <SectionHeading eyebrow="VALIDATION" title="Readiness checks" count={result.validation.issues.length} />
            <div className="check-grid">
              <CheckMetric label="Required fields" value={`${result.validation.required_targets_covered}/${result.validation.required_targets}`} />
              <CheckMetric label="Relationships" value={`${result.validation.relationship_count - result.validation.relationship_conflicts}/${result.validation.relationship_count}`} />
            </div>
            {result.validation.issues.length ? <div className="issue-list">{result.validation.issues.map((issue, index) => (
              <div className={`issue ${issue.severity}`} key={`${issue.code}-${index}`}><span>!</span><div><strong>{issue.code.replace(/_/g, ' ')}</strong><p>{issue.message}</p></div></div>
            ))}</div> : <div className="success-note">All validation checks passed.</div>}
          </section>

          <section className="panel compact-panel">
            <span className="eyebrow">EVIDENCE AVAILABLE</span>
            <h3>Explainability & Audit</h3>
            <p>Review the triggered rules, agent contributions, routing decision and audit reference.</p>
            <button className="text-button" onClick={onAdvanced}>Open Advanced & Audit →</button>
          </section>
        </aside>
      </section>
    </>
  );
}

function History({
  cases,
  onOpenCase,
  onNewCase,
}: {
  cases: CaseRecord[];
  onOpenCase: (record: CaseRecord) => void;
  onNewCase: () => void;
}) {
  return (
    <>
      <PageHeading eyebrow="RECENT CASES" title="Migration case history" copy="Cases are stored locally in this browser so you can revisit recommendations and review decisions." />
      {cases.length ? <div className="history-list">{cases.map((item) => <CaseCard key={item.id} record={item} onOpen={() => onOpenCase(item)} wide />)}</div> : <EmptyPanel title="No recent cases" copy="Run your first mapping analysis to create a case." action="Create a case" onAction={onNewCase} />}
    </>
  );
}

function AdvancedView({ result, audit, onNewCase }: { result: MigrationResult | null; audit: AuditEntry[]; onNewCase: () => void }) {
  return (
    <>
      <PageHeading eyebrow="ADVANCED & AUDIT" title="Technical explainability" copy="Inspect the agent contributions, deterministic rules, routing trace and audit evidence. This view is optional for normal business review." />
      {!result ? <EmptyPanel title="No current analysis" copy="Run a mapping case to inspect its technical trace." action="Create a case" onAction={onNewCase} /> : (
        <>
          <section className="panel advanced-summary">
            <div><span className="eyebrow">RUN REFERENCE</span><strong>{result.audit_reference}</strong><small>Workflow: {result.workflow_id}</small></div>
            <div><span className="eyebrow">ROUTE</span><strong>{result.route.route_name}</strong><small>{result.route.deterministic_test}</small></div>
            <div><span className="eyebrow">CONTROLLED LLM</span><strong>{result.llm_trace.llm_used ? 'Used' : 'Not used'}</strong><small>{result.llm_trace.status} · {result.llm_trace.validation_status}</small></div>
          </section>

          <section className="panel">
            <SectionHeading eyebrow="DETERMINISTIC RULES" title="Triggered rules" count={result.triggered_rules.length} />
            <div className="rule-list">{result.triggered_rules.map((rule) => <span key={rule}>{describeRule(rule)}</span>)}</div>
            <p className="explanation-text">{result.explanation}</p>
          </section>

          <section className="panel">
            <SectionHeading eyebrow="AGENT TRACE" title="Agent contributions" count={result.agent_sequence.length} />
            <div className="agent-list">{result.agent_sequence.map((name, index) => {
              const agent = result.agent_outputs.find((item) => item.agent === name);
              return agent ? <details className="agent-card" key={name}>
                <summary><span>{String(index + 1).padStart(2, '0')}</span><strong>{name}</strong><small>{agent.evidence_count} evidence items</small><b>View details</b></summary>
                <div><p>{agent.responsibility}</p><p><strong>Conclusion:</strong> {agent.summary}</p><h4>Inputs</h4><ul>{agent.input_summary.map((item, itemIndex) => <li key={itemIndex}>{item}</li>)}</ul><h4>Context updates</h4><div className="context-tags">{agent.context_updates.map((item) => <code key={item}>{item}</code>)}</div><h4>Structured output</h4><pre>{JSON.stringify(getStructuredOutput(agent, result), null, 2)}</pre></div>
              </details> : null;
            })}</div>
          </section>

          <section className="panel">
            <SectionHeading eyebrow="ORCHESTRATION" title="Execution and routing trace" count={result.graph_trace.length} />
            <div className="trace-list">{result.graph_trace.map((node, index) => <span key={`${node}-${index}`}><b>{index + 1}</b>{node}</span>)}</div>
            <div className="route-detail"><strong>{result.route.outcome}</strong>{result.route.evidence.map((item) => <p key={item}>{item}</p>)}</div>
          </section>

          <section className="panel">
            <SectionHeading eyebrow="AUDIT HISTORY" title="Recorded runs" count={audit.length} />
            {audit.length ? <div className="audit-list">{audit.slice(0, 10).map((entry) => (
              <details className="audit-row" key={entry.audit_reference}>
                <summary><span><strong>{entry.audit_reference}</strong><small>{entry.source_schema_name} → {entry.destination_schema_name}</small></span><span className={`status-pill ${statusClass(entry.final_status)}`}>{businessStatus(entry.final_status)}</span><b>View</b></summary>
                <div><p>{entry.explanation}</p><small>Workflow {entry.workflow_id} · {new Date(entry.executed_at).toLocaleString()} · {entry.mapping_count} mappings · {entry.validation.review_count} review items</small></div>
              </details>
            ))}</div> : <div className="empty-inline">No audit records are available.</div>}
          </section>
        </>
      )}
    </>
  );
}

function MappingRow({ mapping }: { mapping: Mapping }) {
  return (
    <tr>
      <td><strong>{mapping.source_field ?? 'No source field'}</strong></td>
      <td><strong>{mapping.target_field}</strong></td>
      <td><span className={`status-pill ${statusClass(mapping.status)}`}>{mappingLabel(mapping.status)}</span>{mapping.transformation && <small className="cell-note">{mapping.transformation.replace(/_/g, ' ')}</small>}</td>
      <td><div className="confidence"><span><i style={{ width: `${mapping.confidence * 100}%` }} /></span><strong>{Math.round(mapping.confidence * 100)}%</strong></div></td>
    </tr>
  );
}

function MappingEvidence({ mapping, profile, transformations }: { mapping: Mapping; profile: SchemaProfile; transformations: TransformationStep[] }) {
  const source = profile.fields.find((field) => field.schema_side === 'source' && field.field === mapping.source_field);
  const target = profile.fields.find((field) => field.schema_side === 'destination' && field.field === mapping.target_field);
  const transformation = transformations.find((step) => step.target_field === mapping.target_field);
  return (
    <details className="evidence-row">
      <summary>
        <span><strong>{mapping.source_field ?? 'No source field'}</strong><b>→</b><strong>{mapping.target_field}</strong></span>
        <span className={`status-pill ${statusClass(mapping.status)}`}>{mappingLabel(mapping.status)}</span>
        <span>{Math.round(mapping.confidence * 100)}% confidence</span>
      </summary>
      <div>
        <div className="type-row"><span>Source type: <strong>{source?.declared_type ?? 'Not mapped'}</strong></span><span>Target type: <strong>{target?.declared_type ?? 'Unknown'}</strong></span>{target?.required && <span className="required-tag">Required target</span>}</div>
        <ul>{mapping.evidence.map((evidence, index) => <li key={index}>{evidence}</li>)}</ul>
        {mapping.status === 'DEFAULT' && <p className="default-note">Target default: <strong>{String(mapping.default_value)}</strong></p>}
        {transformation && <div className="preview-grid"><span><small>Sample input</small><code>{formatValues(transformation.sample_evidence)}</code></span><span><small>Expected output</small><code>{transformation.preview_available ? formatValues(transformation.sample_outputs) : transformation.preview_note ?? 'Preview unavailable.'}</code></span></div>}
        <small className="preview-note">Preview only. No CRM records are changed by this analysis.</small>
      </div>
    </details>
  );
}

function CaseCard({ record, onOpen, wide = false }: { record: CaseRecord; onOpen: () => void; wide?: boolean }) {
  return (
    <article className={`case-card ${wide ? 'wide' : ''}`}>
      <div className="case-card-top">
        <span className={`status-pill ${statusClass(record.result.status)}`}>{businessStatus(record.result.status)}</span>
        <small>{new Date(record.createdAt).toLocaleDateString()}</small>
      </div>
      <h3>{record.caseName}</h3>
      <p>{record.request.source_schema.name} → {record.request.destination_schema.name}</p>
      <div className="case-card-meta"><span><strong>{record.result.mappings.length}</strong> mappings</span><span><strong>{record.result.validation.review_count}</strong> reviews</span><span><strong>{record.reviewStatus}</strong></span></div>
      <button className="text-button" onClick={onOpen}>Open case →</button>
    </article>
  );
}

function PageHeading({ eyebrow, title, copy }: { eyebrow: string; title: string; copy: string }) {
  return <section className="page-heading"><span className="eyebrow">{eyebrow}</span><h1>{title}</h1><p>{copy}</p></section>;
}

function SectionHeading({ eyebrow, title, count, copy }: { eyebrow: string; title: string; count: number; copy?: string }) {
  return <div className="section-heading"><div><span className="eyebrow">{eyebrow}</span><h2>{title} <span className="count-pill">{count}</span></h2>{copy && <p>{copy}</p>}</div></div>;
}

function MetricCard({ label, value, foot }: { label: string; value: string; foot: string }) {
  return <div className="metric-card"><span>{label}</span><strong>{value}</strong><small>{foot}</small></div>;
}

function CheckMetric({ label, value }: { label: string; value: string }) {
  return <div className="check-metric"><strong>{value}</strong><span>{label}</span></div>;
}

function EmptyPanel({ title, copy, action, onAction }: { title: string; copy: string; action: string; onAction: () => void }) {
  return <section className="empty-panel"><span>⇄</span><h2>{title}</h2><p>{copy}</p><button className="primary-button" onClick={onAction}>{action} <span>→</span></button></section>;
}

function NoResult({ onNewCase }: { onNewCase: () => void }) {
  return <EmptyPanel title="No recommendation to display" copy="Create a mapping case to generate a result." action="Create a case" onAction={onNewCase} />;
}

function recommendationAction(status: MigrationResult['status']) {
  if (status === 'READY') {
    return {
      title: 'The mapping plan is ready for your review',
      description: 'Required fields are covered and no blocking validation issues were found.',
      nextStep: 'Accept the recommendation',
      guidance: 'Confirm the mappings and transformations, then accept the plan as the basis for your migration design.',
    };
  }
  if (status === 'REVIEW_REQUIRED') {
    return {
      title: 'Human review is required before use',
      description: 'The analysis found mapping or relationship questions that require a business decision.',
      nextStep: 'Review the flagged fields',
      guidance: 'Check the evidence below, confirm the source data or relationship, and record your review decision.',
    };
  }
  return {
    title: 'Resolve required fields before migration',
    description: 'One or more required target fields do not have a safe source mapping or default.',
    nextStep: 'Resolve blocked fields',
    guidance: 'Return to the schema input, add a valid source mapping or target default, and run the analysis again.',
  };
}

function businessStatus(status: string) {
  if (status === 'READY') return 'Ready for review';
  if (status === 'REVIEW_REQUIRED') return 'Needs human review';
  if (status === 'BLOCKED') return 'Resolve required fields';
  return status.replace(/_/g, ' ');
}

function mappingLabel(status: Mapping['status']) {
  const labels: Record<Mapping['status'], string> = {
    DIRECT_MAP: 'Direct mapping',
    TRANSFORM: 'Transform data',
    DEFAULT: 'Use default',
    UNMAPPED: 'Not mapped',
    REVIEW: 'Needs review',
  };
  return labels[status];
}

function countFields(schema: MigrationRequest['source_schema']) {
  return schema.tables.reduce((total, table) => total + table.columns.length, 0);
}

function formatValues(values: unknown[]) {
  return values.length ? values.map((value) => JSON.stringify(value)).join(', ') : 'No sample values supplied.';
}

function getStructuredOutput(agent: MigrationResult['agent_outputs'][number], workflow: MigrationResult) {
  switch (agent.output_artifact) {
    case 'schema_profile':
      return workflow.schema_profile;
    case 'mapping_candidates':
      return workflow.mappings;
    case 'transformation_plan':
      return workflow.transformation_plan;
    case 'validation_results':
      return workflow.validation;
    case 'final_recommendation':
      return { status: workflow.status, score: workflow.score, summary: workflow.summary };
    default:
      return { summary: agent.summary, details: agent.details };
  }
}

function describeRule(rule: string) {
  const descriptions: Record<string, string> = {
    EXACT_NAME_COMPATIBLE_TYPE: 'Exact field name and compatible type → direct map',
    KNOWN_ALIAS_COMPATIBLE_TYPE: 'Configured alias and compatible type → direct map',
    CONVERTIBLE_TYPE_REQUIRES_TRANSFORM: 'Convertible types → transformation required',
    CONFIGURED_TARGET_DEFAULT: 'No source match → configured target default',
    OPTIONAL_TARGET_LEFT_UNMAPPED: 'Optional target without a source → left unmapped',
    REQUIRED_TARGET_REQUIRES_MAPPING_OR_DEFAULT: 'Required target without a safe mapping/default → blocked',
    REQUIRED_SAMPLE_CONVERSION_FAILURE_BLOCKS_MIGRATION: 'Required sample conversion failed → blocked',
    OPTIONAL_SAMPLE_CONVERSION_FAILURE_REQUIRES_REVIEW: 'Optional sample conversion failed → review',
    UNPRESERVED_RELATIONSHIP_REQUIRES_REVIEW: 'Relationship not preserved → review',
    AMBIGUOUS_OR_UNSAFE_MAPPING_REQUIRES_HUMAN_REVIEW: 'Ambiguous or unsafe match → human review',
  };
  return descriptions[rule] ?? rule.replace(/_/g, ' ').toLowerCase();
}

function pageTitle(page: Page) {
  const titles: Record<Page, string> = {
    overview: 'Overview',
    'new-case': 'New mapping case',
    result: 'Recommendation',
    history: 'Recent cases',
    advanced: 'Advanced & Audit',
  };
  return titles[page];
}

function loadCases(): CaseRecord[] {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    return stored ? JSON.parse(stored) as CaseRecord[] : [];
  } catch {
    return [];
  }
}

export default LegacyApp;
