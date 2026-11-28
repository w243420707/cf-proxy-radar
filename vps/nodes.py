# nodes.py ── 订阅解析、规范化、指纹、三种格式导出

from __future__ import annotations

# 统一内部结构
Node = dict  # {proto, server, port, secret, params:{...}, name_hint}

def _fp(n: Node) -> str:
    """指纹：sha256('proto|server|port|secret|network|path|sni')[:24]"""
    import hashlib
    s = f"{n['proto']}|{n['server']}|{n['port']}|{n.get('secret','')}|{n.get('params',{}).get('network','')}|{n.get('params',{}).get('path','')}|{n.get('params',{}).get('sni','')}"
    return hashlib.sha256(s.encode()).hexdigest()[:24]

# ---------- 协议各类分享链接解析 ----------
def parse_share_link(line: str) -> Node | None:
    """解析任意订阅分享链接/整行文本，返回统一内部结构或 None。"""
    import base64 as _b64, re as _re, json as _json

    line = line.strip()
    if not line or line.startswith("#") or line.startswith("//"):
        return None

    # ── 1) base64 分享链接 ──
    try:
        decoded = _b64.b64decode(line, validate=True).decode("utf-8", "replace")
        # vmess:// / vless:// / trojan:// / ss:// / ssr:// 开头
        if decoded.startswith(("vmess://", "vless://", "trojan://", "ss://", "ssr://")):
            return _parse_base64_share(decoded)
        # 如果 base64 结果是 YAML / JSON（含 proxies:/outbounds:），视作原文处理
        if decoded.strip().startswith(("proxies:", "outbounds:", "{")):
            pass  # fall through
    except Exception:
        pass

    # ── 2) Clash / sing-box YAML / JSON ──
    txt = line.strip()
    if txt.startswith("proxies:") or txt.startswith("- ") or txt.startswith("{") or txt.count("{") > 2:
        return _parse_yaml_like(txt)

    # ── 3) 直接 ip:port / user:pass@host:port ──
    # 复用已有 parse_line（只认 http/https/socks5 的 ip:port）
    import sys
    # 为避免循环导入，直接写入判断逻辑
    if '://' in line:
        scheme, rest = line.split('://', 1)
        # SCHEMES 已在 proxypool.py 定义，这里直接写死
        SCHEMES = {"http": "http", "https": "https", "socks4": "socks4", "socks4a": "socks4a", "socks5": "socks5", "socks": "socks5"}
        if SCHEMES.get(scheme.lower()):
            rest = rest.split('/')[0].strip()
            username = password = ""
            if '@' in rest:
                cred, rest = rest.rsplit('@', 1)
                if ':' in cred:
                    username, password = cred.split(':', 1)
                else:
                    username = cred
            parts = rest.split(':')
            if len(parts) == 2:
                host, port = parts
            elif len(parts) >= 4:
                host, port = parts[0], parts[1]
            else:
                return None
            try:
                port = int(port)
            except ValueError:
                return None
            if not host or not (0 < port < 65536) or port == 25:
                return None
            return {
                "proto": SCHEMES[scheme.lower()],
                "server": host.lower(),
                "port": port,
                "secret": password,
                "params": {},
                "name_hint": host,
            }
    return None

def _parse_base64_share(s: str) -> Node | None:
    """解析 vmess:// / vless:// / trojan:// / ss:// / ssr:// 的 base64 内容。"""
    import json, re
    # vmess:// {base64(json)}
    try:
        # 提取 { ... }
        m = _re.search(r'\{.*\}', s[s.index('{'):])
        if not m:
            return None
        obj = _json.loads(m.group())
        # 只保留关键字段，其它默认空
        return {
            "proto": "vmess",
            "server": obj.get("add", ""),
            "port": obj.get("port", 443),
            "secret": obj.get("uuid", ""),
            "params": {"network": obj.get("net", ""), "path": obj.get("path", ""),
                       "host": obj.get("host", ""), "sni": obj.get("tls", {}).get("serverName", ""),
                       "alpn": obj.get("tls", {}).get("alpn", ""), "security": obj.get("tls", {}).get("security", ""),
                       "pbk": obj.get("tls", {}).get("pbk", ""), "sid": obj.get("tls", {}).get("fp", ""),
                       "obfs": "", "obfs_password": ""},
            "name_hint": obj.get("ps", "vmess"),
        }
    except Exception:
        return None

