import { useEffect, useState } from 'react';
import type { DemoScenario } from './api';
import ConnectionWorkspace from './ConnectionWorkspace';
import DependenciesWorkspace from './DependenciesWorkspace';
import DiscoveryWorkspace from './DiscoveryWorkspace';
import MappingWorkspace from './MappingWorkspace';
import SimulationWorkspace from './SimulationWorkspace';
import TransformationWorkspace from './TransformationWorkspace';
import {
  ApiRequestError,
  archiveProject,
  createProject,
  createProjectDraft,
  decideProjectDraft,
  getMe,
  getProjectSummary,
  getScopedScenarios,
  listProjectAnalyses,
  listProjectAudit,
  listConnections,
  listMappingSets,
  listProjectDrafts,
  listProjectGrants,
  listProjects,
  listRelationshipPlans,
  listSnapshots,
  MeResponse,
  Project,
  ProjectGrantMember,
  ProjectSummary,
  reopenProject,
  runProjectAnalysis,
  setProjectGrant,
  submitProjectDraft,
  AuditEvent,
  MappingDraft,
  WorkflowRun,
} from './projectApi';
import {
  SimulationReadiness,
  SimulationRun,
  getSimulationReadiness,
  listSimulations,
  listTransformationRuns,
} from './assessmentApi';

type Tab =
  | 'overview'
  | 'connections'
  | 'discovery'
  | 'mapping'
  | 'dependencies'
  | 'quality'
  | 'simulation'
  | 'analyses'
  | 'reviews'
  | 'audit'
  | 'access';

const DEV_IDENTITIES = [
  { subject: 'dev.analyst.alpha', label: 'Analyst · Alpha tenant' },
  { subject: 'dev.reviewer.alpha', label: 'Reviewer · Alpha tenant' },
  { subject: 'dev.admin.alpha', label: 'Admin · Alpha project grant' },
  { subject: 'dev.admin.unassigned.alpha', label: 'Admin · No project grant' },
  { subject: 'dev.operator.alpha', label: 'Operator · Alpha tenant' },
  { subject: 'dev.analyst.beta', label: 'Analyst · Beta tenant' },
  { subject: 'dev.multi.tenant', label: 'Multi-tenant (fails closed)' },
  { subject: 'dev.disabled.alpha', label: 'Disabled membership (denied)' },
];

const TAB_LABELS: Record<Tab, string> = {
  overview: 'Overview',
  connections: 'Connections',
  discovery: 'Discovery',
  mapping: 'Mapping',
  dependencies: 'Relationships',
  quality: 'Quality & transformation',
  simulation: 'Simulation & review',
  analyses: 'Analyses',
  reviews: 'Drafts & reviews',
  audit: 'Project audit',
  access: 'Access & grants',
};

function messageOf(cause: unknown): string {
  if (cause instanceof ApiRequestError) {
    return cause.correlationId
      ? `${cause.message} (${cause.code}; correlation ${cause.correlationId})`
      : `${cause.message} (${cause.code})`;
  }
  return cause instanceof Error ? cause.message : 'Unexpected error.';
}

function shortId(value: string): string {
  return value.length > 14 ? `${value.slice(0, 8)}…${value.slice(-4)}` : value;
}

function formatDate(value: string): string {
  return new Date(value).toLocaleString();
}

function statusClass(status: string): string {
  return status.toLowerCase().replace(/_/g, '-');
}

function businessStatus(status: string): string {
  if (status === 'READY') return 'Advisory result recorded';
  if (status === 'REVIEW_REQUIRED') return 'Needs human review';
  if (status === 'BLOCKED') return 'Resolve required fields';
  return status.replace(/_/g, ' ');
}

function packageStatusLabel(status: string | undefined): string {
  if (status === 'READY_FOR_APPROVAL') return 'Ready for reviewer signoff (assessment only)';
  if (status === 'BLOCKED') return 'Blocked — resolve the listed blockers';
  if (!status) return 'Status not available';
  return status.replace(/_/g, ' ');
}

function packageStatusClass(status: string | undefined): string {
  if (status === 'READY_FOR_APPROVAL') return 'ok';
  if (status === 'BLOCKED') return 'danger';
  return 'neutral';
}

type JourneyState = {
  connections: number;
  snapshots: number;
  mappingVersions: number;
  plans: number;
  transformationRuns: number;
  simulations: number;
  latestSimulation: SimulationRun | null;
  latestReadiness: SimulationReadiness | null;
};

const EMPTY_JOURNEY: JourneyState = {
  connections: 0,
  snapshots: 0,
  mappingVersions: 0,
  plans: 0,
  transformationRuns: 0,
  simulations: 0,
  latestSimulation: null,
  latestReadiness: null,
};

type PathwayStage = {
  key: string;
  number: number;
  name: string;
  meta: string;
  tab: Tab;
  done: boolean;
};

const OPTIONAL_SAMPLE_NOTE =
  'Optional: the legacy sample analysis stays available on the Analyses tab. It is separate from the migration assessment package.';

