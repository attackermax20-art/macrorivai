CREATE TABLE IF NOT EXISTS licenses (
    code TEXT PRIMARY KEY,
    plan TEXT NOT NULL,
    duration_seconds INTEGER,
    max_bots INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'unused',
    bound_hwid TEXT,
    device_label TEXT NOT NULL DEFAULT '',
    client_ip TEXT NOT NULL DEFAULT '',
    app_version TEXT NOT NULL DEFAULT '',
    activated_at INTEGER,
    expires_at INTEGER,
    last_seen_at INTEGER,
    verify_count INTEGER NOT NULL DEFAULT 0,
    use_count INTEGER NOT NULL DEFAULT 0,
    play_count INTEGER NOT NULL DEFAULT 0,
    last_play_at INTEGER,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS trials (
    hwid TEXT PRIMARY KEY,
    code TEXT NOT NULL,
    started_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS activate_limits (
    key TEXT PRIMARY KEY,
    fails INTEGER NOT NULL DEFAULT 0,
    reset_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_licenses_status ON licenses(status);
CREATE INDEX IF NOT EXISTS idx_licenses_hwid ON licenses(bound_hwid);

CREATE TABLE IF NOT EXISTS bug_reports (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    received_at INTEGER NOT NULL,
    category TEXT NOT NULL,
    source TEXT NOT NULL,
    reason TEXT NOT NULL,
    description TEXT NOT NULL,
    app_version TEXT NOT NULL,
    input_mode TEXT NOT NULL,
    counts TEXT NOT NULL,
    diagnostics TEXT NOT NULL,
    screenshot TEXT NOT NULL,
    reporter TEXT NOT NULL,
    resolved INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_bug_reports_received_at ON bug_reports(received_at);
CREATE INDEX IF NOT EXISTS idx_bug_reports_owner_at ON bug_reports(owner, received_at);
