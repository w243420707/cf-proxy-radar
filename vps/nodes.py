# nodes.py ── 订阅解析、规范化、指纹、三种格式导出
#
# 目标：把 Clash / sing-box / v2rayN / SSR / 普通 ip:port 统一成内部 Node，
# 再从「本轮存活节点」生成三种可直接导入的订阅。

from __future__ import annotations

import base64 as _b64
import hashlib as _hashlib
import json as _json
import re as _re
from urllib.parse import parse_qs, quote, unquote, urlencode, urlparse

Node = dict  # {proto, server, port, secret, params:{...}, name_hint}

SHARE_SCHEMES = (
    "vmess://", "vless://", "trojan://", "ss://", "ssr://",
    "hysteria2://", "hy2://", "hysteria://", "tuic://", "anytls://",
)


def _b64d(s):
    s = (s or "").strip()
    pad = "=" * (-len(s) % 4)
    return _b64.b64decode(s + pad).decode("utf-8", "replace")


def _b64u_d(s):
    s = (s or "").strip()
    pad = "=" * (-len(s) % 4)
    return _b64.urlsafe_b64decode(s + pad).decode("utf-8", "replace")


def _b64u_e(s):
    return _b64.urlsafe_b64encode((s or "").encode()).decode().rstrip("=")


def _fp(n: Node) -> str:
    """指纹：sha256('proto|server|port|secret|network|path|sni')[:24]"""
    s = "%s|%s|%s|%s|%s|%s|%s" % (
        n.get("proto", ""), n.get("server", ""), n.get("port", ""),
        n.get("secret", ""),
        (n.get("params") or {}).get("network", ""),
        (n.get("params") or {}).get("path", ""),
        (n.get("params") or {}).get("sni", ""),
    )
    return _hashlib.sha256(s.encode()).hexdigest()[:24]


def detect_subscription(text) -> bool:
    """判断一份源内容是不是订阅（而不是普通 ip:port 文本）。"""
    t = (text or "").strip()
    if not t:
        return False
    if t.startswith("{") and "outbounds" in t:
        return True
    if _re.search(r"(?m)^\s*proxies\s*:", t):
        return True
    for line in t.splitlines():
        if line.strip().startswith(SHARE_SCHEMES):
            return True
    compact = "".join(t.split())
    if len(compact) > 20:
        try:
            decoded = _b64.b64decode(
                compact + "=" * (-len(compact) % 4), validate=False
            ).decode("utf-8", "replace")
            if decoded and decoded != t and (
                "://" in decoded or "proxies:" in decoded or "outbounds" in decoded
            ):
                return True
        except Exception:
            pass
    return False


# ---------- 分享链接解析 ----------
def _alpn_list(v):
    if isinstance(v, (list, tuple)):
        return [str(x) for x in v if x]
    if not v:
        return []
    return [x for x in str(v).replace("|", ",").split(",") if x]


def _parse_vmess(link: str) -> Node | None:
    raw = link[len("vmess://"):]
    try:
        obj = _json.loads(_b64d(raw))
    except Exception:
        try:
            obj = _json.loads(raw)
        except Exception:
            return None
    if not isinstance(obj, dict):
        return None

    tls_obj = obj.get("tls")
    sni = obj.get("sni", "")
    alpn = []
    pbk = obj.get("pbk", "")
    sid = obj.get("sid", "")
    fp = obj.get("fp", "") or obj.get("security", "") if not isinstance(tls_obj, dict) else ""
    if isinstance(tls_obj, dict) and tls_obj:
        sni = tls_obj.get("serverName") or tls_obj.get("server_name") or sni
        alpn = _alpn_list(tls_obj.get("alpn") or obj.get("alpn"))
        pbk = tls_obj.get("pbk") or tls_obj.get("publicKey") or pbk
        sid = tls_obj.get("sid") or tls_obj.get("shortId") or sid
        fp = tls_obj.get("fp") or fp
        security = "reality" if (pbk or tls_obj.get("reality")) else "tls"
    else:
        alpn = _alpn_list(obj.get("alpn"))
        tls_val = str(tls_obj or obj.get("tls") or "").lower()
        security = "reality" if tls_val == "reality" else ("tls" if tls_val in ("tls", "true", "1") else "")
        if not isinstance(tls_obj, str) and not tls_val:
            security = "tls" if sni else ""
        if fp and _re.match(r"^[A-Za-z0-9._-]+$", fp) and len(fp) <= 4:
            pass  # 兼容把 fp 写在 security 字段里的老订阅

    params = {
        "network": obj.get("net") or obj.get("network") or "",
        "path": obj.get("path") or "",
        "host": obj.get("host") or "",
        "sni": sni,
        "alpn": ",".join(alpn),
        "security": security,
        "scy": obj.get("scy") or obj.get("cipher") or "auto",
        "aid": int(obj.get("aid") or 0),
        "pbk": pbk,
        "sid": sid,
        "fp": fp,
        "insecure": "true" if (obj.get("skip-cert-verify") or obj.get("allowInsecure")) else "",
    }
    try:
        port = int(obj.get("port") or 443)
    except (TypeError, ValueError):
        port = 443
    return {
        "proto": "vmess",
        "server": str(obj.get("add") or obj.get("server") or "").lower(),
        "port": port,
        "secret": str(obj.get("uuid") or obj.get("id") or ""),
        "params": params,
        "name_hint": obj.get("ps") or obj.get("name") or "vmess",
    }


