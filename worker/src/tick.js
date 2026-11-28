// 状态机：每分钟 cron 推进一个 tick，D1 租约保证同一时刻只有一个 tick 在跑。
import { q, one, exec, batch, getSetting, setSetting, upsertProxies } from './db.js';
import { checkProxy, isPrivateHost } from './checker.js';
import { readCached, fetchBatch } from './geo.js';
import { randomHex } from './auth.js';

const LEASE_MS = 120000;
const CHECK_MAX = 38;          // 免费版子请求上限 50：38 次连接 + 结果写入 + 归属地查询
const CHECK_BUDGET_MS = 52000; // cron 每分钟触发，单 tick 预算 52s
const INGEST_LINES = 450;
const RUN_MAX_AGE_MS = 20 * 3600 * 1000;
const MAX_SOURCE_BYTES = 1_500_000;
const KEEP_RUNS = 14;

const SCHEME_MAP = { http: 'http', https: 'https', socks4: 'socks4', socks5: 'socks5', socks: 'socks5' };

function todayUTC() {
  return new Date().toISOString().slice(0, 10);
}

function parseLine(raw) {
  let line = raw.trim();
  if (!line || line.startsWith('#') || line.startsWith('//')) return null;
  const hash = line.indexOf(' #');
  if (hash > 0) line = line.slice(0, hash).trim();

  let proto = null;
  let rest = line;
  const schemeAt = line.indexOf('://');
  if (schemeAt > 0) {
    proto = SCHEME_MAP[line.slice(0, schemeAt).toLowerCase()] || null;
    if (!proto) return null;
    rest = line.slice(schemeAt + 3);
  }
  rest = rest.replace(/\/.*$/, '');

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

  let host;
  let port;
  let extraUser = '';
  let extraPass = '';
  const parts = rest.split(':');
  if (parts.length === 2) {
    host = parts[0];
    port = Number(parts[1]);
  } else if (parts.length >= 4) {
    host = parts[0];
    port = Number(parts[1]);
    extraUser = parts[2];
    extraPass = parts.slice(3).join(':');
  } else {
    return null;
  }

  if (!host || !Number.isInteger(port) || port < 1 || port > 65535) return null;
  if (port === 25) return null;
  if (isPrivateHost(host)) return null;
  if (!proto) proto = 'http';

  return {
    proto,
    host: host.toLowerCase(),
    port,
    username: username || extraUser || '',
    password: password || extraPass || '',
  };
}

function parseBody(body) {
  const rows = [];
  const seen = new Set();
  for (const line of body.split('\n')) {
    const item = parseLine(line);
    if (!item) continue;
    const key = item.proto + '|' + item.host + '|' + item.port + '|' + item.username;
    if (seen.has(key)) continue;
    seen.add(key);
    rows.push(item);
  }
  return rows;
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

  let lineCount = 0;
  for (const src of sources) {
    try {
      const body = await fetchSource(src.url);
      lineCount += body.split('\n').length;
      await exec(env, 'INSERT OR REPLACE INTO run_raw (run_id, source_id, body, line_count, line_offset) VALUES (?,?,?,?,0)', [
        runId,
        src.id,
        body,
        body.split('\n').length,
      ]);
    } catch (e) {
      await exec(env, 'INSERT OR REPLACE INTO run_raw (run_id, source_id, body, line_count, line_offset) VALUES (?,?,?,?,0)', [
        runId,
        src.id,
        '',
        0,
      ]);
    }
  }
  await setSetting(env, 'last_run_day', todayUTC());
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
  const lines = raw.body.split('\n');
  const slice = lines.slice(raw.line_offset, raw.line_offset + INGEST_LINES);
  const rows = parseBody(slice.join('\n'));
  if (rows.length) await upsertProxies(env, rows);
  const next = raw.line_offset + slice.length;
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
  }  await exec(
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
      "SELECT ?, COALESCE(g.country_code,'UNKNOWN'), COALESCE(g.country,'未知'), p.proto, r.alive, COUNT(*) " +
      'FROM run_results r JOIN proxies p ON p.id = r.proxy_id LEFT JOIN ip_geo g ON g.ip = r.exit_ip ' +
      'WHERE r.run_id = ? GROUP BY COALESCE(g.country_code,\'UNKNOWN\'), COALESCE(g.country,\'未知\'), p.proto, r.alive',
    [run.id, run.id]
  );
  await exec(env, "UPDATE runs SET phase = 'done', finished_at = ? WHERE id = ?", [Date.now(), run.id]);

  const old = await q(
    env,
    "SELECT id FROM runs WHERE phase = 'done' ORDER BY id DESC LIMIT ? OFFSET ?",
    [100, KEEP_RUNS]
  );
  if (old.length) {
    const ids = old.map((r) => r.id);
    const marks = ids.map(() => '?').join(',');
    await batch(env, [
      { sql: 'DELETE FROM run_results WHERE run_id IN (' + marks + ')', params: ids },
      { sql: 'DELETE FROM run_summary WHERE run_id IN (' + marks + ')', params: ids },
      { sql: 'DELETE FROM run_raw WHERE run_id IN (' + marks + ')', params: ids },
    ]);
  }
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
    await exec(env, "UPDATE runs SET phase = 'error', finished_at = ?, note = '超时终止' WHERE id = ?", [Date.now(), active.id]);
    return { action: 'aborted', runId: active.id };
  }

  if (!active) {
    const hour = new Date().getUTCHours();
    const scheduleHour = Number(await getSetting(env, 'schedule_hour', '18')) || 0;
    const lastDay = await getSetting(env, 'last_run_day', '');
    const force = await getSetting(env, 'force_due', '0');
    const due = force === '1' || (lastDay !== todayUTC() && hour >= scheduleHour);
    if (!due) return { action: 'idle' };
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
      await exec(env, "UPDATE runs SET phase = 'error' WHERE id = ?", [active.id]);
      done = true;
    }
    return { action: 'tick', runId: active.id, phase: active.phase, done };
  } catch (e) {
    const msg = String(e && e.message ? e.message : e).slice(0, 200);
    const errCount = (active.err_count || 0) + 1;
    console.error('tick failed', active.phase, msg);
    await exec(env, 'UPDATE runs SET err_count = ?, note = ? WHERE id = ?', [errCount, msg, active.id]);
    if (errCount >= 8) {
      await exec(env, "UPDATE runs SET phase = 'error', finished_at = ? WHERE id = ?", [Date.now(), active.id]);
    }
    return { action: 'error', runId: active.id, phase: active.phase, error: msg };
  } finally {
    await releaseLease(env, active.id, owner);
  }
}
