// REST API：除登录外全部要求已登录会话。
import { q, one, exec, getSetting, setSetting } from './db.js';
import {
  hashPassword,
  verifyPassword,
  signSession,
  verifySession,
  readCookie,
  sessionCookie,
  clearCookie,
  sessionPayload,
  randomHex,
  checkLoginRate,
  recordLoginFail,
} from './auth.js';

const json = (data, status = 200, headers = {}) =>
  new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', ...headers },
  });

async function requireSession(request, env) {
  const token = readCookie(request);
  const payload = await verifySession(token, env.APP_SECRET);
  if (!payload) return null;
  const admin = await one(env, 'SELECT username, session_version FROM admin WHERE id = 1');
  if (!admin || admin.session_version !== payload.v) return null;
  return payload;
}

async function latestRun(env) {
  return one(env, "SELECT * FROM runs WHERE phase = 'done' ORDER BY id DESC LIMIT 1");
}

export async function handleApi(request, env, url) {
  const path = url.pathname;
  const method = request.method;

  if (path === '/api/login' && method === 'POST') {
    const ip = request.headers.get('CF-Connecting-IP') || 'unknown';
    if (!(await checkLoginRate(env, ip))) return json({ error: '尝试过于频繁，请稍后再试' }, 429);
    let body;
    try {
      body = await request.json();
    } catch {
      return json({ error: '请求格式错误' }, 400);
    }
    const admin = await one(env, 'SELECT * FROM admin WHERE id = 1');
    if (!admin) return json({ error: '尚未初始化管理员' }, 500);
    if (admin.username !== String(body.username || '') || !(await verifyPassword(String(body.password || ''), admin, env.APP_SECRET))) {
      await recordLoginFail(env, ip);
      return json({ error: '账号或密码错误' }, 401);
    }
    const token = await signSession(sessionPayload(admin.username, admin.session_version), env.APP_SECRET);
    return json({ ok: true, username: admin.username }, 200, { 'Set-Cookie': sessionCookie(token) });
  }

  const session = await requireSession(request, env);
  if (!session) return json({ error: '未登录' }, 401);

  if (path === '/api/logout' && method === 'POST') {
    return json({ ok: true }, 200, { 'Set-Cookie': clearCookie() });
  }

  if (path === '/api/state') {
    const active = await one(env, "SELECT * FROM runs WHERE phase NOT IN ('done','error') ORDER BY id DESC LIMIT 1");
    const last = await latestRun(env);
    const totals = await one(env, 'SELECT COUNT(*) AS c FROM proxies');
    // 检测进行中也要能看：优先用当前轮，没有当前轮才回退到上一轮
    const runId = active ? active.id : last ? last.id : 0;
    let summary = [];
    if (runId) {
      summary = await q(
        env,
        'SELECT country_code, country, proto, alive, cnt FROM run_summary WHERE run_id = ? ORDER BY alive DESC, cnt DESC',
        [runId]
      );
      if (!summary.length) {
        // 尚未 finalize：直接对结果表做实时聚合
        summary = await q(
          env,
          "SELECT COALESCE(g.country_code,'UNKNOWN') AS country_code, COALESCE(g.country,'未知') AS country, " +
            'p.proto AS proto, r.alive AS alive, COUNT(*) AS cnt ' +
            'FROM run_results r JOIN proxies p ON p.id = r.proxy_id LEFT JOIN ip_geo g ON g.ip = r.exit_ip ' +
            'WHERE r.run_id = ? GROUP BY 1, 2, 3, 4 ORDER BY alive DESC, cnt DESC',
          [runId]
        );
      }
    }
    return json({
      active,
      last,
      runId,
      live: !!active,
      proxyTotal: totals?.c || 0,
      scheduleHour: Number(await getSetting(env, 'schedule_hour', '18')),
      timeoutMs: Number(await getSetting(env, 'timeout_ms', '3000')),
      summary,
      now: Date.now(),
    });
  }

  if (path === '/api/proxies') {
    const activeRun = await one(env, "SELECT id FROM runs WHERE phase NOT IN ('done','error') ORDER BY id DESC LIMIT 1");
    const runId = Number(url.searchParams.get('run') || 0) || activeRun?.id || ((await latestRun(env))?.id || 0);
    if (!runId) return json({ rows: [], total: 0 });
    const page = Math.max(1, Number(url.searchParams.get('page') || 1));
    const size = Math.min(200, Math.max(10, Number(url.searchParams.get('size') || 50)));
    const country = url.searchParams.get('country') || '';
    const proto = url.searchParams.get('proto') || '';
    const search = (url.searchParams.get('q') || '').trim();
    const aliveOnly = url.searchParams.get('alive') !== '0';

    const where = ['r.run_id = ?'];
    const params = [runId];
    if (aliveOnly) where.push('r.alive = 1');
    if (country) {
      where.push("COALESCE(g.country_code,'UNKNOWN') = ?");
      params.push(country);
    }
    if (proto) {
      where.push('p.proto = ?');
      params.push(proto);
    }
    if (search) {
      where.push('(p.host LIKE ? OR CAST(p.port AS TEXT) LIKE ?)');
      params.push('%' + search + '%', '%' + search + '%');
    }
    const whereSql =
      'FROM run_results r JOIN proxies p ON p.id = r.proxy_id LEFT JOIN ip_geo g ON g.ip = r.exit_ip WHERE ' +
      where.join(' AND ');
    const totalRow = await one(env, 'SELECT COUNT(*) AS c ' + whereSql, params);
    const rows = await q(
      env,
      'SELECT p.proto, p.host, p.port, p.username, p.password, r.alive, r.latency_ms, r.exit_ip, ' +
        "COALESCE(g.country_code,'UNKNOWN') AS country_code, COALESCE(g.country,'未知') AS country, g.isp " +
        whereSql +
        ' ORDER BY r.alive DESC, r.latency_ms ASC LIMIT ? OFFSET ?',
      [...params, size, (page - 1) * size]
    );
    return json({ rows, total: totalRow?.c || 0, page, size, runId });
  }

  if (path === '/api/runs') {
    const rows = await q(
      env,
      'SELECT id, started_at, finished_at, phase, total, checked, alive, note FROM runs ORDER BY id DESC LIMIT 30'
    );
    return json({ rows });
  }

  if (path === '/api/sources') {
    if (method === 'GET') {
      return json({ rows: await q(env, 'SELECT id, url, enabled, created_at FROM sources ORDER BY id') });
    }
    if (method === 'POST') {
      const body = await request.json().catch(() => ({}));
      const target = String(body.url || '').trim();
      if (!/^https?:\/\//i.test(target)) return json({ error: '需要 http(s) 链接' }, 400);
      await exec(env, 'INSERT OR IGNORE INTO sources (url, enabled, created_at) VALUES (?, 1, ?)', [target, Date.now()]);
      return json({ ok: true });
    }
    if (method === 'DELETE') {
      const id = Number(url.searchParams.get('id') || 0);
      if (!id) return json({ error: '缺少 id' }, 400);
      await exec(env, 'DELETE FROM sources WHERE id = ?', [id]);
      return json({ ok: true });
    }
  }

  if (path === '/api/run-now' && method === 'POST') {
    await setSetting(env, 'force_due', '1');
    return json({ ok: true, message: '已排队，下一分钟开始' });
  }

  if (path === '/api/settings' && method === 'POST') {
    const body = await request.json().catch(() => ({}));
    if (body.timeoutMs) await setSetting(env, 'timeout_ms', String(Math.min(10000, Math.max(1000, Number(body.timeoutMs)))));
    if (body.scheduleHour !== undefined) {
      await setSetting(env, 'schedule_hour', String(Math.min(23, Math.max(0, Number(body.scheduleHour)))));
    }
    return json({ ok: true });
  }

  if (path === '/api/password' && method === 'POST') {
    const body = await request.json().catch(() => ({}));
    const admin = await one(env, 'SELECT * FROM admin WHERE id = 1');
    if (!admin) return json({ error: '未初始化' }, 500);
    if (!(await verifyPassword(String(body.old || ''), admin, env.APP_SECRET))) {
      return json({ error: '原密码不正确' }, 400);
    }
    const next = String(body.new || '');
    if (next.length < 8) return json({ error: '新密码至少 8 位' }, 400);
    const salt = randomHex(16);
    const hash = await hashPassword(next, salt, env.APP_SECRET);
    await exec(env, 'UPDATE admin SET salt = ?, pass_hash = ?, session_version = session_version + 1, updated_at = ? WHERE id = 1', [
      salt,
      hash,
      Date.now(),
    ]);
    const token = await signSession(sessionPayload(admin.username, admin.session_version + 1), env.APP_SECRET);
    return json({ ok: true }, 200, { 'Set-Cookie': sessionCookie(token) });
  }

  if (path === '/api/export') {
    const runId = Number(url.searchParams.get('run') || 0) || ((await latestRun(env))?.id || 0);
    const rows = await q(
      env,
      'SELECT p.proto, p.host, p.port, p.username, p.password, r.latency_ms, ' +
        "COALESCE(g.country_code,'UNKNOWN') AS cc, COALESCE(g.country,'未知') AS country " +
        'FROM run_results r JOIN proxies p ON p.id = r.proxy_id LEFT JOIN ip_geo g ON g.ip = r.exit_ip ' +
        'WHERE r.run_id = ? AND r.alive = 1 ORDER BY cc, r.latency_ms LIMIT 20000',
      [runId]
    );
    const lines = rows.map((r) => {
      const auth = r.username ? r.username + ':' + r.password + '@' : '';
      return r.proto + '://' + auth + r.host + ':' + r.port;
    });
    return new Response(lines.join('\n'), {
      headers: { 'Content-Type': 'text/plain; charset=utf-8', 'Content-Disposition': 'attachment; filename="proxies-' + runId + '.txt"' },
    });
  }

  return json({ error: 'not found' }, 404);
}