def _bracket_bare_ipv6(link: str) -> str:
    """订阅里常见裸 IPv6 主机 `hysteria2://u@2001:db8::1:443?...`，
    urlparse 会当成端口里带冒号而报错。给主机段补上方括号再交给 urlparse。"""
    head, sep, tail = link.partition("://")
    if not sep or "@" not in tail:
        return link
    cred, sep2, rest = tail.partition("@")
    if not sep2:
        return link
    # 主机部分：从开头到最后一个 :端口（端口后是 ? 或 # 或结尾）
    m = _re.match(r"^([0-9a-fA-F:.]+):(\d+)(.*)$", rest, _re.S)
    if not m or ":" not in m.group(1) or "[" in m.group(1):
        return link
    return "%s://%s@[%s]:%s%s" % (head, cred, m.group(1), m.group(2), m.group(3))


def _parse_userinfo_link(link: str, kind: str) -> Node | None:
    link = _bracket_bare_ipv6(link)
    try:
        u = urlparse(link)
        port = u.port
    except ValueError:
        return None
    if not u.hostname:
        return None
    default = {"vless": 443, "trojan": 443, "hysteria2": 443, "hy2": 443,
               "hysteria": 443, "tuic": 443, "anytls": 443, "http": 80,
               "socks5": 1080}.get(kind, 443)
    port = port or default
    secret = unquote(u.username or "")
    password = ""
    if kind == "tuic" and ":" in secret:
        secret, password = secret.split(":", 1)
    q = parse_qs(u.query)
    params = {k: v[-1] for k, v in q.items() if v}
    params["network"] = params.get("network") or params.get("type") or ""
    params["sni"] = params.get("sni") or params.get("serverName") or params.get("server_name") or ""
    params["host"] = params.get("host") or ""
    params["path"] = params.get("path") or params.get("serviceName") or params.get("service_name") or ""
    params["security"] = params.get("security") or ("tls" if params["sni"] else "")
    params["alpn"] = ",".join(_alpn_list(params.get("alpn")))
    if password:
        params["password"] = password
    if params.get("pbk") or params.get("sid"):
        params["security"] = "reality"
    return {
        "proto": "hysteria2" if kind == "hy2" else kind,
        "server": u.hostname.lower(),
        "port": int(port),
        "secret": secret,
        "params": params,
        "name_hint": unquote(u.fragment or ""),
    }


def _parse_ss(link: str) -> Node | None:
    raw = link[len("ss://"):]
    main, sep, frag = raw.partition("#")
    name = unquote(frag) if sep else ""
    query = ""
    if "/?" in main:
        main, query = main.split("/?", 1)
    main = main.split("/", 1)[0]
    try:
        if "@" in main:
            userinfo, hostport = main.rsplit("@", 1)
            try:
                cred = _b64u_d(userinfo)
            except Exception:
                cred = _b64d(userinfo)
        else:
            try:
                decoded = _b64u_d(main)
            except Exception:
                decoded = _b64d(main)
            userinfo, hostport = decoded.rsplit("@", 1)
            cred = _b64d(userinfo)
        method, password = cred.split(":", 1)
        host, port_s = hostport.rsplit(":", 1)
        port = int(port_s)
    except Exception:
        return None
    params = {"method": method, "password": password}
    q = parse_qs(query)
    if q.get("plugin"):
        params["plugin"] = q["plugin"][0]
    return {
        "proto": "ss", "server": host.lower(), "port": port,
        "secret": password, "params": params, "name_hint": name,
    }


