#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Proxy Pool Radar · VPS 版

单文件服务：SQLite 存储 + 内置 WebUI + 每日定时检测 + 四协议并发探测。
仅依赖 Python 3.9+ 标准库，不需要 pip 安装任何东西。

用法：
    python3 proxypool.py --port 8787 --data /opt/proxypool/data.db
    python3 proxypool.py --reset-password
"""

from __future__ import annotations

import argparse
import base64
from array import array
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import sqlite3
import struct
import sys
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from nodes import (
    detect_subscription, parse_share_link, parse_subscription, node_fingerprint,
    export_v2ray, export_clash, export_singbox, node_display_name,
)
from cores import (
    core_status, ensure_cores, probe_nodes, tcp_precheck, validate_singbox,
    StopRequested, stop_current_probe,
)
import urllib.request
import urllib.parse
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

VERSION = "2.5.7"
COOKIE = "ppr_session"
SESSION_TTL = 7 * 24 * 3600
# 检测参数默认值：并发数 × 超时 大致决定一轮耗时，这里集中定义，避免前后端各写一套
DEF_TIMEOUT_MS = 1500
DEF_WORKERS = 80
DEF_BATCH = 400
DEF_PRECHECK_WORKERS = 256
IP_RE = re.compile(r"^(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)$")

# 探测目标：必须是稳定、非 Cloudflare、支持明文 HTTP 的站点
TARGETS = [
    ("ifconfig.me", 80, "/ip"),
    ("checkip.amazonaws.com", 80, "/"),
    ("ip-api.com", 80, "/line/?fields=query"),
]
# 批量扫描只打前两个：ip-api 免费线路经常 3 秒以上，留着它等于给每条死代理加钱
FAST_TARGETS = TARGETS[:2]
# 这些错误说明代理这一端就废了，换目标重试纯属浪费超时
DEAD_ERRORS = ("refused", "rejected", "auth", "not socks", "cannot connect", "unreachable", "no route", "name or service", "timeout:read")

DEFAULT_SOURCE = "https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/all/data.txt"

DB_LOCK = threading.Lock()
RUN_LOCK = threading.Lock()
RUNNING = {"thread": None, "stop": None}


class RunStopped(Exception):
    """用户手动停止：复用现有 error 收尾路径，不另建一套状态。"""
    pass


# ---------------------------------------------------------------- 数据库
def db_connect(path):
    conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA journal_size_limit=16777216")
    return conn


def init_db(conn):
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sources (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          url TEXT NOT NULL UNIQUE,
          enabled INTEGER NOT NULL DEFAULT 1,
          created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS proxies (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          proto TEXT NOT NULL,
          host TEXT NOT NULL,
          port INTEGER NOT NULL,
          username TEXT NOT NULL DEFAULT '',
          password TEXT NOT NULL DEFAULT '',
          first_seen INTEGER NOT NULL,
          last_seen INTEGER NOT NULL,
          UNIQUE (proto, host, port, username)
        );
        CREATE INDEX IF NOT EXISTS idx_proxies_seen ON proxies(last_seen DESC);
        CREATE TABLE IF NOT EXISTS runs (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          started_at INTEGER NOT NULL,
          finished_at INTEGER,
          phase TEXT NOT NULL DEFAULT 'ingest',
          total INTEGER NOT NULL DEFAULT 0,
          checked INTEGER NOT NULL DEFAULT 0,
          alive INTEGER NOT NULL DEFAULT 0,
          note TEXT
        );
        CREATE TABLE IF NOT EXISTS run_results (
          run_id INTEGER NOT NULL,
          proxy_id INTEGER NOT NULL,
          alive INTEGER NOT NULL DEFAULT 0,
          latency_ms INTEGER,
          exit_ip TEXT,
          error TEXT,
          checked_at INTEGER,
          PRIMARY KEY (run_id, proxy_id)
        );
        CREATE INDEX IF NOT EXISTS idx_results_alive ON run_results(run_id, alive);
        CREATE TABLE IF NOT EXISTS ip_geo (
          ip TEXT PRIMARY KEY,
          country_code TEXT NOT NULL DEFAULT 'UNKNOWN',
          country TEXT NOT NULL DEFAULT '未知',
          region TEXT,
          city TEXT,
          isp TEXT NOT NULL DEFAULT '',
          updated_at INTEGER NOT NULL
        );
        -- 英文地名 -> 中文，避免同一个地名反复调翻译接口（每天 1000 次配额）
        CREATE TABLE IF NOT EXISTS geo_zh (
          src TEXT PRIMARY KEY,
          zh TEXT NOT NULL,
          updated_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS run_summary (
          run_id INTEGER NOT NULL,
          country_code TEXT NOT NULL,
          country TEXT NOT NULL DEFAULT '未知',
          proto TEXT NOT NULL,
          alive INTEGER NOT NULL,
          cnt INTEGER NOT NULL,
          PRIMARY KEY (run_id, country_code, proto, alive)
        );
        CREATE TABLE IF NOT EXISTS login_attempts (bucket INTEGER PRIMARY KEY, fails INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS nodes (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          fp TEXT UNIQUE,
          proto TEXT NOT NULL,
          server TEXT NOT NULL,
          port INTEGER NOT NULL,
          secret TEXT NOT NULL DEFAULT '',
          params TEXT NOT NULL DEFAULT '',
          name_hint TEXT,
          source_id INTEGER NOT NULL DEFAULT 0,
          first_seen INTEGER NOT NULL,
          last_seen INTEGER NOT NULL,
          fail_streak INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS node_results (
          run_id INTEGER NOT NULL,
          node_id INTEGER NOT NULL,
          alive INTEGER NOT NULL DEFAULT 0,
          latency_ms INTEGER,
          exit_ip TEXT,
          error TEXT,
          checked_at INTEGER,
          PRIMARY KEY (run_id, node_id)
        );
        CREATE INDEX IF NOT EXISTS idx_nodes_seen ON nodes(last_seen DESC);
        CREATE TABLE IF NOT EXISTS discover_log (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          started_at INTEGER NOT NULL, finished_at INTEGER,
          found INTEGER NOT NULL DEFAULT 0, added INTEGER NOT NULL DEFAULT 0,
          pruned INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'ok', note TEXT
        );
        CREATE TABLE IF NOT EXISTS source_blacklist (
          url TEXT PRIMARY KEY, created_at INTEGER NOT NULL, reason TEXT
        );
        CREATE TABLE IF NOT EXISTS subscription_snapshot (
          id INTEGER PRIMARY KEY CHECK (id = 1),
          run_id INTEGER NOT NULL,
          published_at INTEGER NOT NULL,
          node_count INTEGER NOT NULL,
          payload TEXT NOT NULL
        );
        """
    )
    # 订阅源标记：老行默认 list（纯文本 ip:port），语义正确
    scols = {r["name"] for r in conn.execute("PRAGMA table_info(sources)")}
    if "kind" not in scols:
        conn.execute("ALTER TABLE sources ADD COLUMN kind TEXT NOT NULL DEFAULT 'list'")
    # 自动搜集的来源标记：老行都是手动添加的，默认 manual
    for col, ddl in (
        ("origin", "TEXT NOT NULL DEFAULT 'manual'"),
        ("discovered_at", "INTEGER"),
        ("last_alive_at", "INTEGER"),
        ("status", "TEXT NOT NULL DEFAULT 'active'"),
    ):
        if col not in scols:
            conn.execute("ALTER TABLE sources ADD COLUMN %s %s" % (col, ddl))
    # 轻量迁移：老库补字段
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(proxies)")}
    if "fail_streak" not in cols:
        conn.execute("ALTER TABLE proxies ADD COLUMN fail_streak INTEGER NOT NULL DEFAULT 0")
    if "source_id" not in cols:
        conn.execute("ALTER TABLE proxies ADD COLUMN source_id INTEGER NOT NULL DEFAULT 0")
    rcols = {r["name"] for r in conn.execute("PRAGMA table_info(runs)")}
    if "updated_at" not in rcols:
        # 心跳：每推进一批就写一次，用来判断一轮是不是已经死了
        conn.execute("ALTER TABLE runs ADD COLUMN updated_at INTEGER")
        conn.execute("UPDATE runs SET updated_at = COALESCE(finished_at, started_at) WHERE updated_at IS NULL")
    # 省/市：老库补列。故意留空（NULL）而不是默认 ''——NULL 表示「这行还没按新字段查过」，
    # geo_lookup 会把它当成未命中重新查一次，顺手把历史缓存回填成带省份城市的版本。
    gcols = {r["name"] for r in conn.execute("PRAGMA table_info(ip_geo)")}
    for col in ("region", "city"):
        if col not in gcols:
            conn.execute("ALTER TABLE ip_geo ADD COLUMN %s TEXT" % col)
    # 清洗历史归属地：国家代码统一大写、去空格，空值补默认名
    conn.execute(
        "UPDATE ip_geo SET country_code=UPPER(TRIM(country_code)), country=TRIM(country) "
        "WHERE country_code<>UPPER(TRIM(country_code)) OR country<>TRIM(country)"
    )
    conn.execute("UPDATE ip_geo SET country_code='UNKNOWN' WHERE TRIM(country_code)=''")
    conn.execute("UPDATE ip_geo SET country='未知' WHERE TRIM(country)=''")
    # v2.3.6：地名翻译从 MyMemory 换成设置页配置的 AI 模型。旧机翻结果不可靠
    # （BJ 被翻成「钣金」），清空映射并让 ip_geo 重新查一次，用新模型重翻。
    if get_setting(conn, "geo_translator", "") != "ai-v1":
        conn.execute("DELETE FROM geo_zh")
        conn.execute("UPDATE ip_geo SET region=NULL, city=NULL WHERE region IS NOT NULL OR city IS NOT NULL")
        set_setting(conn, "geo_translator", "ai-v1")
    conn.commit()
    # 升级引导：老库没有快照时，从最近一轮有结果的已完成检测补一份，
    # 否则升级后到下一轮跑完前，订阅会一直空着——那等于换了种方式制造空档。
    bootstrap_snapshot(conn)


def get_setting(conn, key, default=None):
    row = conn.execute("SELECT v FROM settings WHERE k = ?", (key,)).fetchone()
    return row["v"] if row else default


def set_setting(conn, key, value):
    conn.execute(
        "INSERT INTO settings (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
        (key, str(value)),
    )
    conn.commit()


def parse_pos_int(value, default, minimum=1):
    """把设置值折算成整数：下限 minimum（默认 1），不设上限，脏数据回落 default。

    允许 "200"、"200.0" 这类写法；nan / inf / 空串 / 中文都算脏数据。
    """
    try:
        return max(minimum, int(float(value)))
    except (TypeError, ValueError, OverflowError):
        return default


def parse_run_interval(value):
    """把设置值折算成运行间隔（分钟）：脏数据兜底 1440，下限 1，无上限。"""
    return parse_pos_int(value, 1440)


def run_interval_min(conn):
    """读侧统一走同一套兜底，防止老库里存了 0 导致每 30 秒狂跑一轮。"""
    return parse_run_interval(get_setting(conn, "run_interval_min", "1440"))


# ---------------------------------------------------------------- GitHub 自动搜集配置
DISCOVER_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def discover_enabled(conn):
    return get_setting(conn, "discover_enabled", "1") == "1"


def discover_time(conn):
    v = get_setting(conn, "discover_time", "03:30") or ""
    return v if DISCOVER_TIME_RE.match(v) else "03:30"


def discover_daily_cap(conn):
    return parse_pos_int(get_setting(conn, "discover_daily_cap", "10"), 10)


def discover_stale_days(conn):
    return parse_pos_int(get_setting(conn, "discover_stale_days", "7"), 7)


# ---------------------------------------------------------------- 运行日志（只在内存）
# 只给仪表盘看个热闹：环形缓冲、不写库、不落盘，进程重启就清空。
# 上限固定 100 条（约 40KB），页面也只看这 100 条，不会随运行时长膨胀。
LOG_LOCK = threading.Lock()
LOG_SEQ = 0
LOG_LINES = deque(maxlen=100)
LOG_TAIL = 100


def push_log(msg, kind="info"):
    """写一条运行日志。kind: info / ok / bad / warn。"""
    global LOG_SEQ
    with LOG_LOCK:
        LOG_SEQ += 1
        LOG_LINES.append({
            "seq": LOG_SEQ,
            "ts": int(time.time() * 1000),
            "kind": kind,
            "msg": str(msg)[:400],
        })
        return LOG_SEQ


def recent_logs(after=0, limit=LOG_TAIL):
    """取 after 之后的日志（增量轮询），最多 limit 条。"""
    limit = max(1, min(LOG_LINES.maxlen or LOG_TAIL, int(limit or LOG_TAIL)))
    with LOG_LOCK:
        seq = LOG_SEQ
        items = [x for x in LOG_LINES if x["seq"] > after]
    return seq, items[-limit:]


def _fmt_duration(ms):
    """毫秒 → 12s / 3m05s / 1h20m，日志和收尾提示用。"""
    s = max(0, int((ms or 0) // 1000))
    if s < 60:
        return "%ds" % s
    m, s = divmod(s, 60)
    if m < 60:
        return "%dm%02ds" % (m, s)
    h, m = divmod(m, 60)
    return "%dh%02dm" % (h, m)


# ---------------------------------------------------------------- 失败原因说人话
# 探测失败时 Python 抛的是系统原文（[Errno 113] No route to host、timeout:read 之类），
# 直接铺在运行日志里没人看得懂。这里统一翻成中文，原始 errno 保留在括号里方便对照。
ERRNO_ZH = {
    12: "内存不足（本机资源紧张）",
    24: "本机句柄用尽（并发太高，不是节点问题）",
    101: "网络不可达（本机没有到该网段的路由）",
    104: "连接被重置（对端强断，可能被识别或限速）",
    110: "连接超时（对方一直没回应）",
    111: "端口拒绝（主机在线，但这个端口没开）",
    112: "主机已关机",
    113: "主机不可达（路由不到，多半已下线）",
    10060: "连接超时（对方一直没回应）",
    10061: "端口拒绝（主机在线，但这个端口没开）",
    10065: "主机不可达（路由不到，多半已下线）",
    11001: "域名解析失败（DNS 查不到这个地址）",
}

# 顺序敏感：先匹配更具体的串（timeout:read 要排在 timeout 前面）
ERROR_RULES = (
    (("timeout:read",), "连上了但不回数据（假代理或被限速）"),
    (("response too large",), "回包异常巨大（疑似劫持或端口不对）"),
    (("socks handshake truncated", "not socks5"), "端口上不是 SOCKS（协议不对）"),
    (("socks5 auth rejected", "socks5 auth failed"), "SOCKS5 认证失败（账号或密码不对）"),
    (("socks5 connect rejected", "socks4 rejected"), "SOCKS 拒绝转发（代理自己出不去）"),
    (("proxy refused tunnel",), "代理拒绝建隧道（可能要认证或已被限流）"),
    (("bad http response",), "回的不是 HTTP（端口或协议不对）"),
    (("target http",), "能连上，但测试站点被拦了（多半已被限速）"),
    (("no ip in body",), "回包里取不到出口 IP（疑似被篡改）"),
    (("too many open files",), "本机句柄用尽（并发太高，不是节点问题）"),
    (("no route", "unreachable"), "主机不可达（路由不到，多半已下线）"),
    (("refused", "rejected"), "端口拒绝（主机在线，但这个端口没开）"),
    (("reset by peer",), "连接被重置（对端强断，可能被识别或限速）"),
    (("name or service", "getaddrinfo", "nodename nor servname"), "域名解析失败（DNS 查不到这个地址）"),
    (("timed out", "timeout"), "连接超时（对方一直没回应）"),
)


def human_error(err):
    """把探测失败原因翻成中文人话；已经是中文的原样返回。

    errno 优先（最可靠），其次按关键词匹配内部错误串，再不然保留一小段原文避免丢信息。
    """
    text = str(err or "").strip()
    if not text:
        return "未知原因"
    low = text.lower()
    m = re.search(r"errno\s*(\d+)", low)
    if m:
        code = int(m.group(1))
        if code in ERRNO_ZH:
            return "%s（Errno %d）" % (ERRNO_ZH[code], code)
    for keys, zh in ERROR_RULES:
        if any(k in low for k in keys):
            return zh
    if re.search(r"[\u4e00-\u9fff]", text):
        return text[:60]
    return "其他错误（%s）" % text[:60]


# ---------------------------------------------------------------- AI 翻译配置
DEFAULT_AI_RETRIES = 2
MAX_AI_RETRIES = 5
# 稳定校验：同一批地名调用几次、再对结果做多数表决。1 = 不校验。
DEFAULT_AI_VOTES = 1
MAX_AI_VOTES = 5
# 只有这些状态码才值得再试一次：限流和上游抖动过一会儿可能就好。
# 400/401/403/404/422 是密钥、模型名、地址本身的问题，重试只会白烧额度。
AI_RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 520, 522, 523, 524, 529}
AI_RETRY_BASE_SLEEP = 1.0
AI_RETRY_MAX_SLEEP = 8.0


def ai_retries(conn):
    """AI 翻译失败后的重试次数：0 表示不重试，上限 5。"""
    try:
        return min(MAX_AI_RETRIES, max(0, int(get_setting(conn, "ai_retries", str(DEFAULT_AI_RETRIES)))))
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_AI_RETRIES


def ai_votes(conn):
    """每个地名要拿到几次成功返回再比对：1 表示不校验，上限 5。"""
    try:
        return min(MAX_AI_VOTES, max(1, int(get_setting(conn, "ai_votes", str(DEFAULT_AI_VOTES)))))
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_AI_VOTES


def _consensus_places(samples):
    """多次成功返回做多数表决。samples 是等长的译文列表。

    每个位置取出现次数过半（> 实际样本数的一半）的译法；
    没有过半的就用第一次成功的结果，保证不会因为模型各说各话而丢词。
    返回 (chosen_list, agreed_count)。
    """
    if not samples:
        return [], 0
    if len(samples) == 1:
        return list(samples[0]), len(samples[0])
    need = len(samples) // 2 + 1
    width = max(len(s) for s in samples)
    chosen = []
    agreed = 0
    for i in range(width):
        counts = {}
        order = []
        for s in samples:
            v = (s[i] if i < len(s) else "") or ""
            # 模型有时带「1.」前缀，投票前先归一化，否则会当成两个不同答案
            v = re.sub(r"^\s*\d+[.、)]\s*", "", v.strip())
            v = v.strip().strip('"').strip("'").strip()
            if not v:
                continue
            if v not in counts:
                counts[v] = 0
                order.append(v)
            counts[v] += 1
        if not order:
            chosen.append("")
            continue
        best = max(order, key=lambda x: counts[x])
        if counts[best] >= need:
            agreed += 1
            chosen.append(best)
        else:
            fallback = re.sub(r"^\s*\d+[.、)]\s*", "", (samples[0][i] if i < len(samples[0]) else "").strip())
            chosen.append(fallback.strip() or best)
    return chosen, agreed


def _ai_retry_delay(attempt, err):
    """指数退避 1s / 2s / 4s…（上限 8s）；撞限流时至少等 3 秒。"""
    delay = min(AI_RETRY_MAX_SLEEP, AI_RETRY_BASE_SLEEP * (2 ** attempt))
    if str(err).startswith("HTTP 429"):
        delay = max(delay, 3.0)
    return delay


# 默认搜集关键词：一行一个在设置页可改；这里只做老库/空配置的兜底
DEFAULT_DISCOVER_QUERIES = (
    "proxy subscription in:name,description,readme,topics",
    "clash subscription in:name,description,readme,topics",
    "sing-box subscription in:name,description,readme,topics",
    "v2ray subscription in:name,description,readme,topics",
    "hysteria2 subscription in:name,description,readme,topics",
    "tuic proxy in:name,description,readme,topics",
    "free proxy list in:name,description,readme,topics",
    "proxy pool in:name,description,readme,topics",
    "shadowrocket conf in:name,description,readme,topics",
    "stash subscription in:name,description,readme,topics",
    "clash-meta subscription in:name,description,readme,topics",
    "anytls proxy in:name,description,readme,topics",
    "订阅 节点 in:name,description,readme,topics",
    "免费订阅 机场 in:name,description,readme,topics",
    "节点分享 代理 in:name,description,readme,topics",
)
MAX_DISCOVER_QUERIES = 30
MAX_QUERY_LEN = 120


def normalize_queries(text, max_lines=MAX_DISCOVER_QUERIES, max_len=MAX_QUERY_LEN):
    """关键词规范化：一行一个，跳过空行/# 注释，超长截断，去重，最多 30 行。"""
    out = []
    for line in (text or "").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if len(s) > max_len:
            s = s[:max_len]
        if s in out:
            continue
        out.append(s)
        if len(out) >= max_lines:
            break
    return out


def discover_queries(conn):
    """读侧唯一入口；老库没键 / 空串 / 全注释回退默认，不允许 0 组。"""
    return normalize_queries(get_setting(conn, "discover_queries", "")) or list(DEFAULT_DISCOVER_QUERIES)


# ---------------------------------------------------------------- 认证
def hash_password(password, salt, secret):
    return hashlib.pbkdf2_hmac("sha256", (salt + password + secret).encode(), salt.encode(), 120000).hex()


def sign_session(payload, secret):
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    sig = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    return body + "." + sig


def verify_session(token, secret):
    if not token or "." not in token:
        return None
    body, sig = token.rsplit(".", 1)
    expect = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expect):
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except Exception:
        return None
    if not payload.get("exp") or payload["exp"] < int(time.time()):
        return None
    return payload


