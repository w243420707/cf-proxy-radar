# cores.py ── mihomo / sing-box 内核管理与批量测活
#
# 设计：mihomo 单进程 + 每节点一个本地 socks listener，探测时复用
# proxypool.check_proxy 走真实 HTTP 请求，拿到真实延迟与出口 IP。

import atexit
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time

BASE_DIR = os.environ.get("PPR_HOME", "/opt/proxypool")
BIN_DIR = os.path.join(BASE_DIR, "bin")
RUN_DIR = os.path.join(BASE_DIR, "run")
PID_FILE = os.path.join(RUN_DIR, "mihomo.pid")
PORT_BASE = 39000
PORT_SPAN = 100
MAX_BATCH = 100

TYPE_MAP = {
    "vmess": "vmess", "vless": "vless", "trojan": "trojan", "ss": "ss",
    "ssr": "ssr", "hysteria2": "hysteria2", "tuic": "tuic", "anytls": "anytls",
    "socks5": "socks5", "http": "http", "https": "http",
}

# mihomo 各协议认的凭据字段名
SECRET_KEY = {
    "vmess": "uuid", "vless": "uuid", "trojan": "password", "ss": "password",
    "ssr": "password", "hysteria2": "password", "tuic": "password", "anytls": "password",
    "socks5": "username", "http": "username",
}


def _bin(name):
    path = os.path.join(BIN_DIR, name)
    if os.path.isfile(path) and os.access(path, os.X_OK):
        return path
    return None


def core_status():
    """返回 {'mihomo': {ok,ver,path}, 'singbox': {ok,ver,path}}"""
    out = {}
    for key, name, args in (("mihomo", "mihomo", ["-v"]), ("singbox", "sing-box", ["version"])):
        path = _bin(name)
        if not path:
            out[key] = {"ok": False, "ver": "", "path": ""}
            continue
        try:
            p = subprocess.run([path] + args, capture_output=True, text=True, timeout=8)
            txt = (p.stdout or "") + (p.stderr or "")
            m = re.search(r"v?(\d+\.\d+\.\d+)", txt)
            out[key] = {"ok": p.returncode == 0, "ver": m.group(1) if m else "", "path": path}
        except Exception:
            out[key] = {"ok": False, "ver": "", "path": path}
    return out