def _parse_ssr(link: str) -> Node | None:
    raw = link[len("ssr://"):]
    main, sep, frag = raw.partition("#")
    body, _, query = main.partition("/?")
    try:
        parts = _b64d(body).split(":")
        if len(parts) < 6:
            return None
        host, port_s, protocol, method, obfs, pwd_b64 = parts[:6]
        password = _b64u_d(pwd_b64)
        q = parse_qs(query)
        params = {
            "protocol": protocol, "method": method, "obfs": obfs,
            "password": password,
            "obfs_param": _b64u_d(q.get("obfsparam", [""])[0]),
            "protocol_param": _b64u_d(q.get("protoparam", [""])[0]),
        }
        name = _b64u_d(frag) if sep else _b64u_d(q.get("remarks", [""])[0])
    except Exception:
        return None
    try:
        port = int(port_s)
    except ValueError:
        return None
    return {
        "proto": "ssr", "server": host.lower(), "port": port,
        "secret": password, "params": params, "name_hint": name,
    }


def parse_share_link(line: str) -> Node | None:
    """解析单行分享链接，失败返回 None。"""
    s = (line or "").strip()
    if not s or s.startswith("#") or s.startswith("//"):
        return None
    if s.startswith("vmess://"):
        return _parse_vmess(s)
    if s.startswith("vless://"):
        return _parse_userinfo_link(s, "vless")
    if s.startswith("trojan://"):
        return _parse_userinfo_link(s, "trojan")
    if s.startswith("ss://"):
        return _parse_ss(s)
    if s.startswith("ssr://"):
        return _parse_ssr(s)
    if s.startswith("hysteria2://") or s.startswith("hy2://"):
        return _parse_userinfo_link(s, "hysteria2")
    if s.startswith("hysteria://"):
        return _parse_userinfo_link(s, "hysteria")
    if s.startswith("tuic://"):
        return _parse_userinfo_link(s, "tuic")
    if s.startswith("anytls://"):
        return _parse_userinfo_link(s, "anytls")

    if s.startswith("proxies:") or s.startswith("{") or s.startswith("- ") or s.count("{") > 2:
        parsed = _parse_yaml_like(s)
        if isinstance(parsed, list):
            return parsed[0] if parsed else None
        return parsed

    if "://" not in s:
        return None
    scheme, rest = s.split("://", 1)
    scheme_map = {"http": "http", "https": "https", "socks4": "socks4",
                  "socks4a": "socks4a", "socks5": "socks5", "socks": "socks5"}
    proto = scheme_map.get(scheme.lower())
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
        host, port_s = parts
    elif len(parts) >= 4:
        host, port_s = parts[0], parts[1]
    else:
        return None
    try:
        port = int(port_s)
    except ValueError:
        return None
    if not host or not (0 < port < 65536) or port == 25:
        return None
    return {
        "proto": proto, "server": host.lower(), "port": port,
        "secret": password,
        "params": {"username": username} if username else {},
        "name_hint": host,
    }


# ---------- Clash YAML 极简解析（不依赖 PyYAML） ----------
def _yaml_value(v):
    v = (v or "").strip()
    if not v or v.startswith("#"):
        return ""
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
        return v[1:-1]
    if v.startswith("[") and v.endswith("]"):
        return v[1:-1].strip()
    return v


