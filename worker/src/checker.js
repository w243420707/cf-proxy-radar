// 单代理探测：HTTP / HTTPS / SOCKS4a / SOCKS5，串行调用，3s 超时。
// 判定标准：隧道内能拿到目标站点的 HTTP 响应，且 body 是合法 IPv4。
import { connect } from 'cloudflare:sockets';

const enc = new TextEncoder();
const dec = new TextDecoder();
const IP_RE = /^(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)$/;

// 探测目标：必须不在 Cloudflare IP 段（connect() 会直接拒绝）。
export const TARGETS = [
  { host: 'ifconfig.me', port: 80, path: '/ip' },
  { host: 'checkip.amazonaws.com', port: 80, path: '/' },
  { host: 'ip-api.com', port: 80, path: '/line/?fields=query' },
];

function withTimeout(promise, ms, label) {
  let timer;
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error('timeout:' + label)), ms);
  });
  return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
}

class Sock {
  constructor(socket) {
    this.socket = socket;
    this.reader = socket.readable.getReader();
    this.writer = socket.writable.getWriter();
    this.buf = new Uint8Array(0);
    this.eof = false;
  }
  async read(deadline) {
    if (this.eof) return false;
    const remain = deadline - Date.now();
    if (remain <= 0) throw new Error('timeout:read');
    const r = await withTimeout(this.reader.read(), remain, 'read');
    if (r.done) {
      this.eof = true;
      return false;
    }
    const chunk = r.value;
    const merged = new Uint8Array(this.buf.length + chunk.length);
    merged.set(this.buf);
    merged.set(chunk, this.buf.length);
    this.buf = merged;
    return true;
  }
  async write(bytes, deadline) {
    const remain = deadline - Date.now();
    if (remain <= 0) throw new Error('timeout:write');
    await withTimeout(this.writer.write(bytes), remain, 'write');
  }
  async until(marker, deadline, cap = 16384) {
    const needle = enc.encode(marker);
    while (true) {
      const at = indexOf(this.buf, needle);
      if (at >= 0) return at;
      if (this.buf.length > cap) throw new Error('response too large');
      if (!(await this.read(deadline))) return -1;
    }
  }
  async atLeast(n, deadline) {
    while (this.buf.length < n) {
      if (!(await this.read(deadline))) break;
    }
    return this.buf.length >= n;
  }
  shift(n) {
    const out = this.buf.slice(0, n);
    this.buf = this.buf.slice(n);
    return out;
  }
  text() {
    return dec.decode(this.buf);
  }
  async close() {
    try {
      this.reader.releaseLock();
    } catch {}
    try {
      this.writer.releaseLock();
    } catch {}
    try {
      await this.socket.close();
    } catch {}
  }
}

function indexOf(haystack, needle) {
  outer: for (let i = 0; i + needle.length <= haystack.length; i++) {
    for (let j = 0; j < needle.length; j++) {
      if (haystack[i + j] !== needle[j]) continue outer;
    }
    return i;
  }
  return -1;
}

function parseHttp(buf, deadlineText) {
  const sep = deadlineText.indexOf('\r\n\r\n');
  if (sep < 0) return null;
  const head = deadlineText.slice(0, sep);
  const statusLine = head.split('\r\n')[0] || '';
  const m = statusLine.match(/^HTTP\/1\.[01]\s+(\d{3})/);
  if (!m) return null;
  const rest = deadlineText.slice(sep + 4);
  return { status: Number(m[1]), head, body: rest };
}

function extractIp(body) {
  const trimmed = body.trim();
  if (IP_RE.test(trimmed)) return trimmed;
  const m = trimmed.match(/"ip"\s*:\s*"([^"]+)"/);
  if (m && IP_RE.test(m[1])) return m[1];
  const first = trimmed.split(/\s+/)[0] || '';
  if (IP_RE.test(first)) return first;
  return null;
}

