// 状态机：每分钟 cron 推进一个 tick，D1 租约保证同一时刻只有一个 tick 在跑。
import { q, one, exec, batch, getSetting, setSetting, upsertProxies } from './db.js';
import { checkProxy } from './checker.js';
import { readCached, fetchBatch } from './geo.js';
import { randomHex } from './auth.js';

const LEASE_MS = 120000;
const CHECK_MAX = 38;          // 免费版子请求上限 50：38 次连接 + 结果写入 + 归属地查询
const CHECK_BUDGET_MS = 52000; // cron 每分钟触发，单 tick 预算 52s
const INGEST_LINES = 450;      // 纯文本源每 tick 处理行数
const INGEST_ROWS = 400;       // CSV/JSON 源每 tick 入库条数
const RUN_MAX_AGE_MS = 20 * 3600 * 1000;
const MAX_SOURCE_BYTES = 1_500_000;
const KEEP_RUNS = 10;                        // 运行历史保留最近 10 条（含 error）
const KEEP_DATA_MS = 30 * 24 * 3600 * 1000;  // proxies / ip_geo 保留 30 天
const KEEP_LOGIN_MS = 24 * 3600 * 1000;      // login_attempts 保留 24 小时
const PRUNE_IDS = 50;                        // 单批 DELETE IN 上限（绑定参数 ≤100）
const PRUNE_ROUNDS = 2;                      // 每 tick 每类最多清理批数，剩余留下一 tick

const SCHEME_MAP = { http: 'http', https: 'https', socks4: 'socks4', socks5: 'socks5', socks: 'socks5' };

function isPrivateHost(host) {
  if (!host) return true;
  if (host === 'localhost' || host.endsWith('.local')) return true;
  if (!/^\d{1,3}(\.\d{1,3}){3}$/.test(host)) return false;
  const [a, b] = host.split('.').map(Number);
  if (a === 10 || a === 127 || a === 0) return true;
  if (a === 172 && b >= 16 && b <= 31) return true;
  if (a === 192 && b === 168) return true;
  if (a === 169 && b === 254) return true;
  if (a === 100 && b >= 64 && b <= 127) return true;
  return false;
}

function clean(proto, host, port, username = '', password = '') {
  const p = SCHEME_MAP[String(proto || '').toLowerCase()] || 'http';
  const h = String(host || '').trim().toLowerCase();
  const n = Number(port);
  if (!h || !Number.isInteger(n) || n < 1 || n > 65535) return null;
  if (n === 25) return null;
  if (isPrivateHost(h)) return null;
  return { proto: p, host: h, port: n, username: String(username || ''), password: String(password || '') };
}

// ip:port / user:pass@host:port / scheme://host:port
function parseLine(raw) {
  let line = String(raw || '').trim();
  if (!line || line.startsWith('#') || line.startsWith('//')) return null;
  line = line.split(/\s+/)[0];

  let proto = '';
  let rest = line;
  const schemeAt = line.indexOf('://');
  if (schemeAt > 0) {
    proto = line.slice(0, schemeAt).toLowerCase();
    rest = line.slice(schemeAt + 3);
  }
  rest = rest.replace(/[/?#].*$/, '');

  let username = '';
  let password = '';
  const at = rest.lastIndexOf('@');
  if (at > 0) {
    const cred = rest.slice(0, at);
    rest = rest.slice(at + 1);
    const colon = cred.indexOf(':');
    username = colon >= 0 ? cred.slice(0, colon) : cred;
    password = colon >= 0 ? cred.slice(colon + 1) : '';
  }

  const parts = rest.split(':');
  if (parts.length === 2) return clean(proto || 'http', parts[0], parts[1], username, password);
  if (parts.length >= 4) return clean(proto || 'http', parts[0], parts[1], parts[2], parts.slice(3).join(':'));
  return null;
}

function parseCsvLine(line) {
  const out = [];
  let cur = '';
  let quoted = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"') {
      quoted = !quoted;
      continue;
    }
    if (ch === ',' && !quoted) {
      out.push(cur);
      cur = '';
      continue;
    }
    cur += ch;
  }
  out.push(cur);
  return out.map((s) => s.trim());
}