def _apply_raw(raw, text):
    line = (text or "").strip()
    if line.startswith("- "):
        line = line[2:].strip()
    if not line:
        return
    if line.startswith("{") and line.endswith("}"):
        for part in line[1:-1].split(","):
            _apply_raw(raw, part.strip())
        return
    m = _re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", line)
    if not m:
        return
    key, val = m.group(1).lower(), _yaml_value(m.group(2))
    raw[key] = val
    low = val.lower()
    if key in ("ws-opts", "ws_opts", "http-opts", "h2-opts", "grpc-opts", "headers", "reality-opts"):
        if "path" in low:
            pm = _re.search(r"path\s*:\s*([^,}]+)", val, _re.I)
            if pm:
                raw["path"] = _yaml_value(pm.group(1))
        hm = _re.search(r"(?:host|servername)\s*:\s*([^,}]+)", val, _re.I)
        if hm:
            raw["host"] = _yaml_value(hm.group(1))
        if "public-key" in low:
            km = _re.search(r"public-key\s*:\s*([^,}]+)", val, _re.I)
            if km:
                raw["pbk"] = _yaml_value(km.group(1))
        if "short-id" in low:
            sm = _re.search(r"short-id\s*:\s*([^,}]+)", val, _re.I)
            if sm:
                raw["sid"] = _yaml_value(sm.group(1))


def _clash_node(raw):
    typ = (raw.get("type") or raw.get("proto") or "").lower()
    server = raw.get("server") or ""
    try:
        port = int(raw.get("port") or 0)
    except (TypeError, ValueError):
        port = 0
    if not typ or not server or not port:
        return None

    params = {}
    network = raw.get("network") or ""
    if not network:
        if "ws-opts" in raw or "ws_opts" in raw:
            network = "ws"
        elif "grpc-opts" in raw or "grpc_opts" in raw:
            network = "grpc"
        elif "h2-opts" in raw or "h2_opts" in raw:
            network = "h2"
    params["network"] = network
    params["path"] = raw.get("path") or ""
    params["host"] = raw.get("host") or ""
    params["sni"] = raw.get("servername") or raw.get("sni") or ""
    params["alpn"] = ",".join(_alpn_list(raw.get("alpn")))
    params["flow"] = raw.get("flow") or ""
    params["method"] = raw.get("cipher") or raw.get("method") or ""
    params["protocol"] = raw.get("protocol") or ""
    params["obfs"] = raw.get("obfs") or ""
    params["obfs_param"] = raw.get("obfs-param") or raw.get("obfs_param") or ""
    params["pbk"] = raw.get("pbk") or ""
    params["sid"] = raw.get("sid") or ""
    params["insecure"] = "true" if str(raw.get("skip-cert-verify", "")).lower() in ("true", "1", "yes") else ""
    tls_val = str(raw.get("tls", "")).lower()
    if params["pbk"] or tls_val == "reality":
        params["security"] = "reality"
    elif tls_val in ("true", "1", "yes", "tls") or params["sni"]:
        params["security"] = "tls"
    else:
        params["security"] = ""

    secret = raw.get("uuid") or raw.get("password") or raw.get("auth-str") or raw.get("auth") or ""
    if typ in ("socks5", "http"):
        secret = raw.get("username") or secret
        params["password"] = raw.get("password") or ""
    return {
        "proto": typ, "server": server.lower(), "port": port,
        "secret": secret, "params": params,
        "name_hint": raw.get("name") or "",
    }


def _parse_yaml_like(text):
    """解析 Clash YAML 的 proxies 段；返回 Node 列表。"""
    lines = (text or "").splitlines()
    raws = []
    in_proxies = False
    cur = None
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indented = line.startswith((" ", "\t"))
        if not indented and _re.match(r"^proxies\s*:", stripped):
            in_proxies = True
            continue
        if in_proxies and not indented and not stripped.startswith("- "):
            break
        if in_proxies or not indented or stripped.startswith("- "):
            if stripped.startswith("- "):
                if cur is not None:
                    raws.append(cur)
                cur = {}
                _apply_raw(cur, stripped)
            elif cur is not None and indented:
                _apply_raw(cur, stripped)
    if cur is not None:
        raws.append(cur)
    if not raws and (text or "").strip().startswith("- "):
        cur = {}
        _apply_raw(cur, text.strip())
        raws.append(cur)
    out = []
    for raw in raws:
        node = _clash_node(raw)
        if node:
            out.append(node)
    return out


