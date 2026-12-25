-- P01 completion: strengthen identity, artifact binding and lifecycle guards.
-- Service checks cover normal API paths. These database constraints and
-- triggers also reject direct write paths that bypass the service layer.

ALTER TABLE memberships
    ADD CONSTRAINT memberships_tenant_id_id_user_key
        UNIQUE (tenant_id, id, user_id);

ALTER TABLE mapping_drafts
    ADD CONSTRAINT mapping_drafts_artifact_binding_key
        UNIQUE (tenant_id, project_id, id, artifact_sha256, author_user_id),
    ADD CONSTRAINT mapping_drafts_author_identity_fk
        FOREIGN KEY (tenant_id, author_membership_id, author_user_id)
        REFERENCES memberships (tenant_id, id, user_id);

ALTER TABLE mapping_drafts
    DROP CONSTRAINT mapping_drafts_status_check;
ALTER TABLE mapping_drafts
    ADD CONSTRAINT mapping_drafts_status_check
        CHECK (status IN ('DRAFT', 'APPROVED', 'REJECTED'));

ALTER TABLE approvals
    ADD CONSTRAINT approvals_draft_binding_fk
        FOREIGN KEY (tenant_id, project_id, draft_id, artifact_sha256, author_user_id)
        REFERENCES mapping_drafts (
            tenant_id,
            project_id,
            id,
            artifact_sha256,
            author_user_id
        ),
    ADD CONSTRAINT approvals_approver_identity_fk
        FOREIGN KEY (tenant_id, approver_membership_id, approver_user_id)
        REFERENCES memberships (tenant_id, id, user_id);

ALTER TABLE audit_events
    ADD CONSTRAINT audit_events_actor_identity_fk
        FOREIGN KEY (tenant_id, actor_membership_id, actor_user_id)
        REFERENCES memberships (tenant_id, id, user_id);

-- Workflow evidence is immutable after it is recorded.
CREATE FUNCTION workflow_runs_reject_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'workflow_runs is immutable; % is not allowed', TG_OP;
END;
$$;

CREATE TRIGGER workflow_runs_immutable
BEFORE UPDATE OR DELETE ON workflow_runs
FOR EACH ROW
EXECUTE FUNCTION workflow_runs_reject_mutation();

-- Approval records are immutable after creation.
CREATE FUNCTION approvals_reject_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'approvals is immutable; % is not allowed', TG_OP;
END;
$$;

CREATE TRIGGER approvals_immutable
BEFORE UPDATE OR DELETE ON approvals
FOR EACH ROW
EXECUTE FUNCTION approvals_reject_mutation();

-- A mapping draft may move once from DRAFT to a final decision. Its author,
-- workflow link and artifact digest cannot change, and finalized drafts cannot
-- be edited or deleted.
CREATE FUNCTION mapping_drafts_guard_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'mapping_drafts cannot be deleted';
    END IF;
    IF NEW.tenant_id <> OLD.tenant_id
        OR NEW.project_id <> OLD.project_id
        OR NEW.workflow_run_id <> OLD.workflow_run_id
        OR NEW.author_membership_id <> OLD.author_membership_id
        OR NEW.author_user_id <> OLD.author_user_id
        OR NEW.artifact_sha256 <> OLD.artifact_sha256
        OR NEW.created_at <> OLD.created_at THEN
        RAISE EXCEPTION 'mapping_drafts identity and artifact fields are immutable';
    END IF;
    IF OLD.status <> 'DRAFT' THEN
        RAISE EXCEPTION 'finalized mapping draft is immutable';
    END IF;
    IF NEW.status NOT IN ('APPROVED', 'REJECTED') THEN
        RAISE EXCEPTION 'mapping draft may only move from DRAFT to a final decision';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER mapping_drafts_guard_mutation
BEFORE UPDATE OR DELETE ON mapping_drafts
FOR EACH ROW
EXECUTE FUNCTION mapping_drafts_guard_mutation();

-- New workflow evidence, drafts and approvals are rejected for an archived
-- project. The row lock makes the check serialise with archive/reopen.
CREATE FUNCTION p01_require_active_project_for_work()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    project_state TEXT;
BEGIN
    SELECT status
    INTO project_state
    FROM projects
    WHERE tenant_id = NEW.tenant_id AND id = NEW.project_id
    FOR SHARE;

    IF project_state IS NULL THEN
        RAISE EXCEPTION 'PROJECT_NOT_FOUND: owning project does not exist';
    END IF;
    IF project_state <> 'ACTIVE' THEN
        RAISE EXCEPTION 'PROJECT_ARCHIVED: new work is blocked for an archived project';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER workflow_runs_require_active_project
BEFORE INSERT ON workflow_runs
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();

CREATE TRIGGER mapping_drafts_require_active_project
BEFORE INSERT ON mapping_drafts
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();

CREATE TRIGGER approvals_require_active_project
BEFORE INSERT ON approvals
FOR EACH ROW
EXECUTE FUNCTION p01_require_active_project_for_work();
