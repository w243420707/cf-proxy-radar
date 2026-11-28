"""Cloudflare API 最小客户端（仅 stdlib）。

认证：Global API Key -> X-Auth-Email / X-Auth-Key
用途：建 D1、执行 SQL、上传 Worker 模块、设置 cron 与 workers.dev 子域。
"""
from __future__ import annotations

import json
import os
import uuid
import urllib.error
import urllib.request

BASE = "https://api.cloudflare.com/client/v4"


def _multipart(parts):
    """parts: [(name, filename|None, content_type|None, bytes)]"""
    boundary = "----cf" + uuid.uuid4().hex
    out = bytearray()
    for name, filename, ctype, data in parts:
        out += b"--" + boundary.encode() + b"\r\n"
        disp = 'form-data; name="%s"' % name
        if filename:
            disp += '; filename="%s"' % filename
        out += b"Content-Disposition: " + disp.encode() + b"\r\n"
        if ctype:
            out += b"Content-Type: " + ctype.encode() + b"\r\n"
        out += b"\r\n" + data + b"\r\n"
    out += b"--" + boundary.encode() + b"--\r\n"
    return bytes(out), boundary


class CF:
    def __init__(self, email: str, key: str, account_id: str | None = None):
        self.email = email
        self.key = key
        self.account_id = account_id

    # ---------- transport ----------
    def raw(self, method: str, path: str, body: bytes | None = None, ctype: str | None = None):
        url = path if path.startswith("http") else BASE + path
        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("X-Auth-Email", self.email)
        req.add_header("X-Auth-Key", self.key)
        if ctype:
            req.add_header("Content-Type", ctype)
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def call(self, method: str, path: str, payload=None):
        body = None
        ctype = None
        if payload is not None:
            body = json.dumps(payload).encode()
            ctype = "application/json"
        status, data = self.raw(method, path, body, ctype)
        try:
            doc = json.loads(data or b"{}")
        except Exception:
            raise RuntimeError("CF API 非 JSON 响应 (%s): %s" % (status, data[:300]))
        if not doc.get("success"):
            raise RuntimeError("CF API %s %s 失败: %s" % (method, path, json.dumps(doc.get("errors"), ensure_ascii=False)))
        return doc.get("result")

    # ---------- account ----------
    def resolve_account(self):
        if self.account_id:
            return self.account_id
        accounts = self.call("GET", "/accounts")
        if not accounts:
            raise RuntimeError("该凭据下没有可用账号")
        self.account_id = accounts[0]["id"]
        return self.account_id

    def acc(self, path: str):
        return "/accounts/%s%s" % (self.resolve_account(), path)

    # ---------- d1 ----------
    def d1_list(self):
        return self.call("GET", self.acc("/d1/database")) or []

    def d1_ensure(self, name: str) -> str:
        for db in self.d1_list():
            if db.get("name") == name:
                return db["uuid"]
        res = self.call("POST", self.acc("/d1/database"), {"name": name})
        return res["uuid"]

    def d1_query(self, db_id: str, sql: str, params=None):
        payload = {"sql": sql}
        if params:
            payload["params"] = params
        return self.call("POST", self.acc("/d1/database/%s/query" % db_id), payload)

    def d1_exec_file(self, db_id: str, path: str):
        sql = open(path, "r", encoding="utf-8").read()
        return self.d1_query(db_id, sql)

    # ---------- worker ----------
    def upload_script(self, name: str, modules: dict, metadata: dict):
        """modules: {"index.js": "源码", ...}; metadata: main_module/bindings/compatibility_date"""
        parts = [("metadata", None, "application/json", json.dumps(metadata, ensure_ascii=False).encode())]
        for fname, src in modules.items():
            parts.append((fname, fname, "application/javascript+module", src.encode()))
        body, boundary = _multipart(parts)
        status, data = self.raw(
            "PUT",
            self.acc("/workers/scripts/%s" % name),
            body,
            "multipart/form-data; boundary=%s" % boundary,
        )
        try:
            doc = json.loads(data or b"{}")
        except Exception:
            raise RuntimeError("上传失败 (%s): %s" % (status, data[:300]))
        if not doc.get("success"):
            raise RuntimeError("上传失败 (%s): %s" % (status, json.dumps(doc.get("errors"), ensure_ascii=False)))
        return doc.get("result")

    def set_cron(self, name: str, crons):
        return self.call(
            "PUT",
            self.acc("/workers/scripts/%s/schedules" % name),
            [{"cron": c} for c in crons],
        )

    def set_subdomain(self, name: str, enabled=True):
        return self.call(
            "POST",
            self.acc("/workers/scripts/%s/subdomain" % name),
            {"enabled": bool(enabled), "previews_enabled": False},
        )

    def workers_subdomain(self) -> str:
        res = self.call("GET", self.acc("/workers/subdomain"))
        return (res or {}).get("subdomain", "")


def load_credentials(path: str):
    lines = [l.strip() for l in open(path, "r", encoding="utf-8").read().splitlines() if l.strip()]
    if len(lines) < 2:
        raise RuntimeError("CF.TXT 需要两行：邮箱、Global API Key")
    return lines[0], lines[1]


def env_credentials():
    email = os.environ.get("CF_EMAIL")
    key = os.environ.get("CF_API_KEY")
    if not email or not key:
        raise RuntimeError("缺少 CF_EMAIL / CF_API_KEY")
    return email, key