# ---------- sing-box JSON ----------
def parse_singbox_json(text):
    """解析 sing-box 配置里的 outbounds，返回 (nodes, skipped)。"""
    try:
        cfg = _json.loads(text)
    except Exception:
        return [], 0
    if not isinstance(cfg, dict):
        return [], 0
    out = []
    skipped = 0
    for ob in cfg.get("outbounds") or []:
        if not isinstance(ob, dict):
            skipped += 1
            continue
        t = (ob.get("type") or "").lower()
        if t in ("selector", "urltest", "direct", "block", "dns"):
            continue
        proto = {"shadowsocks": "ss"}.get(t, t)
        server = ob.get("server") or ""
        port = ob.get("server_port") or ob.get("port") or 0
        if not server or not port:
            skipped += 1
            continue
        transport = ob.get("transport") or {}
        tls = ob.get("tls") or {}
        params = {
            "network": transport.get("type") or "",
            "path": transport.get("path") or transport.get("service_name") or "",
            "host": "".join((transport.get("headers") or {}).get("Host", [])),
            "sni": tls.get("server_name") or "",
            "alpn": ",".join(_alpn_list(tls.get("alpn"))),
            "security": "reality" if tls.get("reality") else ("tls" if tls.get("enabled") else ""),
            "method": ob.get("method") or "",
            "password": ob.get("password") or "",
            "uuid": ob.get("uuid") or "",
            "aid": ob.get("alter_id") or 0,
            "scy": ob.get("security") or "auto",
            "flow": ob.get("flow") or "",
        }
        out.append({
            "proto": proto, "server": server, "port": int(port),
            "secret": ob.get("uuid") or ob.get("password") or "",
            "params": params, "name_hint": ob.get("tag") or "",
        })
    return out, skipped


# ---------- 订阅总入口 ----------
def parse_subscription(text):
    """整份订阅解析：JSON → YAML → 整体 base64 → 逐行分享链接。"""
    t = (text or "").strip()
    if not t:
        return [], 0

    if t.startswith("{"):
        nodes, skipped = parse_singbox_json(t)
        if nodes:
            return nodes, skipped

    if "proxies:" in t:
        nodes = _parse_yaml_like(t)
        if nodes:
            return nodes, 0

    compact = "".join(t.split())
    if compact and len(compact) > 20:
        try:
            decoded = _b64.b64decode(
                compact + "=" * (-len(compact) % 4), validate=False
            ).decode("utf-8", "replace")
            if decoded and decoded != t and ("://" in decoded or "proxies:" in decoded or "outbounds" in decoded):
                nodes, skipped = parse_subscription(decoded)
                if nodes:
                    return nodes, skipped
        except Exception:
            pass

    nodes, skipped = [], 0
    for line in t.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("- ") or s.startswith("{") or s.count("{") > 2:
            parsed = _parse_yaml_like(s)
            if parsed:
                nodes.extend(parsed)
            else:
                skipped += 1
            continue
        try:
            item = parse_share_link(s)
        except Exception:
            item = None
        if isinstance(item, list):
            nodes.extend(item)
        elif isinstance(item, dict):
            nodes.append(item)
        else:
            skipped += 1
    return nodes, skipped


def node_fingerprint(n):
    return _fp(n)


# ---------- 三种格式导出 ----------
def node_display_name(n: Node, seq: int = 1) -> str:
    """「国家-省/市-协议-序号」；没有省市时退化为「国家-协议-序号」。"""
    params = n.get("params") or {}
    cc = str(params.get("cc") or params.get("country") or "").upper()
    region = params.get("region") or ""
    city = params.get("city") or ""
    proto = (n.get("proto") or "http").upper()
    if cc and region and city:
        return "%s-%s%s-%s-%d" % (cc, region, city, proto, seq)
    if cc and region:
        return "%s-%s-%s-%d" % (cc, region, proto, seq)
    if region and city:
        return "%s%s-%s-%d" % (region, city, proto, seq)
    return "%s-%s-%d" % (cc or "未知", proto, seq)


def _name_of(n):
    return n.get("name_hint") or node_display_name(n, 1)


def _name_sort_key(n):
    """节点名自然序：数字段按数值比，避免「…VM-2」排到「…VM-10」后面。"""
    parts = _re.split(r"(\d+)", _name_of(n))
    return [(1, int(p)) if p.isdigit() else (0, p) for p in parts]