# ---------------------------------------------------------------- 代理探测
def _recv_until(sock, marker, deadline, cap=16384):
    buf = b""
    while marker not in buf:
        if len(buf) > cap:
            raise RuntimeError("response too large")
        remain = deadline - time.time()
        if remain <= 0:
            raise RuntimeError("timeout:read")
        sock.settimeout(remain)
        chunk = sock.recv(4096)
        if not chunk:
            break
        buf += chunk
    return buf


def _recv_all(sock, deadline, cap=32768):
    buf = b""
    while True:
        remain = deadline - time.time()
        if remain <= 0:
            break
        sock.settimeout(remain)
        try:
            chunk = sock.recv(4096)
        except socket.timeout:
            break
        if not chunk:
            break
        buf += chunk
        if len(buf) > cap:
            break
    return buf


def _parse_http(raw):
    text = raw.decode("latin-1", "replace")
    sep = text.find("\r\n\r\n")
    if sep < 0:
        return None, ""
    head = text[:sep]
    m = re.match(r"^HTTP/1\.[01]\s+(\d{3})", head)
    if not m:
        return None, ""
    return int(m.group(1)), text[sep + 4 :]


def _extract_ip(body):
    s = body.strip()
    if IP_RE.match(s.split("\n")[0].strip()):
        return s.split("\n")[0].strip()
    m = re.search(r'"ip"\s*:\s*"([^"]+)"', s)
    if m and IP_RE.match(m.group(1)):
        return m.group(1)
    first = s.split()[0] if s.split() else ""
    return first if IP_RE.match(first) else None


def _recv_exact(sock, n, deadline):
    """读满 n 字节，每次 recv 按剩余 deadline 设超时，避免多次握手累积超时。"""
    buf = b""
    while len(buf) < n:
        remain = deadline - time.time()
        if remain <= 0:
            raise RuntimeError("timeout:read")
        sock.settimeout(remain)
        try:
            part = sock.recv(n - len(buf))
        except socket.timeout:
            raise RuntimeError("timeout:read")
        if not part:
            raise RuntimeError("socks handshake truncated")
        buf += part
    return buf


def _socks5_handshake(sock, proxy, target, deadline):
    # 全类型节点走 mihomo 本地监听，不需要认证，传进来的字典可能没有
    # username/password 键；用 .get() 容错，别让缺键把整批节点判死。
    username = proxy.get("username") or ""
    password = proxy.get("password") or ""
    methods = b"\x05\x02\x00\x02" if username else b"\x05\x01\x00"
    sock.sendall(methods)
    head = _recv_exact(sock, 2, deadline)
    if len(head) < 2 or head[0] != 5:
        raise RuntimeError("not socks5")
    if head[1] == 0xFF:
        raise RuntimeError("socks5 auth rejected")
    if head[1] == 0x02:
        u = username.encode()
        p = password.encode()
        sock.sendall(bytes([1, len(u)]) + u + bytes([len(p)]) + p)
        ar = _recv_exact(sock, 2, deadline)
        if len(ar) < 2 or ar[1] != 0:
            raise RuntimeError("socks5 auth failed")
    host = target[0].encode()
    req = bytes([5, 1, 0, 3, len(host)]) + host + struct.pack("!H", target[1])
    sock.sendall(req)
    rep = _recv_exact(sock, 4, deadline)
    if len(rep) < 4 or rep[1] != 0:
        raise RuntimeError("socks5 connect rejected")
    atyp = rep[3]
    if atyp == 1:
        _recv_exact(sock, 4 + 2, deadline)
    elif atyp == 4:
        _recv_exact(sock, 16 + 2, deadline)
    else:
        ln = _recv_exact(sock, 1, deadline)[0]
        _recv_exact(sock, ln + 2, deadline)


def _socks4_handshake(sock, proxy, target, deadline):
    host = target[0].encode()
    req = bytes([4, 1]) + struct.pack("!H", target[1]) + bytes([0, 0, 0, 1]) + b"\x00" + host + b"\x00"
    sock.sendall(req)
    rep = _recv_exact(sock, 8, deadline)
    if len(rep) < 8 or rep[1] != 0x5A:
        raise RuntimeError("socks4 rejected")


def _attempt(proxy, target, timeout):
    deadline = time.time() + timeout
    sock = socket.create_connection((proxy["host"], proxy["port"]), timeout=timeout)
    try:
        proto = proxy["proto"]
        if proto == "socks5":
            _socks5_handshake(sock, proxy, target, deadline)
        elif proto == "socks4":
            _socks4_handshake(sock, proxy, target, deadline)
        elif proto == "https":
            authority = "%s:%d" % (target[0], target[1])
            sock.sendall(
                ("CONNECT %s HTTP/1.1\r\nHost: %s\r\nProxy-Connection: keep-alive\r\n\r\n" % (authority, authority)).encode()
            )
            head = _recv_until(sock, b"\r\n\r\n", deadline)
            if not re.match(rb"^HTTP/1\.[01] 2\d\d", head):
                raise RuntimeError("proxy refused tunnel")

        if proto == "http":
            req = (
                "GET http://%s%s HTTP/1.1\r\nHost: %s\r\nUser-Agent: Mozilla/5.0\r\nAccept: */*\r\nConnection: close\r\n\r\n"
                % (target[0], target[2], target[0])
            )
        else:
            req = (
                "GET %s HTTP/1.1\r\nHost: %s\r\nUser-Agent: Mozilla/5.0\r\nAccept: */*\r\nConnection: close\r\n\r\n"
                % (target[2], target[0])
            )
        sock.sendall(req.encode())
        raw = _recv_all(sock, deadline)
        if not raw:
            # 连上了但一直不回包，_recv_all 会静默返回空，这里要单独报成超时
            raise RuntimeError("timeout:read")
        status, body = _parse_http(raw)
        if status is None:
            raise RuntimeError("bad http response")
        if not 200 <= status < 300:
            raise RuntimeError("target http %d" % status)
        ip = _extract_ip(body)
        if not ip:
            raise RuntimeError("no ip in body")
        return ip
    finally:
        try:
            sock.close()
        except Exception:
            pass


def check_proxy(proxy, timeout=2.0, targets=None):
    """探测单个代理，任一目标命中即算活。"""
    started = time.time()
    last = "timeout"
    for target in targets or TARGETS:
        attempt_start = time.time()
        try:
            ip = _attempt(proxy, target, timeout)
            return {
                "alive": True,
                "latency_ms": int((time.time() - attempt_start) * 1000),
                "exit_ip": ip,
                "error": None,
            }
        except Exception as exc:
            last = str(exc) or exc.__class__.__name__
            # 代理这一端就废了，换目标也没有意义
            if any(k in last.lower() for k in DEAD_ERRORS):
                break
    return {
        "alive": False,
        "latency_ms": int((time.time() - started) * 1000),
        "exit_ip": None,
        "error": last,
    }


def check_proxies_batch(proxies, timeout, workers=80, stop_event=None, on_result=None):
    """并发探测一批代理，返回 {proxy_id: result}；停止时不再等待整批跑完。

    on_result(proxy, result) 每出一个结果就回调一次，供仪表盘日志实时显示。
    """
    results = {}
    if not proxies:
        return results
    if stop_event is not None and stop_event.is_set():
        return results
    workers = max(1, min(workers, len(proxies)))
    ex = ThreadPoolExecutor(max_workers=workers)
    try:
        futures = {ex.submit(check_proxy, p, timeout, FAST_TARGETS): p for p in proxies}
        for fut in as_completed(futures):
            if stop_event is not None and stop_event.is_set():
                for pending in futures:
                    pending.cancel()
                break
            proxy = futures[fut]
            try:
                res = fut.result()
            except Exception as exc:
                res = {"alive": False, "latency_ms": 0, "exit_ip": None, "error": str(exc)}
            results[proxy["id"]] = res
            if on_result is not None:
                try:
                    on_result(proxy, res)
                except Exception:
                    pass
    finally:
        ex.shutdown(wait=False)
    return results


def should_check(row, run_id):
    """连续失败的代理按失败次数拉长复测间隔，并用 id 打散，避免同一轮扎堆重测。

    免费列表里绝大多数是长期死号，每天全量重测纯属浪费带宽：
    fail_streak=3 时约每 3 轮测一次，>=7 时约每 7 轮测一次，仍能发现复活的代理。
    """
    streak = row["fail_streak"] or 0
    if streak < 3:
        return True
    return (run_id + row["id"]) % min(streak, 7) == 0


SCHEMES = {"http": "http", "https": "https", "socks4": "socks4", "socks4a": "socks4", "socks5": "socks5", "socks": "socks5"}


def is_private_host(host):
    if not host:
        return True
    if host in ("localhost",) or host.endswith(".local"):
        return True
    if not IP_RE.match(host):
        return False
    a, b = (int(x) for x in host.split(".")[:2])
    if a in (0, 10, 127):
        return True
    if a == 172 and 16 <= b <= 31:
        return True
    if a == 192 and b == 168:
        return True
    if a == 169 and b == 254:
        return True
    if a == 100 and 64 <= b <= 127:
        return True
    return False


def parse_line(line):
    line = line.strip()
    if not line or line.startswith("#") or line.startswith("//"):
        return None
    proto = None
    rest = line
    if "://" in line:
        scheme, rest = line.split("://", 1)
        proto = SCHEMES.get(scheme.lower())
        if not proto:
            return None
    rest = rest.split("/")[0].strip()
    username = password = ""
    if "@" in rest:
        cred, rest = rest.rsplit("@", 1)
        if ":" in cred:
            username, password = cred.split(":", 1)
        else:
            username = cred
    parts = rest.split(":")
    if len(parts) == 2:
        host, port = parts
    elif len(parts) >= 4:
        host, port, username, password = parts[0], parts[1], parts[2], ":".join(parts[3:])
    else:
        return None
    try:
        port = int(port)
    except ValueError:
        return None
    if not host or not (0 < port < 65536) or port == 25:
        return None
    if is_private_host(host):
        return None
    return {
        "proto": proto or "http",
        "host": host.lower(),
        "port": port,
        "username": username or "",
        "password": password or "",
    }


# ---------------------------------------------------------------- 归属地
CJK_RE = re.compile(r"[\u4e00-\u9fff]")

def _ai_translate_attempt(texts, base_url, api_key, model, timeout):
    """单次调用。返回 (translated_list, ok, err, retryable)。"""
    try:
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": "你是专业的地理翻译官，把英文地名、省份、城市准确翻成中文，只返回中文，不要任何解释、不要加引号、不要加标点符号以外的标点。每行一个。"},
                {"role": "user", "content": "把以下英文地名翻成中文，每行对应一个：\n" + "\n".join([f"{i+1}.{t}" for i, t in enumerate(texts)])}
            ],
            "temperature": 0,
        }
        base = base_url.rstrip("/")
        # 用户可能填 https://host/v1，也可能只填 https://host
        url = base + "/chat/completions" if base.endswith("/v1") else base + "/v1/chat/completions"
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            # Python 默认 UA 会被 Cloudflare 按指纹拦成 403（error code 1010），跟密钥无关
            "User-Agent": "WorkBuddy/5.11.3 WorkBuddy/5.11.3 CLI/2.176.0",
            "Accept": "application/json",
        })
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
        try:
            result = json.loads(raw)
        except ValueError:
            # 网关偶尔回一段 HTML 维护页，等一会儿再试通常就好了
            return texts, False, "返回不是 JSON：%s" % raw.strip()[:160], True
        choices = result.get("choices") or []
        if not choices:
            return texts, False, "接口返回里没有 choices，检查模型名", True
        out = []
        for c in choices:
            msg = c.get("message", {}).get("content", "") or ""
            # 每行一个，可能带换行，按行拆开
            for line in msg.splitlines():
                line = line.strip().strip('"').strip("'").strip()
                if line:
                    out.append(line)
        # 未命中的保留原文
        while len(out) < len(texts):
            out.append(texts[len(out)])
        return out, True, "", False
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        # 401/403/404 这类是配置问题，重试没意义
        return texts, False, ("HTTP %s %s" % (e.code, body.strip())).strip(), e.code in AI_RETRY_STATUS
    except (TimeoutError, socket.timeout) as e:
        return texts, False, "超时：%s" % (str(e) or "无响应"), True
    except urllib.error.URLError as e:
        return texts, False, "网络错误：%s" % (getattr(e, "reason", e),), True
    except OSError as e:
        # 连接被重置、对端提前断开等，属于可恢复
        return texts, False, "网络错误：%s" % e, True
    except Exception as e:
        return texts, False, str(e)[:300], False


