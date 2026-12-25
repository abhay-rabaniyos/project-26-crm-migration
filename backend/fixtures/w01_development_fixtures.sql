-- P01-W01 synthetic development fixtures.
-- Two disjoint tenants each have a project with the same external_id.
-- All identities, emails and names are synthetic. Never use in production.

INSERT INTO tenants (id, slug, name, status) VALUES
    ('11111111-1111-4111-8111-111111111111', 'tenant-alpha', 'Tenant Alpha', 'ACTIVE'),
    ('22222222-2222-4222-8222-222222222222', 'tenant-beta', 'Tenant Beta', 'ACTIVE');

INSERT INTO users (id, subject, display_name) VALUES
    ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'dev.analyst.alpha', 'Dev Analyst Alpha'),
    ('bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', 'dev.reviewer.alpha', 'Dev Reviewer Alpha'),
    ('cccccccc-cccc-4ccc-8ccc-cccccccccccc', 'dev.analyst.beta', 'Dev Analyst Beta'),
    ('dddddddd-dddd-4ddd-8ddd-dddddddddddd', 'dev.disabled.alpha', 'Dev Disabled Alpha'),
    ('eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee', 'dev.multi.tenant', 'Dev Multi Tenant'),
    ('ffffffff-ffff-4fff-8fff-ffffffffffff', 'dev.no.membership', 'Dev No Membership');

INSERT INTO memberships (id, tenant_id, user_id, role, status) VALUES
    ('10000000-0000-4000-8000-000000000001', '11111111-1111-4111-8111-111111111111', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'ANALYST', 'ACTIVE'),
    ('10000000-0000-4000-8000-000000000002', '11111111-1111-4111-8111-111111111111', 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', 'REVIEWER', 'ACTIVE'),
    ('10000000-0000-4000-8000-000000000003', '22222222-2222-4222-8222-222222222222', 'cccccccc-cccc-4ccc-8ccc-cccccccccccc', 'ANALYST', 'ACTIVE'),
    ('10000000-0000-4000-8000-000000000004', '11111111-1111-4111-8111-111111111111', 'dddddddd-dddd-4ddd-8ddd-dddddddddddd', 'ANALYST', 'DISABLED'),
    ('10000000-0000-4000-8000-000000000005', '11111111-1111-4111-8111-111111111111', 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee', 'ANALYST', 'ACTIVE'),
    ('10000000-0000-4000-8000-000000000006', '22222222-2222-4222-8222-222222222222', 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee', 'ANALYST', 'ACTIVE');

INSERT INTO projects (
    id,
    tenant_id,
    external_id,
    name,
    status,
    created_by_membership_id
) VALUES
    ('20000000-0000-4000-8000-000000000001', '11111111-1111-4111-8111-111111111111', 'crm-migration-001', 'Alpha CRM Migration', 'ACTIVE', '10000000-0000-4000-8000-000000000001'),
    ('20000000-0000-4000-8000-000000000002', '11111111-1111-4111-8111-111111111111', 'alpha-appointments-002', 'Alpha Appointments Migration', 'ACTIVE', '10000000-0000-4000-8000-000000000002'),
    ('20000000-0000-4000-8000-000000000003', '22222222-2222-4222-8222-222222222222', 'crm-migration-001', 'Beta CRM Migration', 'ACTIVE', '10000000-0000-4000-8000-000000000003');

INSERT INTO project_grants (
    id,
    tenant_id,
    project_id,
    membership_id,
    grant_role
) VALUES
    ('30000000-0000-4000-8000-000000000001', '11111111-1111-4111-8111-111111111111', '20000000-0000-4000-8000-000000000001', '10000000-0000-4000-8000-000000000001', 'ANALYST'),
    ('30000000-0000-4000-8000-000000000002', '11111111-1111-4111-8111-111111111111', '20000000-0000-4000-8000-000000000002', '10000000-0000-4000-8000-000000000002', 'REVIEWER'),
    ('30000000-0000-4000-8000-000000000003', '22222222-2222-4222-8222-222222222222', '20000000-0000-4000-8000-000000000003', '10000000-0000-4000-8000-000000000003', 'ANALYST');