def export_v2ray(nodes):
    """生成 v2rayN 导入用的分享链接（每行一条）；外层订阅再做 base64。

    按节点名排序后再输出，导入客户端里的顺序和界面上的区域名一致。
    """
    out = []
    for n in sorted(nodes, key=_name_sort_key):
        p = n.get("params") or {}
        name = _name_of(n)
        proto = (n.get("proto") or "").lower()
        server = n.get("server", "")
        port = int(n.get("port") or 0)
        secret = n.get("secret", "")

        if proto == "vmess":
            obj = {
                "v": "2", "ps": name, "add": server, "port": port,
                "id": secret, "aid": int(p.get("aid") or 0),
                "net": p.get("network") or "tcp",
                "type": p.get("headerType") or "none",
                "host": p.get("host") or "",
                "path": p.get("path") or "",
                "tls": p.get("security") or "",
                "sni": p.get("sni") or "",
                "scy": p.get("scy") or "auto",
                "fp": p.get("fp") or "",
            }
            alpn = _alpn_list(p.get("alpn"))
            if alpn:
                obj["alpn"] = ",".join(alpn)
            if p.get("pbk"):
                obj["pbk"] = p["pbk"]
            if p.get("sid"):
                obj["sid"] = p["sid"]
            out.append("vmess://" + _b64.b64encode(
                _json.dumps(obj, ensure_ascii=False).encode()
            ).decode())
        elif proto == "vless":
            q = {"type": p.get("network") or "tcp"}
            for k in ("security", "host", "path", "sni", "alpn", "pbk", "sid", "flow", "fp"):
                if p.get(k):
                    q[k] = p[k]
            out.append("vless://%s@%s:%d?%s#%s" % (
                quote(secret, safe=""), server, port,
                urlencode(q), quote(name, safe="")))
        elif proto == "trojan":
            q = {}
            for k in ("security", "type", "host", "path", "sni", "alpn", "fp"):
                if p.get(k):
                    q[k] = p[k]
            tail = "?" + urlencode(q) if q else ""
            out.append("trojan://%s@%s:%d%s#%s" % (
                quote(secret, safe=""), server, port, tail, quote(name, safe="")))
        elif proto == "ss":
            method = p.get("method") or p.get("cipher") or "aes-256-gcm"
            password = p.get("password") or secret
            userinfo = _b64u_e("%s:%s" % (method, password))
            q = {}
            if p.get("plugin"):
                q["plugin"] = p["plugin"]
            tail = "?" + urlencode(q) if q else ""
            out.append("ss://%s@%s:%d%s#%s" % (
                userinfo, server, port, tail, quote(name, safe="")))
        elif proto == "ssr":
            password = p.get("password") or secret
            body = "%s:%d:%s:%s:%s:%s" % (
                server, port, p.get("protocol") or "origin",
                p.get("method") or "aes-256-cfb", p.get("obfs") or "plain",
                _b64u_e(password),
            )
            params = []
            if p.get("obfs_param"):
                params.append("obfsparam=" + _b64u_e(p["obfs_param"]))
            if p.get("protocol_param"):
                params.append("protoparam=" + _b64u_e(p["protocol_param"]))
            params.append("remarks=" + _b64u_e(name))
            out.append("ssr://%s/?%s" % (_b64u_e(body), "&".join(params)))
        elif proto in ("hysteria2", "hy2"):
            q = {}
            for k in ("sni", "alpn", "obfs", "insecure"):
                if p.get(k):
                    q[k] = p[k]
            tail = "?" + urlencode(q) if q else ""
            out.append("hysteria2://%s@%s:%d%s#%s" % (
                quote(secret, safe=""), server, port, tail, quote(name, safe="")))
        elif proto == "tuic":
            q = {}
            for k in ("sni", "alpn", "congestion_control", "insecure"):
                if p.get(k):
                    q[k] = p[k]
            user = quote(secret, safe="")
            if p.get("password"):
                user += ":" + quote(p["password"], safe="")
            tail = "?" + urlencode(q) if q else ""
            out.append("tuic://%s@%s:%d%s#%s" % (
                user, server, port, tail, quote(name, safe="")))
        elif proto == "hysteria":
            q = {}
            for k in ("upmbps", "downmbps", "sni", "alpn", "insecure", "obfs"):
                if p.get(k):
                    q[k] = p[k]
            tail = "?" + urlencode(q) if q else ""
            out.append("hysteria://%s@%s:%d%s#%s" % (
                quote(secret, safe=""), server, port, tail, quote(name, safe="")))
        elif proto in ("http", "https", "socks5", "socks4", "socks4a"):
            scheme = "http" if proto == "https" else proto
            user = p.get("username") or secret
            password = p.get("password") or ""
            auth = ""
            if user:
                auth = quote(str(user), safe="")
                if password:
                    auth += ":" + quote(str(password), safe="")
                auth += "@"
            q = {}
            if proto == "https" or p.get("security") == "tls":
                q["security"] = "tls"
            if p.get("sni"):
                q["sni"] = p["sni"]
            tail = "?" + urlencode(q) if q else ""
            out.append("%s://%s%s:%d%s#%s" % (
                scheme, auth, server, port, tail, quote(name, safe="")))
        else:
            out.append("#%s:%s:%d%s" % (proto, server, port, (" " + name) if name else ""))
    return "\n".join(out)