def ensure_cores(force=False):
    """启动时自检测活内核，缺失则自动下载。

    返回 (status, changed)。下载失败只告警、不阻止服务启动：普通 ip:port
    代理不依赖内核，仍能正常测活。这样即使旧版 install.sh 因自更新漏装
    内核，只要新代码部署上去，进程重启就会自己补齐。
    """
    try:
        os.makedirs(BIN_DIR, exist_ok=True)
        os.makedirs(RUN_DIR, exist_ok=True)
    except Exception as exc:
        print("[内核] 无法创建目录 %s：%s" % (BIN_DIR, exc), flush=True)
        return core_status(), False

    st = core_status()
    if not force and st.get("mihomo", {}).get("ok") and st.get("singbox", {}).get("ok"):
        return st, False

    import gzip
    import io
    import platform
    import tarfile
    import urllib.request

    machine = platform.machine().lower()
    if machine in ("x86_64", "amd64"):
        m_arch = s_arch = "amd64"
    elif machine in ("aarch64", "arm64"):
        m_arch = s_arch = "arm64"
    elif machine in ("armv7l", "armv6l"):
        m_arch = s_arch = "armv7"
    else:
        print("[内核] 未识别架构 %s，跳过自动下载；分享链接节点将无法测活" % machine, flush=True)
        return st, False

    def api(repo):
        req = urllib.request.Request(
            "https://api.github.com/repos/%s/releases/latest" % repo,
            headers={"User-Agent": "proxypool-radar", "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(req, timeout=25) as resp:
            return json.load(resp)

    def fetch(asset):
        req = urllib.request.Request(
            asset["browser_download_url"],
            headers={"User-Agent": "proxypool-radar"},
        )
        with urllib.request.urlopen(req, timeout=180) as resp:
            return resp.read()

    def write_exec(path, data):
        tmp = path + ".new"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.chmod(tmp, 0o755)
        os.replace(tmp, path)

    changed = False

    if force or not st.get("mihomo", {}).get("ok"):
        try:
            rel = api("MetaCubeX/mihomo")
            tag = rel.get("tag_name", "")
            assets = [a for a in rel.get("assets", []) if a.get("name")]
            names = [a["name"] for a in assets]
            preferred = [
                "mihomo-linux-%s-%s.gz" % (m_arch, tag),
                "mihomo-linux-%s-v1-%s.gz" % (m_arch, tag),
                "mihomo-linux-%s-compatible-%s.gz" % (m_arch, tag),
            ]
            name = next((p for p in preferred if p in names), None)
            if not name:
                name = next((n for n in names if n.startswith("mihomo-linux-%s-" % m_arch)
                             and n.endswith(".gz") and tag in n), None)
            if not name:
                print("[内核] mihomo：没有适配 %s 的发行包" % m_arch, flush=True)
            else:
                print("[内核] 正在下载 mihomo %s（约 20MB）…" % tag, flush=True)
                asset = next(a for a in assets if a["name"] == name)
                write_exec(os.path.join(BIN_DIR, "mihomo"), gzip.decompress(fetch(asset)))
                print("[内核] mihomo %s 已就绪" % tag, flush=True)
                changed = True
        except Exception as exc:
            print("[内核] mihomo 下载失败：%s" % exc, flush=True)

    if force or not st.get("singbox", {}).get("ok"):
        try:
            rel = api("SagerNet/sing-box")
            tag = rel.get("tag_name", "")
            version = tag[1:] if tag.startswith("v") else tag
            assets = [a for a in rel.get("assets", []) if a.get("name")]
            names = [a["name"] for a in assets]
            preferred = [
                "sing-box-%s-linux-%s.tar.gz" % (version, s_arch),
                "sing-box-%s-linux-%s-glibc.tar.gz" % (version, s_arch),
                "sing-box-%s-linux-%s-musl.tar.gz" % (version, s_arch),
            ]
            name = next((p for p in preferred if p in names), None)
            if not name:
                name = next((n for n in names if n.startswith("sing-box-%s-linux-%s" % (version, s_arch))
                             and n.endswith(".tar.gz")), None)
            if not name:
                print("[内核] sing-box：没有适配 %s 的发行包" % s_arch, flush=True)
            else:
                print("[内核] 正在下载 sing-box %s（约 30MB）…" % version, flush=True)
                asset = next(a for a in assets if a["name"] == name)
                with tarfile.open(fileobj=io.BytesIO(fetch(asset)), mode="r:gz") as tf:
                    member = next((m for m in tf.getmembers()
                                   if m.isfile() and os.path.basename(m.name) == "sing-box"), None)
                    if not member:
                        raise RuntimeError("压缩包里找不到 sing-box 可执行文件")
                    data = tf.extractfile(member).read()
                write_exec(os.path.join(BIN_DIR, "sing-box"), data)
                print("[内核] sing-box %s 已就绪" % version, flush=True)
                changed = True
        except Exception as exc:
            print("[内核] sing-box 下载失败：%s" % exc, flush=True)

    return core_status(), changed


def _yaml_quote(v):
    s = str(v).replace("\\", "\\\\").replace('"', '\\"')
    return '"%s"' % s


def _proxy_block(name, node):
    proto = (node.get("proto") or "").lower()
    ctype = TYPE_MAP.get(proto)
    if not ctype:
        return None
    params = node.get("params") or {}
    lines = ['  - name: %s' % _yaml_quote(name), '    type: %s' % ctype]
    lines.append('    server: %s' % _yaml_quote(node.get("server", "")))
    lines.append('    port: %d' % int(node.get("port") or 0))

    secret = node.get("secret") or params.get("password") or params.get("uuid") or ""
    skey = SECRET_KEY.get(proto)
    if proto in ("socks5", "http"):
        if secret:
            lines.append('    username: %s' % _yaml_quote(secret))
        if params.get("password"):
            lines.append('    password: %s' % _yaml_quote(params["password"]))
    elif skey and secret:
        lines.append('    %s: %s' % (skey, _yaml_quote(secret)))

    if proto == "ss":
        lines.append('    cipher: %s' % _yaml_quote(params.get("method") or "aes-256-gcm"))
        if params.get("plugin"):
            lines.append('    plugin: %s' % _yaml_quote(params["plugin"]))
            if params.get("plugin_opts"):
                lines.append('    plugin-opts: %s' % _yaml_quote(params["plugin_opts"]))
    if proto == "ssr":
        lines.append('    cipher: %s' % _yaml_quote(params.get("method") or "aes-256-cfb"))
        lines.append('    protocol: %s' % _yaml_quote(params.get("protocol") or "origin"))
        lines.append('    obfs: %s' % _yaml_quote(params.get("obfs") or "plain"))
    if proto in ("vmess", "vless"):
        lines.append('    alterId: %d' % int(params.get("aid") or 0))
        lines.append('    cipher: %s' % _yaml_quote(params.get("scy") or "auto"))
        if params.get("flow"):
            lines.append('    flow: %s' % _yaml_quote(params["flow"]))
    if proto in ("vmess", "vless", "trojan"):
        network = params.get("network") or "tcp"
        lines.append('    network: %s' % network)
        if network == "ws":
            opts = []
            if params.get("path"):
                opts.append("path: %s" % _yaml_quote(params["path"]))
            if params.get("host"):
                opts.append("headers: {Host: %s}" % _yaml_quote(params["host"]))
            if opts:
                lines.append("    ws-opts: {%s}" % ", ".join(opts))
        if network == "grpc":
            svc = params.get("path") or params.get("serviceName") or params.get("service_name")
            if svc:
                lines.append("    grpc-opts: {grpc-service-name: %s}" % _yaml_quote(svc))
        if params.get("security") in ("tls", "reality") or params.get("sni"):
            lines.append('    tls: true')
            if params.get("sni"):
                lines.append('    servername: %s' % _yaml_quote(params["sni"]))
            if params.get("alpn"):
                lines.append('    alpn: [%s]' % _yaml_quote(params["alpn"]))
            if params.get("insecure"):
                lines.append('    skip-cert-verify: true')
            if params.get("security") == "reality":
                lines.append('    reality-opts: {public-key: %s, short-id: %s}'
                             % (_yaml_quote(params.get("pbk", "")), _yaml_quote(params.get("sid", ""))))
    if proto == "hysteria2":
        if params.get("sni"):
            lines.append('    sni: %s' % _yaml_quote(params["sni"]))
        if params.get("obfs_password"):
            lines.append('    obfs: %s' % _yaml_quote(params.get("obfs") or "salamander"))
            lines.append('    obfs-password: %s' % _yaml_quote(params["obfs_password"]))
        if params.get("insecure"):
            lines.append('    skip-cert-verify: true')
    if proto == "tuic":
        if params.get("sni"):
            lines.append('    sni: %s' % _yaml_quote(params["sni"]))
        if params.get("alpn"):
            lines.append('    alpn: [%s]' % _yaml_quote(params["alpn"]))
        if params.get("congestion_control"):
            lines.append('    congestion-controller: %s' % _yaml_quote(params["congestion_control"]))
        if params.get("insecure"):
            lines.append('    skip-cert-verify: true')
    if proto == "anytls":
        if params.get("sni"):
            lines.append('    sni: %s' % _yaml_quote(params["sni"]))
        if params.get("insecure"):
            lines.append('    skip-cert-verify: true')
    return "\n".join(lines)


def _mihomo_config(nodes, base):
    blocks = []
    listeners = []
    for i, node in enumerate(nodes):
        block = _proxy_block("n%d" % i, node)
        if not block:
            continue
        blocks.append(block)
        listeners.append(
            '  - {name: "in%d", type: socks, listen: 127.0.0.1, port: %d, proxy: "n%d"}'
            % (i, base + i, i)
        )
    head = ["log-level: silent", "mode: global", "proxies:"]
    return "\n".join(head + blocks + ["listeners:"] + listeners + ['rules: ["MATCH,DIRECT"]', ""])


def _port_free(base, span):
    for p in range(base, base + span):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", p))
        except OSError:
            return False
        finally:
            s.close()
    return True


def _pick_base(span):
    for i in range(5):
        base = PORT_BASE + i * span
        if _port_free(base, span):
            return base
    return PORT_BASE


def _wait_ports(ports, deadline):
    for p in ports:
        while time.time() < deadline:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(0.4)
            try:
                if s.connect_ex(("127.0.0.1", p)) == 0:
                    break
            finally:
                s.close()
            time.sleep(0.15)
        else:
            return False
    return True


def _stop(proc):
    if proc is None or proc.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except Exception:
        try:
            proc.terminate()
        except Exception:
            pass
    try:
        proc.wait(timeout=3)
    except Exception:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            pass


def sweep_stale():
    """启动时清掉上次遗留的 mihomo 进程与临时文件。"""
    try:
        if os.path.isfile(PID_FILE):
            pid = int(open(PID_FILE).read().strip() or 0)
            if pid:
                try:
                    os.killpg(os.getpgid(pid), signal.SIGTERM)
                except Exception:
                    pass
    except Exception:
        pass
    try:
        os.makedirs(RUN_DIR, exist_ok=True)
        for f in os.listdir(RUN_DIR):
            if f.startswith("mihomo-") or f == "mihomo.pid":
                try:
                    os.remove(os.path.join(RUN_DIR, f))
                except Exception:
                    pass
    except Exception:
        pass


def probe_nodes(nodes, timeout=2.0, workers=80, batch=MAX_BATCH):
    """批量探测节点，返回与 nodes 等长的结果列表。

    每批启动一个 mihomo 进程，批内每节点一个 socks listener，
    再用 check_proxy 走真实 HTTP 请求拿延迟与出口 IP。
    """
    results = [{"alive": False, "latency_ms": 0, "exit_ip": None, "error": "not checked"} for _ in nodes]
    mihomo = _bin("mihomo")
    if not mihomo:
        for r in results:
            r["error"] = "mihomo 未安装"
        return results
    if not nodes:
        return results

    import proxypool as _pp  # 延迟导入，避免循环依赖

    os.makedirs(RUN_DIR, exist_ok=True)
    for start in range(0, len(nodes), batch):
        chunk = nodes[start:start + batch]
        base = _pick_base(len(chunk))
        cfg_path = os.path.join(RUN_DIR, "mihomo-%d.yaml" % os.getpid())
        with open(cfg_path, "w", encoding="utf-8") as f:
            f.write(_mihomo_config(chunk, base))

        proc = None
        try:
            proc = subprocess.Popen(
                [mihomo, "-f", cfg_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            with open(PID_FILE, "w") as f:
                f.write(str(proc.pid))
            ports = [base + i for i in range(len(chunk))]
            if not _wait_ports(ports, time.time() + 8):
                for i in range(len(chunk)):
                    results[start + i] = {"alive": False, "latency_ms": 0, "exit_ip": None,
                                          "error": "mihomo 启动超时"}
                continue

            proxies = [{"id": i, "proto": "socks5", "host": "127.0.0.1", "port": base + i}
                       for i in range(len(chunk))]
            probed = _pp.check_proxies_batch(proxies, timeout, workers=workers)
            for i in range(len(chunk)):
                results[start + i] = probed.get(i) or {
                    "alive": False, "latency_ms": 0, "exit_ip": None, "error": "timeout"}
        except Exception as exc:
            for i in range(len(chunk)):
                results[start + i] = {"alive": False, "latency_ms": 0, "exit_ip": None, "error": str(exc)[:120]}
        finally:
            _stop(proc)
            try:
                os.remove(cfg_path)
            except Exception:
                pass
            try:
                os.remove(PID_FILE)
            except Exception:
                pass
    return results


def validate_singbox(cfg):
    """用 sing-box check 验证导出的配置；内核缺失时返回 (None, '未安装')。"""
    path = _bin("sing-box")
    if not path:
        return None, "sing-box 未安装"
    tmp = os.path.join(RUN_DIR, "singbox-check.json")
    os.makedirs(RUN_DIR, exist_ok=True)
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False)
        p = subprocess.run([path, "check", "-c", tmp], capture_output=True, text=True, timeout=15)
        return p.returncode == 0, (p.stderr or p.stdout or "")[:300]
    except Exception as exc:
        return False, str(exc)[:300]
    finally:
        try:
            os.remove(tmp)
        except Exception:
            pass


atexit.register(sweep_stale)
