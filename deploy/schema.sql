-- Proxy Pool Radar · D1 schema v1

CREATE TABLE IF NOT EXISTS admin (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  username TEXT NOT NULL,
  salt TEXT NOT NULL,
  pass_hash TEXT NOT NULL,
  session_version INTEGER NOT NULL DEFAULT 1,
  updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
  k TEXT PRIMARY KEY,
  v TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sources (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  url TEXT NOT NULL UNIQUE,
  enabled INTEGER NOT NULL DEFAULT 1,
  created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS proxies (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  proto TEXT NOT NULL CHECK (proto IN ('http','https','socks4','socks5')),
  host TEXT NOT NULL,
  port INTEGER NOT NULL,
  username TEXT NOT NULL DEFAULT '',
  password TEXT NOT NULL DEFAULT '',
  first_seen INTEGER NOT NULL,
  last_seen INTEGER NOT NULL,
  UNIQUE (proto, host, port, username)
);
CREATE INDEX IF NOT EXISTS idx_proxies_proto ON proxies(proto);
CREATE INDEX IF NOT EXISTS idx_proxies_seen ON proxies(last_seen DESC);

CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at INTEGER NOT NULL,
  finished_at INTEGER,
  phase TEXT NOT NULL DEFAULT 'ingest',
  cursor INTEGER NOT NULL DEFAULT 0,
  lease_until INTEGER NOT NULL DEFAULT 0,
  lease_owner TEXT NOT NULL DEFAULT '',
  total INTEGER NOT NULL DEFAULT 0,
  checked INTEGER NOT NULL DEFAULT 0,
  alive INTEGER NOT NULL DEFAULT 0,
  err_count INTEGER NOT NULL DEFAULT 0,
  note TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_phase ON runs(phase, lease_until);

CREATE TABLE IF NOT EXISTS run_raw (
  run_id INTEGER NOT NULL,
  source_id INTEGER NOT NULL,
  body TEXT NOT NULL,
  line_count INTEGER NOT NULL,
  line_offset INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (run_id, source_id)
);

CREATE TABLE IF NOT EXISTS run_results (
  run_id INTEGER NOT NULL,
  proxy_id INTEGER NOT NULL,
  alive INTEGER NOT NULL DEFAULT 0,
  latency_ms INTEGER,
  exit_ip TEXT,
  error TEXT,
  checked_at INTEGER,
  PRIMARY KEY (run_id, proxy_id)
);
CREATE INDEX IF NOT EXISTS idx_runres_alive ON run_results(run_id, alive);
CREATE INDEX IF NOT EXISTS idx_runres_ip ON run_results(run_id, exit_ip);

CREATE TABLE IF NOT EXISTS ip_geo (
  ip TEXT PRIMARY KEY,
  country_code TEXT NOT NULL DEFAULT 'UNKNOWN',
  country TEXT NOT NULL DEFAULT '未知',
  isp TEXT NOT NULL DEFAULT '',
  updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS run_summary (
  run_id INTEGER NOT NULL,
  country_code TEXT NOT NULL,
  country TEXT NOT NULL DEFAULT '未知',
  proto TEXT NOT NULL,
  alive INTEGER NOT NULL,
  cnt INTEGER NOT NULL,
  PRIMARY KEY (run_id, country_code, proto, alive)
);
CREATE INDEX IF NOT EXISTS idx_summary_run ON run_summary(run_id);

CREATE TABLE IF NOT EXISTS login_attempts (
  bucket INTEGER PRIMARY KEY,
  minute INTEGER NOT NULL DEFAULT 0,
  fails INTEGER NOT NULL DEFAULT 0
);
