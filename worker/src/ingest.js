// 代理源适配（每行解析，产出统一格式 {proto, host, port, username, password}）

const SCHEME_MAP = { http: 'http', https: 'https', socks4: 'socks4', socks5: 'socks5' };

function parseLine(raw) {
  let line = raw.trim();
  if (!line || line.startsWith('#') || line.startsWith('//')) return null;

  let rest = line;

  // 去除已知前缀
  const prefixes = ['http://', 'https://', 'socks4://', 'socks5://'];
  for (const p of prefixes) {
    if (line.startsWith(p)) {
      rest = line.slice(p.length);
      break;
    }
  }

  // 处理用户名密码
  let username = '';
  let password = '';
  const at = rest.indexOf('@');
  if (at > 0) {
    const cred = rest.slice(0, at);
    rest = rest.slice(at + 1);
    const colon = cred.indexOf(':');
    username = colon >= 0 ? cred.slice(0, colon) : cred;
    password = colon >= 0 ? cred.slice(colon + 1) : '';
  }

  // 现在 rest 是 host:port
  let host;
  let port;
  const parts = rest.split(':');
  if (parts.length === 2) {
    host = parts[0];
    port = Number(parts[1]);
  } else {
    return null;
  }

  if (!host || !Number.isInteger(port) || port < 1 || port > 65535) return null;
  if (port === 25) return null;
  if (isPrivateHost(host)) return null;

  // 协议：如果原始行有前缀直接用，否则默认 http
  const proto = SCHEME_MAP[line.slice(0, 10).toLowerCase()] || 'http';

  return {
    proto,
    host: host.toLowerCase(),
    port,
    username: username || '',
    password: password || '',
  };
}

// 是否为私网地址
function isPrivateHost(host) {
  if (!host) return true;
  if (host === 'localhost' || host.endsWith('.local')) return true;
  if (!/^\d+\.\d+\.\d+\.\d+$/.test(host)) return false;
  const a = Number(host.split('.')[0]);
  if (a === 10 || a === 127 || a === 0) return true;
  if (a === 172 && Number(host.split('.')[1]) >= 16 && Number(host.split('.')[1]) <= 31) return true;
  if (a === 192 && Number(host.split('.')[1]) === 168) return true;
  if (a === 169 && Number(host.split('.')[1]) === 254) return true;
  return false;
}

// 日志（仅写控制台，不会计入 D1 quota）
function log(msg, ...args) {
  // console.error(msg, ...args);
}

// ===================== 源专用解析 =====================

// CSV 行：ip,port,type,country,...
function csvRows(text) { return text.split(/\r?\n/).map(s => s.trim()).filter(s => s && !s.startsWith('#')); }

function parseCSVRow(row) {
  let fields = [];
  let inQ = false, f = '', i = 0;
  while (i < row.length) {
    const ch = row[i];
    if (ch === '"') { inQ = !inQ; i++; continue; }
    if (ch === ',' && !inQ) { fields.push(f); f = ''; i++; continue; }
    f += ch; i++;
  }
  fields.push(f);
  const ipPort = fields[0] || '';
  const m = ipPort.match(/^([^:]+):(\d+)$/);
  if (!m) return null;
  const host = m[1];
  const port = Number(m[2]);
  if (!host || !Number.isInteger(port) || port < 1 || port > 65535) return null;
  let proto = 'http';
  if (fields.length > 1) {
    const tag = String(fields[1] || '').toLowerCase();
    if (['http','https','socks4','socks5'].includes(tag)) proto = tag;
  }
  return { proto, host, port, username: '', password: '' };
}

// JSON API：{ip,port,protocol,...}
function parseJSONAPI(item) {
  const ip = String(item.ip || item.IP || item.ip_address || '').trim();
  const port = Number(item.port || item.Port || item.port);
  if (!ip || !port) return null;
  let proto = String(item.protocol || item.protocol || '').toLowerCase();
  if (!['http','https','socks4','socks5'].includes(proto)) proto = 'http';
  const user = String(item.username || item.user || '').trim();
  const pwd = String(item.password || item.pass || '').trim();
  return { proto, host: ip, port, username: user || '', password: pwd || '' };
}

// RoundProxies：{data:[{ip,port,protocols:[...],...}]}
function parseRoundProxies(data) {
  if (!Array.isArray(data)) return [];
  const out = [];
  for (const item of data) {
    const ip = String(item.ip || '').trim();
    const port = Number(item.port || '');
    if (!ip || !port) continue;
    let proto = 'http';
    if (item.protocols && Array.isArray(item.protocols)) {
      proto = item.protocols[0].toLowerCase();
      if (!['http','https','socks4','socks5'].includes(proto)) proto = 'http';
    } else {
      proto = String(item.protocol || '').toLowerCase();
      if (!['http','https','socks4','socks5'].includes(proto)) proto = 'http';
    }
    const user = String(item.username || item.user || '').trim();
    const pwd = String(item.password || item.pass || '').trim();
    out.push({ proto, host: ip, port, username: user || '', password: pwd || '' });
  }
  return out;
}