function ProjectWorkspace({ onOpenLegacy }: { onOpenLegacy: () => void }) {
  const [subject, setSubject] = useState('dev.analyst.alpha');
  const [identityReloadToken, setIdentityReloadToken] = useState(0);
  const [projectRefreshToken, setProjectRefreshToken] = useState(0);
  const [identityLoading, setIdentityLoading] = useState(true);
  const [me, setMe] = useState<MeResponse | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState('');
  const [scenarios, setScenarios] = useState<DemoScenario[]>([]);
  const [selectedScenarioId, setSelectedScenarioId] = useState('');
  const [summary, setSummary] = useState<ProjectSummary | null>(null);
  const [analyses, setAnalyses] = useState<WorkflowRun[]>([]);
  const [drafts, setDrafts] = useState<MappingDraft[]>([]);
  const [audit, setAudit] = useState<AuditEvent[]>([]);
  const [tab, setTab] = useState<Tab>('overview');
  const [projectLoading, setProjectLoading] = useState(false);
  const [accessError, setAccessError] = useState<{ code: string; message: string } | null>(null);
  const [knownCorrelationId, setKnownCorrelationId] = useState<string | undefined>(undefined);
  const [pageError, setPageError] = useState('');
  const [notice, setNotice] = useState('');
  const [actionBusy, setActionBusy] = useState('');
  const [lifecycleReason, setLifecycleReason] = useState('');
  const [reviewReasons, setReviewReasons] = useState<Record<string, string>>({});
  const [showCreate, setShowCreate] = useState(false);
  const [newExternalId, setNewExternalId] = useState('');
  const [newName, setNewName] = useState('');
  const [journey, setJourney] = useState<JourneyState>(EMPTY_JOURNEY);

  useEffect(() => {
    let cancelled = false;
    setIdentityLoading(true);
    setPageError('');
    setMe(null);
    setProjects([]);
    setSelectedProjectId('');
    setSummary(null);
    setAnalyses([]);
    setDrafts([]);
    setAudit([]);
    setAccessError(null);
    setKnownCorrelationId(undefined);
    setScenarios([]);
    setSelectedScenarioId('');
    setTab('overview');
    setShowCreate(false);

    Promise.all([
      getMe(subject),
      listProjects(subject),
      getScopedScenarios(subject),
    ])
      .then(([profile, projectList, scenarioItems]) => {
        if (cancelled) return;
        setMe(profile);
        setProjects(projectList.items);
        setScenarios(scenarioItems);
        setSelectedScenarioId(scenarioItems[0]?.id ?? '');
        const grantIds = new Set(profile.project_grants.map((grant) => grant.project_id));
        const initialProject =
          projectList.items.find((project) => grantIds.has(project.id)) ??
          projectList.items[0];
        setSelectedProjectId(initialProject?.id ?? '');
      })
      .catch((cause: unknown) => {
        if (!cancelled) setPageError(messageOf(cause));
      })
      .finally(() => {
        if (!cancelled) setIdentityLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [subject, identityReloadToken]);

  useEffect(() => {
    if (!me || !selectedProjectId) {
      setSummary(null);
      setAnalyses([]);
      setDrafts([]);
      setAudit([]);
      setAccessError(null);
      setProjectLoading(false);
      return;
    }
    let cancelled = false;
    setProjectLoading(true);
    setPageError('');
    setAccessError(null);
    setKnownCorrelationId(undefined);
    setLifecycleReason('');
    setReviewReasons({});

    Promise.all([
      getProjectSummary(subject, selectedProjectId),
      listProjectAnalyses(subject, selectedProjectId),
      listProjectDrafts(subject, selectedProjectId),
      listProjectAudit(subject, selectedProjectId),
    ])
      .then(([summaryResult, analysisItems, draftList, auditList]) => {
        if (cancelled) return;
        setSummary(summaryResult);
        setAnalyses(analysisItems);
        setDrafts(draftList.items);
        setAudit(auditList.items);
      })
      .catch((cause: unknown) => {
        if (cancelled) return;
        setSummary(null);
        setAnalyses([]);
        setDrafts([]);
        setAudit([]);
        if (cause instanceof ApiRequestError && (cause.status === 403 || cause.status === 404)) {
          setAccessError({ code: cause.code, message: cause.message });
          setKnownCorrelationId(cause.correlationId);
        } else {
          setPageError(messageOf(cause));
        }
      })
      .finally(() => {
        if (!cancelled) setProjectLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [subject, me, selectedProjectId, projectRefreshToken]);

  useEffect(() => {
    if (!me || !selectedProjectId) {
      setJourney(EMPTY_JOURNEY);
      return;
    }
    let cancelled = false;
    const projectId = selectedProjectId;
    Promise.all([
      listConnections(subject, projectId),
      listSnapshots(subject, projectId),
      listMappingSets(subject, projectId),
      listRelationshipPlans(subject, projectId),
      listTransformationRuns(subject, projectId),
      listSimulations(subject, projectId),
    ])
      .then(async ([connectionList, snapshotList, mappingList, planList, runList, simList]) => {
        if (cancelled) return;
        const ordered = [...simList.items].sort(
          (left, right) => new Date(right.created_at).getTime() - new Date(left.created_at).getTime(),
        );
        const latestSimulation = ordered[0] ?? null;
        let latestReadiness: SimulationReadiness | null = null;
        if (latestSimulation) {
          try {
            latestReadiness = await getSimulationReadiness(subject, projectId, latestSimulation.id);
          } catch {
            latestReadiness = null;
          }
        }
        if (cancelled) return;
        setJourney({
          connections: connectionList.items.length,
          snapshots: snapshotList.items.length,
          mappingVersions: mappingList.items.reduce((sum, item) => sum + item.versions.length, 0),
          plans: planList.items.length,
          transformationRuns: runList.items.length,
          simulations: simList.items.length,
          latestSimulation,
          latestReadiness,
        });
      })
      .catch(() => {
        if (!cancelled) setJourney(EMPTY_JOURNEY);
      });
    return () => {
      cancelled = true;
    };
  }, [subject, me, selectedProjectId, projectRefreshToken]);

  const selectedProject = projects.find((project) => project.id === selectedProjectId) ?? null;
  const grantRole = me?.project_grants.find(
    (grant) => grant.project_id === selectedProjectId,
  )?.grant_role;
  const hasAccess = Boolean(grantRole) && !accessError;
  const isActive = selectedProject?.status === 'ACTIVE';
  const canAnalyze =
    me?.membership_role === 'ANALYST' && grantRole === 'ANALYST' && isActive;
  const canReview =
    me?.membership_role === 'REVIEWER' && grantRole === 'REVIEWER' && isActive;
  const canLifecycle = me?.membership_role === 'ADMIN' && grantRole === 'ADMIN';
  const canManageGrants = me?.membership_role === 'ADMIN';
  const tabs: Tab[] = hasAccess
    ? [
        'overview',
        'connections',
        'discovery',
        'mapping',
        'dependencies',
        'quality',
        'simulation',
        'analyses',
        'reviews',
        'audit',
        ...(canManageGrants ? (['access'] as Tab[]) : []),
      ]
    : [];

  const pathwayStages: PathwayStage[] = [
    {
      key: 'connect',
      number: 1,
      name: 'Connect and capture',
      meta: `${journey.connections} connection(s) · ${journey.snapshots} snapshot(s)`,
      tab: 'connections',
      done: journey.connections > 0 && journey.snapshots > 0,
    },
    {
      key: 'discover',
      number: 2,
      name: 'Explore schema and profile',
      meta: journey.snapshots > 0 ? `${journey.snapshots} snapshot(s) to explore` : 'No snapshot yet',
      tab: 'discovery',
      done: journey.snapshots > 0,
    },
    {
      key: 'map',
      number: 3,
      name: 'Map and relate',
      meta: `${journey.mappingVersions} mapping version(s) · ${journey.plans} relationship plan(s)`,
      tab: 'mapping',
      done: journey.mappingVersions > 0 && journey.plans > 0,
    },
    {
      key: 'test',
      number: 4,
      name: 'Test the rules',
      meta: `${journey.transformationRuns} preview run(s)`,
      tab: 'quality',
      done: journey.transformationRuns > 0,
    },
    {
      key: 'simulate',
      number: 5,
      name: 'Simulate and review',
      meta:
        journey.simulations > 0
          ? `${journey.simulations} package(s) · latest: ${packageStatusLabel(journey.latestReadiness?.status)}`
          : 'No package yet',
      tab: 'simulation',
      done: journey.simulations > 0,
    },
    {
      key: 'export',
      number: 6,
      name: 'Export evidence',
      meta: canReview ? 'Reviewer-only evidence package' : 'Reviewer action · not an analyst step',
      tab: 'simulation',
      done: false,
    },
  ];

  const currentStageKey = (() => {
    if (!selectedProject || selectedProject.status !== 'ACTIVE') return null;
    if (canAnalyze) {
      return pathwayStages.find((stage) => stage.key !== 'export' && !stage.done)?.key ?? null;
    }
    if (canReview && journey.simulations > 0) return 'simulate';
    if (canReview) return 'connect';
    return null;
  })();

  const refreshProject = () => setProjectRefreshToken((value) => value + 1);

  const selectProject = (projectId: string) => {
    setSelectedProjectId(projectId);
    setTab('overview');
    setPageError('');
    setNotice('');
  };

  const runAnalysis = async () => {
    if (!selectedProject || !canAnalyze) return;
    const scenario = scenarios.find((item) => item.id === selectedScenarioId);
    if (!scenario) {
      setPageError('Choose a sample schema input before running the analysis.');
      return;
    }
    setActionBusy('analysis');
    setPageError('');
    setNotice('');
    try {
      const result = await runProjectAnalysis(subject, selectedProject.id, scenario.request);
      setNotice(`Analysis recorded with status ${result.status}.`);
      setTab('analyses');
      refreshProject();
    } catch (cause) {
      setPageError(messageOf(cause));
    } finally {
      setActionBusy('');
    }
  };

  const createDraft = async (workflowId: string) => {
    if (!selectedProject || !canAnalyze) return;
    setActionBusy(`draft:${workflowId}`);
    setPageError('');
    setNotice('');
    try {
      const created = await createProjectDraft(subject, selectedProject.id, workflowId);
      setNotice(
        `Mapping draft ${shortId(created.id)} created as DRAFT with artifact ${shortId(created.artifact_sha256)}. Submit it for review when ready.`,
      );
      refreshProject();
    } catch (cause) {
      setPageError(messageOf(cause));
    } finally {
      setActionBusy('');
    }
  };

  const submitDraft = async (draft: MappingDraft) => {
    if (!selectedProject || !canAnalyze) return;
    setActionBusy(`submit:${draft.id}`);
    setPageError('');
    setNotice('');
    try {
      const submitted = await submitProjectDraft(subject, selectedProject.id, draft.id);
      setNotice(
        `Mapping draft ${shortId(submitted.id)} submitted for review with artifact ${shortId(submitted.artifact_sha256)}.`,
      );
      refreshProject();
    } catch (cause) {
      setPageError(messageOf(cause));
    } finally {
      setActionBusy('');
    }
  };

  const decideDraft = async (draft: MappingDraft, decision: 'APPROVED' | 'REJECTED') => {
    if (!selectedProject || !canReview) return;
    const reason = (reviewReasons[draft.id] ?? '').trim();
    if (!reason) {
      setPageError('Add a review reason before recording a decision.');
      return;
    }
    setActionBusy(`decision:${draft.id}`);
    setPageError('');
    setNotice('');
    try {
      const approval = await decideProjectDraft(subject, selectedProject.id, draft.id, {
        decision,
        reason,
        artifact_sha256: draft.artifact_sha256,
      });
      setNotice(`${approval.decision} recorded against artifact ${shortId(approval.artifact_sha256)}.`);
      setReviewReasons((current) => ({ ...current, [draft.id]: '' }));
      refreshProject();
    } catch (cause) {
      setPageError(messageOf(cause));
    } finally {
      setActionBusy('');
    }
  };

  const runLifecycleAction = async (action: 'archive' | 'reopen') => {
    if (!selectedProject || !canLifecycle) return;
    const reason = lifecycleReason.trim();
    if (!reason) {
      setPageError('Add a lifecycle reason before continuing.');
      return;
    }
    setActionBusy(action);
    setPageError('');
    setNotice('');
    try {
      const updated =
        action === 'archive'
          ? await archiveProject(subject, selectedProject.id, reason)
          : await reopenProject(subject, selectedProject.id, reason);
      setProjects((current) =>
        current.map((project) => (project.id === updated.id ? updated : project)),
      );
      setLifecycleReason('');
      setNotice(
        action === 'archive'
          ? `Project archived at version ${updated.version}. New work is blocked and evidence remains readable.`
          : `Project reopened at version ${updated.version}.`,
      );
      refreshProject();
    } catch (cause) {
      setPageError(messageOf(cause));
    } finally {
      setActionBusy('');
    }
  };

  const submitCreateProject = async () => {
    const externalId = newExternalId.trim();
    const name = newName.trim();
    if (!externalId || !name) {
      setPageError('External ID and project name are required.');
      return;
    }
    setActionBusy('create-project');
    setPageError('');
    setNotice('');
    try {
      const created = await createProject(subject, { external_id: externalId, name });
      setNewExternalId('');
      setNewName('');
      setShowCreate(false);
      setNotice(
        `Project ${created.external_id} created. An explicit project grant is required before workspace actions.`,
      );
      setIdentityReloadToken((value) => value + 1);
    } catch (cause) {
      setPageError(messageOf(cause));
    } finally {
      setActionBusy('');
    }
  };

  const nextAction = (): { tab: Tab | null; title: string; detail: string } => {
    if (!selectedProject) return { tab: null, title: 'Select a project', detail: 'Choose a project from the sidebar.' };
    if (selectedProject.status === 'ARCHIVED') {
      return {
        tab: null,
        title: 'Project archived — evidence is read-only',
        detail: 'Existing evidence stays readable. Reopen the project to create new work.',
      };
    }
    if (canAnalyze) {
      if (journey.connections === 0) {
        return {
          tab: 'connections',
          title: 'Add a source connection',
          detail: 'A migration assessment starts with a read-only source connection. Secrets are referenced, not stored.',
        };
      }
      if (journey.snapshots === 0) {
        return {
          tab: 'connections',
          title: 'Capture a source snapshot',
          detail: 'Test the connection, discover its schema, then acquire an immutable snapshot for profiling.',
        };
      }
      if (journey.mappingVersions === 0) {
        return {
          tab: 'mapping',
          title: 'Create a mapping version',
          detail: 'Map the source schema to the target schema. Every target field gets one explicit disposition.',
        };
      }
      if (journey.plans === 0) {
        return {
          tab: 'dependencies',
          title: 'Create a relationship plan',
          detail: 'Resolve parent keys and ordering before the simulation can check relationships.',
        };
      }
      if (journey.transformationRuns === 0) {
        return {
          tab: 'quality',
          title: 'Run a transformation preview',
          detail: 'Test the mapping rules on the snapshot and inspect held or rejected rows.',
        };
      }
      if (journey.simulations === 0) {
        return {
          tab: 'simulation',
          title: 'Create a zero-write simulation',
          detail: 'Check readiness, blockers and row accounting for one exact package. Nothing is written to the destination.',
        };
      }
      if (summary && summary.pending_draft_count > 0) {
        return {
          tab: 'reviews',
          title: 'Submit your draft for review',
          detail: 'A draft is waiting for submission. A reviewer cannot decide it before submission.',
        };
      }
      if (journey.latestReadiness?.status === 'BLOCKED') {
        return {
          tab: 'simulation',
          title: 'Resolve blockers in the latest package',
          detail: 'Read the plain reasons in the latest simulation package. Fix the input, then create a new simulation. Older packages stay separate.',
        };
      }
      return {
        tab: 'simulation',
        title: 'Continue with the latest simulation package',
        detail: 'Check current readiness, reviewer decisions and export evidence for this exact package.',
      };
    }
    if (canReview) {
      if (summary && summary.pending_draft_count > 0) {
        return {
          tab: 'reviews',
          title: 'Review submitted mapping drafts',
          detail: 'Inspect evidence and record an independent decision against the exact artifact.',
        };
      }
      if (journey.simulations === 0) {
        return {
          tab: 'simulation',
          title: 'No simulation package to review yet',
          detail: 'An analyst must create a zero-write simulation before an independent review is possible.',
        };
      }
      return {
        tab: 'simulation',
        title: 'Review the latest simulation package',
        detail: 'See what needs a decision, check the masked evidence, then approve or return against the exact package digest.',
      };
    }
    return {
      tab: null,
      title: 'Read-only access',
      detail:
        'Your role and grant allow scoped reads only. Reviewer decisions and analyst work require the matching membership and project grant.',
    };
  };

  const renderOverview = () => {
    if (!selectedProject || !summary || !me) return null;
    const next = nextAction();
    return (
      <div className="p01-overview-grid">
        <section className="p01-card p01-metrics-card" data-testid="next-action-card">
          <div className="p01-card-heading">
            <div>
              <span className="eyebrow">WHAT CAN I DO NEXT</span>
              <h2>{next.title}</h2>
            </div>
            {next.tab && (
              <button
                className="p01-primary-button"
                data-testid="next-action-button"
                onClick={() => setTab(next.tab as Tab)}
              >
                Open {TAB_LABELS[next.tab]}
              </button>
            )}
          </div>
          <p className="p01-copy">{next.detail}</p>
          {canAnalyze && (
            <p className="p01-muted-note">{OPTIONAL_SAMPLE_NOTE}</p>
          )}
        </section>
        <section className="p01-card p01-metrics-card p01-readiness-card" data-testid="overview-package-readiness">
          <div className="p01-card-heading">
            <div>
              <span className="eyebrow">LATEST PACKAGE READINESS</span>
              <h2>One exact simulation package</h2>
            </div>
            {journey.latestReadiness && (
              <span
                className={`assess-pill ${packageStatusClass(journey.latestReadiness.status)}`}
                data-testid="overview-package-status"
              >
                {journey.latestReadiness.status === 'READY_FOR_APPROVAL' ? '✓ ' : '✕ '}
                {packageStatusLabel(journey.latestReadiness.status)}
              </span>
            )}
          </div>
          {!journey.latestSimulation ? (
            <div className="empty-inline" data-testid="overview-no-package">
              No zero-write simulation package exists for this project yet. Readiness is shown only
              after an analyst creates one.
            </div>
          ) : (
            <>
              <p className="p01-copy">
                This status, the blockers and the row counts below belong only to this package.
                Project counts and older packages do not change them.
              </p>
              <div className="p01-meta-row">
                <span>
                  Created: <strong>{formatDate(journey.latestSimulation.created_at)}</strong>
                </span>
                <span>
                  Package digest:{' '}
                  <strong data-testid="overview-package-sha">
                    {shortId(journey.latestSimulation.package_sha256)}
                  </strong>
                </span>
                <span>
                  Packages in project: <strong>{journey.simulations}</strong>{' '}
                  {journey.simulations > 1 ? '(older packages kept separate)' : ''}
                </span>
              </div>
              {journey.latestReadiness?.stale && (
                <div className="p01-info-note">
                  A bound input changed after this package was created. Readiness is recalculated
                  from the current inputs. Create a new simulation for the new inputs.
                </div>
              )}
              {journey.latestReadiness && (
                <p className="p01-muted-note">{journey.latestReadiness.note}</p>
              )}
              {journey.latestReadiness && journey.latestReadiness.blockers.length > 0 && (
                <ul className="assess-blocker-list" data-testid="overview-package-blockers">
                  {journey.latestReadiness.blockers.map((blocker, index) => (
                    <li key={`${blocker.code}-${index}`}>
                      <strong>{blocker.code}</strong>
                      <span>{blocker.message}</span>
                    </li>
                  ))}
                </ul>
              )}
              {journey.latestReadiness && journey.latestReadiness.blockers.length === 0 && (
                <div className="success-note">
                  The server reports no blocker for this exact package. This is still not migration
                  authorization.
                </div>
              )}
              <div className="assess-metric-row">
                <div className="assess-metric">
                  <span>Selected source rows</span>
                  <strong>{journey.latestSimulation.accounting?.selected_source_rows ?? '—'}</strong>
                </div>
                <div className="assess-metric ok">
                  <span>Transformed (export eligible)</span>
                  <strong>{journey.latestSimulation.accounting?.transformed ?? '—'}</strong>
                </div>
                <div className="assess-metric caution">
                  <span>Held</span>
                  <strong>{journey.latestSimulation.accounting?.held ?? '—'}</strong>
                </div>
                <div className="assess-metric danger">
                  <span>Rejected</span>
                  <strong>{journey.latestSimulation.accounting?.rejected ?? '—'}</strong>
                </div>
                <div className="assess-metric neutral">
                  <span>Excluded</span>
                  <strong>{journey.latestSimulation.accounting?.excluded ?? '—'}</strong>
                </div>
                <div className="assess-metric">
                  <span>Unexplained</span>
                  <strong>{journey.latestSimulation.accounting?.unexplained_rows ?? '—'}</strong>
                </div>
              </div>
              <div className="p01-button-row">
                <button className="p01-secondary-button" onClick={() => setTab('simulation')}>
                  Open Simulation &amp; review
                </button>
              </div>
              <details className="p01-audit-row">
                <summary>
                  <span>
                    <strong>Technical details for this package</strong>
                    <small>Full digest and accounting source</small>
                  </span>
                  <span className="p01-muted">Expand</span>
                </summary>
                <div>
                  <p>Simulation ID: <code>{journey.latestSimulation.id}</code></p>
                  <p>Package SHA-256: <code>{journey.latestSimulation.package_sha256}</code></p>
                  <p>Stored status at creation: <code>{journey.latestSimulation.stored_status}</code></p>
                  <p>
                    Row accounting reconciled:{' '}
                    <code>{String(Boolean(journey.latestSimulation.accounting?.reconciled))}</code>
                  </p>
                </div>
              </details>
            </>
          )}
        </section>
        <section className="p01-card p01-metrics-card">
          <div className="p01-card-heading">
            <div>
              <span className="eyebrow">PROJECT RECORD</span>
              <h2>Project counts (not a readiness signal)</h2>
            </div>
            <span className="p01-muted">Tenant {me.tenant_name}</span>
          </div>
          <p className="p01-copy">
            These counts cover the whole project. They are separate from the readiness of one
            simulation package.
          </p>
          <div className="p01-metric-grid">
            <SummaryMetric id="summary-runs" label="Workflow runs" value={summary.workflow_run_count} />
            <SummaryMetric id="summary-drafts" label="Mapping drafts" value={summary.mapping_draft_count} />
            <SummaryMetric id="summary-pending" label="Pending review" value={summary.pending_draft_count} />
            <SummaryMetric id="summary-approved" label="Approved" value={summary.approved_draft_count} />
            <SummaryMetric id="summary-rejected" label="Rejected" value={summary.rejected_draft_count} />
            <SummaryMetric id="summary-audit" label="Audit events" value={summary.audit_event_count} />
          </div>
        </section>

        <section className="p01-card p01-metrics-card">
          <div className="p01-card-heading">
            <div>
              <span className="eyebrow">ACCESS</span>
              <h2>Role and project grant</h2>
            </div>
          </div>
          <div className="p01-badge-row">
            <span className="p01-role-badge">Membership: {me.membership_role}</span>
            <span className="p01-role-badge">Project grant: {grantRole}</span>
          </div>
          <p className="p01-copy">
            Navigation reflects your role and grant. The backend still enforces every action.
          </p>
          <ul className="p01-capability-list">
            <Capability label="Read project summary, evidence and audit" allowed={hasAccess} />
            <Capability label="Run advisory analysis and create drafts" allowed={Boolean(canAnalyze)} />
            <Capability
              label="Create identity registries, transformation previews and zero-write simulations"
              allowed={Boolean(canAnalyze)}
            />
            <Capability
              label="Approve or reject another user's draft, exclusions, simulation signoff and export"
              allowed={Boolean(canReview)}
            />
            <Capability label="Archive or reopen project" allowed={Boolean(canLifecycle)} />
          </ul>
        </section>

        <section className="p01-card p01-lifecycle-card">
          <div className="p01-card-heading">
            <div>
              <span className="eyebrow">LIFECYCLE</span>
              <h2>Project state and history</h2>
            </div>
            <span className={`status-pill ${statusClass(selectedProject.status)}`}>
              {selectedProject.status}
            </span>
          </div>
          <dl className="p01-definition-list">
            <div><dt>Version</dt><dd>{selectedProject.version}</dd></div>
            <div><dt>Created</dt><dd>{formatDate(selectedProject.created_at)}</dd></div>
            {selectedProject.archived_at && (
              <div><dt>Archived</dt><dd>{formatDate(selectedProject.archived_at)}</dd></div>
            )}
            {selectedProject.archive_reason && (
              <div><dt>Archive reason</dt><dd>{selectedProject.archive_reason}</dd></div>
            )}
          </dl>
          {selectedProject.status === 'ARCHIVED' && (
            <div className="p01-info-note">
              New analyses, drafts and decisions are blocked. Existing workflow evidence,
              approvals and audit history stay readable.
            </div>
          )}
          {canLifecycle ? (
            <div className="p01-form-block">
              <label className="field-label" htmlFor="lifecycle-reason">
                {selectedProject.status === 'ACTIVE' ? 'Archive reason' : 'Reopen reason'}
              </label>
              <textarea
                id="lifecycle-reason"
                data-testid="lifecycle-reason"
                className="p01-textarea"
                value={lifecycleReason}
                onChange={(event) => setLifecycleReason(event.target.value)}
                placeholder={
                  selectedProject.status === 'ACTIVE'
                    ? 'Explain why this project is closing'
                    : 'Explain why this project is reopening'
                }
              />
              {selectedProject.status === 'ACTIVE' ? (
                <button
                  data-testid="archive-button"
                  className="p01-danger-button"
                  disabled={Boolean(actionBusy) || !lifecycleReason.trim()}
                  onClick={() => runLifecycleAction('archive')}
                >
                  {actionBusy === 'archive' ? 'Archiving…' : 'Archive project'}
                </button>
              ) : (
                <button
                  data-testid="reopen-button"
                  className="p01-primary-button"
                  disabled={Boolean(actionBusy) || !lifecycleReason.trim()}
                  onClick={() => runLifecycleAction('reopen')}
                >
                  {actionBusy === 'reopen' ? 'Reopening…' : 'Reopen project'}
                </button>
              )}
            </div>
          ) : (
            <div className="p01-muted-note">
              Only an ADMIN membership with an explicit ADMIN project grant can archive or reopen.
            </div>
          )}
        </section>
      </div>
    );
  };

  const renderAnalyses = () => {
    if (!selectedProject || !me) return null;
    const selectedScenario = scenarios.find((item) => item.id === selectedScenarioId);
    return (
      <div className="p01-stack">
        <section className="p01-card">
          <div className="p01-card-heading">
            <div>
              <span className="eyebrow">ADVISORY ANALYSIS</span>
              <h2>Run the accepted deterministic workflow</h2>
            </div>
            <span className="p01-muted">No CRM writes</span>
          </div>
          {canAnalyze ? (
            <>
              <p className="p01-copy">
                The accepted AA008 five-agent workflow runs behind the scoped API and stores
                evidence against this project.
              </p>
              <div className="p01-action-row">
                <label className="p01-field">
                  <span className="field-label">Sample schema input</span>
                  <select
                    data-testid="scenario-select"
                    className="select-input"
                    value={selectedScenarioId}
                    onChange={(event) => setSelectedScenarioId(event.target.value)}
                  >
                    {scenarios.map((scenario) => (
                      <option key={scenario.id} value={scenario.id}>{scenario.name}</option>
                    ))}
                  </select>
                </label>
                <button
                  data-testid="run-analysis-button"
                  className="p01-primary-button"
                  disabled={Boolean(actionBusy) || !selectedScenario}
                  onClick={runAnalysis}
                >
                  {actionBusy === 'analysis' ? 'Running…' : 'Run analysis'}
                </button>
              </div>
              {selectedScenario && (
                <div className="scenario-note">
                  <strong>{selectedScenario.name}</strong>
                  <span>{selectedScenario.description}</span>
                </div>
              )}
            </>
          ) : (
            <div className="p01-muted-note">
              {selectedProject.status === 'ARCHIVED'
                ? 'Archived project: new analyses are blocked. Existing evidence is read-only.'
                : 'Read-only role or project grant. Only an ANALYST membership with an ANALYST project grant can run analyses.'}
            </div>
          )}
        </section>

        <section className="p01-card">
          <div className="p01-card-heading">
            <div>
              <span className="eyebrow">PERSISTED EVIDENCE</span>
              <h2>Analyses <span className="count-pill">{analyses.length}</span></h2>
            </div>
          </div>
          {analyses.length === 0 ? (
            <div className="empty-inline">No analyses are recorded for this project.</div>
          ) : (
            <div className="p01-list">
              {[...analyses].reverse().map((run) => (
                <article className="p01-item" key={run.id} data-testid={`analysis-${run.workflow_id}`}>
                  <div className="p01-item-top">
                    <span className={`status-pill ${statusClass(run.status)}`}>
                      {businessStatus(run.status)}
                    </span>
                    <span className="p01-muted">{formatDate(run.created_at)}</span>
                  </div>
                  <h3>{run.result.summary}</h3>
                  <p className="p01-copy">{run.result.explanation}</p>
                  <div className="p01-meta-row">
                    <span>Route: <strong>{run.route_name}</strong></span>
                    <span>Score: <strong>{Math.round(run.result.score * 100)}%</strong></span>
                    <span>Required coverage: <strong>{Math.round(run.result.validation.required_coverage * 100)}%</strong></span>
                    <span>Mappings: <strong>{run.result.mappings.length}</strong></span>
                  </div>
                  <div className="p01-hash-line">
                    <span>Workflow</span>
                    <code>{run.workflow_id}</code>
                    <span>Result SHA-256</span>
                    <code>{run.result_sha256}</code>
                  </div>
                  {canAnalyze && (
                    <button
                      data-testid={`create-draft-${run.workflow_id}`}
                      className="p01-secondary-button"
                      disabled={Boolean(actionBusy)}
                      onClick={() => createDraft(run.workflow_id)}
                    >
                      {actionBusy === `draft:${run.workflow_id}` ? 'Creating draft…' : 'Create mapping draft'}
                    </button>
                  )}
                </article>
              ))}
            </div>
          )}
        </section>
      </div>
    );
  };

  const renderReviews = () => {
    if (!selectedProject || !me) return null;
    return (
      <div className="p01-stack">
        <section className="p01-card">
          <div className="p01-card-heading">
            <div>
              <span className="eyebrow">REVIEWER INDEPENDENCE</span>
              <h2>Mapping drafts <span className="count-pill">{drafts.length}</span></h2>
            </div>
            <span className="p01-muted">Decision binds to the artifact SHA-256</span>
          </div>
          {drafts.length === 0 ? (
            <div className="empty-inline">No mapping drafts exist for this project.</div>
          ) : (
            <div className="p01-list">
              {[...drafts].reverse().map((draft) => {
                const ownDraft = draft.author_user_id === me.user_id;
                const isDraft = draft.status === 'DRAFT';
                const inReview = draft.status === 'IN_REVIEW';
                const activeProject = selectedProject.status === 'ACTIVE';
                const canSubmit = Boolean(canAnalyze) && isDraft && ownDraft && activeProject;
                const canDecide = Boolean(canReview) && inReview && !ownDraft;
                const reason = reviewReasons[draft.id] ?? '';
                return (
                  <article className="p01-item" key={draft.id} data-testid={`draft-${draft.id}`}>
                    <div className="p01-item-top">
                      <span className={`status-pill ${statusClass(draft.status)}`}>
                        {draft.status}
                      </span>
                      <span className="p01-muted">Updated {formatDate(draft.updated_at)}</span>
                    </div>
                    <h3>Draft {shortId(draft.id)}</h3>
                    <div className="p01-hash-line">
                      <span>Artifact SHA-256</span>
                      <code data-testid="draft-artifact-hash">{draft.artifact_sha256}</code>
                      <span>Author user</span>
                      <code>{draft.author_user_id}</code>
                    </div>
                    {isDraft && !activeProject && (
                      <div className="p01-muted-note">
                        Archived project: this draft cannot be submitted for review.
                      </div>
                    )}
                    {canSubmit && (
                      <div className="p01-button-row">
                        <button
                          data-testid={`submit-draft-${draft.id}`}
                          className="p01-primary-button"
                          disabled={Boolean(actionBusy)}
                          onClick={() => submitDraft(draft)}
                        >
                          {actionBusy === `submit:${draft.id}` ? 'Submitting…' : 'Submit for review'}
                        </button>
                      </div>
                    )}
                    {isDraft && activeProject && ownDraft && !canAnalyze && (
                      <div className="p01-muted-note">
                        Only an ANALYST membership with an ANALYST project grant can submit this draft.
                      </div>
                    )}
                    {isDraft && activeProject && !ownDraft && (
                      <div className="p01-muted-note">
                        This draft is not submitted for review yet. The author must submit it first.
                      </div>
                    )}
                    {inReview && !activeProject && (
                      <div className="p01-muted-note">
                        Archived project: reviewer decisions are blocked.
                      </div>
                    )}
                    {inReview && activeProject && ownDraft && (
                      <div className="p01-muted-note">
                        You authored this draft. Reviewer independence blocks a self-decision.
                      </div>
                    )}
                    {inReview && activeProject && !canReview && !ownDraft && (
                      <div className="p01-muted-note">
                        Read-only view. Only a REVIEWER membership with a REVIEWER project grant can decide.
                      </div>
                    )}
                    {canDecide && (
                      <div className="p01-review-box">
                        <label className="field-label" htmlFor={`review-reason-${draft.id}`}>
                          Review reason
                        </label>
                        <input
                          id={`review-reason-${draft.id}`}
                          data-testid={`review-reason-${draft.id}`}
                          className="text-input"
                          value={reason}
                          onChange={(event) =>
                            setReviewReasons((current) => ({
                              ...current,
                              [draft.id]: event.target.value,
                            }))
                          }
                          placeholder="Record the evidence you checked"
                        />
                        <div className="p01-button-row">
                          <button
                            data-testid={`approve-draft-${draft.id}`}
                            className="p01-primary-button"
                            disabled={Boolean(actionBusy) || !reason.trim()}
                            onClick={() => decideDraft(draft, 'APPROVED')}
                          >
                            {actionBusy === `decision:${draft.id}` ? 'Saving…' : 'Approve draft'}
                          </button>
                          <button
                            data-testid={`reject-draft-${draft.id}`}
                            className="p01-secondary-button"
                            disabled={Boolean(actionBusy) || !reason.trim()}
                            onClick={() => decideDraft(draft, 'REJECTED')}
                          >
                            Reject draft
                          </button>
                        </div>
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          )}
        </section>
      </div>
    );
  };

  const renderAudit = () => {
    if (!selectedProject) return null;
    return (
      <div className="p01-stack">
        <section className="p01-card">
          <div className="p01-card-heading">
            <div>
              <span className="eyebrow">PROJECT AUDIT</span>
              <h2>Project-scoped audit history <span className="count-pill">{audit.length}</span></h2>
            </div>
            <span className="p01-muted">Append-only PostgreSQL evidence</span>
          </div>
          <div className="p01-info-note">
            This view shows only audit events for the selected project. It never shows the
            legacy global AA008 audit list.
          </div>
          {audit.length === 0 ? (
            <div className="empty-inline">No audit events are recorded for this project.</div>
          ) : (
            <div className="p01-audit-list" data-testid="project-audit-list">
              {[...audit].reverse().map((event) => (
                <details className="p01-audit-row" key={event.id}>
                  <summary>
                    <span>
                      <strong>{event.action}</strong>
                      <small>
                        {event.entity_type} · {formatDate(event.created_at)}
                      </small>
                    </span>
                    <span className="p01-muted">{shortId(event.actor_membership_id)}</span>
                  </summary>
                  <div>
                    <p>
                      Entity: <code>{event.entity_id ?? 'project scope'}</code>
                    </p>
                    <p>
                      Actor user: <code>{event.actor_user_id}</code>
                    </p>
                    <p>
                      Membership: <code>{event.actor_membership_id}</code>
                    </p>
                    {event.correlation_id && (
                      <p>
                        Correlation: <code>{event.correlation_id}</code>
                      </p>
                    )}
                    <pre>{JSON.stringify(event.metadata, null, 2)}</pre>
                  </div>
                </details>
              ))}
            </div>
          )}
        </section>
      </div>
    );
  };

  return (
    <div className="p01-shell">
      <aside className="p01-sidebar">
        <div className="p01-brand">
          <span className="p01-brand-mark">P26</span>
          <span>
            <strong>Migration Intelligence</strong>
            <small>Enterprise project workspace</small>
          </span>
        </div>

        <section className="p01-identity-panel">
          <span className="eyebrow">DEVELOPMENT IDENTITY</span>
          <label className="field-label" htmlFor="identity-select">Synthetic subject</label>
          <select
            id="identity-select"
            data-testid="identity-select"
            className="p01-select"
            value={subject}
            onChange={(event) => {
              setSubject(event.target.value);
              setNotice('');
              setPageError('');
            }}
          >
            {DEV_IDENTITIES.map((identity) => (
              <option key={identity.subject} value={identity.subject}>
                {identity.label}
              </option>
            ))}
          </select>
          <p className="p01-dev-warning">
            Development-only identity for local validation. This is not production authentication.
          </p>
          {me && (
            <div className="p01-me-card">
              <strong>{me.display_name}</strong>
              <span>{me.tenant_name} · {me.tenant_slug}</span>
              <span className="p01-role-badge">{me.membership_role}</span>
            </div>
          )}
        </section>

        <section className="p01-project-panel p01-pathway-panel" data-testid="pathway-panel">
          <div className="p01-panel-heading">
            <span className="eyebrow">MIGRATION PATHWAY</span>
          </div>
          {tabs.length === 0 ? (
            <div className="p01-empty-side">Select a granted project to see the pathway.</div>
          ) : (
            <ol className="p01-pathway">
              {pathwayStages.map((stage) => {
                const state = stage.done ? 'done' : currentStageKey === stage.key ? 'current' : 'idle';
                return (
                  <li key={stage.key}>
                    <button
                      type="button"
                      data-testid={`pathway-${stage.key}`}
                      className={`p01-pathway-step ${state}`}
                      aria-current={currentStageKey === stage.key ? 'step' : undefined}
                      onClick={() => setTab(stage.tab)}
                    >
                      <span className="p01-pathway-num">{stage.done ? '✓' : stage.number}</span>
                      <span className="p01-pathway-text">
                        <strong>{stage.name}</strong>
                        <small>{stage.meta}</small>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ol>
          )}
          <p className="p01-pathway-note">
            Steps guide the order of work. Every permitted section stays open from the tabs.
          </p>
        </section>

        <section className="p01-project-panel">
          <div className="p01-panel-heading">
            <span className="eyebrow">PROJECTS</span>
            <button
              data-testid="new-project-button"
              className="p01-link-button"
              onClick={() => setShowCreate((value) => !value)}
            >
              {showCreate ? 'Cancel' : '+ New project'}
            </button>
          </div>
          {showCreate && (
            <div className="p01-create-form">
              <label className="field-label" htmlFor="new-project-external-id">External ID</label>
              <input
                id="new-project-external-id"
                data-testid="new-project-external-id"
                className="p01-input"
                value={newExternalId}
                onChange={(event) => setNewExternalId(event.target.value)}
                placeholder="crm-migration-002"
              />
              <label className="field-label" htmlFor="new-project-name">Project name</label>
              <input
                id="new-project-name"
                data-testid="new-project-name"
                className="p01-input"
                value={newName}
                onChange={(event) => setNewName(event.target.value)}
                placeholder="New migration project"
              />
              <button
                data-testid="create-project-submit"
                className="p01-primary-button"
                disabled={Boolean(actionBusy)}
                onClick={submitCreateProject}
              >
                {actionBusy === 'create-project' ? 'Creating…' : 'Create project'}
              </button>
            </div>
          )}
          {projects.length === 0 && !identityLoading ? (
            <div className="p01-empty-side">No projects in this tenant.</div>
          ) : (
            <div className="p01-project-list">
              {projects.map((project) => {
                const grant = me?.project_grants.find((item) => item.project_id === project.id);
                return (
                  <button
                    key={project.id}
                    data-testid={`project-option-${project.id}`}
                    className={`p01-project-option ${selectedProjectId === project.id ? 'active' : ''}`}
                    onClick={() => selectProject(project.id)}
                  >
                    <span className="p01-project-name">{project.name}</span>
                    <small>{project.external_id}</small>
                    <span className="p01-project-tags">
                      <span className={`p01-tiny-pill ${statusClass(project.status)}`}>
                        {project.status}
                      </span>
                      <span className={`p01-tiny-pill ${grant ? 'assigned' : 'unassigned'}`}>
                        {grant ? grant.grant_role : 'NOT ASSIGNED'}
                      </span>
                    </span>
                  </button>
                );
              })}
            </div>
          )}
        </section>

        <div className="p01-sidebar-footer">
          <button
            data-testid="open-legacy-demo"
            className="p01-legacy-button"
            onClick={onOpenLegacy}
          >
            Open AA008 advisory demo (legacy)
          </button>
          <small>Synthetic development data only · No CRM writes</small>
        </div>
      </aside>

      <main className="p01-main">
        <header className="p01-topbar">
          <div>
            <span className="eyebrow">PROJECT WORKSPACE</span>
            <strong>{selectedProject?.name ?? 'Scoped projects'}</strong>
          </div>
          {me && (
            <div className="p01-top-meta">
              <span>{me.subject}</span>
              <span>{me.membership_role}</span>
            </div>
          )}
        </header>

        <div className="p01-content">
          {pageError && (
            <div className="error-banner" role="alert" data-testid="page-error">
              <strong>Unable to complete the action.</strong> {pageError}
            </div>
          )}
          {notice && (
            <div className="success-banner" role="status" data-testid="page-notice">
              {notice}
            </div>
          )}

          {identityLoading ? (
            <div className="p01-state" data-testid="identity-loading">
              Loading project workspace…
            </div>
          ) : !me ? (
            <div className="p01-state">
              <h2>Workspace unavailable</h2>
              <p>{pageError || 'The development identity is not valid for the project workspace.'}</p>
            </div>
          ) : projects.length === 0 ? (
            <div className="p01-state">
              <span className="p01-state-icon">+</span>
              <h2>No projects in this tenant</h2>
              <p>Create the first project from the sidebar. The project needs an explicit grant before workspace actions.</p>
              <button className="p01-primary-button" onClick={() => setShowCreate(true)}>Create a project</button>
            </div>
          ) : !selectedProject ? (
            <div className="p01-state">
              <h2>Select a project</h2>
              <p>Choose a project from the sidebar to view its scoped summary, evidence and audit history.</p>
            </div>
          ) : (
            <>
              <section className="p01-project-header" data-testid="project-header">
                <div>
                  <div className="p01-badge-row">
                    <span className="p01-role-badge">{selectedProject.external_id}</span>
                    <span
                      data-testid="project-status"
                      className={`status-pill ${statusClass(selectedProject.status)}`}
                    >
                      {selectedProject.status}
                    </span>
                    <span className="p01-version">v{selectedProject.version}</span>
                    <span className="p01-role-badge">
                      {grantRole ? `Project grant: ${grantRole}` : 'No project grant'}
                    </span>
                  </div>
                  <h1>{selectedProject.name}</h1>
                  <p>
                    Tenant {me.tenant_name} · Assessment project
                  </p>
                </div>
              </section>

              {accessError ? (
                <section className="p01-denied-panel" data-testid="access-denied">
                  <span className="p01-state-icon">!</span>
                  <div>
                    <span className="eyebrow">ACCESS DENIED BY BACKEND</span>
                    <h2>Explicit project assignment required</h2>
                    <p>{accessError.message}</p>
                    <p className="p01-muted">
                      Error code: <code>{accessError.code}</code>
                      {knownCorrelationId ? <> · Correlation: <code>{knownCorrelationId}</code></> : null}
                    </p>
                    <p className="p01-copy">
                      The project is visible in your tenant list, but project summary, evidence and
                      audit are protected by an explicit grant. No hidden menu is used as a security boundary.
                    </p>
                  </div>
                </section>
              ) : null}
              {accessError && canManageGrants && selectedProject && me && (
                <div className="p01-stack" data-testid="denied-grants-section">
                  <div className="p01-info-note">
                    As a tenant ADMIN you can assign the grant here. Assign ADMIN to yourself to
                    open project evidence and lifecycle actions.
                  </div>
                  <ProjectGrantsPanel
                    subject={subject}
                    projectId={selectedProject.id}
                    currentMembershipId={me.membership_id}
                    onOwnGrantSaved={() => {
                      setNotice('Your project grant changed. Reloading your workspace access…');
                      setIdentityReloadToken((value) => value + 1);
                    }}
                  />
                </div>
              )}
              {accessError ? null : projectLoading && !summary ? (
                <div className="p01-state" data-testid="project-loading">
                  Loading scoped project data…
                </div>
              ) : (
                <>
                  <nav className="p01-tabs" aria-label="Project workspace sections">
                    {tabs.map((item) => (
                      <button
                        key={item}
                        data-testid={`tab-${item}`}
                        className={`p01-tab ${tab === item ? 'active' : ''}`}
                        onClick={() => setTab(item)}
                      >
                        {TAB_LABELS[item]}
                      </button>
                    ))}
                  </nav>
                  {tab === 'overview' && renderOverview()}
                  {tab === 'connections' && selectedProject && (
                    <ConnectionWorkspace
                      subject={subject}
                      projectId={selectedProject.id}
                      canManage={Boolean(canAnalyze)}
                      projectActive={isActive}
                    />
                  )}
                  {tab === 'discovery' && selectedProject && (
                    <DiscoveryWorkspace
                      subject={subject}
                      projectId={selectedProject.id}
                      canManage={Boolean(canAnalyze)}
                      projectActive={isActive}
                    />
                  )}
                  {tab === 'mapping' && selectedProject && (
                    <MappingWorkspace
                      subject={subject}
                      projectId={selectedProject.id}
                      canManage={Boolean(canAnalyze)}
                      canReview={Boolean(canReview)}
                      projectActive={isActive}
                    />
                  )}
                  {tab === 'dependencies' && selectedProject && (
                    <DependenciesWorkspace
                      subject={subject}
                      projectId={selectedProject.id}
                      canManage={Boolean(canAnalyze)}
                      projectActive={isActive}
                    />
                  )}
                  {tab === 'quality' && selectedProject && (
                    <TransformationWorkspace
                      subject={subject}
                      projectId={selectedProject.id}
                      canManage={Boolean(canAnalyze)}
                      projectActive={isActive}
                    />
                  )}
                  {tab === 'simulation' && selectedProject && (
                    <SimulationWorkspace
                      subject={subject}
                      projectId={selectedProject.id}
                      canManage={Boolean(canAnalyze)}
                      canReview={Boolean(canReview)}
                      projectActive={isActive}
                    />
                  )}
                  {tab === 'analyses' && renderAnalyses()}
                  {tab === 'reviews' && renderReviews()}
                  {tab === 'audit' && renderAudit()}
                  {tab === 'access' && canManageGrants && selectedProject && me && (
                    <ProjectGrantsPanel
                      subject={subject}
                      projectId={selectedProject.id}
                      currentMembershipId={me.membership_id}
                      onOwnGrantSaved={() => {
                        setNotice('Your project grant changed. Reloading your workspace access…');
                        setIdentityReloadToken((value) => value + 1);
                      }}
                    />
                  )}
                </>
              )}
            </>
          )}

          <footer className="p01-footer">
            Project 26 · Migration assessment workbench · Development-only synthetic identity · No destination writes
          </footer>
        </div>
      </main>
    </div>
  );
}

function ProjectGrantsPanel({
  subject,
  projectId,
  currentMembershipId,
  onOwnGrantSaved,
}: {
  subject: string;
  projectId: string;
  currentMembershipId?: string;
  onOwnGrantSaved?: () => void;
}) {
  const [members, setMembers] = useState<ProjectGrantMember[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState('');
  const [selectedRoles, setSelectedRoles] = useState<Record<string, string>>({});
  const [reloadToken, setReloadToken] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError('');
    listProjectGrants(subject, projectId)
      .then((response) => {
        if (cancelled) return;
        setMembers(response.items);
        const roles: Record<string, string> = {};
        response.items.forEach((member) => {
          roles[member.membership_id] = member.grant_role ?? '';
        });
        setSelectedRoles(roles);
      })
      .catch((cause: unknown) => {
        if (!cancelled) setError(messageOf(cause));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [subject, projectId, reloadToken]);

  const saveGrant = async (member: ProjectGrantMember) => {
    const role = selectedRoles[member.membership_id] ?? '';
    if (!role) {
      setError(`Choose a grant role for ${member.display_name} before saving.`);
      return;
    }
    setBusy(member.membership_id);
    setError('');
    setNotice('');
    try {
      const updated = await setProjectGrant(
        subject,
        projectId,
        member.membership_id,
        role,
      );
      setNotice(`Project grant ${updated.grant_role} saved for ${updated.display_name}.`);
      setReloadToken((value) => value + 1);
      if (member.membership_id === currentMembershipId && onOwnGrantSaved) {
        onOwnGrantSaved();
      }
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy('');
    }
  };

  return (
    <div className="p01-stack" data-testid="project-grants-panel">
      <section className="p01-card">
        <div className="p01-card-heading">
          <div>
            <span className="eyebrow">EXPLICIT PROJECT ASSIGNMENT</span>
            <h2>Access & grants <span className="count-pill">{members.length}</span></h2>
          </div>
          <span className="p01-muted">Tenant members only</span>
        </div>
        <p className="p01-copy">
          Assign a project grant to a tenant membership. A member without a grant cannot read or
          work on this project. The grant role must match the membership role for actions: an
          ANALYST membership with an ANALYST grant can run analyses and create drafts.
        </p>
        {error && (
          <div className="error-banner" role="alert" data-testid="grants-error">
            {error}
          </div>
        )}
        {notice && (
          <div className="success-banner" role="status" data-testid="grants-notice">
            {notice}
          </div>
        )}
        {loading ? (
          <div className="p01-state" data-testid="grants-loading">
            Loading tenant members…
          </div>
        ) : members.length === 0 ? (
          <div className="empty-inline">No memberships exist in this tenant.</div>
        ) : (
          <table className="p01-preview-table" data-testid="project-grants-table">
            <thead>
              <tr>
                <th>Member</th>
                <th>Membership role</th>
                <th>Status</th>
                <th>Project grant</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {members.map((member) => {
                const selectedRole = selectedRoles[member.membership_id] ?? '';
                const disabled = member.membership_status !== 'ACTIVE';
                return (
                  <tr key={member.membership_id} data-testid={`grant-row-${member.subject}`}>
                    <td>
                      <strong>{member.display_name}</strong>
                      <div className="p01-muted">{member.subject}</div>
                    </td>
                    <td>{member.membership_role}</td>
                    <td>{member.membership_status}</td>
                    <td>
                      <select
                        data-testid={`grant-role-${member.subject}`}
                        className="select-input"
                        value={selectedRole}
                        disabled={disabled}
                        onChange={(event) =>
                          setSelectedRoles((current) => ({
                            ...current,
                            [member.membership_id]: event.target.value,
                          }))
                        }
                      >
                        <option value="">Not assigned</option>
                        <option value="ANALYST">ANALYST</option>
                        <option value="REVIEWER">REVIEWER</option>
                        <option value="OPERATOR">OPERATOR</option>
                        <option value="ADMIN">ADMIN</option>
                      </select>
                    </td>
                    <td>
                      <button
                        data-testid={`grant-save-${member.subject}`}
                        className="p01-primary-button"
                        disabled={disabled || Boolean(busy) || !selectedRole}
                        onClick={() => saveGrant(member)}
                      >
                        {busy === member.membership_id ? 'Saving…' : 'Save grant'}
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
        <div className="p01-muted-note">
          Only a tenant ADMIN membership can view or change grants. Grant changes are recorded in the
          project audit history. A member still needs a grant for project evidence and actions.
        </div>
      </section>
    </div>
  );
}

function SummaryMetric({ id, label, value }: { id: string; label: string; value: number }) {
  return (
    <div className="p01-metric" data-testid={id}>
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function Capability({ label, allowed }: { label: string; allowed: boolean }) {
  return (
    <li className={allowed ? 'allowed' : 'blocked'}>
      <span>{allowed ? '✓' : '—'}</span>
      {label}
    </li>
  );
}

export default ProjectWorkspace;
