"""一键部署：D1 → schema → 管理员 → 上传 Worker → cron → 自定义域名 → 冒烟。

用法：
    python deploy.py                 # 完整部署（幂等）
    python deploy.py --password xxx  # 指定管理员初始密码
环境：
    CF.TXT（同目录上级）：第一行邮箱，第二行 Global API Key
"""
from __future__ import annotations

import argparse
import hashlib
import os
import json
import secrets
import sys
import time
import urllib.request
from pathlib import Path

from cf import CF, load_credentials

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "worker" / "src"
DB_NAME = "proxypool"
SCRIPT = "proxypool"
HOSTNAME = "proxytest.114431.xyz"
ZONE_NAME = "114431.xyz"
CRON = "* * * * *"
MODULES = ["index.js", "api.js", "auth.js", "checker.js", "db.js", "geo.js", "tick.js", "ui.js"]
SOURCES = [
    # 纯文本（带协议前缀）
    "https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/all/data.txt",
    "https://raw.githubusercontent.com/iplocate/free-proxy-list/main/all-proxies.txt",
    "https://raw.githubusercontent.com/maximilianfeix/free-proxy-list/main/all.txt",
    "https://raw.githubusercontent.com/solproxy/sol-free-proxy-list/main/all.txt",
    # CSV（ip,port,type,...）
    "https://raw.githubusercontent.com/Thordata/awesome-free-proxy-list/refs/heads/main/proxies/all.csv",
    # JSON API
    "https://proxy.syndrid.com/api/v2/proxies?limit=250",
    "https://roundproxies.com/api/get-free-proxies/?limit=100000&page=1&sort_by=lastChecked&sort_type=desc",
]