// ===================== 通用 fetch =====================

async function fetchText(cf, url) {
  try {
    const res = await fetch(url, { cf: { cacheTtl: 0 }, signal: new AbortController().signal });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const text = await res.text();
    const rows = text.split('\n').map(s => s.trim()).filter(s => s && !s.startsWith('#'));
    const out = [];
    for (const r of rows) {
      const parsed = parseLine(r);
      if (parsed) out.push(parsed);
    }
    return out;
  } catch (e) {
    log('Text fetch error %s: %s', url, e);
    return [];
  }
}

async function fetchCSV(cf, url) {
  try {
    const res = await fetch(url, { cf: { cacheTtl: 0 }, signal: new AbortController().signal });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const text = await res.text();
    const rows = csvRows(text);
    const out = [];
    for (const r of rows) {
      const parsed = parseCSVRow(r);
      if (parsed) out.push(parsed);
    }
    return out;
  } catch (e) {
    log('CSV fetch error %s: %s', url, e);
    return [];
  }
}

async function fetchAPI(cf, url) {
  try {
    const res = await fetch(url, { cf: { cacheTtl: 0 }, signal: new AbortController().signal });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const data = await res.json();
    if (!Array.isArray(data)) return [];
    const out = [];
    for (const item of data) {
      const parsed = parseJSONAPI(item);
      if (parsed) out.push(parsed);
    }
    return out;
  } catch (e) {
    log('API fetch error %s: %s', url, e);
    return [];
  }
}

async function fetchAPIData(cf, url) {
  try {
    const res = await fetch(url, { cf: { cacheTtl: 0 }, signal: new AbortController().signal });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const data = await res.json();
    if (!data || !data.data || !Array.isArray(data.data)) return [];
    return parseRoundProxies(data.data);
  } catch (e) {
    log('API data fetch error %s: %s', url, e);
    return [];
  }
}

// ===================== 源配置清单 =====================

export const SOURCE_URLS = [
  // 1. 纯文本（带协议前缀）
  "https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/all/data.txt",
  "https://raw.githubusercontent.com/iplocate/free-proxy-list/main/all-proxies.txt",
  "https://cdn.jsdelivr.net/gh/maximilianfeix/free-proxy-list/main/all.txt",
  "https://cdn.jsdelivr.net/gh/solproxy/sol-free-proxy-list/main/all.txt",
  // CSV（ip,port,type,country,...）
  "https://cdn.jsdelivr.net/gh/Thordata/awesome-free-proxy-list/refs/heads/main/proxies/all.csv",
  // JSON API（protocol,host,port...）
  "https://proxy.syndrid.com/api/v2/proxies?limit=250",
  // JSON API data[] 结构
  "https://roundproxies.com/api/get-free-proxies/?limit=500&page=1&sort_by=lastChecked&sort_type=desc",
];

// ===================== 主流程：源拉取与入库 =====================

export async function ingestSources(env) {
  const ROWS_PER_INSERT = 14;
  const now = Date.now();
  const totalUpserted = [];

  for (const url of SOURCE_URLS) {
    let rows = [];

    // 根据 URL 后缀或域名决定解析路径
    if (url.includes('Thordata') || url.includes('awesome-free-proxy-list')) {
      rows = await fetchCSV(env, url);
    } else if (url.includes('roundproxies')) {
      rows = await fetchAPIData(env, url);
    } else if (url.includes('syndrid')) {
      rows = await fetchAPI(env, url);
    } else {
      rows = await fetchText(env, url);
    }

    if (!rows.length) continue;

    // 按协议分组，每组最多 ROWS_PER_INSERT 条一次 upsert
    const byProto = {};
    for (const r of rows) {
      byProto[r.proto] = (byProto[r.proto] || []).concat(r);
    }

    for (const [proto, part] of Object.entries(byProto)) {
      for (let i = 0; i < part.length; i += ROWS_PER_INSERT) {
        const chunk = part.slice(i, i + ROWS_PER_INSERT);
        const statements = chunk.map((r) => {
          const params = [r.proto, r.host, r.port, r.username || '', r.password || '', now, now];
          return {
            sql:
              'INSERT INTO proxies (proto, host, port, username, password, first_seen, last_seen) VALUES (?,?,?,?,?,?,?) ' +
              'ON CONFLICT(proto, host, port, username) DO UPDATE SET last_seen = excluded.last_seen, password = excluded.password',
            params,
          };
        });
        await env.DB.batch(statements);
        totalUpserted.push({ proto, count: chunk.length, source: url });
      }
    }
  }

  return totalUpserted;
}