async function handshake(proxy, target, deadline, secure) {
  const socket = connect(
    { hostname: proxy.host, port: proxy.port },
    secure ? { secureTransport: 'on' } : undefined
  );
  const sock = new Sock(socket);
  await withTimeout(socket.opened, Math.max(1, deadline - Date.now()), 'connect');

  if (proxy.proto === 'socks5') {
    const methods = proxy.username ? [0x00, 0x02] : [0x00];
    await sock.write(new Uint8Array([0x05, methods.length, ...methods]), deadline);
    await sock.atLeast(2, deadline);
    const greet = sock.shift(2);
    if (greet[0] !== 0x05) throw new Error('not socks5');
    if (greet[1] === 0xff) throw new Error('socks5 auth rejected');
    if (greet[1] === 0x02) {
      const u = enc.encode(proxy.username || '');
      const p = enc.encode(proxy.password || '');
      const auth = new Uint8Array(3 + u.length + p.length);
      auth[0] = 0x01;
      auth[1] = u.length;
      auth.set(u, 2);
      auth[2 + u.length] = p.length;
      auth.set(p, 3 + u.length);
      await sock.write(auth, deadline);
      await sock.atLeast(2, deadline);
      const ar = sock.shift(2);
      if (ar[1] !== 0x00) throw new Error('socks5 auth failed');
    }
    const host = enc.encode(target.host);
    const req = new Uint8Array(7 + host.length);
    req.set([0x05, 0x01, 0x00, 0x03, host.length], 0);
    req.set(host, 5);
    req[5 + host.length] = target.port >> 8;
    req[6 + host.length] = target.port & 0xff;
    await sock.write(req, deadline);
    await sock.atLeast(4, deadline);
    const head = sock.shift(4);
    if (head[1] !== 0x00) throw new Error('socks5 connect code ' + head[1]);
    const atyp = head[3];
    const addrLen = atyp === 0x01 ? 4 : atyp === 0x04 ? 16 : 0;
    if (atyp === 0x03) {
      await sock.atLeast(1, deadline);
      addrLen = sock.buf[0] + 1;
    }
    await sock.atLeast(addrLen + 2, deadline);
    sock.shift(addrLen + 2);
  } else if (proxy.proto === 'socks4') {
    // SOCKS4a：DSTIP=0.0.0.1，USERID 空（1 个 0x00），随后是域名 + 结束符
    const host = enc.encode(target.host);
    const req = new Uint8Array(10 + host.length);
    req.set([0x04, 0x01, target.port >> 8, target.port & 0xff, 0, 0, 0, 1, 0x00], 0);
    req.set(host, 9);
    req[9 + host.length] = 0x00;
    await sock.write(req, deadline);
    await sock.atLeast(8, deadline);
    const reply = sock.shift(8);
    if (reply[1] !== 0x5a) throw new Error('socks4 rejected ' + reply[1]);
  } else {
    const authority = target.host + ':' + target.port;
    if (proxy.proto === 'https') {
      await sock.write(
        enc.encode('CONNECT ' + authority + ' HTTP/1.1\r\nHost: ' + authority + '\r\nProxy-Connection: keep-alive\r\n\r\n'),
        deadline
      );
      const at = await sock.until('\r\n\r\n', deadline);
      if (at < 0) throw new Error('connect tunnel closed');
      const head = sock.text().slice(0, at);
      sock.shift(at + 4);
      if (!/^HTTP\/1\.[01] 2\d\d/.test(head)) throw new Error('proxy refused tunnel');
    }
  }
  return sock;
}

async function attempt(proxy, target, timeoutMs, secure) {
  const deadline = Date.now() + timeoutMs;
  let sock;
  try {
    sock = await handshake(proxy, target, deadline, secure);
  } catch (e) {
    const err = e instanceof Error ? e : new Error(String(e));
    err.stage = 'handshake';
    throw err;
  }
  try {
    const request =
      proxy.proto === 'http'
        ? 'GET http://' + target.host + target.path + ' HTTP/1.1\r\nHost: ' + target.host + '\r\nUser-Agent: Mozilla/5.0\r\nAccept: */*\r\nConnection: close\r\n\r\n'
        : 'GET ' + target.path + ' HTTP/1.1\r\nHost: ' + target.host + '\r\nUser-Agent: Mozilla/5.0\r\nAccept: */*\r\nConnection: close\r\n\r\n';
    await sock.write(enc.encode(request), deadline);
    const at = await sock.until('\r\n\r\n', deadline);
    if (at < 0) throw new Error('empty response');
    let guard = 0;
    while (!sock.eof && guard++ < 8) {
      try {
        await sock.read(deadline);
      } catch {
        break;
      }
    }
    const parsed = parseHttp(sock.buf, sock.text());
    if (!parsed) throw new Error('bad http');
    const ip = extractIp(parsed.body);
    if (!ip) throw new Error('no ip in body');
    return { status: parsed.status, exitIp: ip };
  } finally {
    await sock.close();
  }
}

export async function checkProxy(proxy, options = {}) {
  const timeoutMs = options.timeoutMs || 3000;
  const targets = options.targets || TARGETS;
  const started = Date.now();
  const modes = proxy.proto === 'https' ? [false, true] : [false];
  let lastError = null;

  for (const target of targets) {
    for (const secure of modes) {
      try {
        const res = await attempt(proxy, target, timeoutMs, secure);
        return {
          alive: true,
          latencyMs: Date.now() - started,
          exitIp: res.exitIp,
          status: res.status,
          error: null,
        };
      } catch (e) {
        lastError = e && e.message ? e.message : String(e);
        // 握手阶段就失败 = 代理本身不可达，换目标站也没用，直接判定死亡
        if (e && e.stage === 'handshake') return { alive: false, latencyMs: Date.now() - started, exitIp: null, status: 0, error: lastError };
      }
    }
  }
  return { alive: false, latencyMs: Date.now() - started, exitIp: null, status: 0, error: lastError };
}

export function isPrivateHost(host) {
  if (!host) return true;
  if (host === 'localhost' || host.endsWith('.local')) return true;
  if (!IP_RE.test(host)) return false;
  const [a, b] = host.split('.').map(Number);
  if (a === 10 || a === 127 || a === 0) return true;
  if (a === 172 && b >= 16 && b <= 31) return true;
  if (a === 192 && b === 168) return true;
  if (a === 169 && b === 254) return true;
  if (a === 100 && b >= 64 && b <= 127) return true;
  return false;
}