function parseCsv(text) {
  const lines = text.split(/\r?\n/).filter((l) => l.trim());
  if (!lines.length) return [];
  const head = parseCsvLine(lines[0]).map((h) => h.toLowerCase());
  const idxIp = head.findIndex((h) => ['ip', 'host', 'address', 'ip_address'].includes(h));
  const idxPort = head.findIndex((h) => h === 'port');
  const idxType = head.findIndex((h) => ['type', 'protocol', 'protocols', 'scheme'].includes(h));
  const idxUser = head.findIndex((h) => ['username', 'user', 'login'].includes(h));
  const idxPass = head.findIndex((h) => ['password', 'pass', 'pwd'].includes(h));
  const hasHeader = idxIp >= 0 && idxPort >= 0;

  const rows = [];
  for (let i = hasHeader ? 1 : 0; i < lines.length; i++) {
    const f = parseCsvLine(lines[i]);
    let row = null;
    if (hasHeader) {
      row = clean(f[idxType] || 'http', f[idxIp], f[idxPort], idxUser >= 0 ? f[idxUser] : '', idxPass >= 0 ? f[idxPass] : '');
    } else if (f.length >= 2) {
      row = clean(f[2] || 'http', f[0], f[1]);
    }
    if (row) rows.push(row);
  }
  return rows;
}

function pickArray(doc) {
  if (Array.isArray(doc)) return doc;
  if (!doc || typeof doc !== 'object') return [];
  for (const key of ['data', 'proxies', 'results', 'items', 'list']) {
    if (Array.isArray(doc[key])) return doc[key];
    if (doc[key] && typeof doc[key] === 'object') {
      const nested = pickArray(doc[key]);
      if (nested.length) return nested;
    }
  }
  return [];
}

function parseJson(text) {
  let doc;
  try {
    doc = JSON.parse(text);
  } catch {
    return [];
  }
  const rows = [];
  for (const item of pickArray(doc)) {
    if (!item || typeof item !== 'object') continue;
    const host = item.ip || item.IP || item.host || item.address || item.ip_address || '';
    const port = item.port || item.Port || '';
    const proto = item.protocol || (Array.isArray(item.protocols) ? item.protocols[0] : '') || item.type || 'http';
    const row = clean(proto, host, port, item.username || item.user || '', item.password || item.pass || '');
    if (row) rows.push(row);
  }
  return rows;
}

// 自动识别 纯文本 / CSV / JSON
function parseBody(text) {
  const body = String(text || '').trim();
  if (!body) return [];

  let rows = [];
  if (body.startsWith('{') || body.startsWith('[')) rows = parseJson(body);

  if (!rows.length) {
    const first = body.split(/\r?\n/).find((l) => l.trim()) || '';
    const looksCsv = first.includes(',') && /(^|,)\s*(ip|host|port)\s*(,|$)/i.test(first);
    rows = looksCsv ? parseCsv(body) : body.split(/\r?\n/).map(parseLine).filter(Boolean);
  }
  if (!rows.length) rows = body.split(/\r?\n/).map(parseLine).filter(Boolean);

  const seen = new Set();
  const out = [];
  for (const r of rows) {
    const key = r.proto + '|' + r.host + '|' + r.port + '|' + r.username;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(r);
  }
  return out;
}

function isStructured(body) {
  const trimmed = String(body || '').trimStart();
  if (trimmed.startsWith('{') || trimmed.startsWith('[')) return true;
  const first = trimmed.split(/\r?\n/)[0] || '';
  return first.includes(',') && /(^|,)\s*(ip|host|port)\s*(,|$)/i.test(first);
}

async function fetchSource(url) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 20000);
  try {
    const res = await fetch(url, { signal: controller.signal, cf: { cacheTtl: 0 } });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const text = await res.text();
    return text.length > MAX_SOURCE_BYTES ? text.slice(0, MAX_SOURCE_BYTES) : text;
  } finally {
    clearTimeout(timer);
  }
}

export async function startRun(env, reason = 'schedule') {
  const sources = await q(env, 'SELECT id, url FROM sources WHERE enabled = 1 ORDER BY id');
  if (!sources.length) return null;

  const started = Date.now();
  const info = await exec(env, 'INSERT INTO runs (started_at, phase, note) VALUES (?, ?, ?)', [started, 'ingest', reason]);
  const runId = info.last_row_id;
  if (!runId) throw new Error('无法创建 run');

  for (const src of sources) {
    let body = '';
    try {
      body = await fetchSource(src.url);
    } catch (e) {
      console.error('source failed', src.url, e && e.message);
    }
    const lineCount = body ? body.split('\n').length : 0;
    await exec(
      env,
      'INSERT OR REPLACE INTO run_raw (run_id, source_id, body, line_count, line_offset) VALUES (?,?,?,?,0)',
      [runId, src.id, body, lineCount]
    );
  }
  await setSetting(env, 'force_due', '0');
  return runId;
}

