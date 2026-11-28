// 诊断探针：验证 cloudflare:sockets 的 connect() 在本账号可用，并检查 SOCKS5 握手。
// 部署后访问  /            直接出站 HTTP 测试
//            /socks?host=&port=  SOCKS5 握手 + CONNECT 测试
import { connect } from 'cloudflare:sockets';

const enc = new TextEncoder();
const dec = new TextDecoder();

function withTimeout(promise, ms, label) {
  return Promise.race([
    promise,
    new Promise((_, reject) => setTimeout(() => reject(new Error('timeout:' + label)), ms)),
  ]);
}

async function readSome(socket, limit = 600) {
  const reader = socket.readable.getReader();
  let text = '';
  while (text.length < limit) {
    const { done, value } = await reader.read();
    if (done) break;
    text += dec.decode(value, { stream: true });
  }
  try {
    reader.releaseLock();
  } catch {}
  return text;
}

async function direct(host = 'api.ipify.org', port = 80) {
  const t0 = Date.now();
  const socket = connect({ hostname: host, port: Number(port) });
  try {
    const writer = socket.writable.getWriter();
    await withTimeout(
      writer.write(enc.encode('GET / HTTP/1.1\r\nHost: ' + host + '\r\nUser-Agent: probe\r\nConnection: close\r\n\r\n')),
      5000,
      'write'
    );
    const text = await withTimeout(readSome(socket), 5000, 'read');
    return { ok: true, ms: Date.now() - t0, head: text.slice(0, 300) };
  } finally {
    try {
      await socket.close();
    } catch {}
  }
}

async function socks5(host, port) {
  const t0 = Date.now();
  const socket = connect({ hostname: host, port: Number(port) });
  try {
    const writer = socket.writable.getWriter();
    const reader = socket.readable.getReader();
    await writer.write(new Uint8Array([5, 1, 0]));
    const greet = await withTimeout(reader.read(), 5000, 'greeting');
    const g = greet.value || new Uint8Array();
    if (g[0] !== 5) throw new Error('not socks5: ' + JSON.stringify(Array.from(g)));

    const hostBytes = enc.encode('api.ipify.org');
    const req = new Uint8Array(7 + hostBytes.length);
    req.set([5, 1, 0, 3, hostBytes.length]);
    req.set(hostBytes, 5);
    req[5 + hostBytes.length] = 0;
    req[6 + hostBytes.length] = 80;
    await writer.write(req);

    const rep = await withTimeout(reader.read(), 5000, 'connect');
    const r = rep.value || new Uint8Array();
    if (r[1] !== 0) throw new Error('socks reply code ' + r[1]);
    try {
      reader.releaseLock();
    } catch {}

    const w2 = socket.writable.getWriter();
    await w2.write(enc.encode('GET /?format=json HTTP/1.1\r\nHost: api.ipify.org\r\nConnection: close\r\n\r\n'));
    const text = await withTimeout(readSome(socket), 5000, 'body');
    return { ok: true, ms: Date.now() - t0, socks_reply: r[1], head: text.slice(0, 300) };
  } finally {
    try {
      await socket.close();
    } catch {}
  }
}

export default {
  async fetch(request) {
    const url = new URL(request.url);
    const job = url.pathname === '/socks'
      ? socks5(url.searchParams.get('host'), url.searchParams.get('port'))
      : direct(url.searchParams.get('host') || 'api.ipify.org', url.searchParams.get('port') || 80);
    const t0 = Date.now();
    try {
      const result = await job;
      return Response.json({ target: url.pathname, result });
    } catch (e) {
      return Response.json({ target: url.pathname, error: String(e && e.message ? e.message : e), ms: Date.now() - t0 }, { status: 500 });
    }
  },
};
