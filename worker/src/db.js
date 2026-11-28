// D1 访问封装：查询、批量写、多行 upsert、settings 读写。
const ROWS_PER_INSERT = 14; // 7 列 × 14 = 98 个绑定参数，低于 D1 的 100 上限

export async function q(env, sql, params = []) {
  const stmt = env.DB.prepare(sql);
  const res = await (params.length ? stmt.bind(...params) : stmt).all();
  return res.results || [];
}

export async function one(env, sql, params = []) {
  const rows = await q(env, sql, params);
  return rows[0] || null;
}

export async function exec(env, sql, params = []) {
  const stmt = env.DB.prepare(sql);
  const res = await (params.length ? stmt.bind(...params) : stmt).run();
  return res.meta || {};
}

export async function batch(env, statements) {
  if (!statements || !statements.length) return [];
  const out = [];
  for (let i = 0; i < statements.length; i += 50) {
    const slice = statements.slice(i, i + 50).map((s) => env.DB.prepare(s.sql).bind(...(s.params || [])));
    out.push(...(await env.DB.batch(slice)));
  }
  return out;
}

export async function getSetting(env, key, fallback = null) {
  const row = await one(env, 'SELECT v FROM settings WHERE k = ?', [key]);
  return row ? row.v : fallback;
}

export async function setSetting(env, key, value) {
  await exec(env, 'INSERT INTO settings (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v', [key, String(value)]);
}

export async function upsertProxies(env, rows) {
  if (!rows.length) return 0;
  const now = Date.now();
  const statements = [];
  for (let i = 0; i < rows.length; i += ROWS_PER_INSERT) {
    const part = rows.slice(i, i + ROWS_PER_INSERT);
    const placeholders = part.map(() => '(?,?,?,?,?,?,?)').join(',');
    const params = [];
    for (const r of part) {
      params.push(r.proto, r.host, r.port, r.username || '', r.password || '', now, now);
    }
    statements.push({
      sql:
        'INSERT INTO proxies (proto, host, port, username, password, first_seen, last_seen) VALUES ' +
        placeholders +
        ' ON CONFLICT(proto, host, port, username) DO UPDATE SET last_seen = excluded.last_seen, password = excluded.password',
      params,
    });
  }
  await batch(env, statements);
  return rows.length;
}

export async function schemaStatements() {
  // 保留给本地调试：schema 由 deploy/schema.sql 统一维护
  return [];
}
