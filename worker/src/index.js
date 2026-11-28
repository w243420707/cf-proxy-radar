// 入口文件：默认导出 fetch + scheduled。所有路由都在内联 HTML 中通过 fetch('/api/*') 访问。

import { runOnce } from './tick.js';
import { handleApi } from './api.js';
import { verifySession, readCookie } from './auth.js';
import { one, q } from './db.js';
import { LOGIN_HTML, APP_HTML } from './ui.js';

function json(data, status = 200, headers = {}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', ...headers },
  });
}

async function isLoggedIn(request, env) {
  const token = readCookie(request);
  const payload = await verifySession(token, env.APP_SECRET);
  if (!payload) return null;
  const admin = await one(env, 'SELECT username, session_version FROM admin WHERE id = 1');
  if (!admin || admin.session_version !== payload.v) return null;
  return payload;
}

function parseCountry(countryCode) {
  if (!countryCode) return null;
  return countryCode.toUpperCase().replace(/^./, c => c.toLowerCase());
}

// ---------- 页面路由（最外层） ----------
export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const path = url.pathname;
    const cookie = request.headers.get('Cookie') || '';

    // 1. API 路由（除登录外要求已登录）
    if (path.startsWith('/api/')) {
      try {
        return await handleApi(request, env, url);
      } catch (e) {
        console.error('api error', path, e && e.stack ? e.stack : e);
        return json({ error: String(e && e.message ? e.message : e) }, 500);
      }
    }

    // 2. 纯文本订阅：GET /{CC}.txt / /all.txt（公开访问，不检查登录）
    if (path === '/all.txt' || /^\/[A-Za-z]{2}\.txt$/.test(path)) {
      const countryCode = path === '/all.txt' ? null : path.slice(1, 3).toUpperCase();
      try {
        const run = await one(env, "SELECT MAX(id) AS rid FROM runs WHERE phase = 'done'");
        const runId = run ? run.rid : 0;
        const params = [runId];
        let sql =
          'SELECT r.proto, p.host, p.port, p.username, p.password, r.latency_ms ' +
          'FROM run_results r JOIN proxies p ON p.id = r.proxy_id ' +
          'LEFT JOIN ip_geo g ON g.ip = r.exit_ip ' +
          'WHERE r.run_id = ? AND r.alive = 1';
        if (countryCode) {
          sql += ' AND g.country_code = ?';
          params.push(countryCode);
        }
        sql += ' ORDER BY r.latency_ms ASC LIMIT 5000';
        const rows = await q(env, sql, params);
        const lines = rows.map((r) => {
          const auth = r.username ? r.username + ':' + r.password + '@' : '';
          return r.proto + '://' + auth + r.host + ':' + r.port;
        });
        return new Response(lines.join('\n'), {
          headers: {
            'Content-Type': 'text/plain; charset=utf-8',
            'Cache-Control': 'public, max-age=60',
            'X-Country': countryCode || 'all',
            'X-Total': String(lines.length),
          },
        });
      } catch {
        return new Response('', { status: 200, headers: { 'Content-Type': 'text/plain; charset=utf-8' } });
      }
    }

    // 3. 根路径与登录页
    if (path === '/' || path === '/login') {
      if (await isLoggedIn(request, env)) {
        return new Response(APP_HTML, { headers: { 'Content-Type': 'text/html; charset=utf-8' } });
      }
      return new Response(LOGIN_HTML, { headers: { 'Content-Type': 'text/html; charset=utf-8' } });
    }

    // 4. 其他返回 404
    return new Response('Not Found', { status: 404 });
  },

  async scheduled(event, env, ctx) {
    try {
      await runOnce(env);
    } catch (e) {
      console.error('scheduled error:', e);
    }
  },
};