def _yaml_str(v):
    return '"%s"' % str(v or "").replace("\\", "\\\\").replace('"', '\\"')


def export_clash(nodes):
    """生成 Clash / Mihomo YAML，节点名就是区域名。"""
    lines = ["proxies:"]
    names = []
    for n in nodes:
        p = n.get("params") or {}
        name = _name_of(n)
        names.append(name)
        typ = (n.get("proto") or "").lower()
        is_https = typ == "https"
        if is_https:
            typ = "http"
        server = n.get("server", "")
        port = int(n.get("port") or 0)
        lines.append("  - name: " + _yaml_str(name))
        lines.append("    type: " + typ)
        lines.append("    server: " + _yaml_str(server))
        lines.append("    port: %d" % port)

        if typ in ("vmess", "vless"):
            lines.append("    uuid: " + _yaml_str(n.get("secret", "")))
            lines.append("    alterId: %d" % int(p.get("aid") or 0))
            lines.append("    cipher: " + _yaml_str(p.get("scy") or "auto"))
            if p.get("flow"):
                lines.append("    flow: " + _yaml_str(p["flow"]))
        elif typ == "hysteria":
            lines.append("    auth: " + _yaml_str(n.get("secret", "")))
            up = p.get("upmbps") or p.get("up")
            down = p.get("downmbps") or p.get("down")
            if up:
                lines.append("    up: " + _yaml_str("%s Mbps" % up))
            if down:
                lines.append("    down: " + _yaml_str("%s Mbps" % down))
        elif typ in ("trojan", "ss", "ssr", "hysteria2", "tuic", "anytls"):
            lines.append("    password: " + _yaml_str(p.get("password") or n.get("secret", "")))
        elif typ in ("socks5", "http"):
            lines.append("    username: " + _yaml_str(n.get("secret", "")))
            if p.get("password"):
                lines.append("    password: " + _yaml_str(p["password"]))
        if typ == "ss":
            lines.append("    cipher: " + _yaml_str(p.get("method") or "aes-256-gcm"))
            if p.get("plugin"):
                lines.append("    plugin: " + _yaml_str(p["plugin"]))
        if typ == "ssr":
            lines.append("    cipher: " + _yaml_str(p.get("method") or "aes-256-cfb"))
            lines.append("    protocol: " + _yaml_str(p.get("protocol") or "origin"))
            lines.append("    obfs: " + _yaml_str(p.get("obfs") or "plain"))
        if typ == "tuic":
            lines.append("    uuid: " + _yaml_str(n.get("secret", "")))
            if p.get("congestion_control"):
                lines.append("    congestion-controller: " + _yaml_str(p["congestion_control"]))

        network = p.get("network") or ""
        if network:
            lines.append("    network: " + network)
        if network == "ws":
            ws = []
            if p.get("path"):
                ws.append("path: " + _yaml_str(p["path"]))
            if p.get("host"):
                ws.append("Host: " + _yaml_str(p["host"]))
            if ws:
                lines.append("    ws-opts: {" + ", ".join(ws) + "}")
        if network == "grpc" and (p.get("path") or p.get("serviceName") or p.get("service_name")):
            svc = p.get("path") or p.get("serviceName") or p.get("service_name")
            lines.append("    grpc-opts: {grpc-service-name: " + _yaml_str(svc) + "}")
        if is_https or p.get("security") in ("tls", "reality") or p.get("sni"):
            lines.append("    tls: true")
            if p.get("sni"):
                lines.append("    servername: " + _yaml_str(p["sni"]))
            alpn = _alpn_list(p.get("alpn"))
            if alpn:
                lines.append("    alpn: [" + ", ".join(_yaml_str(x) for x in alpn) + "]")
            if p.get("insecure"):
                lines.append("    skip-cert-verify: true")
            if p.get("security") == "reality":
                lines.append("    reality-opts: {public-key: %s, short-id: %s}" % (
                    _yaml_str(p.get("pbk", "")), _yaml_str(p.get("sid", ""))))
        lines.append("")

    if not names:
        lines[0] = "proxies: []"
    lines += ["proxy-groups:", "  - name: \"PROXY\"", "    type: select", "    proxies:"]
    if names:
        for name in names:
            lines.append("      - " + _yaml_str(name))
    else:
        lines.append("      - DIRECT")
    lines += ["rules:", "  - MATCH,PROXY"]
    return "\n".join(lines)