async function ingestTick(env, run) {
  const raw = await one(
    env,
    'SELECT * FROM run_raw WHERE run_id = ? AND line_offset < line_count ORDER BY source_id LIMIT 1',
    [run.id]
  );
  if (!raw) {
    const row = await one(env, 'SELECT COUNT(*) AS c FROM proxies WHERE last_seen >= ?', [run.started_at]);
    await exec(env, "UPDATE runs SET phase = 'check', cursor = 0, total = ?, err_count = 0 WHERE id = ?", [row?.c || 0, run.id]);
    return true;
  }

  const body = raw.body || '';
  let rows;
  let next;
  if (isStructured(body)) {
    // CSV/JSON 必须整段解析；按行号推进会导致 JSON 被切断
    rows = parseBody(body).slice(0, INGEST_ROWS);
    next = raw.line_count;
  } else {
    const lines = body.split('\n');
    const slice = lines.slice(raw.line_offset, raw.line_offset + INGEST_LINES);
    rows = parseBody(slice.join('\n'));
    next = raw.line_offset + slice.length;
  }

  if (rows.length) await upsertProxies(env, rows);
  await exec(env, 'UPDATE run_raw SET line_offset = ? WHERE run_id = ? AND source_id = ?', [next, run.id, raw.source_id]);
  return false;
}

async function checkTick(env, run) {
  const timeoutMs = Number(await getSetting(env, 'timeout_ms', '3000')) || 3000;

  // 先补归属地：此时还没有打开任何 socket，不会撞 6 连接上限
  try {
    const pending = await q(
      env,
      'SELECT DISTINCT exit_ip FROM run_results WHERE run_id = ? AND alive = 1 AND exit_ip IS NOT NULL ' +
        'AND exit_ip NOT IN (SELECT ip FROM ip_geo) LIMIT 40',
      [run.id]
    );
    if (pending.length) await fetchBatch(env, pending.map((r) => r.exit_ip));
  } catch (e) {
    console.error('inline geo failed', e);
  }

  const page = await q(
    env,
    'SELECT id, proto, host, port, username, password FROM proxies WHERE id > ? AND last_seen >= ? ORDER BY id LIMIT ?',
    [run.cursor, run.started_at, CHECK_MAX]
  );
  if (!page.length) {
    await exec(env, "UPDATE runs SET phase = 'geo', cursor = 0, err_count = 0 WHERE id = ?", [run.id]);
    return true;
  }

  const deadline = Date.now() + CHECK_BUDGET_MS;
  const results = [];
  const exitIps = [];
  let cursor = run.cursor;
  let alive = 0;
  for (const p of page) {
    if (Date.now() > deadline) break;
    const res = await checkProxy(
      { proto: p.proto, host: p.host, port: p.port, username: p.username, password: p.password },
      { timeoutMs }
    );
    results.push([run.id, p.id, res.alive ? 1 : 0, res.latencyMs, res.exitIp, res.error ? String(res.error).slice(0, 120) : null, Date.now()]);
    cursor = p.id;
    if (res.alive) {
      alive += 1;
      if (res.exitIp) exitIps.push(res.exitIp);
    }
  }

  // 多行合并写入：14 行 × 7 列 = 98 个参数，把子请求数压到最低（免费版上限 50）
  if (results.length) {
    const statements = [];
    for (let i = 0; i < results.length; i += 14) {
      const part = results.slice(i, i + 14);
      statements.push({
        sql:
          'INSERT OR REPLACE INTO run_results (run_id, proxy_id, alive, latency_ms, exit_ip, error, checked_at) VALUES ' +
          part.map(() => '(?,?,?,?,?,?,?)').join(','),
        params: part.flat(),
      });
    }
    await batch(env, statements);
  }

  // 边检测边补归属地：每个 tick 最多 1 批，界面不用等到 geo 阶段才有地区
  if (exitIps.length) {
    try {
      await fetchBatch(env, exitIps);
    } catch (e) {
      console.error('inline geo failed', e);
    }
  }

  await exec(
    env,
    'UPDATE runs SET cursor = ?, checked = checked + ?, alive = alive + ? WHERE id = ?',
    [cursor, results.length, alive, run.id]
  );
  return false;
}