def _geo_translate_request(texts, base_url, api_key, model, timeout=30, retries=None):
    """批量调用兼容 OpenAI 接口的模型翻译一批英文地名。
    返回 (translated_list, ok, err, attempts)；retries 是失败后的重试次数。
    base_url / api_key / model 任意为空时直接返回原文且 ok=False。
    """
    if not (base_url and api_key and model):
        return texts, False, "Base URL、密钥、模型都要填", 0
    # 有的用户会把整段 "Bearer xxx" 粘进来，去掉前缀避免变成 "Bearer Bearer xxx"
    api_key = re.sub(r"^\s*Bearer\s+", "", str(api_key), flags=re.I).strip().strip('"').strip("'")
    try:
        retries = max(0, min(MAX_AI_RETRIES, int(retries if retries is not None else DEFAULT_AI_RETRIES)))
    except (TypeError, ValueError, OverflowError):
        retries = DEFAULT_AI_RETRIES

    attempts = 0
    err = ""
    for i in range(retries + 1):
        attempts = i + 1
        out, ok, err, retryable = _ai_translate_attempt(texts, base_url, api_key, model, timeout)
        if ok:
            if attempts > 1:
                sys.stderr.write("[geo] AI 翻译第 %d 次尝试成功\n" % attempts)
            return out, True, "", attempts
        if not retryable or i >= retries:
            break
        delay = _ai_retry_delay(i, err)
        sys.stderr.write("[geo] AI 翻译失败，%.1fs 后重试（%d/%d）：%s\n" % (delay, i + 1, retries, err))
        time.sleep(delay)
    if attempts > 1:
        err = "%s（已重试 %d 次）" % (err, attempts - 1)
    return texts, False, err, attempts


def _needs_translate(text, cc):
    """判断一个地名要不要送去翻译：中文跳过、中国地名跳过、2-5 位大写缩写跳过。"""
    text = (text or "").strip()
    if not text or CJK_RE.search(text):
        return False
    if (cc or "").upper() == "CN":
        return False
    if re.fullmatch(r"[A-Z]{1,5}", text):
        return False
    return True


def _resolve_places(conn, pairs):
    """把一批 (cc, region, city) 里的英文地名翻成中文。
    先查 geo_zh 缓存，未命中的按 40 条一批调 AI 模型，结果写回缓存。
    返回 {(原文): 译文}。
    """
    need = []
    for cc, region, city in pairs:
        for t in (region, city):
            if _needs_translate(t, cc) and t not in need:
                need.append(t)
    if not need:
        return {}
    resolved = {}
    # 分批查缓存，避免一次 IN 几千个参数撞 SQLite 变量上限
    for i in range(0, len(need), 500):
        chunk = need[i : i + 500]
        marks = ",".join("?" * len(chunk))
        for row in conn.execute("SELECT src, zh FROM geo_zh WHERE src IN (%s)" % marks, chunk):
            resolved[row["src"]] = row["zh"]

    todo = [t for t in need if t not in resolved]
    base = get_setting(conn, "ai_base_url", "")
    key = get_setting(conn, "ai_api_key", "")
    model = get_setting(conn, "ai_model", "")
    if todo and base and key and model:
        # 重试次数、采样次数都用设置页里的值
        retries = ai_retries(conn)
        votes = ai_votes(conn)
        for i in range(0, len(todo), 40):
            chunk = todo[i : i + 40]
            samples = []
            for v in range(votes):
                out, ok, err, attempts = _geo_translate_request(chunk, base, key, model, retries=retries)
                if ok:
                    samples.append(out)
                    continue
                # 第 v+1 次采样失败：已经有样本就先用已有的，一次都没有就整轮不翻
                sys.stderr.write(
                    "[geo] AI 翻译第 %d/%d 次采样失败（共 %d 次尝试）：%s\n" % (v + 1, votes, attempts, err)
                )
                break
            if not samples:
                sys.stderr.write("[geo] 本轮跳过翻译，地名保留英文\n")
                break
            if len(samples) > 1:
                out, agreed = _consensus_places(samples)
                sys.stderr.write(
                    "[geo] %d 次采样比对：%d/%d 项达到多数一致\n" % (len(samples), agreed, len(chunk))
                )
            else:
                out = samples[0]
            added = []
            for src, zh in zip(chunk, out):
                zh = (zh or "").strip()
                # 模型可能返回「1. 莫尔黑德城」这种带序号的，去掉前缀
                zh = re.sub(r"^\s*\d+[.、)]\s*", "", zh).strip()
                if zh and zh != src and CJK_RE.search(zh):
                    conn.execute(
                        "INSERT OR REPLACE INTO geo_zh (src, zh, updated_at) VALUES (?,?,?)",
                        (src, zh, int(time.time() * 1000)),
                    )
                    resolved[src] = zh
                    added.append(src)
            if added:
                sample = "、".join("%s→%s" % (s, resolved[s]) for s in added[:3])
                push_log("地名翻译 %d 条：%s%s" % (
                    len(added), sample, " 等" if len(added) > 3 else ""))
    return resolved


