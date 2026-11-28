// 入口文件：默认导出 fetch + scheduled。所有路由都在内联 HTML 中通过 fetch('/api/*') 访问。

import { runOnce } from './tick.js';
import { handleApi } from './api.js';
import { verifySession, readCookie } from './auth.js';
import { one } from './db.js';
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
  if (!payload) return false;
  const admin = await one(env, 'SELECT session_version FROM admin WHERE id = 1');
  return !!admin && admin.session_version === payload.v;
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const path = url.pathname;

    // 静态资源（favicon 等）
    if (path === '/favicon.ico') return new Response(null, { status: 204 });

    // API 路由（除登录外都要求已登录）
    if (path.startsWith('/api/')) {
      return handleApi(request, env, url);
    }

    // 根路径和登录页
    if (path === '/' || path === '/login') {
      if (await isLoggedIn(request, env)) {
        return new Response(APP_HTML, { headers: { 'Content-Type': 'text/html; charset=utf-8' } });
      }
      return new Response(LOGIN_HTML, { headers: { 'Content-Type': 'text/html; charset=utf-8' } });
    }

    // 其他路径返回 404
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