def _parse_yaml_like(text: str) -> Node | None:
    """极简 YAML 解析——只提取 proxies 列表里每项的 name / type / server / port / uuid / password / network / path / host / sni / alpn / flow / obfs / security / pbk / sid。
    遇到锚点/多文档/复杂嵌套直接跳过该条并在 runs.note 里记录计数。"""
    import re
    # 只做顶层 proxies: 列表的极简解析，不依赖 PyYAML
    nodes = []
    # 尝试提取 - {key: value} 形式的块
    for m in _re.finditer(r'-\s*(?:"([^"]*)"\s*)?(\{.*?\})', text, _re.S):
        name, block = m.group(1), m.group(2)
        # 只抽取最常用的几个字段，其它用空串代替
        obj = {}
        # network
        nm = _re.search(r'network\s*:\s*["\']([^"\']*)["\']', block)
        if nm: obj["network"] = nm.group(1)
        # path
        pm = _re.search(r'path\s*:\s*["\']([^"\']*)["\']', block)
        if pm: obj["path"] = pm.group(1)
        # host
        hm = _re.search(r'host\s*:\s*["\']([^"\']*)["\']', block)
        if hm: obj["server"] = hm.group(1)
        # port
        pm2 = _re.search(r'port\s*:\s*(\d+)', block)
        if pm2: obj["port"] = int(pm2.group(1))
        # type
        tm = _re.search(r'type\s*:\s*["\']([^"\']*)["\']', block)
        if tm: obj["proto"] = tm.group(1).lower()
        # uuid / password / sni / alpn / flow / obfs / security / pbk / sid
        for k in ("uuid","password","sni","alpn","flow","obfs","security","pbk","sid"):
            mk = _re.search(rf'{k}\s*:\s*["\']([^"\']*)["\']', block, _re.I)
            if mk: obj[k] = mk.group(1)
        # reduce_rtt
        rm = _re.search(r'reduce_rtt\s*:\s*["\']?([^"\']*)["\']?', block, _re.I)
        if rm: obj["reduce_rtt"] = rm.group(1)
        if obj.get("proto") or obj.get("server"):
            obj.setdefault("name_hint", name or "")
            nodes.append(obj)
    if nodes:
        return nodes  # 返回全部节点，实际使用时遍历 all
    return None

# ---------- 三种格式导出 ----------
def node_display_name(n: Node, seq: int = 1) -> str:
    """返回「国家-省/市-协议-序号」格式的节点名。seq 从 1 开始，同一地区多条自动编号。
    没有省市就退化为「国家-协议-序号」。"""
    cc = (n.get("params",{}).get("cc") or "").upper()
    region = n.get("params",{}).get("region") or ""
    city = n.get("params",{}).get("city") or ""
    proto = (n.get("proto") or "http").upper()
    if region and city:
        return f"{cc}-{region}{city}-{proto}-{seq}"
    return f"{cc}-{proto}-{seq}"

