// 出口 IP 归属地：D1 缓存优先 → ip-api 批量（每 tick 1 批 ≤100）→ ipwho.is 少量降级。
import { q, batch } from './db.js';

const IP_API_BATCH = 'http://ip-api.com/batch?lang=zh-CN';
const IP_WHO_IS = 'https://ipwho.is/';
const BATCH_SIZE = 100;
const FALLBACK_MAX = 5;

function chunk(list, size) {
  const out = [];
  for (let i = 0; i < list.length; i += size) out.push(list.slice(i, i + size));
  return out;
}

function normalize(row) {
  return {
    cc: (row && (row.countryCode || row.country_code)) || 'UNKNOWN',
    country: (row && (row.country || row.country_name)) || '未知',
    isp: (row && row.isp) || '',
  };
}

export async function readCached(env, ips) {
  const map = new Map();
  const unique = [...new Set(ips.filter(Boolean))];
  for (const part of chunk(unique, 90)) {
    const rows = await q(
      env,
      'SELECT ip, country_code, country, isp FROM ip_geo WHERE ip IN (' + part.map(() => '?').join(',') + ')',
      part
    );
    for (const row of rows || []) map.set(row.ip, normalize(row));
  }
  return map;
}

export async function fetchBatch(env, ips) {
  const unique = [...new Set(ips.filter(Boolean))].slice(0, BATCH_SIZE);
  if (!unique.length) return new Map();

  const map = new Map();
  try {
    const res = await fetch(IP_API_BATCH, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(unique.map((ip) => ({ query: ip, fields: 'status,country,countryCode,isp,query' }))),
    });
    if (res.ok) {
      const rows = await res.json();
      if (Array.isArray(rows)) {
        rows.forEach((row, i) => {
          const ip = (row && row.query) || unique[i];
          if (row && row.status === 'success') map.set(ip, normalize(row));
        });
      }
    }
  } catch {
    // 静默降级
  }

  const missing = unique.filter((ip) => !map.has(ip)).slice(0, FALLBACK_MAX);
  for (const ip of missing) {
    try {
      const res = await fetch(IP_WHO_IS + encodeURIComponent(ip));
      if (!res.ok) continue;
      const j = await res.json();
      if (j && j.success !== false) map.set(ip, normalize(j));
    } catch {
      // 继续
    }
  }

  if (map.size) {
    const now = Date.now();
    await batch(
      env,
      [...map.entries()].map(([ip, g]) => ({
        sql: 'INSERT INTO ip_geo (ip, country_code, country, isp, updated_at) VALUES (?,?,?,?,?) ' +
          'ON CONFLICT(ip) DO UPDATE SET country_code=excluded.country_code, country=excluded.country, isp=excluded.isp, updated_at=excluded.updated_at',
        params: [ip, g.cc, g.country, g.isp, now],
      }))
    );
  }
  return map;
}