def log(msg):
    print("[deploy]", msg, flush=True)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def sql_quote(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def d1_rows(cf, db_id, sql, params=None):
    """D1 /query 返回 [ {results: [...], meta: {...}} ]，这里统一取出数据行。"""
    res = cf.d1_query(db_id, sql, params)
    if isinstance(res, list) and res:
        first = res[0]
        if isinstance(first, dict) and "results" in first:
            return first["results"] or []
        return res
    if isinstance(res, dict):
        return res.get("results", [])
    return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--password", default="")
    ap.add_argument("--skip-domain", action="store_true")
    args = ap.parse_args()

    email, key = load_credentials(str(ROOT / "CF.TXT"))
    cf = CF(email, key)
    account = cf.resolve_account()
    log("account " + account)

    # 1. D1
    db_id = cf.d1_ensure(DB_NAME)
    log("d1 " + db_id)

    # 2. schema
    schema = (ROOT / "deploy" / "schema.sql").read_text(encoding="utf-8")
    try:
        cf.d1_query(db_id, schema)
        log("schema applied")
    except Exception as exc:
        log("schema 跳过（%s）" % str(exc)[:60])

    # 2b. 幂等迁移：老库补 login_attempts.minute（新库已由 schema.sql 建好）
    try:
        cols = d1_rows(cf, db_id, "PRAGMA table_info(login_attempts)")
        if any(c.get("name") == "minute" for c in cols):
            log("login_attempts.minute exists")
        else:
            cf.d1_query(db_id, "ALTER TABLE login_attempts ADD COLUMN minute INTEGER NOT NULL DEFAULT 0")
            log("login_attempts.minute added")
    except Exception as exc:
        log("login_attempts.minute 迁移跳过（%s）" % str(exc)[:60])

    # 3. APP_SECRET：优先从 D1 读，D1 不可用时回退到本地缓存文件（额度耗尽也能继续部署）
    secret_file = ROOT / "deploy" / ".app_secret"
    app_secret = ""
    try:
        rows = d1_rows(cf, db_id, "SELECT v FROM settings WHERE k = 'app_secret'")
        if rows:
            app_secret = rows[0]["v"]
        else:
            app_secret = secrets.token_hex(32)
            cf.d1_query(
                db_id,
                "INSERT INTO settings (k, v) VALUES ('app_secret', ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
                [app_secret],
            )
    except Exception as exc:
        log("D1 读取失败，改用本地密钥缓存：%s" % str(exc)[:80])
        if secret_file.exists():
            app_secret = secret_file.read_text(encoding="utf-8").strip()
        else:
            app_secret = secrets.token_hex(32)
    if app_secret and not secret_file.exists():
        secret_file.write_text(app_secret, encoding="utf-8")
        try:
            os.chmod(secret_file, 0o600)
        except Exception:
            pass
    log("app_secret ready")

    # 4. 预设代理源（幂等）
    now_ms = int(time.time() * 1000)
    seeded = 0
    for url in SOURCES:
        try:
            cf.d1_query(db_id, "INSERT OR IGNORE INTO sources (url, enabled, created_at) VALUES (?, 1, ?)", [url, now_ms])
            seeded += 1
        except Exception:
            break
    log("sources seeded: %d/%d" % (seeded, len(SOURCES)))

    # 5. 管理员
    try:
        admin_rows = d1_rows(cf, db_id, "SELECT username FROM admin WHERE id = 1")
    except Exception:
        admin_rows = []
    password = args.password
    if not admin_rows:
        password = password or secrets.token_urlsafe(12)
        salt = secrets.token_hex(16)
        pass_hash = sha256_hex(salt + ":" + password + ":" + app_secret)
        try:
            cf.d1_query(
                db_id,
                "INSERT INTO admin (id, username, salt, pass_hash, session_version, updated_at) VALUES (1, 'admin', ?, ?, 1, ?)",
                [salt, pass_hash, int(time.time() * 1000)],
            )
            log("admin created: admin / " + password)
        except Exception as exc:
            log("admin 写入失败（D1 不可用，稍后自动重试）：%s" % str(exc)[:60])
    else:
        log("admin exists, keep password")

    # 6. 上传 Worker（多模块）
    modules = {name: (SRC / name).read_text(encoding="utf-8") for name in MODULES}
    metadata = {
        "main_module": "index.js",
        "compatibility_date": "2026-11-01",
        "compatibility_flags": [],
        "bindings": [
            {"type": "d1", "name": "DB", "database_id": db_id},
            {"type": "secret_text", "name": "APP_SECRET", "text": app_secret},
        ],
        "observability": {"enabled": True},
    }
    cf.upload_script(SCRIPT, modules, metadata)
    log("worker uploaded (%d modules)" % len(modules))

    # 7. cron
    cf.set_cron(SCRIPT, [CRON])
    log("cron " + CRON)

    # 8. 自定义域名（Global Key 不支持 Custom Domains API，改用 Route + 代理 DNS）
    if not args.skip_domain:
        zones = cf.call("GET", "/zones?name=" + ZONE_NAME)
        zone = next((z for z in zones if z["name"] == ZONE_NAME), None)
        if not zone:
            log("zone not found: " + ZONE_NAME)
        else:
            zid = zone["id"]
            routes = cf.call("GET", "/zones/%s/workers/routes" % zid) or []
            if not any(r.get("pattern") == HOSTNAME + "/*" for r in routes):
                cf.call("POST", "/zones/%s/workers/routes" % zid, {"pattern": HOSTNAME + "/*", "script": SCRIPT})
                log("route created")
            records = cf.call("GET", "/zones/%s/dns_records?name=%s" % (zid, HOSTNAME)) or []
            if not records:
                cf.call(
                    "POST",
                    "/zones/%s/dns_records" % zid,
                    {"type": "AAAA", "name": HOSTNAME, "content": "100::", "proxied": True, "ttl": 1, "comment": "proxy pool radar"},
                )
                log("dns created")
            log("domain https://" + HOSTNAME)

    # 9. 冒烟
    time.sleep(3)
    base = "https://" + HOSTNAME
    try:
        with urllib.request.urlopen(base + "/login", timeout=30) as r:
            body = r.read(400).decode("utf-8", "replace")
        log("smoke /login -> %s (%s)" % (r.status, "ok" if "管理登录" in body else "unexpected"))
    except Exception as e:
        log("smoke failed: %s" % e)

    print()
    print("=" * 52)
    print("地址   :", base)
    print("账号   : admin")
    if password:
        print("密码   :", password)
    else:
        print("密码   : （沿用已有密码，如需重置请删除 D1 中 admin 行后重跑）")
    print("=" * 52)


if __name__ == "__main__":
    sys.exit(main())