def geo_lookup(ips, conn):
    """返回 {ip: {cc, country, region, city, isp}}，命中缓存的不再请求。

    缓存命中要求 region IS NOT NULL：那是 v2.0.7 起才写的字段，老行是 NULL，
    会被重新查一次把省/市补上（一次性回填），之后照常走缓存。
    ip-api 只给英文 province/city；这里把英文地名批量交给设置页配置的 AI 模型翻译，
    结果写进 geo_zh 缓存表，同一个地名只翻一次。
    """
    ips = [ip for ip in dict.fromkeys(ips) if ip]
    if not ips:
        return {}
    out = {}
    marks = ",".join("?" * len(ips))
    for row in conn.execute(
        "SELECT ip, country_code, country, region, city, isp FROM ip_geo WHERE ip IN (%s) AND region IS NOT NULL" % marks,
        ips,
    ):
        out[row["ip"]] = {
            "cc": row["country_code"],
            "country": row["country"],
            "region": row["region"] or "",
            "city": row["city"] or "",
            "isp": row["isp"],
        }

    pending = [ip for ip in ips if ip not in out]
    for i in range(0, len(pending), 100):
        batch = pending[i : i + 100]
        try:
            body = json.dumps(
                [
                    # regionName/city 跟国家在同一个 batch 响应里，多要这两个字段不额外消耗额度
                    {"query": ip, "fields": "status,country,countryCode,regionName,city,isp,query"}
                    for ip in batch
                ]
            ).encode()
            req = urllib.request.Request(
                "http://ip-api.com/batch?lang=zh-CN", data=body, headers={"Content-Type": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                rows = json.loads(resp.read().decode())
            for row, ip in zip(rows, batch):
                if row.get("status") == "success":
                    out[ip] = {
                        # 国家代码统一大写去空格：历史数据里的大小写/空格差异会让汇总分组出现同码不同名
                        "cc": (row.get("countryCode") or "").strip().upper() or "UNKNOWN",
                        "country": (row.get("country") or "").strip() or "未知",
                        "region": (row.get("regionName") or "").strip(),
                        "city": (row.get("city") or "").strip(),
                        "isp": (row.get("isp") or "").strip(),
                    }
        except Exception as exc:
            # 归属地失败不影响可用性，但要在日志里留痕，否则界面全是「未知」查不出原因
            sys.stderr.write("[geo] %d 个 IP 查询失败：%s\n" % (len(batch), exc))
        if i + 100 < len(pending):
            # ip-api 免费额度 45 次/分钟，批间留 4.2 秒；最后一批不用等
            time.sleep(4.2)

    # 批量翻译英文地名（老库里的英文也会在这里补翻）
    pairs = [(g["cc"], g["region"], g["city"]) for g in out.values()]
    resolved = _resolve_places(conn, pairs)
    for g in out.values():
        g["region"] = resolved.get(g["region"], g["region"])
        g["city"] = resolved.get(g["city"], g["city"])

    now = int(time.time() * 1000)
    for ip, g in out.items():
        conn.execute(
            "INSERT OR REPLACE INTO ip_geo (ip, country_code, country, region, city, isp, updated_at) VALUES (?,?,?,?,?,?,?)",
            (ip, g["cc"], g["country"], g["region"], g["city"], g["isp"], now),
        )
    conn.commit()
    return out


def write_summary(conn, run_id):
    """把一轮结果聚合成展示用的 run_summary。

    分组必须只按主键 (run_id, country_code, proto, alive)：同一个国家代码偶尔会带
    不同的英文名（ip-api 不同批次写法不一致），把 country 也放进 GROUP BY 会得到
    「主键相同、国家名不同」的两行，INSERT 直接撞 UNIQUE，整轮被误判失败。
    """
    conn.execute("DELETE FROM run_summary WHERE run_id=?", (run_id,))
    conn.execute(
        "INSERT OR REPLACE INTO run_summary (run_id, country_code, country, proto, alive, cnt) "
        "SELECT ?, cc, country, proto, alive, SUM(cnt) FROM ("
        "  SELECT COALESCE(g.country_code,'UNKNOWN') AS cc, MIN(COALESCE(g.country,'未知')) AS country, "
        "         p.proto AS proto, r.alive AS alive, COUNT(*) AS cnt "
        "  FROM run_results r JOIN proxies p ON p.id=r.proxy_id LEFT JOIN ip_geo g ON g.ip=r.exit_ip "
        "  WHERE r.run_id=? GROUP BY COALESCE(g.country_code,'UNKNOWN'), p.proto, r.alive "
        "  UNION ALL "
        "  SELECT COALESCE(g.country_code,'UNKNOWN') AS cc, MIN(COALESCE(g.country,'未知')) AS country, "
        "         n.proto AS proto, r.alive AS alive, COUNT(*) AS cnt "
        "  FROM node_results r JOIN nodes n ON n.id=r.node_id LEFT JOIN ip_geo g ON g.ip=r.exit_ip "
        "  WHERE r.run_id=? GROUP BY COALESCE(g.country_code,'UNKNOWN'), n.proto, r.alive "
        ") GROUP BY cc, country, proto, alive",
        (run_id, run_id, run_id),
    )
    conn.commit()


def live_summary(conn, run_id):
    """实时聚合（检测途中、或汇总缺失时兜底），结构跟 run_summary 一致。"""
    return [
        dict(r)
        for r in conn.execute(
            "SELECT cc AS country_code, country, proto, alive, SUM(cnt) AS cnt FROM ("
            "  SELECT COALESCE(g.country_code,'UNKNOWN') AS cc, MIN(COALESCE(g.country,'未知')) AS country, "
            "         p.proto AS proto, r.alive AS alive, COUNT(*) AS cnt "
            "  FROM run_results r JOIN proxies p ON p.id=r.proxy_id LEFT JOIN ip_geo g ON g.ip=r.exit_ip "
            "  WHERE r.run_id=? GROUP BY COALESCE(g.country_code,'UNKNOWN'), p.proto, r.alive "
            "  UNION ALL "
            "  SELECT COALESCE(g.country_code,'UNKNOWN') AS cc, MIN(COALESCE(g.country,'未知')) AS country, "
            "         n.proto AS proto, r.alive AS alive, COUNT(*) AS cnt "
            "  FROM node_results r JOIN nodes n ON n.id=r.node_id LEFT JOIN ip_geo g ON g.ip=r.exit_ip "
            "  WHERE r.run_id=? GROUP BY COALESCE(g.country_code,'UNKNOWN'), n.proto, r.alive "
            ") GROUP BY cc, country, proto, alive ORDER BY alive DESC, cnt DESC",
            (run_id, run_id),
        )
    ]


# ---------------------------------------------------------------- 检测流程
def current_run_id(conn, prefer_active=True):
    """界面该展示哪一轮：进行中的 > 最近完成的 > 最近有结果的（finalize 失败兜底）。

    /all.txt 订阅传 prefer_active=False：检测跑到一半时不要把半截列表推给订阅者，
    宁可多给一天旧的完整结果。
    """
    queries = [
        "SELECT id AS rid FROM runs WHERE phase NOT IN ('done','error') ORDER BY id DESC LIMIT 1",
        "SELECT MAX(id) AS rid FROM runs WHERE phase='done'",
        "SELECT run_id AS rid FROM run_results GROUP BY run_id ORDER BY run_id DESC LIMIT 1",
    ]
    if not prefer_active:
        queries[0], queries[1] = queries[1], queries[0]
    for sql in queries:
        row = conn.execute(sql).fetchone()
        if row and row["rid"]:
            return row["rid"]
    return 0


def subscription_run_id(conn):
    """订阅取最近一轮「确实有存活结果」的数据；普通代理和订阅节点都能算。"""
    row = conn.execute(
        "SELECT MAX(rid) AS rid FROM ("
        "SELECT r.run_id AS rid FROM run_results r JOIN runs s ON s.id=r.run_id "
        "WHERE r.alive=1 AND s.phase='done' "
        "UNION ALL "
        "SELECT n.run_id AS rid FROM node_results n JOIN runs s ON s.id=n.run_id "
        "WHERE n.alive=1 AND s.phase='done'"
        ")"
    ).fetchone()
    if row and row["rid"]:
        return row["rid"]
    row = conn.execute(
        "SELECT MAX(rid) AS rid FROM ("
        "SELECT run_id AS rid FROM run_results WHERE alive=1 "
        "UNION ALL SELECT run_id AS rid FROM node_results WHERE alive=1)"
    ).fetchone()
    if row and row["rid"]:
        return row["rid"]
    return current_run_id(conn, prefer_active=False)


def subscription_nodes(conn, rid=None):
    """把本轮存活的普通代理 + 全类型节点合并成导出所需的内部结构。

    rid 可显式指定：/all-basic.txt 在当前轮次没有传统协议时，会回退到
    最近一轮有传统协议存活的数据，免得只因这轮全是分享链接节点就返回空。
    """
    rid = rid or subscription_run_id(conn)
    if not rid:
        return []
    nodes = []
    counters = {}
    seen = set()

    def add(proto, server, port, secret, params, country, cc, region, city):
        proto = str(proto or "").lower()
        if proto == "https":
            proto = "http"
            params.setdefault("security", "tls")
            params.setdefault("sni", server)
        if not proto or not server or not int(port or 0):
            return
        key = (proto, server, int(port), secret or "",
               params.get("username") or "", params.get("password") or "")
        if key in seen:
            return
        seen.add(key)
        # cc 必须是两字母国家代码（地区 txt 按 /HK.txt 这类代码过滤，
        # 节点名也靠它显示国旗）；country 是中文名，不能塞进 cc。
        place_cc = cc or params.get("cc") or country or ""
        place_region = region or params.get("region") or ""
        place_city = city or params.get("city") or ""
        p = dict(params or {})
        p["cc"] = place_cc
        p["region"] = place_region
        p["city"] = place_city
        seq_key = (place_cc, place_region, place_city, proto)
        counters[seq_key] = counters.get(seq_key, 0) + 1
        name = node_display_name({"proto": proto, "params": p}, counters[seq_key])
        p["ps"] = name
        nodes.append({
            "proto": proto, "server": server, "port": int(port),
            "secret": secret or "", "params": p, "name_hint": name,
        })

    # 1) 订阅源解析出来的全类型节点
    for row in conn.execute(
        "SELECT n.proto, n.server, n.port, n.secret, n.params, "
        "g.country, g.country_code, g.region, g.city "
        "FROM node_results r JOIN nodes n ON n.id=r.node_id "
        "LEFT JOIN ip_geo g ON g.ip=r.exit_ip "
        "WHERE r.run_id=? AND r.alive=1 ORDER BY r.latency_ms ASC",
        (rid,),
    ).fetchall():
        try:
            params = json.loads(row["params"] or "{}")
        except Exception:
            params = {}
        add(row["proto"], row["server"], row["port"], row["secret"], params,
            row["country"], row["country_code"], row["region"], row["city"])

    # 2) 普通 ip:port 代理：这是 /all.txt 里那 873 条，之前订阅没带上
    for row in conn.execute(
        "SELECT p.proto, p.host, p.port, p.username, p.password, "
        "g.country, g.country_code, g.region, g.city "
        "FROM run_results r JOIN proxies p ON p.id=r.proxy_id "
        "LEFT JOIN ip_geo g ON g.ip=r.exit_ip "
        "WHERE r.run_id=? AND r.alive=1 ORDER BY r.latency_ms ASC",
        (rid,),
    ).fetchall():
        username = row["username"] or ""
        password = row["password"] or ""
        add(row["proto"], row["host"], row["port"], username,
            {"username": username, "password": password},
            row["country"], row["country_code"], row["region"], row["city"])

    return nodes


# ---------------------------------------------------------------- 订阅快照
def build_snapshot_payload(conn, rid):
    """把某一轮的结果整理成可发布的数据；GET 时只读这份，不再现查当前轮。"""
    nodes = subscription_nodes(conn, rid) if rid else []
    basic_nodes = None
    basic_run_id = None
    if nodes and not any(n["proto"] in ("http", "https", "socks4", "socks5") for n in nodes):
        # 保留 v2.2.3 的回退：这轮只跑出分享链接节点时，/all-basic.txt
        # 仍给最近一轮确实有传统代理存活的完整结果。回退在发布时算好，
        # GET 只读快照，不会在检测中途因当前轮半截结果而改变。
        row = conn.execute(
            "SELECT MAX(r.run_id) rid FROM run_results r "
            "JOIN proxies p ON p.id=r.proxy_id "
            "JOIN runs s ON s.id=r.run_id "
            "WHERE r.alive=1 AND s.phase='done' "
            "AND p.proto IN ('http','https','socks4','socks5')"
        ).fetchone()
        if row and row["rid"]:
            basic_run_id = int(row["rid"])
            basic_nodes = subscription_nodes(conn, basic_run_id)
    return {
        "nodes": nodes,
        "basic_nodes": basic_nodes,
        "basic_run_id": basic_run_id,
    }


def publish_snapshot(conn, rid):
    """单条 upsert 替换唯一快照行：读者只会看到提交前或提交后的完整一份。"""
    payload = build_snapshot_payload(conn, rid)
    now = int(time.time() * 1000)
    with DB_LOCK:
        conn.execute(
            "INSERT INTO subscription_snapshot (id, run_id, published_at, node_count, payload) "
            "VALUES (1, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
            "run_id=excluded.run_id, published_at=excluded.published_at, "
            "node_count=excluded.node_count, payload=excluded.payload",
            (rid, now, len(payload["nodes"]), json.dumps(payload, ensure_ascii=False)),
        )
        conn.commit()


def bootstrap_snapshot(conn):
    """老库升级时补第一份快照；已有快照一行都不碰。"""
    if conn.execute("SELECT 1 FROM subscription_snapshot WHERE id=1").fetchone():
        return
    rid = subscription_run_id(conn)
    payload = build_snapshot_payload(conn, rid) if rid else {
        "nodes": [], "basic_nodes": None, "basic_run_id": None,
    }
    with DB_LOCK:
        conn.execute(
            "INSERT INTO subscription_snapshot (id, run_id, published_at, node_count, payload) "
            "VALUES (1, ?, ?, ?, ?) ON CONFLICT(id) DO NOTHING",
            (rid, int(time.time() * 1000), len(payload["nodes"]),
             json.dumps(payload, ensure_ascii=False)),
        )
        conn.commit()


def load_snapshot(conn):
    """快照缺失/损坏时返回空结构，所有订阅地址仍 200，不 404/500。"""
    empty = {
        "rid": 0, "published_at": 0, "nodes": [],
        "basic_nodes": None, "basic_run_id": None,
    }
    try:
        row = conn.execute(
            "SELECT run_id, published_at, payload FROM subscription_snapshot WHERE id=1"
        ).fetchone()
        if not row:
            return empty
        data = json.loads(row["payload"])

        def usable(value):
            if not isinstance(value, list):
                return None
            out = []
            for item in value:
                if not isinstance(item, dict) or not isinstance(item.get("params"), dict):
                    continue
                if not all(k in item for k in ("proto", "server", "port", "secret")):
                    continue
                out.append(item)
            return out

        nodes = usable(data.get("nodes")) or []
        basic = usable(data.get("basic_nodes"))
        return {
            "rid": int(row["run_id"]),
            "published_at": int(row["published_at"]),
            "nodes": nodes,
            "basic_nodes": basic,
            "basic_run_id": data.get("basic_run_id"),
        }
    except Exception:
        return empty


def render_txt_lines(nodes, basic_only=False, cc=None):
    """纯函数：把快照里的节点渲染成 txt 行，不碰数据库。"""
    lines = []
    for n in nodes:
        p = n["params"] or {}
        node_cc = (p.get("cc") or "").upper()
        if cc and node_cc != cc:
            continue
        proto = n["proto"]
        if basic_only and proto not in ("http", "https", "socks4", "socks5"):
            continue
        server = n["server"]
        port = int(n["port"] or 0)
        secret = n["secret"] or ""
        name = n.get("name_hint") or ""
        if proto in ("http", "https", "socks5", "socks4"):
            user = p.get("username") or ""
            pwd = p.get("password") or ""
            auth = "%s:%s@" % (user, pwd) if user else ""
            lines.append("%s://%s%s:%d" % (proto, auth, server, port))
        elif proto == "ss":
            cred = base64.b64encode(
                ("%s:%s" % (p.get("method") or "aes-256-gcm", secret)).encode()
            ).decode()
            suffix = ("#" + urllib.parse.quote(name)) if name else ""
            lines.append("ss://%s@%s:%d%s" % (cred, server, port, suffix))
        elif proto == "vmess":
            vm = {
                "v": "2", "ps": name, "add": server, "port": str(port),
                "id": secret, "aid": str(p.get("aid") or 0),
                "net": p.get("network") or "tcp",
                "type": "none", "host": p.get("host") or "",
                "path": p.get("path") or "",
                "tls": "tls" if (p.get("security") in ("tls", "reality") or p.get("sni")) else "",
                "sni": p.get("sni") or "",
            }
            lines.append("vmess://" + base64.b64encode(
                json.dumps(vm, ensure_ascii=False).encode()
            ).decode())
        elif proto == "vless":
            q = {}
            for k in ("security", "type", "path", "host", "sni", "flow"):
                if p.get(k):
                    q[k] = p[k]
            tail = ("?" + urllib.parse.urlencode(q)) if q else ""
            suffix = ("#" + urllib.parse.quote(name)) if name else ""
            lines.append("vless://%s@%s:%d%s%s" % (secret, server, port, tail, suffix))
        elif proto == "trojan":
            q = {}
            if p.get("sni"):
                q["sni"] = p["sni"]
            tail = ("?" + urllib.parse.urlencode(q)) if q else ""
            suffix = ("#" + urllib.parse.quote(name)) if name else ""
            lines.append("trojan://%s@%s:%d%s%s" % (secret, server, port, tail, suffix))
    return lines


def fetch_source(source):
    """拉一个源的内容。返回 (source, text, ok)：失败与空内容必须分开，否则会把抖动误判成零节点。"""
    try:
        req = urllib.request.Request(source["url"], headers={"User-Agent": "proxypool/2.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            return source, resp.read().decode("utf-8", "replace"), True
    except Exception:
        return source, "", False


def fetch_sources(sources):
    """并发拉取，仅用于「清理无效源」这种低频批量操作（几十个源串行会等到天荒地老）。"""
    if not sources:
        return []
    with ThreadPoolExecutor(max_workers=min(8, len(sources))) as ex:
        return list(ex.map(fetch_source, sources))


def iter_fetched_sources(sources):
    """串行逐个拉取，供每轮 ingest 使用。

    并发拉取时所有响应体同时躺在内存里，订阅源动辄几 MB，8 路并发峰值能到几十 MB；
    串行下一个源解析完就丢弃正文，峰值只留一个。代价是总耗时变长（单源超时 30s）。
    """
    for source in sources:
        yield fetch_source(source)


def short_url(url, width=68):
    """日志里只留 host+path，太长就截断。"""
    text = re.sub(r"^https?://", "", str(url or ""))
    if len(text) <= width:
        return text
    return text[: width - 1] + "…"


def parse_source_nodes(text):
    """返回 (kind, items, failed)。items 为 (fp_or_None, node)，fp 只对订阅节点有效。

    ingest 与「清理无效源」共用这一套解析口径，避免两处判断漂移。
    """
    if detect_subscription(text):
        try:
            parsed, _skipped = parse_subscription(text)
        except Exception:
            return "sub", [], True
        items = []
        for item in parsed:
            if not isinstance(item, dict) or not item.get("server") or not item.get("port"):
                continue
            try:
                fp = node_fingerprint(item)
            except Exception:
                continue
            items.append((fp, item))
        return "sub", items, False
    items = []
    for line in (text or "").splitlines():
        item = parse_line(line)
        if item:
            items.append((None, item))
    return "list", items, False


def save_source_items(conn, sid, kind, items, now):
    """把一个源解析出的条目立刻写库，返回写进去的条数。

    去重交给唯一键（proxies 的 proto+host+port+username、nodes 的 fp），
    不再像以前那样在内存里攒一个全量 dict：200 万条代理光那个 dict 就要 1GB+。
    """
    if kind == "sub":
        rows, seen = [], set()
        for fp, item in items:
            if fp in seen:  # 同一份订阅里重复的节点，写库前先就地去掉
                continue
            seen.add(fp)
            rows.append((
                fp, item["proto"], item["server"], int(item["port"]), item.get("secret", ""),
                json.dumps(item.get("params", {}), ensure_ascii=False), item.get("name_hint", ""),
                sid, now, now,
            ))
        if rows:
            conn.executemany(
                "INSERT INTO nodes (fp, proto, server, port, secret, params, name_hint, source_id, first_seen, last_seen)"
                " VALUES (?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(fp) DO UPDATE SET last_seen=excluded.last_seen, "
                "first_seen=min(first_seen,excluded.first_seen), source_id=excluded.source_id",
                rows,
            )
        return len(rows)

    rows = [
        (item["proto"], item["host"], item["port"], item["username"], item["password"], now, now, sid)
        for _fp, item in items
    ]
    if rows:
        conn.executemany(
            "INSERT INTO proxies (proto, host, port, username, password, first_seen, last_seen, source_id) "
            "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(proto, host, port, username) "
            "DO UPDATE SET last_seen=excluded.last_seen, password=excluded.password, source_id=excluded.source_id",
            rows,
        )
    return len(rows)


def load_nodes(conn, ids=None, since=None):
    """读节点完整配置，params 解析成 dict。

    ids 给列表就按 id 取（预筛通过的那批），给 None 就按 since 取本轮入库的全部。
    按 id 分批查，避免一次 IN 几万个参数撞 SQLite 上限。
    """
    cols = "id, fp, proto, server, port, secret, params, name_hint"
    out = []

    def add(rows):
        for row in rows:
            try:
                params = json.loads(row["params"] or "{}")
            except Exception:
                params = {}
            node = dict(row)
            node["params"] = params
            out.append(node)

    if ids is None:
        add(conn.execute("SELECT %s FROM nodes WHERE last_seen >= ?" % cols, (int(since or 0),)))
        return out
    for i in range(0, len(ids), 500):
        part = list(ids[i : i + 500])
        add(conn.execute(
            "SELECT %s FROM nodes WHERE id IN (%s)" % (cols, ",".join("?" * len(part))), part))
    return out


# ---------------------------------------------------------------- 文件句柄上限
# 每个在跑的探测占 1 个 socket（=1 个 fd）。Linux 默认 soft limit 常见是 1024，
# 并发一调高就会大面积报 [Errno 24] Too many open files，看着像代理全挂，其实是进程自己开不出 fd。
FD_RESERVE = 256


def fd_soft_limit():
    """当前进程的文件句柄软上限；读不到（Windows / 受限环境）返回 0。"""
    try:
        import resource
        soft, _hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        return int(soft) if soft and soft > 0 else 0
    except Exception:
        return 0


def raise_fd_limit():
    """把软上限抬到硬上限（不需要 root，硬上限由 systemd / ulimit 决定）。

    返回 (原软上限, 现软上限, 硬上限)，读不到返回 (0, 0, 0)。
    """
    try:
        import resource
        old, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        try:
            target = int(hard)
        except (TypeError, ValueError, OverflowError):
            target = 0
        # RLIM_INFINITY 在 Linux 上是 -1，不拿它当目标值
        if target > 0 and target > old:
            try:
                resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard))
            except (ValueError, OSError):
                pass
        soft, hard2 = resource.getrlimit(resource.RLIMIT_NOFILE)
        try:
            hard2 = int(hard2)
        except (TypeError, ValueError, OverflowError):
            hard2 = 0
        return int(old), int(soft), max(0, hard2)
    except Exception:
        return 0, 0, 0


def fd_worker_cap(workers, reserve=FD_RESERVE):
    """按句柄软上限收并发，返回 (实际并发, 软上限)。

    上限读不到、或小到连预留都不够时不干预（有些容器里 RLIMIT 不可信）。
    """
    soft = fd_soft_limit()
    if soft <= reserve:
        return workers, soft
    return min(workers, max(32, soft - reserve)), soft


def run_pipeline(conn, reason="manual", stop_event=None):
    started = int(time.time() * 1000)
    cur = conn.execute(
        "INSERT INTO runs (started_at, phase, note, updated_at) VALUES (?, 'ingest', ?, ?)",
        (started, reason, started),
    )
    conn.commit()
    run_id = cur.lastrowid
    push_log("开始检测轮次 #%d（%s）" % (run_id, "手动" if reason == "manual" else "定时"))
    timeout = parse_pos_int(get_setting(conn, "timeout_ms", str(DEF_TIMEOUT_MS)), DEF_TIMEOUT_MS) / 1000.0

    def ensure_active():
        if stop_event is not None and stop_event.is_set():
            raise RunStopped("用户手动停止")

    # 心跳：节点测活一批可能跑很久，持续刷新 updated_at，
    # 免得看门狗把还在正常跑的一轮误判成「5 分钟没进展」。
    heartbeat_stop = threading.Event()

    def heartbeat():
        while not heartbeat_stop.wait(20):
            try:
                with DB_LOCK:
                    conn.execute(
                        "UPDATE runs SET updated_at=? WHERE id=? AND phase NOT IN ('done','error')",
                        (int(time.time() * 1000), run_id),
                    )
                    conn.commit()
            except Exception:
                pass

    hb = threading.Thread(target=heartbeat, daemon=True)
    hb.start()

    try:
        ensure_active()
        # --- ingest：串行逐个源拉取，拉到就解析、解析完丢正文，内存峰值只留一个源
        sources = [dict(r) for r in conn.execute(
            "SELECT id, url FROM sources WHERE enabled = 1 ORDER BY id")]
        push_log("开始拉取 %d 个源（串行，逐个下载）" % len(sources))

        node_counts = {}
        failed_sids = set()
        written_proxies = written_nodes = 0
        for idx, source in enumerate(sources, 1):
            ensure_active()
            label = "%d/%d %s" % (idx, len(sources), short_url(source["url"]))
            push_log("↓ " + label)
            t0 = time.time()
            _source, text, ok = fetch_source(source)
            sid = source["id"]
            if not ok:
                failed_sids.add(sid)
                push_log("✗ %s 拉取失败（%.1fs）" % (label, time.time() - t0), "bad")
                continue
            kind, items, parse_failed = parse_source_nodes(text)
            text = ""  # 解析完立刻丢掉正文，别让几十个订阅正文同时驻留
            if parse_failed:
                failed_sids.add(sid)
                push_log("✗ %s 解析失败（%.1fs）" % (label, time.time() - t0), "bad")
                continue
            node_counts[sid] = len(items)
            conn.execute("UPDATE sources SET kind=? WHERE id=?", (kind, sid))
            # 这个源解析完立刻入库并提交，内存里只留一个源的量
            written = save_source_items(conn, sid, kind, items, int(time.time() * 1000))
            conn.commit()
            if kind == "sub":
                written_nodes += written
            else:
                written_proxies += written
            items = []
            push_log(
                "✓ %s %s %d 条 %.1fs" % (label, "订阅" if kind == "sub" else "列表", written, time.time() - t0),
                "ok" if written else "warn",
            )
        ensure_active()
        # 本轮真正入库的条数（跨源去重后的库内真实值，读一次索引范围就够）
        db_proxies = conn.execute(
            "SELECT COUNT(*) c FROM proxies WHERE last_seen >= ?", (started,)).fetchone()["c"]
        db_nodes = conn.execute(
            "SELECT COUNT(*) c FROM nodes WHERE last_seen >= ?", (started,)).fetchone()["c"]
        push_log("拉取完成：普通代理 %d 个（写入 %d）· 订阅节点 %d 个（写入 %d）" % (
            db_proxies, written_proxies, db_nodes, written_nodes))
        ensure_active()
        # 零节点自动源：连续 2 轮没解析出任何节点就彻底删掉，别占着库
        try:
            purge_zero_node_sources(conn, node_counts, failed_sids)
        except Exception as exc:
            sys.stderr.write("[purge] 零节点源清理失败：%s\n" % exc)
        ensure_active()

        # --- TCP 预筛：先只读轻量字段（id/proto/server/port），筛完再取通过节点的完整配置。
        # 60 万节点如果全量 dict 驻留内存要 400MB+，没必要为筛不中的节点付这个钱。
        pre_total = 0
        pre_skipped = 0
        pre_ms = 0
        pre_stats = {}
        node_items = []
        precheck_on = bool(db_nodes) and get_setting(conn, "precheck_enabled", "1") != "0"
        if precheck_on:
            ensure_active()
            pre_workers = parse_pos_int(
                get_setting(conn, "precheck_workers", str(DEF_PRECHECK_WORKERS)),
                DEF_PRECHECK_WORKERS,
            )
            pre_workers_cfg = pre_workers
            pre_workers, _fd = fd_worker_cap(pre_workers)
            if pre_workers < pre_workers_cfg:
                push_log(
                    "预筛并发 %d 超过系统文件句柄上限 %d，本次按 %d 跑"
                    % (pre_workers_cfg, _fd, pre_workers),
                    "warn",
                )
            light = [
                (row["id"], row["proto"], row["server"], row["port"])
                for row in conn.execute(
                    "SELECT id, proto, server, port FROM nodes WHERE last_seen >= ?", (started,))
            ]
            pre_total = len(light)
            probes = [{"proto": p, "server": s, "port": port} for _nid, p, s, port in light]
            pre_t0 = time.time()

            def pre_note(done, total):
                push_log("TCP 预筛 %d/%d · %.0fs" % (done, total, time.time() - pre_t0))

            try:
                flags = tcp_precheck(probes, timeout=max(0.3, min(1.2, timeout)),
                                     workers=pre_workers, stop_event=stop_event,
                                     stats=pre_stats, progress=pre_note)
            except StopRequested:
                raise
            except Exception as exc:
                # 预筛本身出错不能让整轮检测失败：全部放行，交给内核判断
                sys.stderr.write("[precheck] 预筛异常，全部放行：%s\n" % exc)
                flags = [True] * len(probes)
            keep_ids = [nid for (nid, _p, _s, _port), ok in zip(light, flags) if ok]
            pre_skipped = pre_total - len(keep_ids)
            pre_ms = int((time.time() - pre_t0) * 1000)
            del light, probes, flags
            node_items = load_nodes(conn, keep_ids)
            del keep_ids
            ensure_active()
        elif db_nodes:
            node_items = load_nodes(conn, since=started)  # 关闭预筛：整轮节点都测

        # --- TCP 预筛收尾：写统计、写日志
        if precheck_on:
            set_setting(conn, "last_precheck", json.dumps({
                "ts": int(time.time() * 1000), "total": pre_total,
                "passed": len(node_items), "skipped": pre_skipped, "ms": pre_ms,
                "untested": pre_stats.get("untested", 0),
            }, ensure_ascii=False))
        if pre_total:
            extra = ""
            if pre_stats.get("untested"):
                # 预算跑完还有没测到的：如实说出来，别让人以为剩下的是「连不上」
                extra = " · 预算用尽未测 %d" % pre_stats["untested"]
            push_log("TCP 预筛：%d 通过 / %d 跳过%s · %.1fs" % (
                len(node_items), pre_skipped, extra, pre_ms / 1000.0))

        # 只把待测 id 留在内存里（array 每个 8 字节，200 万条约 16MB），字段到每批再查。
        # 老写法 fetchall 200 万行 Row，光这一份就 1GB，测活还没开始内存就满了。
        sel_ids = array("q")
        for r in conn.execute(
            "SELECT id, fail_streak FROM proxies WHERE last_seen >= ? ORDER BY id", (started,)
        ):
            if should_check(r, run_id):
                sel_ids.append(r["id"])
        conn.execute(
            "UPDATE runs SET phase='check', total=?, updated_at=? WHERE id=?",
            (len(sel_ids) + len(node_items), int(time.time() * 1000), run_id),
        )
        conn.commit()
        # 每轮只读一次：并发、批大小都是「最小 1、不设上限」；超过系统句柄上限时按上限收敛
        workers_cfg = parse_pos_int(get_setting(conn, "check_workers", str(DEF_WORKERS)), DEF_WORKERS)
        workers, fd_soft = fd_worker_cap(workers_cfg)
        if workers < workers_cfg:
            push_log(
                "并发 %d 超过系统文件句柄上限 %d（预留 %d），本轮按 %d 跑；调高 LimitNOFILE 可放开"
                % (workers_cfg, fd_soft, FD_RESERVE, workers),
                "warn",
            )
        batch_size = parse_pos_int(get_setting(conn, "check_batch", str(DEF_BATCH)), DEF_BATCH)
        push_log("开始检测：普通代理 %d 个 · 订阅节点 %d 个 · 并发 %d%s" % (
            len(sel_ids), len(node_items), workers,
            (" · 句柄上限 %d" % fd_soft) if fd_soft else ""))

        # --- check（分批并发）
        alive = checked = 0
        pending_geo, last_geo_at = [], 0.0
        log_at = [0.0, 0.0]
        fd_err = [0]

        def on_probe(proxy, res):
            """每出一条检测结果就写日志，但限流：存活 0.7 秒一条，失败 3 秒留一条样例。

            免费池里大半是死号，失败不采样的话日志会被 ✗ 刷满，看不到有效信息。
            """
            alive = bool(res.get("alive"))
            if not alive and "too many open files" in str(res.get("error") or "").lower():
                fd_err[0] += 1
                if fd_err[0] == 1:
                    push_log(
                        "文件句柄耗尽（Errno 24）：本轮结果会失真，调低并发或调高 systemd 的 LimitNOFILE",
                        "bad",
                    )
            slot = 0 if alive else 1
            now_ts = time.time()
            if now_ts - log_at[slot] < (0.7 if alive else 3.0):
                return
            log_at[slot] = now_ts
            addr = "%s:%s" % (proxy["host"], proxy["port"])
            if alive:
                tail = (" · " + res["exit_ip"]) if res.get("exit_ip") else ""
                push_log("✓ %s %dms%s" % (addr, int(res.get("latency_ms") or 0), tail), "ok")
            else:
                push_log("✗ %s %s" % (addr, human_error(res.get("error"))), "bad")

        for i in range(0, len(sel_ids), batch_size):
            ensure_active()
            part = sel_ids[i : i + batch_size]
            batch = [dict(r) for r in conn.execute(
                "SELECT id, proto, host, port, username, password FROM proxies WHERE id IN (%s) ORDER BY id"
                % ",".join("?" * len(part)), list(part),
            )]
            results = check_proxies_batch(
                batch, timeout, workers=workers, stop_event=stop_event, on_result=on_probe
            )

            now = int(time.time() * 1000)
            out = []
            ok_ids, bad_ids = [], []
            for p in batch:
                res = results.get(p["id"]) or {"alive": False, "latency_ms": 0, "exit_ip": None, "error": "timeout"}
                out.append((run_id, p["id"], 1 if res["alive"] else 0, res["latency_ms"], res["exit_ip"], res["error"], now))
                (ok_ids if res["alive"] else bad_ids).append(p["id"])
            conn.executemany(
                "INSERT OR REPLACE INTO run_results (run_id, proxy_id, alive, latency_ms, exit_ip, error, checked_at) "
                "VALUES (?,?,?,?,?,?,?)",
                out,
            )
            for ids, expr in ((ok_ids, "0"), (bad_ids, "fail_streak+1")):
                for j in range(0, len(ids), 500):
                    part = ids[j : j + 500]
                    conn.execute(
                        "UPDATE proxies SET fail_streak=%s WHERE id IN (%s)" % (expr, ",".join("?" * len(part))),
                        part,
                    )
            checked += len(batch)
            alive += len(ok_ids)
            conn.execute(
                "UPDATE runs SET checked=?, alive=?, updated_at=? WHERE id=?", (checked, alive, now, run_id)
            )
            conn.commit()
            # 每批小结一行：批次很大时日志里也能看出「还在动、存活多少」
            lats = [x[3] for x in out if x[2]]
            push_log(
                "本批 %d 个：存活 %d · 平均 %s · 进度 %d/%d"
                % (
                    len(batch), len(ok_ids),
                    ("%dms" % (sum(lats) / len(lats))) if lats else "—",
                    checked, len(sel_ids) + len(node_items),
                ),
                "ok" if ok_ids else "warn",
            )
            ensure_active()

            # 边测边解析归属地：累积本批存活 IP，最多每 3 秒查一次（ip-api 免费限 45 次/分钟，
            # 批次跑得快时不能每批都发请求），命中 ip_geo 缓存的不会发网络请求。
            # 不这么做的话仪表盘要等整轮跑完（geo 阶段）才有地区，中途只能看到一片空白。
            if ok_ids:
                pending_geo.extend((results.get(pid) or {}).get("exit_ip") for pid in ok_ids)
            if pending_geo and time.time() - last_geo_at >= 3.0:
                batch_ips = [ip for ip in dict.fromkeys(pending_geo) if ip][:100]  # ip-api batch 上限 100
                pending_geo = []
                last_geo_at = time.time()
                if batch_ips:
                    try:
                        geo_lookup(batch_ips, conn)
                    except Exception as exc:
                        sys.stderr.write("[geo] 增量解析 %d 个 IP 失败：%s\n" % (len(batch_ips), exc))
        # --- 全类型节点：mihomo 批量测活，边测边写结果与进度
        if node_items:
            ensure_active()
            node_now = int(time.time() * 1000)
            conn.execute(
                "UPDATE runs SET phase='node', updated_at=? WHERE id=?", (node_now, run_id)
            )
            conn.commit()
            push_log("开始内核测活：%d 个订阅节点" % len(node_items))

            alive_base = alive
            node_alive = 0
            node_checked = 0

            node_by_id = {n["id"]: n for n in node_items}
            node_log_at = [0.0]

            def save_node_chunk(node_ids, chunk_results):
                nonlocal node_alive, node_checked
                if stop_event is not None and stop_event.is_set():
                    return
                now = int(time.time() * 1000)
                out = []
                for nid, res in zip(node_ids, chunk_results):
                    if nid not in node_by_id:
                        continue
                    res = res or {}
                    is_alive = 1 if res.get("alive") else 0
                    out.append((
                        run_id, nid, is_alive, int(res.get("latency_ms") or 0),
                        res.get("exit_ip"), str(res.get("error") or "")[:200], now,
                    ))
                    node_alive += is_alive
                if not out:
                    return
                conn.executemany(
                    "INSERT OR REPLACE INTO node_results "
                    "(run_id, node_id, alive, latency_ms, exit_ip, error, checked_at) "
                    "VALUES (?,?,?,?,?,?,?)", out,
                )
                node_checked += len(out)
                conn.execute(
                    "UPDATE runs SET checked=?, alive=?, phase='node-geo', updated_at=? "
                    "WHERE id=? AND phase NOT IN ('done','error')",
                    (checked + node_checked, alive_base + node_alive, now, run_id),
                )
                conn.commit()
                # 内核测活一块一块出结果，限流到约 1 条/1.5 秒
                if time.time() - node_log_at[0] >= 1.5:
                    node_log_at[0] = time.time()
                    push_log(
                        "内核测活 %d/%d · 存活 %d"
                        % (node_checked, len(node_items), node_alive),
                        "ok" if node_alive else "warn",
                    )

            try:
                node_workers = workers
                node_batch = parse_pos_int(get_setting(conn, "node_batch", "32"), 32)
                probe_nodes(node_items, timeout=timeout, workers=node_workers, batch=node_batch,
                            stop_event=stop_event, progress=save_node_chunk)
            except StopRequested:
                raise
            except Exception as exc:
                sys.stderr.write("[node] 测活异常：%s\n" % exc)
                node_alive = 0
                node_checked = 0
                save_node_chunk([n["id"] for n in node_items], [
                    {"alive": False, "latency_ms": 0, "exit_ip": None,
                     "error": ("测活异常：%s" % exc)[:200]}
                    for _ in node_items
                ])
            ensure_active()
            checked += len(node_items)
            alive = alive_base + node_alive
            conn.execute(
                "UPDATE runs SET checked=?, alive=?, phase='node-geo', updated_at=? "
                    "WHERE id=? AND phase NOT IN ('done','error')",
                (checked, alive, int(time.time() * 1000), run_id),
            )
            conn.commit()
            ensure_active()

        conn.execute(
            "UPDATE runs SET checked=?, alive=?, phase='geo', updated_at=? WHERE id=?",
            (checked, alive, int(time.time() * 1000), run_id),
        )
        conn.commit()

        # --- geo：普通代理和全类型节点都用同一份归属地缓存
        ips = [
            r["exit_ip"]
            for r in conn.execute(
                "SELECT exit_ip FROM run_results WHERE run_id=? AND alive=1 AND exit_ip IS NOT NULL "
                "UNION SELECT exit_ip FROM node_results WHERE run_id=? AND alive=1 AND exit_ip IS NOT NULL",
                (run_id, run_id),
            )
        ]
        ensure_active()
        if ips:
            push_log("解析 %d 个出口 IP 的归属地" % len(ips))
        geo_lookup(ips, conn)
        conn.execute(
            "UPDATE runs SET phase='finalize', updated_at=? WHERE id=?", (int(time.time() * 1000), run_id)
        )
        conn.commit()

        # --- finalize
        ensure_active()
        try:
            write_summary(conn, run_id)
        except Exception as exc:
            # 汇总只是给界面看的缓存，写失败不该把整轮检测判死（原始结果都在 run_results）
            sys.stderr.write("[finalize] 汇总写入失败：%s（检测结果不受影响）\n" % exc)
        done_at = int(time.time() * 1000)
        conn.execute(
            "UPDATE runs SET phase='done', finished_at=?, updated_at=? WHERE id=?",
            (done_at, done_at, run_id),
        )
        set_setting(conn, "last_finish_ts", str(done_at))
        # 订阅快照：只有真正跑完的轮次才发布；0 存活也照实发布空快照。
        # 发布失败保留上一份，不让一轮汇总异常把订阅打空。
        try:
            publish_snapshot(conn, run_id)
        except Exception as exc:
            sys.stderr.write("[snapshot] 发布失败，保留上一份快照：%s\n" % exc)
        # 淘汰自动源：只做状态变更，失败也不影响本轮检测结果
        try:
            prune_stale_sources(conn, run_id)
        except Exception as exc:
            sys.stderr.write("[prune] 自动源淘汰失败：%s\n" % exc)
        cleanup_all(conn, allow_vacuum=False)
        push_log("本轮完成：存活 %d / 检测 %d · 用时 %s" % (
            alive, checked, _fmt_duration(done_at - started)), "ok")
        return run_id
    except Exception as exc:
        failed_at = int(time.time() * 1000)
        conn.execute(
            "UPDATE runs SET phase='error', finished_at=?, updated_at=?, note=? WHERE id=?",
            (failed_at, failed_at, str(exc)[:200], run_id),
        )
        set_setting(conn, "last_finish_ts", str(failed_at))
        cleanup_all(conn, allow_vacuum=False)
        push_log("本轮中止：%s" % human_error(str(exc)[:160]), "bad")
        return run_id
    finally:
        heartbeat_stop.set()
        hb.join(timeout=1)


def cleanup_all(conn, allow_vacuum=True):
    """统一清理入口：历史轮次 / 过期代理与归属地 / 登录失败记录 / 每周 VACUUM。

    runs 保留最近 10 条（error 也算历史，照样留），多出来的连行本体带
    run_results / run_summary 一起删；分批循环而不是 LIMIT 100 OFFSET，
    老写法在历史超过 100 条后就永远清不干净。
    allow_vacuum=False 用于活跃 run 的收尾路径——VACUUM 会独占库，
    正在跑的线程不碰；调度轮询时才按 RUN_LOCK 判断是否做。
    """
    try:
        # 历史轮次：保留最近 10 条，分批删到空
        while True:
            ids = [
                r["id"]
                for r in conn.execute(
                    "SELECT id FROM runs WHERE id NOT IN "
                    "(SELECT id FROM runs ORDER BY id DESC LIMIT 10) LIMIT 200"
                ).fetchall()
            ]
            if not ids:
                break
            marks = ",".join("?" * len(ids))
            conn.execute("DELETE FROM run_results WHERE run_id IN (%s)" % marks, ids)
            conn.execute("DELETE FROM node_results WHERE run_id IN (%s)" % marks, ids)
            conn.execute("DELETE FROM run_summary WHERE run_id IN (%s)" % marks, ids)
            conn.execute("DELETE FROM runs WHERE id IN (%s)" % marks, ids)
            conn.commit()

        # 代理 / 归属地：30 天未更新的删掉，分批
        cutoff_30d = int(time.time() * 1000) - 30 * 24 * 3600 * 1000
        for sql in (
            "DELETE FROM proxies WHERE id IN (SELECT id FROM proxies WHERE last_seen < ? LIMIT 200)",
            "DELETE FROM ip_geo WHERE ip IN (SELECT ip FROM ip_geo WHERE updated_at < ? LIMIT 200)",
        ):
            while True:
                cur = conn.execute(sql, (cutoff_30d,))
                conn.commit()
                if cur.rowcount <= 0:
                    break

        # 登录失败记录：按分钟桶保留 24 小时
        conn.execute("DELETE FROM login_attempts WHERE bucket < ?", (int(time.time() // 60) - 1440,))
        # 搜集日志：UI 只看最新一条，30 天之前的历史没有保留价值
        conn.execute("DELETE FROM discover_log WHERE started_at < ?", (cutoff_30d,))
        conn.commit()

        # VACUUM 每周一次；活跃 run 期间（RUN_LOCK 被占）一律跳过
        if allow_vacuum and not RUN_LOCK.locked():
            now_ms = int(time.time() * 1000)
            last_vac = get_setting(conn, "last_vacuum_at", "")
            try:
                due = not last_vac or now_ms - int(last_vac) >= 7 * 24 * 3600 * 1000
            except (TypeError, ValueError):
                due = True
            if due:
                conn.execute("VACUUM")
                set_setting(conn, "last_vacuum_at", str(now_ms))
    except Exception as exc:
        # 清理是后台维护，失败不该把一轮正常检测判死
        sys.stderr.write("[cleanup] 清理失败：%s\n" % exc)


def stale_after_ms(conn):
    """一轮多久没推进就算死了：按「一批最长耗时」估，留 3 倍余量再加 2 分钟。"""
    workers = parse_pos_int(get_setting(conn, "check_workers", str(DEF_WORKERS)), DEF_WORKERS)
    batch = parse_pos_int(get_setting(conn, "check_batch", str(DEF_BATCH)), DEF_BATCH)
    timeout_ms = parse_pos_int(get_setting(conn, "timeout_ms", str(DEF_TIMEOUT_MS)), DEF_TIMEOUT_MS)
    return int(max(300_000, batch / workers * timeout_ms * 3 + 120_000))


def close_run(conn, run_id, note):
    now = int(time.time() * 1000)
    conn.execute(
        "UPDATE runs SET phase='error', finished_at=?, updated_at=?, note=? "
        "WHERE id=? AND phase NOT IN ('done','error')",
        (now, now, note, run_id),
    )
    conn.commit()


def close_orphan_runs(conn, reason="服务重启，上轮中断"):
    """进程重启后，上一轮停在非终态就再没人收尾，界面会永远显示「进行中」。启动时统一关掉。"""
    rows = conn.execute("SELECT id FROM runs WHERE phase NOT IN ('done','error')").fetchall()
    for row in rows:
        close_run(conn, row["id"], reason)
    return len(rows)


def repair_failed_finalize(conn):
    """补收「检测跑完了、只是汇总那一步写失败」的轮次。

    老版本按 country 一起分组，同名国家代码出现两种写法时 INSERT 撞 UNIQUE，
    整轮被标成 error，其实 run_results 是完整的。启动时重写汇总并改回 done，
    免得用户白跑一轮、页面还显示「上一轮中断」。
    """
    rows = conn.execute(
        "SELECT id FROM runs WHERE phase='error' AND note LIKE '%UNIQUE constraint failed: run_summary%' "
        "ORDER BY id DESC LIMIT 5"
    ).fetchall()
    fixed = 0
    for row in rows:
        rid = row["id"]
        if not conn.execute("SELECT 1 FROM run_results WHERE run_id=? LIMIT 1", (rid,)).fetchone():
            continue
        try:
            write_summary(conn, rid)
        except Exception as exc:
            sys.stderr.write("[repair] 第 %d 轮补汇总失败：%s\n" % (rid, exc))
            continue
        now = int(time.time() * 1000)
        conn.execute(
            "UPDATE runs SET phase='done', finished_at=COALESCE(finished_at, ?), updated_at=?, note=NULL WHERE id=?",
            (now, now, rid),
        )
        conn.commit()
        fixed += 1
    return fixed


def reap_stale_run(conn):
    """读状态时顺手判心跳：停了很久的一轮直接收尾，返回是否收尾过。"""
    row = conn.execute(
        "SELECT * FROM runs WHERE phase NOT IN ('done','error') ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if not row:
        return False
    last = row["updated_at"] or row["started_at"]
    idle = int(time.time() * 1000) - last
    if idle > stale_after_ms(conn):
        # 判中断要连后台一起停：只改数据库，worker 会继续跑并占着锁
        ev = RUNNING.get("stop")
        if ev is not None and RUN_LOCK.locked():
            ev.set()
            stop_current_probe()
        close_run(conn, row["id"], "已 %d 分钟没有进展，判定中断" % max(1, idle // 60000))
        set_setting(conn, "last_finish_ts", str(int(time.time() * 1000)))
        return True
    return False


def start_run_async(conn, reason="manual"):
    # 先抢锁再起线程：否则连点两下会排队跑两轮
    if not RUN_LOCK.acquire(blocking=False):
        return False

    stop_event = threading.Event()
    RUNNING["stop"] = stop_event

    def worker():
        try:
            run_pipeline(conn, reason, stop_event)
        finally:
            if RUNNING.get("stop") is stop_event:
                RUNNING["stop"] = None
            RUNNING["thread"] = None
            RUN_LOCK.release()

    RUNNING["thread"] = threading.Thread(target=worker, daemon=True)
    RUNNING["thread"].start()
    return True


# ---------------------------------------------------------------- GitHub 自动搜集
DISCOVER_LOCK = threading.Lock()
CLEANUP_LOCK = threading.Lock()
DISCOVER_PER_PAGE = 20
DISCOVER_MAX_REPOS = 30
# 搜索走 api.github.com 计入匿名 10 次/分钟，7 秒间隔时任意 60s 窗口最多 9 次，留 1 次余量
DISCOVER_SEARCH_SLEEP = 7.0
# README 走 raw.githubusercontent.com 不吃搜索配额，保持原速
DISCOVER_README_SLEEP = 1.5
# 抓 http(s) URL：中文/README 里常见用反引号、尖括号、中文标点包住，这里一起截断
_URL_RE = re.compile(r"https?://[^\s<>\"'`，。；、）)\]}]+")
# 抓链接时先把明显不是订阅的站点/文件挡掉：文档站、API 说明、游戏官网、订阅管理 SaaS 等
# 都是 GitHub README 里最常混进来的噪声，集中在这里列，不散落到后面的判断里
_BAD_URL_RE = re.compile(
    r"(github\.com|shields\.io|badge|travis-ci|codecov|readthedocs|gitbook"
    r"|node_modules/|\.github/|/(package|tsconfig|manifest|composer)\.json(\?|$)"
    r"|\.(png|jpe?g|gif|svg|webp)(\?|$)"
    r"|/(?:llms|openapi|swagger)\.(?:txt|json|ya?ml)(\?|$)"
    r"|/submissions?(?:[/?]|$)|/subscriptions?(?:[/?]|$)"
    r"|/(?:docs?|specs?|api-docs|swagger-ui)(?:[/?]|$)"
    r"|clashofclans|clashroyale|substack|submanager|subrouter|subthaedit"
    r"|apps\.apple\.com|zoho\.com|haproxy|nps\.gov|filezilla-project|appsecco"
    r"|whatthecommit|architecture\.txt|filexfer-\d+\.txt)",
    re.I,
)
# 关键词只作强提示行的兜底，必须带词边界；裸 sub/proxy/free/pool 会命中 substack / haproxy 之类
_HINT_RE = re.compile(
    r"(\b(?:subscribe|subscription|clash(?:-meta)?|v2ray|vless|vmess|ss2022|ssr?|trojan"
    r"|sing[- ]?box|shadowrocket|stash|hysteria2?|tuic|anytls|snell|singbox"
    r"|proxy|pool|free|config)\b"
    r"|订阅|节点|代理|机场|分享链接|all\.txt|data\.txt)",
    re.I,
)
# 只识别 http(s) 链接——裸分享链接（hysteria2:// 等）不能当源去拉取
# 形态判断只认 URL 本身：.txt/.json/.yaml 单独出现（llms.txt / openapi.json）不再算订阅
_SHAPE_RE = re.compile(
    r"((?:^|[/ .-])sub\."
    r"|/(?:sub|subscribe|subscription|clash|v2ray|vmess|vless|trojan|ss2022|ssr?|ss"
    r"|sing-box|shadowrocket|stash|hysteria2?|tuic|anytls|snell)(?:[/?#]|$)"
    r"|/api/v1/profile(?:[/?#]|$)"
    r"|/(?:all|data|nodes?|proxies?|proxy)[-_.]?\w*\.(?:txt|ya?ml|json|conf)(?:\?|$)"
    r"|/[^/?]*?(?:sub|clash|v2ray|vmess|vless|trojan|hysteria|tuic|ss|node|proxy)"
    r"[^/?]*\.(?:txt|ya?ml|json|conf)(?:\?|$))",
    re.I,
)
_STRONG_LINE_RE = re.compile(
    r"(订阅地址|订阅链接|节点链接|节点订阅|机场订阅|一键订阅|配置链接|导入链接"
    r"|sing-box\s*订阅|shadowrocket\s*订阅|stash\s*订阅|hysteria2?\s*订阅|tuic\s*订阅"
    r"|sub\s*url|subscribe\s*url|subscription\s*link|sub\s*link)",
    re.I,
)


def extract_links(text):
    """从 README 文本里提取像订阅 / 代理池的链接。只做文本规则，不探活。

    先挡显式噪声，再看 URL 自身形态；形态不足时只认「订阅地址：...」这类强提示行，
    避免整行出现一个「订阅」就把旁边的 llms.txt / openapi.yaml 一起收进来。
    """
    out = []
    for line in (text or "").splitlines():
        for u in _URL_RE.findall(line):
            u = u.strip().rstrip(".,;:!?)]}>")
            if not u.startswith(("http://", "https://")) or _BAD_URL_RE.search(u):
                continue
            if _SHAPE_RE.search(u):
                out.append(u)
            elif _STRONG_LINE_RE.search(line) and _HINT_RE.search(line):
                out.append(u)
    return list(dict.fromkeys(out))


def discover_due(conn, now=None):
    """到点且今天没跑过才 True。传 now 方便离线单测。"""
    if not discover_enabled(conn):
        return False
    n = now or datetime.now()
    today, hhmm = n.strftime("%Y-%m-%d"), n.strftime("%H:%M")
    if get_setting(conn, "last_discover_day", "") == today:
        return False
    return hhmm >= discover_time(conn)


def _discover_http(url, timeout=15):
    req = urllib.request.Request(url, headers={
        "User-Agent": "proxypool/2.0",
        "Accept": "application/vnd.github+json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(), resp.headers


def discover_once(conn):
    """匿名搜索 GitHub 仓库，读 README 提取候选链接。返回 (links, status, note)。"""
    repos, note, status = [], [], "ok"
    note.append("仅搜近 3 天有 push 的仓库")
    queries = discover_queries(conn)
    # 搜索慢（避开匿名限流），README 快（不吃配额）；两段时间预算分开，互不挤占
    started = time.time()
    search_deadline = started + len(queries) * DISCOVER_SEARCH_SLEEP + 60
    # 只收近 3 天还有 push 的仓库：老仓库 README 里的订阅链接基本已经失效
    since = (datetime.now(timezone.utc).date() - timedelta(days=3)).isoformat()
    for q in queries:
        if time.time() > search_deadline:
            status = "timeout"
            break
        # 用户自定义关键词若已带 pushed: 就尊重原写法，否则统一加上时间限制
        search_q = q if "pushed:" in q else "%s pushed:>=%s" % (q, since)
        api = ("https://api.github.com/search/repositories?q=%s&sort=stars&order=desc&per_page=%d"
               % (urllib.parse.quote(search_q), DISCOVER_PER_PAGE))
        try:
            raw, headers = _discover_http(api, timeout=10)
            if headers.get("X-RateLimit-Remaining") == "0":
                status = "rate_limited"
                break
            data = json.loads(raw.decode("utf-8", "replace"))
            for item in data.get("items", []):
                full = item.get("full_name") or ""
                if full and item.get("default_branch"):
                    repos.append((full, item["default_branch"], item.get("stargazers_count") or 0))
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429):
                status = "rate_limited"
                note.append("GitHub 限流 %d，本轮只处理已搜到的仓库" % exc.code)
                break
            note.append("搜索失败 %s：%s" % (q, exc.code))
        except Exception as exc:
            note.append("搜索失败 %s：%s" % (q, str(exc)[:80]))
        time.sleep(DISCOVER_SEARCH_SLEEP)

    # 去重后按 stars 取前 N 个；stars 高的仓库 README 质量更稳
    uniq = {}
    for full, branch, stars in repos:
        if full not in uniq or stars > uniq[full][1]:
            uniq[full] = (branch, stars)
    ranked = sorted(uniq.items(), key=lambda kv: kv[1][1], reverse=True)[:DISCOVER_MAX_REPOS]

    links = []
    readme_deadline = time.time() + 90
    for full, (branch, _stars) in ranked:
        if time.time() > readme_deadline:
            status = "timeout"
            break
        raw_url = "https://raw.githubusercontent.com/%s/%s/README.md" % (full, branch)
        try:
            raw, _ = _discover_http(raw_url, timeout=10)
            links.extend(extract_links(raw.decode("utf-8", "replace")))
        except Exception:
            # 单个仓库 README 拿不到很常见（无 README / 大小写不同），不影响整轮
            pass
        time.sleep(DISCOVER_README_SLEEP)
    return list(dict.fromkeys(links)), status, "；".join(note)[:500]


def discover_pipeline(conn):
    """搜集一次并写库。返回 (found, added, status, note)。"""
    started = int(time.time() * 1000)
    log_id = conn.execute(
        "INSERT INTO discover_log (started_at, status) VALUES (?, 'running')", (started,)
    ).lastrowid
    conn.commit()
    links, status, note = [], "error", ""
    try:
        links, status, note = discover_once(conn)
        cap = discover_daily_cap(conn)
        blacklist = {r["url"] for r in conn.execute("SELECT url FROM source_blacklist")}
        added = 0
        for url in links:
            if added >= cap:
                break
            if url in blacklist:
                continue
            cur = conn.execute(
                "INSERT OR IGNORE INTO sources (url, enabled, created_at, origin, discovered_at, status) "
                "VALUES (?,1,?,'discover',?,'active')",
                (url, started, started),
            )
            added += cur.rowcount
        conn.execute(
            "UPDATE discover_log SET finished_at=?, found=?, added=?, status=?, note=? WHERE id=?",
            (int(time.time() * 1000), len(links), added, status, note, log_id),
        )
        conn.commit()
        return len(links), added, status, note
    except Exception as exc:
        msg = "[discover] 搜集失败：%s" % exc
        sys.stderr.write(msg + "\n")
        conn.execute(
            "UPDATE discover_log SET finished_at=?, status='error', note=? WHERE id=?",
            (int(time.time() * 1000), msg[:500], log_id),
        )
        conn.commit()
        return 0, 0, "error", msg[:500]


def start_discover_async(conn):
    if not DISCOVER_LOCK.acquire(blocking=False):
        return False

    def worker():
        try:
            discover_pipeline(conn)
        finally:
            DISCOVER_LOCK.release()

    threading.Thread(target=worker, daemon=True).start()
    return True


def purge_zero_node_sources(conn, node_counts, failed_sids, immediate=False):
    """连续 2 轮解析不出节点的自动源直接删掉，不只是停用。

    只动 origin='discover'：手动添加的源由用户自己掌控。拉取失败和解析异常不算
    「零节点」，避免网络抖动把好源误删。库表之间没有外键级联，节点/代理必须显式删。
    """
    rows = conn.execute(
        "SELECT id, url FROM sources WHERE origin='discover' AND status='active'"
    ).fetchall()
    now = int(time.time() * 1000)
    removed = []
    for row in rows:
        sid = row["id"]
        if sid in failed_sids:
            continue
        key = "zero_streak:%d" % sid
        if node_counts.get(sid, 0) > 0:
            if get_setting(conn, key, "0") != "0":
                set_setting(conn, key, "0")
            continue
        try:
            streak = int(get_setting(conn, key, "0"))
        except (TypeError, ValueError):
            streak = 0
        streak += 1
        if not immediate and streak < 2:
            set_setting(conn, key, str(streak))
            continue
        conn.execute(
            "INSERT OR IGNORE INTO source_blacklist (url, created_at, reason) VALUES (?,?,?)",
            (row["url"], now, "连续 2 次解析无有效节点"),
        )
        conn.execute("DELETE FROM nodes WHERE source_id=?", (sid,))
        conn.execute("DELETE FROM proxies WHERE source_id=?", (sid,))
        conn.execute("DELETE FROM sources WHERE id=?", (sid,))
        conn.execute("DELETE FROM settings WHERE k=?", (key,))
        removed.append(row["url"])
    if removed:
        conn.execute(
            "INSERT INTO discover_log (started_at, finished_at, pruned, status, note) "
            "VALUES (?,?,?, 'ok', ?)",
            (now, now, len(removed), "删除 %d 个零节点自动源" % len(removed)),
        )
    conn.commit()
    return len(removed)


def cleanup_invalid_sources(conn):
    """「清理无效源」按钮：现拉一遍自动源，0 节点的立刻删，结果写 settings 供 UI 展示。"""
    if not CLEANUP_LOCK.acquire(blocking=False):
        return False

    def worker():
        try:
            rows = [dict(r) for r in conn.execute(
                "SELECT id, url FROM sources WHERE origin='discover' AND enabled=1 ORDER BY id")]
            counts, failed = {}, set()
            for source, text, ok in fetch_sources(rows):
                sid = source["id"]
                if not ok:
                    failed.add(sid)
                    continue
                _kind, items, parse_failed = parse_source_nodes(text)
                if parse_failed:
                    failed.add(sid)
                    continue
                counts[sid] = len(items)
            removed = purge_zero_node_sources(conn, counts, failed, immediate=True)
            set_setting(conn, "last_cleanup_invalid", json.dumps({
                "checked": len(rows), "removed": removed, "at": int(time.time() * 1000),
            }, ensure_ascii=False))
        except Exception as exc:
            sys.stderr.write("[cleanup-invalid] 清理失败：%s\n" % exc)
            set_setting(conn, "last_cleanup_invalid", json.dumps({
                "checked": 0, "removed": 0, "error": str(exc)[:200],
                "at": int(time.time() * 1000),
            }, ensure_ascii=False))
        finally:
            CLEANUP_LOCK.release()

    threading.Thread(target=worker, daemon=True).start()
    return True


def prune_stale_sources(conn, run_id):
    """每轮检测收尾后：回写各源最近存活时间，淘汰连续 N 天颗粒无收的自动源。

    淘汰只改状态不删行——界面「已淘汰」列表还能看到并「复用」。
    """
    now = int(time.time() * 1000)
    # 本轮有存活结果的源（节点靠 nodes.source_id，普通代理靠 proxies.source_id）
    conn.execute(
        "UPDATE sources SET last_alive_at=? WHERE id IN ("
        "SELECT n.source_id FROM node_results r JOIN nodes n ON n.id=r.node_id "
        "WHERE r.run_id=? AND r.alive=1 AND n.source_id>0 "
        "UNION "
        "SELECT p.source_id FROM run_results r JOIN proxies p ON p.id=r.proxy_id "
        "WHERE r.run_id=? AND r.alive=1 AND p.source_id>0)",
        (now, run_id, run_id),
    )
    cutoff = now - discover_stale_days(conn) * 24 * 3600 * 1000
    rows = conn.execute(
        "SELECT id, url FROM sources WHERE origin='discover' AND status='active' "
        "AND COALESCE(last_alive_at, discovered_at, created_at) < ?",
        (cutoff,),
    ).fetchall()
    for row in rows:
        conn.execute("UPDATE sources SET status='pruned', enabled=0 WHERE id=?", (row["id"],))
        conn.execute(
            "INSERT OR IGNORE INTO source_blacklist (url, created_at, reason) VALUES (?,?,?)",
            (row["url"], now, "连续 %d 天无可用节点" % discover_stale_days(conn)),
        )
    if rows:
        conn.execute(
            "INSERT INTO discover_log (started_at, finished_at, pruned, status, note) "
            "VALUES (?,?,?, 'ok', ?)",
            (now, now, len(rows), "淘汰 %d 个长期无存活的自动源" % len(rows)),
        )
    conn.commit()
    return len(rows)


def restore_source(conn, sid):
    """复用已淘汰的自动源：移出黑名单、恢复启用、重置存活宽限期。"""
    row = conn.execute(
        "SELECT url FROM sources WHERE id=? AND origin='discover' AND status='pruned'", (sid,)
    ).fetchone()
    if not row:
        return False
    now = int(time.time() * 1000)
    conn.execute("DELETE FROM source_blacklist WHERE url=?", (row["url"],))
    conn.execute(
        "UPDATE sources SET status='active', enabled=1, last_alive_at=? WHERE id=?", (now, sid)
    )
    conn.commit()
    return True


def scheduler(conn):
    while True:
        try:
            # 长期不跑也要清：last_cleanup_at 把清理节流到每 30 分钟一次
            now_ms = int(time.time() * 1000)
            last_clean = get_setting(conn, "last_cleanup_at", "")
            try:
                clean_due = not last_clean or now_ms - int(last_clean) >= 30 * 60 * 1000
            except (TypeError, ValueError):
                clean_due = True
            if clean_due:
                cleanup_all(conn, allow_vacuum=not RUN_LOCK.locked())
                set_setting(conn, "last_cleanup_at", str(now_ms))

            # 每日 GitHub 搜集：到点且今天没跑过就起一个后台线程，不堵检测调度
            if discover_due(conn):
                set_setting(conn, "last_discover_day", datetime.now().strftime("%Y-%m-%d"))
                start_discover_async(conn)

            # 调度基准 = 上一轮结束时间；last 缺失/非法就立刻补跑一轮
            interval_ms = run_interval_min(conn) * 60000
            last = get_setting(conn, "last_finish_ts", "")
            try:
                due = not last or now_ms - int(last) >= interval_ms
            except (TypeError, ValueError):
                due = True
            if due:
                # 起得来才起轮：锁被占着就下轮再试，别把基准往前推
                start_run_async(conn, "schedule")
        except Exception:
            pass
        time.sleep(30)


# ---------------------------------------------------------------- WebUI
from ui_html import LOGIN_HTML as _LOGIN_HTML, APP_HTML as _APP_HTML  # noqa: E402

# 版本号只在 VERSION 里维护一份；页面用它渲染页脚，方便肉眼确认更新是否真的生效
LOGIN_HTML = _LOGIN_HTML.replace("__APP_VERSION__", VERSION)
APP_HTML = _APP_HTML.replace("__APP_VERSION__", VERSION)


class Handler(BaseHTTPRequestHandler):
    server_version = "ProxyPoolRadar/" + VERSION
    conn = None
    secret = ""

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    # ---------- helpers
    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json(self, data, code=200, extra=None):
        self._send(code, json.dumps(data, ensure_ascii=False), "application/json; charset=utf-8", extra)

    def _subscription(self, path):
        snap = load_snapshot(self.conn)
        nodes = snap["nodes"]
        extra = {
            "X-Node-Count": str(len(nodes)),
            "X-Run-Id": str(snap["rid"]),
            "X-Snapshot-At": str(snap["published_at"]),
        }
        # 诊断头反映实时库状态，仅用于排障，不代表本次订阅 body 的取数轮次。
        # 诊断头：这几个数字让「订阅为空/只有普通代理」能在不登录的情况下定位，
        # 分别为 源数 / 节点库总数 / 最近一轮节点存活数 / 最近一轮节点总数。
        try:
            src = self.conn.execute("SELECT COUNT(*) c FROM sources WHERE enabled=1").fetchone()["c"]
            total_nodes = self.conn.execute("SELECT COUNT(*) c FROM nodes").fetchone()["c"]
            nrow = self.conn.execute(
                "SELECT SUM(alive) a, COUNT(*) c FROM node_results WHERE run_id=("
                "SELECT run_id FROM node_results ORDER BY run_id DESC LIMIT 1)"
            ).fetchone()
            errs = self.conn.execute(
                "SELECT COALESCE(error,'none') e, COUNT(*) c FROM node_results WHERE run_id=("
                "SELECT run_id FROM node_results ORDER BY run_id DESC LIMIT 1) "
                "GROUP BY COALESCE(error,'none') ORDER BY c DESC LIMIT 3"
            ).fetchall()
            # HTTP 头只能放 ASCII，中文错误先转成安全字符
            top = "; ".join(
                "%s x%d" % ((r["e"] or "none").encode("ascii", "replace").decode()[:60], r["c"])
                for r in errs
            )
            try:
                pc = json.loads(get_setting(self.conn, "last_precheck", "{}"))
                pc_text = "%s/%s/%s/%sms" % (
                    pc.get("total", 0), pc.get("passed", 0),
                    pc.get("skipped", 0), pc.get("ms", 0),
                )
                if pc.get("untested"):
                    # 预算用尽没测到的，单独标出来（HTTP 头只能 ASCII）
                    pc_text += "+%duntested" % pc["untested"]
            except Exception:
                pc_text = "off"
            extra["X-Diag"] = "sources=%d nodes=%d alive=%d results=%d precheck=%s err=[%s]" % (
                src, total_nodes, nrow["a"] or 0, nrow["c"] or 0, pc_text, top,
            )
        except Exception:
            pass
        if path in ("/sub/v2ray", "/sub/v2rayn"):
            body = export_v2ray(nodes)
            return self._send(
                200, base64.b64encode(body.encode("utf-8")).decode("ascii"),
                "text/plain; charset=utf-8", extra,
            )
        if path == "/sub/clash":
            return self._send(200, export_clash(nodes), "text/yaml; charset=utf-8", extra)
        return self._send(200, export_singbox(nodes), "application/json; charset=utf-8", extra)

    def _cookie(self):
        raw = self.headers.get("Cookie", "")
        for part in raw.split(";"):
            if "=" in part:
                k, v = part.strip().split("=", 1)
                if k == COOKIE:
                    return v
        return None

    def _session(self):
        payload = verify_session(self._cookie(), self.secret)
        if not payload:
            return None
        row = self.conn.execute("SELECT v FROM settings WHERE k='session_version'").fetchone()
        version = int(row["v"]) if row else 1
        return payload if payload.get("v") == version else None

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}

    # ---------- routes
    def do_GET(self):
        url = urlparse(self.path)
        path = url.path
        qs = parse_qs(url.query)

        if path in ("/", "/login"):
            if self._session():
                return self._send(200, APP_HTML, "text/html; charset=utf-8")
            return self._send(200, LOGIN_HTML, "text/html; charset=utf-8")

        if path in ("/all.txt", "/all-basic.txt") or re.match(r"^/[A-Za-z]{2}\.txt$", path):
            basic_only = path == "/all-basic.txt"
            cc = None if path in ("/all.txt", "/all-basic.txt") else path[1:3].upper()
            # 只读取最后一次完整检测发布的快照：检测开始后、完成前，
            # 客户端拿到的仍是上一轮的完整结果，不会看到半截列表。
            snap = load_snapshot(self.conn)
            used_rid = snap["rid"]
            nodes = snap["nodes"]
            extra = {
                "X-Node-Count": "0",
                "X-Run-Id": str(used_rid),
                "X-Snapshot-At": str(snap["published_at"]),
            }
            if basic_only and snap["basic_nodes"] is not None:
                nodes = snap["basic_nodes"]
                used_rid = snap["basic_run_id"] or used_rid
                extra["X-Run-Id"] = str(used_rid)
                extra["X-Basic-Run-Id"] = str(used_rid)
            lines = render_txt_lines(nodes, basic_only=basic_only, cc=cc)
            extra["X-Node-Count"] = str(len(lines))
            return self._send(200, "\n".join(lines), "text/plain; charset=utf-8", extra)

        if path in ("/sub/v2ray", "/sub/v2rayn", "/sub/clash", "/sub/singbox"):
            return self._subscription(path)

        if path.startswith("/api/"):
            return self._api_get(path, qs)

        return self._send(404, "Not Found")

    def do_POST(self):
        url = urlparse(self.path)
        path = url.path
        if not path.startswith("/api/"):
            return self._send(404, "Not Found")
        return self._api_post(path)

    def _api_get(self, path, qs):
        if not self._session():
            return self._json({"error": "未登录"}, 401)

        if path == "/api/log":
            # 增量拉日志：after 是前端已经拿到的最大 seq
            try:
                after = int((qs.get("after") or ["0"])[0])
            except (TypeError, ValueError, OverflowError):
                after = 0
            seq, rows = recent_logs(after, LOG_TAIL)
            return self._json({"seq": seq, "rows": rows})

        if path == "/api/state":
            reap_stale_run(self.conn)
            active = self.conn.execute(
                "SELECT * FROM runs WHERE phase NOT IN ('done','error') ORDER BY id DESC LIMIT 1"
            ).fetchone()
            last = self.conn.execute("SELECT * FROM runs WHERE phase='done' ORDER BY id DESC LIMIT 1").fetchone()
            last_error = self.conn.execute(
                "SELECT * FROM runs WHERE phase='error' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            summary = []
            if active:
                # 检测进行中：run_summary 要等 finalize 才写，这里直接对已测结果实时聚合
                rid = active["id"]
                summary = live_summary(self.conn, rid)
            elif last:
                rid = last["id"]
                summary = [
                    dict(r)
                    for r in self.conn.execute(
                        "SELECT country_code, country, proto, alive, cnt FROM run_summary WHERE run_id=? "
                        "ORDER BY alive DESC, cnt DESC",
                        (rid,),
                    )
                ]
                if not summary:
                    # 汇总缺失（老版本 finalize 写失败留下的轮次）也照样能看
                    summary = live_summary(self.conn, rid)
            else:
                # 还没有跑完的轮次：退回最近有结果的一轮，别让页面一片空白
                row = self.conn.execute(
                    "SELECT run_id AS rid FROM run_results GROUP BY run_id ORDER BY run_id DESC LIMIT 1"
                ).fetchone()
                rid = row["rid"] if row else 0
                summary = live_summary(self.conn, rid) if rid else []
            return self._json(
                {
                    "active": dict(active) if active else None,
                    "stopping": bool(RUNNING.get("stop") and RUNNING["stop"].is_set()),
                    "last": dict(last) if last else None,
                    "lastError": dict(last_error) if last_error else None,
                    "runId": rid,
                    "proxyTotal": (active or last)["total"] if (active or last) else 0,
                    "runIntervalMin": run_interval_min(self.conn),
                    "timeoutMs": parse_pos_int(get_setting(self.conn, "timeout_ms", str(DEF_TIMEOUT_MS)), DEF_TIMEOUT_MS),
                    "checkWorkers": parse_pos_int(get_setting(self.conn, "check_workers", str(DEF_WORKERS)), DEF_WORKERS),
                    "checkBatch": parse_pos_int(get_setting(self.conn, "check_batch", str(DEF_BATCH)), DEF_BATCH),
                    "fdLimit": fd_soft_limit(),
                    "precheckEnabled": get_setting(self.conn, "precheck_enabled", "1") != "0",
                    "precheckWorkers": parse_pos_int(get_setting(self.conn, "precheck_workers", str(DEF_PRECHECK_WORKERS)), DEF_PRECHECK_WORKERS),
                    "nodeBatch": parse_pos_int(get_setting(self.conn, "node_batch", "32"), 32),
                    "discoverEnabled": discover_enabled(self.conn),
                    "discoverTime": discover_time(self.conn),
                    "discoverDailyCap": discover_daily_cap(self.conn),
                    "discoverStaleDays": discover_stale_days(self.conn),
                    "discoverQueries": "\n".join(discover_queries(self.conn)),
                    "aiBaseUrl": get_setting(self.conn, "ai_base_url", ""),
                    "aiModel": get_setting(self.conn, "ai_model", ""),
                    "aiKeySet": bool(get_setting(self.conn, "ai_api_key", "")),
                    "aiRetries": ai_retries(self.conn),
                    "aiVotes": ai_votes(self.conn),
                    "lastDiscover": dict(row) if (row := self.conn.execute(
                        "SELECT * FROM discover_log WHERE status<>'running' ORDER BY id DESC LIMIT 1"
                    ).fetchone()) else None,
                    "prunedCount": self.conn.execute(
                        "SELECT COUNT(*) c FROM sources WHERE origin='discover' AND status='pruned'"
                    ).fetchone()["c"],
                    "lastCleanupInvalid": json.loads(
                        get_setting(self.conn, "last_cleanup_invalid", "null")
                    ),
                    "summary": summary,
                    "now": int(time.time() * 1000),
                }
            )

        if path == "/api/proxies":
            rid = int(qs.get("run", ["0"])[0] or 0) or current_run_id(self.conn)
            page = max(1, int(qs.get("page", ["1"])[0]))
            size = min(200, max(10, int(qs.get("size", ["50"])[0])))
            country = qs.get("country", [""])[0]
            region = qs.get("region", [""])[0]
            proto = qs.get("proto", [""])[0]
            search = qs.get("q", [""])[0].strip()
            alive_only = qs.get("alive", ["1"])[0] != "0"

            # 普通代理写 run_results/proxies，订阅节点写 node_results/nodes；列表要混显，这里合并
            base = (
                "FROM ("
                "SELECT p.proto, p.host, p.port, p.username, p.password, r.alive, r.latency_ms, r.exit_ip, "
                "'proxy' AS kind, '' AS secret, '{}' AS params, '' AS name_hint "
                "FROM run_results r JOIN proxies p ON p.id=r.proxy_id WHERE r.run_id=? "
                "UNION ALL "
                "SELECT n.proto, n.server AS host, n.port, '' AS username, '' AS password, "
                "r.alive, r.latency_ms, r.exit_ip, 'node' AS kind, n.secret, n.params, n.name_hint "
                "FROM node_results r JOIN nodes n ON n.id=r.node_id WHERE r.run_id=? "
                ") x LEFT JOIN ip_geo g ON g.ip=x.exit_ip "
            )
            cols = (
                "x.proto, x.host, x.port, x.username, x.password, x.alive, x.latency_ms, x.exit_ip, "
                "x.kind, x.secret, x.params, x.name_hint, "
                "COALESCE(g.country_code,'UNKNOWN') AS country_code, COALESCE(g.country,'未知') AS country, "
                "COALESCE(g.region,'') AS region, COALESCE(g.city,'') AS city, COALESCE(g.isp,'') AS isp "
            )
            where, params = [], [rid, rid]
            if alive_only:
                where.append("alive = 1")
            if country:
                where.append("COALESCE(country_code,'UNKNOWN') = ?")
                params.append(country)
            if region:
                where.append("COALESCE(region,'') = ?")
                params.append(region)
            if proto:
                where.append("proto = ?")
                params.append(proto)
            if search:
                where.append("(host LIKE ? OR CAST(port AS TEXT) LIKE ?)")
                params.extend(["%" + search + "%", "%" + search + "%"])
            clause = " AND ".join(where) if where else "1=1"
            merged = "SELECT DISTINCT " + cols + " " + base
            total = self.conn.execute(
                "SELECT COUNT(*) c FROM (" + merged + ") WHERE " + clause, params
            ).fetchone()["c"]
            rows = [
                dict(r)
                for r in self.conn.execute(
                    merged + " WHERE " + clause + " ORDER BY alive DESC, latency_ms ASC LIMIT ? OFFSET ?",
                    params + [size, (page - 1) * size],
                )
            ]
            # 复制串一律复用订阅导出的同一份构造，客户端拿到就能直接导入
            for r in rows:
                if r["kind"] == "node":
                    try:
                        p = json.loads(r["params"] or "{}")
                    except (TypeError, ValueError):
                        p = {}
                    node = {"proto": r["proto"], "server": r["host"], "port": r["port"],
                            "secret": r["secret"] or "", "params": p,
                            "name_hint": r["name_hint"] or ""}
                else:
                    node = {"proto": r["proto"], "server": r["host"], "port": r["port"],
                            "secret": r["password"] or "",
                            "params": {"username": r["username"] or "", "password": r["password"] or ""},
                            "name_hint": ""}
                lines = render_txt_lines([node], basic_only=False)
                r["share"] = lines[0] if lines else "%s://%s:%d" % (
                    r["proto"], r["host"], int(r["port"] or 0))
                for k in ("kind", "secret", "params"):
                    r.pop(k, None)
            return self._json({"rows": rows, "total": total, "page": page, "size": size, "runId": rid})

        if path == "/api/regions":
            # 省份下拉的数据源：当前这一轮、当前国家下每个省/州有多少条可用
            rid = int(qs.get("run", ["0"])[0] or 0) or current_run_id(self.conn)
            country = qs.get("country", [""])[0]
            sql = (
                "SELECT g.region AS region, COUNT(*) AS cnt "
                "FROM run_results r JOIN proxies p ON p.id=r.proxy_id LEFT JOIN ip_geo g ON g.ip=r.exit_ip "
                "WHERE r.run_id=? AND r.alive=1 AND COALESCE(g.region,'')<>'' "
                "AND COALESCE(g.country_code,'UNKNOWN') NOT IN ('HK','MO','TW')"
            )
            params = [rid]
            if country:
                sql += " AND COALESCE(g.country_code,'UNKNOWN')=?"
                params.append(country)
            sql += " GROUP BY g.region ORDER BY cnt DESC"
            rows = [dict(r) for r in self.conn.execute(sql, params)]
            return self._json({"rows": rows, "runId": rid})

        if path == "/api/runs":
            rows = [
                dict(r)
                for r in self.conn.execute(
                    "SELECT id, started_at, finished_at, phase, total, checked, alive, note FROM runs ORDER BY id DESC LIMIT 10"
                )
            ]
            return self._json({"rows": rows})

        if path == "/api/sources":
            rows = [dict(r) for r in self.conn.execute(
                "SELECT id, url, enabled, created_at, origin, discovered_at, last_alive_at, status "
                "FROM sources ORDER BY id"
            )]
            return self._json({"rows": rows})

        return self._json({"error": "not found"}, 404)

    def _api_post(self, path):
        if path == "/api/login":
            ip = self.client_address[0]
            bucket = int(time.time() // 60)
            row = self.conn.execute("SELECT fails FROM login_attempts WHERE bucket=?", (bucket,)).fetchone()
            if row and row["fails"] >= 5:
                return self._json({"error": "尝试过于频繁，请稍后再试"}, 429)
            body = self._body()
            user = get_setting(self.conn, "admin_user", "admin")
            salt = get_setting(self.conn, "admin_salt", "")
            pwhash = get_setting(self.conn, "admin_hash", "")
            candidate = hash_password(str(body.get("password", "")), salt, self.secret)
            if str(body.get("username", "")) != user or not hmac.compare_digest(candidate, pwhash):
                self.conn.execute(
                    "INSERT INTO login_attempts (bucket, fails) VALUES (?,1) ON CONFLICT(bucket) DO UPDATE SET fails=fails+1",
                    (bucket,),
                )
                self.conn.commit()
                return self._json({"error": "账号或密码错误"}, 401)
            version = int(get_setting(self.conn, "session_version", "1"))
            token = sign_session({"u": user, "v": version, "exp": int(time.time()) + SESSION_TTL}, self.secret)
            return self._json(
                {"ok": True, "username": user},
                200,
                {"Set-Cookie": "%s=%s; Path=/; HttpOnly; SameSite=Lax; Max-Age=%d" % (COOKIE, token, SESSION_TTL)},
            )

        if not self._session():
            return self._json({"error": "未登录"}, 401)

        if path == "/api/logout":
            return self._json({"ok": True}, 200, {"Set-Cookie": "%s=; Path=/; Max-Age=0" % COOKIE})

        if path == "/api/run-now":
            ok = start_run_async(self.conn, "manual")
            return self._json({"ok": ok, "message": "已开始检测" if ok else "已有任务在跑"})

        if path == "/api/discover-now":
            ok = start_discover_async(self.conn)
            return self._json({"ok": ok, "message": "已开始搜集" if ok else "正在搜集，请稍候"})

        if path == "/api/cleanup-invalid":
            ok = cleanup_invalid_sources(self.conn)
            return self._json({"ok": ok, "message": "已开始清理" if ok else "正在清理，请稍候"})

        if path == "/api/ai-test":
            body = self._body()
            base = str(body.get("aiBaseUrl") or get_setting(self.conn, "ai_base_url", "")).strip().rstrip("/")
            key = str(body.get("aiApiKey") or get_setting(self.conn, "ai_api_key", "")).strip()
            model = str(body.get("aiModel") or get_setting(self.conn, "ai_model", "")).strip()
            try:
                retries = int(body["aiRetries"]) if "aiRetries" in body else ai_retries(self.conn)
            except (TypeError, ValueError, OverflowError):
                retries = ai_retries(self.conn)
            if not (base and key and model):
                return self._json({"ok": False, "error": "Base URL、密钥、模型都要填"})
            out, ok, err, attempts = _geo_translate_request(
                ["New York", "Tokyo", "London"], base, key, model, retries=retries
            )
            if not ok:
                return self._json({"ok": False, "error": err or "调用失败", "attempts": attempts})
            return self._json({
                "ok": True,
                "sample": " / ".join(x for x in out[:3] if x),
                "attempts": attempts,
            })

        if path == "/api/stop":
            ev = RUNNING.get("stop")
            if ev is None or not RUN_LOCK.locked():
                return self._json({"ok": False, "message": "当前没有检测任务"})
            if ev.is_set():
                stop_current_probe()
                return self._json({"ok": True, "message": "正在停止"})
            ev.set()
            stop_current_probe()
            return self._json({"ok": True, "message": "已请求停止，正在终止当前检测"})

        if path == "/api/sources":
            body = self._body()
            url = str(body.get("url", "")).strip()
            if not re.match(r"^https?://", url):
                return self._json({"error": "需要 http(s) 链接"}, 400)
            self.conn.execute(
                "INSERT OR IGNORE INTO sources (url, enabled, created_at) VALUES (?,1,?)",
                (url, int(time.time() * 1000)),
            )
            self.conn.commit()
            return self._json({"ok": True})

        if path == "/api/sources/batch":
            # 批量导入：一行一个链接，一次请求写完；空行 / 注释 / 非 http(s) 跳过。
            body = self._body()
            text = str(body.get("text", ""))
            urls, seen = [], set()
            for line in text.splitlines():
                u = line.strip()
                if not u or u.startswith("#") or not re.match(r"^https?://", u):
                    continue
                if u not in seen:
                    seen.add(u)
                    urls.append(u)
            now = int(time.time() * 1000)
            added = 0
            for u in urls:
                cur = self.conn.execute(
                    "INSERT OR IGNORE INTO sources (url, enabled, created_at) VALUES (?,1,?)",
                    (u, now),
                )
                added += cur.rowcount
            self.conn.commit()
            return self._json({"ok": True, "added": added, "total": len(urls)})

        if path == "/api/sources/toggle":
            body = self._body()
            sid, enabled = int(body.get("id") or 0), 1 if body.get("enabled") else 0
            cur = self.conn.execute(
                "UPDATE sources SET enabled=? WHERE id=? AND origin='discover' AND status='active'",
                (enabled, sid),
            )
            self.conn.commit()
            return self._json({"ok": bool(cur.rowcount)})

        if path == "/api/sources/restore":
            body = self._body()
            ok = restore_source(self.conn, int(body.get("id") or 0))
            return self._json({"ok": ok, "message": "已复用，重新开始计时" if ok else "源不存在或未被淘汰"})

        if path == "/api/settings":
            body = self._body()
            if "timeoutMs" in body:
                set_setting(self.conn, "timeout_ms", str(parse_pos_int(body["timeoutMs"], DEF_TIMEOUT_MS)))
            if "runIntervalMin" in body:
                set_setting(self.conn, "run_interval_min", str(parse_run_interval(body["runIntervalMin"])))
            if "checkWorkers" in body:
                set_setting(self.conn, "check_workers", str(parse_pos_int(body["checkWorkers"], DEF_WORKERS)))
            if "checkBatch" in body:
                set_setting(self.conn, "check_batch", str(parse_pos_int(body["checkBatch"], DEF_BATCH)))
            if "precheckEnabled" in body:
                on = str(body["precheckEnabled"]).lower() in ("1", "true", "on", "yes")
                set_setting(self.conn, "precheck_enabled", "1" if on else "0")
            if "precheckWorkers" in body:
                set_setting(self.conn, "precheck_workers", str(parse_pos_int(body["precheckWorkers"], DEF_PRECHECK_WORKERS)))
            if "nodeBatch" in body:
                set_setting(self.conn, "node_batch", str(parse_pos_int(body["nodeBatch"], 32)))
            if "discoverEnabled" in body:
                on = str(body["discoverEnabled"]).lower() in ("1", "true", "on", "yes")
                set_setting(self.conn, "discover_enabled", "1" if on else "0")
            if "discoverTime" in body:
                v = str(body["discoverTime"]).strip()
                set_setting(self.conn, "discover_time", v if DISCOVER_TIME_RE.match(v) else "03:30")
            if "discoverQueries" in body:
                raw = body.get("discoverQueries")
                raw = "" if raw is None else str(raw)
                set_setting(self.conn, "discover_queries", "\n".join(normalize_queries(raw)))
            if "aiBaseUrl" in body:
                v = str(body.get("aiBaseUrl") or "").strip().rstrip("/")
                if v and not re.match(r"^https?://", v):
                    v = ""
                set_setting(self.conn, "ai_base_url", v)
            if "aiModel" in body:
                set_setting(self.conn, "ai_model", str(body.get("aiModel") or "").strip()[:120])
            if "aiRetries" in body:
                try:
                    n = min(MAX_AI_RETRIES, max(0, int(body["aiRetries"])))
                except (TypeError, ValueError, OverflowError):
                    n = DEFAULT_AI_RETRIES
                set_setting(self.conn, "ai_retries", str(n))
            if "aiVotes" in body:
                try:
                    n = min(MAX_AI_VOTES, max(1, int(body["aiVotes"])))
                except (TypeError, ValueError, OverflowError):
                    n = DEFAULT_AI_VOTES
                set_setting(self.conn, "ai_votes", str(n))
            # 密钥只写不读：留空表示保持原值，传 __clear__ 才清空
            if "aiApiKey" in body:
                v = str(body.get("aiApiKey") or "").strip()
                if v == "__clear__":
                    set_setting(self.conn, "ai_api_key", "")
                elif v:
                    set_setting(self.conn, "ai_api_key", v[:400])
            for key, store_key, default in (
                ("discoverDailyCap", "discover_daily_cap", 10),
                ("discoverStaleDays", "discover_stale_days", 7),
            ):
                if key in body:
                    set_setting(self.conn, store_key, str(parse_pos_int(body[key], default)))
            return self._json({"ok": True})

        if path == "/api/password":
            body = self._body()
            salt = get_setting(self.conn, "admin_salt", "")
            pwhash = get_setting(self.conn, "admin_hash", "")
            if not hmac.compare_digest(hash_password(str(body.get("old", "")), salt, self.secret), pwhash):
                return self._json({"error": "原密码不正确"}, 400)
            new = str(body.get("new", ""))
            if len(new) < 8:
                return self._json({"error": "新密码至少 8 位"}, 400)
            new_salt = secrets.token_hex(16)
            set_setting(self.conn, "admin_salt", new_salt)
            set_setting(self.conn, "admin_hash", hash_password(new, new_salt, self.secret))
            version = int(get_setting(self.conn, "session_version", "1")) + 1
            set_setting(self.conn, "session_version", str(version))
            user = get_setting(self.conn, "admin_user", "admin")
            token = sign_session({"u": user, "v": version, "exp": int(time.time()) + SESSION_TTL}, self.secret)
            return self._json(
                {"ok": True},
                200,
                {"Set-Cookie": "%s=%s; Path=/; HttpOnly; SameSite=Lax; Max-Age=%d" % (COOKIE, token, SESSION_TTL)},
            )

        return self._json({"error": "not found"}, 404)

    def do_DELETE(self):
        url = urlparse(self.path)
        if url.path != "/api/sources":
            return self._send(404, "Not Found")
        if not self._session():
            return self._json({"error": "未登录"}, 401)
        qs = parse_qs(url.query)
        sid = int(qs.get("id", ["0"])[0] or 0)
        if sid:
            row = self.conn.execute(
                "SELECT url, origin FROM sources WHERE id=?", (sid,)
            ).fetchone()
            if row and row["origin"] == "discover":
                # 自动源被手删就拉黑：明天搜到同一链接也不会再加回来
                self.conn.execute(
                    "INSERT OR IGNORE INTO source_blacklist (url, created_at, reason) VALUES (?,?,?)",
                    (row["url"], int(time.time() * 1000), "手动删除自动源"),
                )
            self.conn.execute("DELETE FROM sources WHERE id=?", (sid,))
            self.conn.commit()
        return self._json({"ok": True})


# ---------------------------------------------------------------- 启动
def ensure_admin(conn, secret, user=None, password=None):
    if get_setting(conn, "admin_hash"):
        return None
    user = user or "admin"
    password = password or secrets.token_urlsafe(9)
    salt = secrets.token_hex(16)
    set_setting(conn, "admin_user", user)
    set_setting(conn, "admin_salt", salt)
    set_setting(conn, "admin_hash", hash_password(password, salt, secret))
    set_setting(conn, "session_version", "1")
    return password


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=int(os.environ.get("PPR_PORT", "8787")))
    ap.add_argument("--host", default=os.environ.get("PPR_HOST", "0.0.0.0"))
    ap.add_argument("--data", default=os.environ.get("PPR_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.db")))
    ap.add_argument("--secret-file", default=os.environ.get("PPR_SECRET_FILE", ""))
    ap.add_argument("--password", default=os.environ.get("PPR_PASSWORD", ""))
    ap.add_argument("--reset-password", action="store_true")
    ap.add_argument("--init-only", action="store_true", help="只初始化数据库与管理员，不启动服务")
    args = ap.parse_args()

    os.makedirs(os.path.dirname(os.path.abspath(args.data)) or ".", exist_ok=True)
    conn = db_connect(args.data)
    init_db(conn)

    secret_path = args.secret_file or os.path.join(os.path.dirname(os.path.abspath(args.data)), "secret.key")
    if os.path.exists(secret_path):
        secret = open(secret_path, "r", encoding="utf-8").read().strip()
    else:
        secret = secrets.token_hex(32)
        with open(secret_path, "w", encoding="utf-8") as fh:
            fh.write(secret)
        os.chmod(secret_path, 0o600)

    if args.reset_password:
        salt = secrets.token_hex(16)
        new_password = args.password or secrets.token_urlsafe(9)
        set_setting(conn, "admin_salt", salt)
        set_setting(conn, "admin_hash", hash_password(new_password, salt, secret))
        set_setting(conn, "session_version", str(int(get_setting(conn, "session_version", "1")) + 1))
        print("新密码：%s" % new_password)
        return 0

    created = ensure_admin(conn, secret, password=args.password or None)
    if created:
        print("初始账号：admin  密码：%s" % created)

    if args.init_only:
        if not conn.execute("SELECT COUNT(*) c FROM sources").fetchone()["c"]:
            conn.execute(
                "INSERT INTO sources (url, enabled, created_at) VALUES (?,1,?)",
                (DEFAULT_SOURCE, int(time.time() * 1000)),
            )
            conn.commit()
        print("数据库已就绪：%s" % args.data)
        return 0

    if not conn.execute("SELECT COUNT(*) c FROM sources").fetchone()["c"]:
        conn.execute(
            "INSERT INTO sources (url, enabled, created_at) VALUES (?,1,?)",
            (DEFAULT_SOURCE, int(time.time() * 1000)),
        )
        conn.commit()

    # 探测是「一个并发一个 socket」，Linux 默认 1024 会把高并发直接卡死在 fd 上。
    # systemd 里写了 LimitNOFILE 最好；没写时这里把软上限抬到硬上限（不需要 root）。
    fd_old, fd_now, fd_hard = raise_fd_limit()
    if fd_now:
        if fd_now > fd_old:
            print("文件句柄上限：%d → %d（硬上限 %d）" % (fd_old, fd_now, fd_hard), flush=True)
        else:
            print("文件句柄上限：%d" % fd_now, flush=True)

    # 只有真正起服务时才收尾孤儿运行：--reset-password / --init-only 不碰运行状态
    orphans = close_orphan_runs(conn)
    if orphans:
        print("已收尾 %d 个上轮中断的运行（不处理的话界面会一直显示「进行中」）" % orphans, flush=True)
    repaired = repair_failed_finalize(conn)
    if repaired:
        print("已补收 %d 个「检测完成但汇总写失败」的轮次，数据恢复为正常完成" % repaired, flush=True)

    # 测活内核自举：分享链接节点（vmess/vless/ss/…）必须靠 mihomo 起本地监听。
    # 旧版 install.sh 在 git pull 自更新时会漏装内核，这里在进程启动时兜底。
    try:
        _cores, _cores_changed = ensure_cores()
        if _cores_changed:
            set_setting(conn, "last_finish_ts", "0")
            print("测活内核已就绪，约 30 秒内自动跑新一轮；分享链接节点将进入订阅", flush=True)
        elif not any(_cores.get(k, {}).get("ok") for k in ("mihomo", "singbox")):
            print("注意：测活内核不可用，分享链接节点本轮无法测活（普通代理不受影响）", flush=True)
    except Exception as exc:
        print("内核自检失败：%s" % exc, flush=True)

    threading.Thread(target=scheduler, args=(conn,), daemon=True).start()

    Handler.conn = conn
    Handler.secret = secret
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print("Proxy Pool Radar v%s 已启动 http://%s:%d" % (VERSION, args.host, args.port), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("bye")
    return 0


if __name__ == "__main__":
    sys.exit(main())
