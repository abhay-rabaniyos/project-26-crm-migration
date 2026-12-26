-- P01 submission lifecycle: DRAFT -> IN_REVIEW -> APPROVED or REJECTED.
-- A reviewer decision is only valid after the author submits the exact draft
-- for review. The database guards enforce the same transition order for
-- direct write paths that bypass the API service layer.

ALTER TABLE mapping_drafts
    DROP CONSTRAINT mapping_drafts_status_check;
ALTER TABLE mapping_drafts
    ADD CONSTRAINT mapping_drafts_status_check
        CHECK (status IN ('DRAFT', 'IN_REVIEW', 'APPROVED', 'REJECTED'));

CREATE OR REPLACE FUNCTION mapping_drafts_guard_mutation()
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
    IF OLD.status = 'DRAFT' THEN
        IF NEW.status <> 'IN_REVIEW' THEN
            RAISE EXCEPTION 'mapping draft may only move from DRAFT to IN_REVIEW';
        END IF;
    ELSIF OLD.status = 'IN_REVIEW' THEN
        IF NEW.status NOT IN ('APPROVED', 'REJECTED') THEN
            RAISE EXCEPTION 'mapping draft in review may only move to APPROVED or REJECTED';
        END IF;
    ELSE
        RAISE EXCEPTION 'finalized mapping draft is immutable';
    END IF;
    RETURN NEW;
END;
$$;

-- An approval record requires the draft to be submitted for review.
CREATE FUNCTION approvals_require_draft_in_review()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    draft_state TEXT;
BEGIN
    SELECT status
    INTO draft_state
    FROM mapping_drafts
    WHERE tenant_id = NEW.tenant_id
      AND project_id = NEW.project_id
      AND id = NEW.draft_id;

    IF draft_state IS NOT NULL AND draft_state <> 'IN_REVIEW' THEN
        RAISE EXCEPTION 'MAPPING_NOT_IN_REVIEW: approval requires a draft submitted for review';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER approvals_require_draft_in_review
BEFORE INSERT ON approvals
FOR EACH ROW
EXECUTE FUNCTION approvals_require_draft_in_review();
