// 检测器自测：?p=proto://host:port,proto://host:port 串行跑一遍，返回 JSON。
import { checkProxy } from './checker.js';

export default {
  async fetch(request) {
    const url = new URL(request.url);
    const raw = url.searchParams.get('p') || '';
    const items = raw
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
      .slice(0, 12)
      .map((s) => {
        const m = s.match(/^([a-z0-9]+):\/\/(?:([^:@]+):([^@]*)@)?([^:/]+):(\d+)$/i);
        if (!m) return null;
        return { proto: m[1].toLowerCase(), username: m[2] || '', password: m[3] || '', host: m[4], port: Number(m[5]) };
      })
      .filter(Boolean);

    const out = [];
    for (const p of items) {
      const t0 = Date.now();
      try {
        const r = await checkProxy(p, { timeoutMs: 3000 });
        out.push({ ...p, ...r, wall: Date.now() - t0 });
      } catch (e) {
        out.push({ ...p, alive: false, error: String(e && e.message ? e.message : e), wall: Date.now() - t0 });
      }
    }
    return Response.json({ count: out.length, results: out });
  },
};
