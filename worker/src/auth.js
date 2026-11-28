// 认证：密码哈希（sha256 + 盐 + 服务端椒）、HMAC 会话 Cookie、登录限速。
const enc = new TextEncoder();

const COOKIE = 'ppr_session';
const SESSION_TTL = 7 * 24 * 3600;

function b64url(bytes) {
  let s = '';
  const arr = new Uint8Array(bytes);
  for (const b of arr) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function unb64url(str) {
  const s = str.replace(/-/g, '+').replace(/_/g, '/');
  const pad = s.length % 4 ? '='.repeat(4 - (s.length % 4)) : '';
  return atob(s + pad);
}

async function sha256Hex(text) {
  const digest = await crypto.subtle.digest('SHA-256', enc.encode(text));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

async function hmacHex(secret, text) {
  const key = await crypto.subtle.importKey('raw', enc.encode(secret), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  const sig = await crypto.subtle.sign('HMAC', key, enc.encode(text));
  return [...new Uint8Array(sig)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

export function randomHex(bytes = 16) {
  const buf = new Uint8Array(bytes);
  crypto.getRandomValues(buf);
  return [...buf].map((b) => b.toString(16).padStart(2, '0')).join('');
}

export async function hashPassword(password, salt, secret) {
  return sha256Hex(salt + ':' + password + ':' + secret);
}

export function timingSafeEqual(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string' || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

export async function verifyPassword(password, admin, secret) {
  const hash = await hashPassword(password, admin.salt, secret);
  return timingSafeEqual(hash, admin.pass_hash);
}

export async function signSession(payload, secret) {
  const body = b64url(enc.encode(JSON.stringify(payload)));
  const sig = await hmacHex(secret, body);
  return body + '.' + sig;
}

export async function verifySession(token, secret) {
  if (!token || typeof token !== 'string') return null;
  const dot = token.lastIndexOf('.');
  if (dot <= 0) return null;
  const body = token.slice(0, dot);
  const sig = token.slice(dot + 1);
  const expect = await hmacHex(secret, body);
  if (!timingSafeEqual(sig, expect)) return null;
  try {
    const payload = JSON.parse(unb64url(body));
    if (!payload || !payload.exp || payload.exp < Math.floor(Date.now() / 1000)) return null;
    return payload;
  } catch {
    return null;
  }
}

export function readCookie(request, name = COOKIE) {
  const header = request.headers.get('Cookie') || '';
  for (const part of header.split(';')) {
    const [k, ...rest] = part.trim().split('=');
    if (k === name) return rest.join('=');
  }
  return null;
}

export function sessionCookie(token, maxAge = SESSION_TTL) {
  return `${COOKIE}=${token}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=${maxAge}`;
}

export function clearCookie() {
  return `${COOKIE}=; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=0`;
}

export function sessionPayload(username, version) {
  return { u: username, v: version, exp: Math.floor(Date.now() / 1000) + SESSION_TTL };
}

// 登录限速：每 IP 每分钟最多 5 次失败
export async function checkLoginRate(env, ip) {
  const bucket = Math.floor(Date.now() / 60000);
  const key = `${ip}|${bucket}`;
  const row = await env.DB.prepare('SELECT fails FROM login_attempts WHERE bucket = ?').bind(hashBucket(key)).first();
  return (row?.fails || 0) < 5;
}

function hashBucket(key) {
  let h = 0;
  for (let i = 0; i < key.length; i++) h = (h * 31 + key.charCodeAt(i)) | 0;
  return h;
}

export async function recordLoginFail(env, ip) {
  const minute = Math.floor(Date.now() / 60000);
  const key = hashBucket(`${ip}|${minute}`);
  await env.DB.prepare(
    'INSERT INTO login_attempts (bucket, minute, fails) VALUES (?, ?, 1) ON CONFLICT(bucket) DO UPDATE SET minute = excluded.minute, fails = fails + 1'
  ).bind(key, minute).run();
}
