-- migrate_v12_6_identity_policy_kernel.sql
-- Stage 3 Data & Identity Trust Boundary (Q1 LOCKED: FULL 6 TABLES)
-- Strictly additive & idempotent. ZERO plaintext secrets (AD-017).

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- 1. Entitas Principal (human / agent / service / system)
CREATE TABLE IF NOT EXISTS principals (
    principal_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    principal_code  VARCHAR(100) UNIQUE NOT NULL,
    principal_type  VARCHAR(20) NOT NULL CHECK (principal_type IN ('human', 'agent', 'service', 'system')),
    trust_level     SMALLINT NOT NULL DEFAULT 1 CHECK (trust_level BETWEEN 1 AND 3),
    status          VARCHAR(20) NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended', 'revoked')),
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Kredensial ter-hash (ZERO plaintext secret — hanya key_prefix + SHA-256 hex digest)
CREATE TABLE IF NOT EXISTS credentials (
    credential_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    principal_id    UUID NOT NULL REFERENCES principals(principal_id) ON DELETE CASCADE,
    key_prefix      VARCHAR(24) NOT NULL,
    key_hash        TEXT UNIQUE NOT NULL,
    label           VARCHAR(100),
    expires_at      TIMESTAMPTZ,
    revoked_at      TIMESTAMPTZ,
    last_used_at    TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. Keanggotaan Proyek (Project Isolation Boundary; '*' hanya untuk admin/system)
CREATE TABLE IF NOT EXISTS project_memberships (
    membership_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    principal_id    UUID NOT NULL REFERENCES principals(principal_id) ON DELETE CASCADE,
    project_code    VARCHAR(50) NOT NULL,
    role            VARCHAR(50) NOT NULL DEFAULT 'worker',
    granted_by      VARCHAR(100),
    expires_at      TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (principal_id, project_code)
);

-- 4. Katalog Capability Standar
CREATE TABLE IF NOT EXISTS capabilities (
    capability_code VARCHAR(100) PRIMARY KEY,
    domain          VARCHAR(50) NOT NULL,
    risk_level      VARCHAR(10) NOT NULL DEFAULT 'MEDIUM' CHECK (risk_level IN ('LOW', 'MEDIUM', 'HIGH')),
    description     TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 5. Policy Bindings (mengikat Principal + Project + Capability + Constraints)
CREATE TABLE IF NOT EXISTS policy_bindings (
    binding_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    principal_id    UUID NOT NULL REFERENCES principals(principal_id) ON DELETE CASCADE,
    project_code    VARCHAR(50) NOT NULL,
    capability_code VARCHAR(100) NOT NULL REFERENCES capabilities(capability_code) ON DELETE CASCADE,
    effect          VARCHAR(15) NOT NULL DEFAULT 'ALLOW' CHECK (effect IN ('ALLOW', 'DENY', 'REQUIRE_HITL')),
    constraints     JSONB NOT NULL DEFAULT '{}'::jsonb,
    granted_by      VARCHAR(100),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (principal_id, project_code, capability_code)
);

-- 6. Execution Permits (bukti izin jangka pendek dari Policy Kernel)
CREATE TABLE IF NOT EXISTS execution_permits (
    permit_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    trace_id        VARCHAR(64) NOT NULL,
    principal_id    UUID REFERENCES principals(principal_id) ON DELETE SET NULL,
    project_code    VARCHAR(50),
    operation       VARCHAR(100) NOT NULL,
    decision        VARCHAR(20) NOT NULL CHECK (decision IN ('ALLOW', 'DENY', 'REQUIRE_HITL')),
    reason          TEXT,
    constraints     JSONB NOT NULL DEFAULT '{}'::jsonb,
    evidence        JSONB,
    status          VARCHAR(20) NOT NULL DEFAULT 'issued' CHECK (status IN ('issued', 'committed', 'rejected', 'expired')),
    expires_at      TIMESTAMPTZ NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at     TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_credentials_prefix ON credentials(key_prefix);
CREATE INDEX IF NOT EXISTS idx_credentials_principal ON credentials(principal_id);
CREATE INDEX IF NOT EXISTS idx_memberships_proj ON project_memberships(project_code);
CREATE INDEX IF NOT EXISTS idx_policy_bindings_lookup ON policy_bindings(principal_id, project_code);
CREATE INDEX IF NOT EXISTS idx_permits_trace ON execution_permits(trace_id);
CREATE INDEX IF NOT EXISTS idx_permits_principal ON execution_permits(principal_id, status);

-- Seed katalog capability standar (idempotent)
INSERT INTO capabilities (capability_code, domain, risk_level, description) VALUES
    ('tasks.read',       'tasks',     'LOW',    'Membaca daftar & detail task dalam proyek'),
    ('tasks.create',     'tasks',     'MEDIUM', 'Membuat task baru pada Task Bus'),
    ('tasks.claim',      'tasks',     'MEDIUM', 'Mengklaim task & mengirim heartbeat dengan fencing_token'),
    ('tasks.complete',   'tasks',     'MEDIUM', 'Menyelesaikan task IN_PROGRESS dengan bukti verifier'),
    ('tasks.recover',    'tasks',     'HIGH',   'Menginterupsi atau memulihkan task worker lain'),
    ('locks.read',       'locks',     'LOW',    'Melihat daftar file lock aktif proyek'),
    ('locks.acquire',    'locks',     'MEDIUM', 'Mengunci file secara atomik dalam proyek'),
    ('locks.release',    'locks',     'MEDIUM', 'Melepaskan file lock milik sendiri dalam proyek'),
    ('memory.read',      'memory',    'LOW',    'Query & baca memori kognitif proyek'),
    ('memory.write',     'memory',    'MEDIUM', 'Menyimpan memori, changelog, atau error trace proyek'),
    ('events.read',      'events',    'LOW',    'Menyimak SSE/WebSocket event stream proyek'),
    ('events.emit',      'events',    'MEDIUM', 'Mengirim event ke Event Bus proyek'),
    ('scheduler.read',   'scheduler', 'LOW',    'Melihat jadwal & riwayat run job proyek'),
    ('scheduler.manage', 'scheduler', 'HIGH',   'Menjalankan, toggle, atau menghapus job scheduler'),
    ('registry.read',    'registry',  'LOW',    'Melihat layanan & tool terfederasi dalam proyek'),
    ('registry.invoke',  'registry',  'HIGH',   'Memanggil tool terfederasi (mis. keylocker)'),
    ('system.admin',     'system',    'HIGH',   'Akses administratif penuh lintas proyek'),
    ('identity.manage',  'identity',  'HIGH',   'Mengelola principals, credentials, scopes, dan bindings')
ON CONFLICT (capability_code) DO NOTHING;
