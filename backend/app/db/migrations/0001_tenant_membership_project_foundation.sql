-- P01-W01 foundation: tenants, users, memberships, projects and project grants.
-- Every scoped table carries tenant_id. Project-scoped tables carry project_id
-- and reference projects through a composite (tenant_id, project_id) foreign key.

CREATE TABLE tenants (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    slug TEXT NOT NULL,
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT tenants_slug_key UNIQUE (slug),
    CONSTRAINT tenants_slug_not_blank CHECK (length(btrim(slug)) > 0),
    CONSTRAINT tenants_name_not_blank CHECK (length(btrim(name)) > 0),
    CONSTRAINT tenants_status_check CHECK (status IN ('ACTIVE', 'DISABLED'))
);

CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subject TEXT NOT NULL,
    display_name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT users_subject_key UNIQUE (subject),
    CONSTRAINT users_subject_not_blank CHECK (length(btrim(subject)) > 0),
    CONSTRAINT users_display_name_not_blank CHECK (length(btrim(display_name)) > 0)
);

CREATE TABLE memberships (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    user_id UUID NOT NULL REFERENCES users (id),
    role TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT memberships_tenant_user_key UNIQUE (tenant_id, user_id),
    CONSTRAINT memberships_tenant_id_id_key UNIQUE (tenant_id, id),
    CONSTRAINT memberships_role_check CHECK (role IN ('ADMIN', 'ANALYST', 'REVIEWER', 'OPERATOR')),
    CONSTRAINT memberships_status_check CHECK (status IN ('ACTIVE', 'DISABLED'))
);

CREATE TABLE projects (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    external_id TEXT NOT NULL,
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    version INTEGER NOT NULL DEFAULT 1,
    created_by_membership_id UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT projects_external_id_not_blank CHECK (length(btrim(external_id)) > 0),
    CONSTRAINT projects_name_not_blank CHECK (length(btrim(name)) > 0),
    CONSTRAINT projects_status_check CHECK (status IN ('ACTIVE', 'ARCHIVED')),
    CONSTRAINT projects_version_check CHECK (version >= 1),
    CONSTRAINT projects_tenant_external_id_key UNIQUE (tenant_id, external_id),
    CONSTRAINT projects_tenant_id_id_key UNIQUE (tenant_id, id),
    CONSTRAINT projects_created_by_membership_fk
        FOREIGN KEY (tenant_id, created_by_membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE INDEX projects_tenant_created_idx ON projects (tenant_id, created_at, id);

CREATE TABLE project_grants (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants (id),
    project_id UUID NOT NULL,
    membership_id UUID NOT NULL,
    grant_role TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT project_grants_tenant_project_membership_key
        UNIQUE (tenant_id, project_id, membership_id),
    CONSTRAINT project_grants_grant_role_check
        CHECK (grant_role IN ('ADMIN', 'ANALYST', 'REVIEWER', 'OPERATOR')),
    CONSTRAINT project_grants_project_fk
        FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id),
    CONSTRAINT project_grants_membership_fk
        FOREIGN KEY (tenant_id, membership_id)
        REFERENCES memberships (tenant_id, id)
);

CREATE INDEX project_grants_membership_idx ON project_grants (tenant_id, membership_id);
