// 源文本解析：自动识别 纯文本 / CSV / JSON，统一输出 {proto, host, port, username, password}
const SCHEME_MAP = { http: 'http', https: 'https', socks4: 'socks4', socks5: 'socks5' };

export function isPrivateHost(host) {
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

// ip:port / user:pass@host:port / scheme://...
export function parseLine(raw) {
  let line = String(raw || '').trim();
  if (!line || line.startsWith('#') || line.startsWith('//')) return null;
  line = line.split(/\s+/)[0];

  let proto = '';
  let rest = line;
  const at = line.indexOf('://');
  if (at > 0) {
    proto = line.slice(0, at).toLowerCase();
    rest = line.slice(at + 3);
  }
  rest = rest.replace(/[/?#].*$/, '');

  let username = '';
  let password = '';
  const atSign = rest.lastIndexOf('@');
  if (atSign > 0) {
    const cred = rest.slice(0, atSign);
    rest = rest.slice(atSign + 1);
    const colon = cred.indexOf(':');
    username = colon >= 0 ? cred.slice(0, colon) : cred;
    password = colon >= 0 ? cred.slice(colon + 1) : '';
  }

  const parts = rest.split(':');
  if (parts.length === 2) return clean(proto || 'http', parts[0], parts[1], username, password);
  if (parts.length >= 4) {
    // host:port:user:pass（部分老列表格式）
    return clean(proto || 'http', parts[0], parts[1], parts[2], parts.slice(3).join(':'));
  }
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
  const idxIp = head.findIndex((h) => ['ip', 'host', 'address', 'ip_address', 'proxy'].includes(h));
  const idxPort = head.findIndex((h) => h === 'port');
  const idxType = head.findIndex((h) => ['type', 'protocol', 'protocols', 'scheme'].includes(h));
  const idxUser = head.findIndex((h) => ['username', 'user', 'login'].includes(h));
  const idxPass = head.findIndex((h) => ['password', 'pass', 'pwd'].includes(h));
  const hasHeader = idxIp >= 0 && idxPort >= 0;

  const rows = [];
  for (let i = hasHeader ? 1 : 0; i < lines.length; i++) {
    const f = parseCsvLine(lines[i]);
    let item = null;
    if (hasHeader) {
      item = clean(f[idxType] || 'http', f[idxIp], f[idxPort], idxUser >= 0 ? f[idxUser] : '', idxPass >= 0 ? f[idxPass] : '');
    } else if (f.length >= 2) {
      item = clean(f[2] || 'http', f[0], f[1]);
    }
    if (item) rows.push(item);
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
    const proto =
      item.protocol ||
      (Array.isArray(item.protocols) ? item.protocols[0] : '') ||
      item.type ||
      'http';
    const row = clean(proto, host, port, item.username || item.user || '', item.password || item.pass || '');
    if (row) rows.push(row);
  }
  return rows;
}

/** 自动识别格式并解析，返回去重后的数组 */
export function parseSource(text) {
  const body = String(text || '').trim();
  if (!body) return [];

  let rows = [];
  if (body.startsWith('{') || body.startsWith('[')) {
    rows = parseJson(body);
  }
  if (!rows.length) {
    const firstLine = body.split(/\r?\n/).find((l) => l.trim()) || '';
    const looksCsv = firstLine.includes(',') && /(^|,)\s*(ip|host|port)\s*(,|$)/i.test(firstLine);
    rows = looksCsv ? parseCsv(body) : body.split(/\r?\n/).map(parseLine).filter(Boolean);
  }
  if (!rows.length) {
    // 兜底：JSON 里没有标准字段时再试一次纯文本
    rows = body.split(/\r?\n/).map(parseLine).filter(Boolean);
  }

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