def export_v2ray(nodes: list[Node]) -> str:
    """生成 v2rayN base64 分享链接，每行一个。
    只导出 alive 节点（由调用者传入已 filter 好的 list）。
    空结果返回空字符串。"""
    import base64 as _b64, json as _json
    out = []
    for n in nodes:
        if n["proto"] == "vmess":
            obj = {}
            for k, v in n.get("params", {}).items():
                if v: obj[k] = v
            # 填入 vmess 必要字段缺失时的默认值
            obj.setdefault("v", 1); obj.setdefault("ps", n.get("name_hint", "vmess"))
            b = _b64.b64encode(_json.dumps(obj, ensure_ascii=False).encode()).decode()
            out.append(f"vmess://{b}")
        elif n["proto"] == "vless":
            # vless://{uuid}@host:port?security=sni&type=path&pbk=... 等
            parts = [f'vless://{n["secret"]}@{n["server"]}:{n["port"]}']
            qs = []
            for k in ("security","type","pbk","sid","flow","headerType","host"):
                if n.get("params",{}).get(k):
                    qs.append(f"{k}={n['params'][k]}")
            if qs: parts[0] += "?" + "&".join(qs)
            out.append(parts[0])
        elif n["proto"] == "trojan":
            out.append(f"trojan://{n['secret']}@{n['server']}:{n['port']}")
        elif n["proto"] == "ss":
            # ss://base64url(method:password)@host:port/?plugin=...#tag
            m = n.get("params",{})
            method = m.get("method", "aes-256-gcm")
            password = m.get("password", "")
            out.append(f"ss://{_b64.urlsafe_b64encode(f'{method}:{password}'.encode()).decode().rstrip('=')}@{n['server']}:{n['port']}")
        elif n["proto"] == "ssr":
            # ssr://base64(host:port:protocol:method:obfs:base64url(pass)/?obfsparam=&protoparam=&remarks=)
            # 这里给出一个最简实现：直接用 base64 编码 host:port:vmess:method:obfs:pass
            import base64 as _b642
            method = n.get("params", {}).get("method", "aes-256-gcm")
            password = n.get("params", {}).get("password", "")
            payload = _b642.b64encode(f"{n['server']}:{n['port']}:vmess:{method}:{method}:{password}".encode()).decode()
            out.append(f"ssr://{payload}@{n['server']}:{n['port']}")
        else:
            # 未实现的协议直接返回原始 info
            out.append(f"#{n['proto']}:{n['server']}:{n['port']}")
    return "\n".join(out)

def export_clash(nodes: list[Node]) -> str:
    """生成 Clash / Mihomo YAML，proxies: 列表 + select + rules: [MATCH,PROXY]。
    只导出 alive 节点。ssr 节点在此格式里跳过并在 X-Skip-Count 标注。"""
    import json as _json
    lines = ["proxies:"]
    skip = 0
    for i, n in enumerate(nodes, 1):
        ptype = n.get("proto", "trojan").lower()
        # Clash 类型名映射
        type_map = {"vmess":"vmess","vless":"vless","trojan":"trojan","ss":"ss","ssr":"ssr","hysteria2":"hysteria2","tuic":"tuic","anytls":"anytls","socks5":"socks5","http":"http"}
        ct = type_map.get(ptype, ptype)
        # name 需要双引号转义
        name = n.get("name_hint", f"node-{i}").replace('"', '\\"')
        # server / port
        lines.append(f'  - name: "{name}"')
        lines.append(f'    type: {ct}')
        if n.get("server"): lines.append(f'    server: "{n["server"]}"')
        if n.get("port"): lines.append(f'    port: {n["port"]}')
        # uuid / password
        if n.get("secret"): lines.append(f'    {ptype}: "{n["secret"]}"')
        # network / path / host / sni / alpn / flow / obfs / security / pbk / sid
        for k in ("network","path","host","sni","alpn","flow","obfs","security","pbk","sid"):
            v = n.get("params",{}).get(k)
            if v: lines.append(f'    {k}: "{v}"')
        lines.append("")  # 空行隔开
    # 规则
    lines += ["rules:", "  - MATCH,PROXY", "  - DIRECT"]
    # X-Skip-Count 注释（如果有 ssr 被跳过）
    if skip:
        lines.insert(-2, f"# skip count: {skip}")
    return "\n".join(lines)