def export_singbox(nodes):
    """生成 sing-box JSON；节点名用 tag，便于在客户端里按地区识别。"""
    outbounds = [{"type": "direct", "tag": "direct"}]
    tags = []
    type_map = {
        "vmess": "vmess", "vless": "vless", "trojan": "trojan",
        "ss": "shadowsocks", "hysteria2": "hysteria2", "hy2": "hysteria2",
        "tuic": "tuic", "anytls": "anytls", "socks5": "socks5",
        "http": "http", "https": "http",
    }
    for n in nodes:
        p = n.get("params") or {}
        typ = type_map.get((n.get("proto") or "").lower())
        if not typ:
            continue
        tag = _name_of(n)
        ob = {
            "type": typ,
            "tag": tag,
            "server": n.get("server", ""),
            "server_port": int(n.get("port") or 0),
        }
        tags.append(tag)
        secret = n.get("secret", "")
        if typ == "vmess":
            ob["uuid"] = secret
            ob["alter_id"] = int(p.get("aid") or 0)
            ob["security"] = p.get("scy") or "auto"
        elif typ == "vless":
            ob["uuid"] = secret
            if p.get("flow"):
                ob["flow"] = p["flow"]
        elif typ == "trojan":
            ob["password"] = p.get("password") or secret
        elif typ == "shadowsocks":
            ob["method"] = p.get("method") or "aes-256-gcm"
            ob["password"] = p.get("password") or secret
        elif typ in ("socks5", "http"):
            ob["username"] = secret
            if p.get("password"):
                ob["password"] = p["password"]
        elif typ == "hysteria2":
            ob["password"] = secret or p.get("password", "")
        elif typ == "tuic":
            ob["uuid"] = secret
            ob["password"] = p.get("password", "")
            if p.get("congestion_control"):
                ob["congestion_control"] = p["congestion_control"]

        network = p.get("network") or ""
        if network == "ws" or p.get("path"):
            transport = {"type": "ws", "path": p.get("path") or ""}
            if p.get("host"):
                transport["headers"] = {"Host": [p["host"]]}
            ob["transport"] = transport
        elif network == "grpc":
            ob["transport"] = {"type": "grpc", "service_name": p.get("path") or p.get("host") or ""}

        if p.get("security") in ("tls", "reality") or p.get("sni"):
            tls = {"enabled": True}
            if p.get("sni"):
                tls["server_name"] = p["sni"]
            alpn = _alpn_list(p.get("alpn"))
            if alpn:
                tls["alpn"] = alpn
            if p.get("insecure"):
                tls["insecure"] = True
            if p.get("security") == "reality":
                reality = {}
                if p.get("pbk"):
                    reality["public_key"] = p["pbk"]
                if p.get("sid"):
                    reality["short_id"] = p["sid"]
                if reality:
                    tls["reality"] = reality
            ob["tls"] = tls
        outbounds.append(ob)

    outbounds.append({
        "type": "selector", "tag": "PROXY",
        "outbounds": tags + ["direct"],
    })
    cfg = {
        "log": {"level": "info", "timestamp": True},
        "dns": {"servers": []},
        "inbounds": [],
        "outbounds": outbounds,
        "routing": {"rules": [{"type": "rule", "action": "route", "outbound": "PROXY"}]},
    }
    return _json.dumps(cfg, ensure_ascii=False, indent=2)