async function geoTick(env, run) {
  const rows = await q(
    env,
    'SELECT DISTINCT exit_ip FROM run_results WHERE run_id = ? AND alive = 1 AND exit_ip IS NOT NULL ' +
      'AND exit_ip NOT IN (SELECT ip FROM ip_geo) LIMIT 100',
    [run.id]
  );
  if (!rows.length) {
    await exec(env, "UPDATE runs SET phase = 'finalize', cursor = 0 WHERE id = ?", [run.id]);
    return true;
  }
  const ips = rows.map((r) => r.exit_ip);
  const cached = await readCached(env, ips);
  const missing = ips.filter((ip) => !cached.has(ip));
  let progress = 0;
  if (missing.length) {
    const fetched = await fetchBatch(env, missing);
    progress = fetched.size;
  }
  if (!progress) {
    const errCount = (run.err_count || 0) + 1;
    if (errCount >= 5) {
      await exec(env, "UPDATE runs SET phase = 'finalize', cursor = 0, err_count = 0 WHERE id = ?", [run.id]);
      return true;
    }
    await exec(env, 'UPDATE runs SET err_count = ? WHERE id = ?', [errCount, run.id]);
  } else if (run.err_count) {
    await exec(env, 'UPDATE runs SET err_count = 0 WHERE id = ?', [run.id]);
  }
  return false;
}

async function finalize(env, run) {
  await exec(
    env,
    'INSERT OR REPLACE INTO run_summary (run_id, country_code, country, proto, alive, cnt) ' +
      "SELECT ?, COALESCE(g.country_code,'UNKNOWN'), MIN(COALESCE(g.country,'未知')), p.proto, r.alive, COUNT(*) " +
      'FROM run_results r JOIN proxies p ON p.id = r.proxy_id LEFT JOIN ip_geo g ON g.ip = r.exit_ip ' +
      'WHERE r.run_id = ? GROUP BY COALESCE(g.country_code,\'UNKNOWN\'), p.proto, r.alive',
    [run.id, run.id]
  );
  const now = Date.now();
  await exec(env, "UPDATE runs SET phase = 'done', finished_at = ? WHERE id = ?", [now, run.id]);
  await setSetting(env, 'last_finish_ts', String(now));
  await prune(env);
}

// 清理过期数据：分批循环直到清空，每 tick 限量，剩余留到下一 tick。
// 只在终态与空闲分支调用，避免占用 checkTick 的 D1 子请求预算。
async function prune(env) {
  // 清理失败不该把已经跑完的一轮改成 error，下次 tick 再试。
  try {
    const cutoff = Date.now() - KEEP_DATA_MS;
    const loginCutoff = Math.floor((Date.now() - KEEP_LOGIN_MS) / 60000);

    // 运行历史：保留最近 KEEP_RUNS 条（含 error），连带清掉明细
    for (let i = 0; i < PRUNE_ROUNDS; i++) {
      const old = await q(env, 'SELECT id FROM runs ORDER BY id DESC LIMIT ? OFFSET ?', [PRUNE_IDS, KEEP_RUNS]);
      if (!old.length) break;
      const ids = old.map((r) => r.id);
      const marks = ids.map(() => '?').join(',');
      await batch(env, [
        { sql: 'DELETE FROM run_results WHERE run_id IN (' + marks + ')', params: ids },
        { sql: 'DELETE FROM run_summary WHERE run_id IN (' + marks + ')', params: ids },
        { sql: 'DELETE FROM run_raw WHERE run_id IN (' + marks + ')', params: ids },
        { sql: 'DELETE FROM runs WHERE id IN (' + marks + ')', params: ids },
      ]);
    }

    // 代理池：last_seen 超过 30 天
    for (let i = 0; i < PRUNE_ROUNDS; i++) {
      const old = await q(env, 'SELECT id FROM proxies WHERE last_seen < ? ORDER BY id LIMIT ?', [cutoff, PRUNE_IDS]);
      if (!old.length) break;
      const ids = old.map((r) => r.id);
      const marks = ids.map(() => '?').join(',');
      await exec(env, 'DELETE FROM proxies WHERE id IN (' + marks + ')', ids);
    }

    // 归属地缓存：updated_at 超过 30 天
    for (let i = 0; i < PRUNE_ROUNDS; i++) {
      const old = await q(env, 'SELECT ip FROM ip_geo WHERE updated_at < ? ORDER BY ip LIMIT ?', [cutoff, PRUNE_IDS]);
      if (!old.length) break;
      const ips = old.map((r) => r.ip);
      const marks = ips.map(() => '?').join(',');
      await exec(env, 'DELETE FROM ip_geo WHERE ip IN (' + marks + ')', ips);
    }

    // 登录失败记录：minute 超过 24 小时
    for (let i = 0; i < PRUNE_ROUNDS; i++) {
      const old = await q(env, 'SELECT bucket FROM login_attempts WHERE minute < ? ORDER BY bucket LIMIT ?', [loginCutoff, PRUNE_IDS]);
      if (!old.length) break;
      const ids = old.map((r) => r.bucket);
      const marks = ids.map(() => '?').join(',');
      await exec(env, 'DELETE FROM login_attempts WHERE bucket IN (' + marks + ')', ids);
    }
  } catch (e) {
    console.error('prune failed', e && e.message ? e.message : e);
  }
}