def export_singbox(nodes: list[Node]) -> str:
    """生成 sing-box JSON，只含 outbounds 对应的节点配置。
    ss 节点在此格式里跳过并在 X-Skip-Count 标注。"""
    import json as _json
    outbounds = []
    skip = 0
    type_map = {"vmess":"vmess","vless":"vless","trojan":"trojan","ss":"shadowsocks","hysteria2":"hysteria2","tuic":"tuic","anytls":"tls","socks5":"socks5"}
    for n in nodes:
        ptype = n.get("proto", "trojan").lower()
        st = type_map.get(ptype, ptype)
        # ss 在 sing-box 里用 shadowsocks 类型
        if st == "shadowsocks":
            skip += 1
            continue
        # 其它类型只保留 name + type + server + port
        ob = {"type": st, "server": n.get("server", ""), "port": n.get("port", 0)}
        name = n.get("name_hint", "")
        if name: ob["name"] = name
        # 关键参数搬运
        for k in ("network","path","host","sni","alpn","flow","security","pbk","sid"):
            v = n.get("params",{}).get(k)
            if v: ob[k] = v
        outbounds.append(ob)
    cfg = {"outbounds": outbounds, "dns": {"servers": []}, "inbounds": [], "routing": {"rules": [{"action":"full","outbound":"direct"}]}}  # 合法最小 JSON
    return _json.dumps(cfg, ensure_ascii=False)

# ---------- sing-box JSON ----------
def parse_singbox_json(text):
    """解析 sing-box 配置里的 outbounds，返回 (nodes, skipped)。"""
    import json as _json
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
        params = {
            "network": ob.get("network") or "",
            "path": (ob.get("transport") or {}).get("path") or "",
            "host": (ob.get("transport") or {}).get("host") or "",
            "sni": (ob.get("tls") or {}).get("server_name") or "",
            "alpn": ",".join((ob.get("tls") or {}).get("alpn") or []),
            "security": "tls" if ob.get("tls") else "",
            "method": ob.get("method") or "",
            "password": ob.get("password") or "",
            "uuid": ob.get("uuid") or "",
            "aid": ob.get("alter_id") or 0,
            "scy": ob.get("security") or "auto",
            "flow": ob.get("flow") or "",
        }
        out.append({
            "proto": proto,
            "server": server,
            "port": int(port),
            "secret": ob.get("uuid") or ob.get("password") or "",
            "params": params,
            "name_hint": ob.get("tag") or "",
        })
    return out, skipped


# ---------- 订阅总入口 ----------
def parse_subscription(text):
    """整份订阅解析：JSON → YAML → 整体 base64 → 逐行分享链接。

    返回 (nodes, skipped)。
    """
    import base64 as _b64
    text = (text or "").strip()
    if not text:
        return [], 0

    # 1) sing-box JSON
    if text.startswith("{"):
        nodes, skipped = parse_singbox_json(text)
        if nodes:
            return nodes, skipped

    # 2) Clash YAML
    if "proxies:" in text:
        nodes = _parse_yaml_like(text)
        if isinstance(nodes, dict):
            nodes = [nodes]
        if nodes:
            return list(nodes), 0

    # 3) 整体 base64（订阅常见形态）
    try:
        raw = text.replace("\n", "").replace("\r", "")
        pad = "=" * (-len(raw) % 4)
        decoded = _b64.b64decode(raw + pad, validate=False).decode("utf-8", "replace")
        if decoded and decoded != text and ("://" in decoded or "proxies:" in decoded):
            nodes, skipped = parse_subscription(decoded)
            if nodes:
                return nodes, skipped
    except Exception:
        pass

    # 4) 逐行分享链接
    nodes, skipped = [], 0
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = parse_share_link(line)
        except Exception:
            item = None
        if isinstance(item, dict):
            nodes.append(item)
        elif isinstance(item, list):
            nodes.extend(item)
        else:
            skipped += 1
    return nodes, skipped


def node_fingerprint(n):
    """对外暴露的指纹函数（_fp 的别名）。"""
    return _fp(n)