async function idleCleanup(env) {
  const last = Number(await getSetting(env, 'last_cleanup_at', '0')) || 0;
  if (Date.now() - last < 3600000) return;
  await prune(env);
  await setSetting(env, 'last_cleanup_at', String(Date.now()));
}

async function acquireLease(env, runId, owner) {
  const until = Date.now() + LEASE_MS;
  const meta = await exec(
    env,
    'UPDATE runs SET lease_until = ?, lease_owner = ? WHERE id = ? AND lease_until <= ?',
    [until, owner, runId, Date.now()]
  );
  return (meta.changes || 0) === 1;
}

async function releaseLease(env, runId, owner) {
  await exec(env, 'UPDATE runs SET lease_until = 0, lease_owner = ? WHERE id = ? AND lease_owner = ?', ['', runId, owner]);
}

export async function runOnce(env) {
  const active = await one(env, "SELECT * FROM runs WHERE phase NOT IN ('done','error') ORDER BY id DESC LIMIT 1");

  if (active && Date.now() - active.started_at > RUN_MAX_AGE_MS) {
    const now = Date.now();
    await exec(env, "UPDATE runs SET phase = 'error', finished_at = ?, note = '超时终止' WHERE id = ?", [now, active.id]);
    await setSetting(env, 'last_finish_ts', String(now));
    await prune(env);
    return { action: 'aborted', runId: active.id };
  }

  if (!active) {
    const interval = Math.max(1, Math.floor(Number(await getSetting(env, 'run_interval_min', '1440')))) || 1440;
    const last = Number(await getSetting(env, 'last_finish_ts', '0')) || 0;
    const force = await getSetting(env, 'force_due', '0');
    const due = force === '1' || !last || Date.now() - last >= interval * 60000;
    if (!due) {
      await idleCleanup(env);
      return { action: 'idle' };
    }
    const runId = await startRun(env, force === '1' ? 'manual' : 'schedule');
    return { action: runId ? 'started' : 'no-sources', runId };
  }

  const owner = randomHex(8);
  if (!(await acquireLease(env, active.id, owner))) return { action: 'busy', runId: active.id };

  try {
    let done = false;
    if (active.phase === 'ingest') done = await ingestTick(env, active);
    else if (active.phase === 'check') done = await checkTick(env, active);
    else if (active.phase === 'geo') done = await geoTick(env, active);
    else if (active.phase === 'finalize') {
      await finalize(env, active);
      done = true;
    } else {
      const now = Date.now();
      await exec(env, "UPDATE runs SET phase = 'error', finished_at = ? WHERE id = ?", [now, active.id]);
      await setSetting(env, 'last_finish_ts', String(now));
      await prune(env);
      done = true;
    }
    return { action: 'tick', runId: active.id, phase: active.phase, done };
  } catch (e) {
    const msg = String(e && e.message ? e.message : e).slice(0, 200);
    const errCount = (active.err_count || 0) + 1;
    console.error('tick failed', active.phase, msg);
    await exec(env, 'UPDATE runs SET err_count = ?, note = ? WHERE id = ?', [errCount, msg, active.id]);
    if (errCount >= 8) {
      const now = Date.now();
      await exec(env, "UPDATE runs SET phase = 'error', finished_at = ? WHERE id = ?", [now, active.id]);
      await setSetting(env, 'last_finish_ts', String(now));
      await prune(env);
    }
    return { action: 'error', runId: active.id, phase: active.phase, error: msg };
  } finally {
    await releaseLease(env, active.id, owner);
  }
}
