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
import threading
import time

BASE_DIR = os.environ.get("PPR_HOME", "/opt/proxypool")
BIN_DIR = os.path.join(BASE_DIR, "bin")
RUN_DIR = os.path.join(BASE_DIR, "run")
PID_FILE = os.path.join(RUN_DIR, "mihomo.pid")
PORT_BASE = 39000
PORT_SPAN = 100
MAX_BATCH = 32
KERNEL_WAIT_SEC = 3.0
UDP_PROTOS = frozenset(("hysteria", "hysteria2", "hy2", "tuic"))
DEF_PRECHECK_WORKERS = 256
DEF_PRECHECK_TIMEOUT = 1.2
ACTIVE_PROC = None
ACTIVE_LOCK = threading.Lock()


class StopRequested(Exception):
    """内核测活收到停止请求：向上抛，交回 run_pipeline 统一收尾。"""
    pass

# 内核版本与镜像：优先从本项目 Releases 下载，上游仓库只作兜底。
# 换版本时同时更新这里的版本号，并把新二进制传到 cores-v1 Release。
CORE_VERSIONS = {"mihomo": "v1.19.34", "singbox": "v1.14.6"}
MIRROR_RELEASE = "https://github.com/w243420707/cf-proxy-radar/releases/download/cores-v1"
ARCH_MAP = {
    "x86_64": "amd64", "amd64": "amd64",
    "aarch64": "arm64", "arm64": "arm64",
}

TYPE_MAP = {
    "vmess": "vmess", "vless": "vless", "trojan": "trojan", "ss": "ss",
    "ssr": "ssr", "hysteria": "hysteria", "hysteria2": "hysteria2",
    "tuic": "tuic", "anytls": "anytls",
    "socks5": "socks5", "http": "http", "https": "http",
}

# mihomo 各协议认的凭据字段名
SECRET_KEY = {
    "vmess": "uuid", "vless": "uuid", "trojan": "password", "ss": "password",
    "ssr": "password", "hysteria": "auth", "hysteria2": "password",
    "tuic": "password", "anytls": "password",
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
    inst = []
    for key in ("mihomo", "singbox"):
        want = CORE_VERSIONS[key].lstrip("v")
        if not force and st.get(key, {}).get("ok") and st.get(key, {}).get("ver") == want:
            continue
        path = os.path.join(BIN_DIR, "mihomo" if key == "mihomo" else "sing-box")
        try:
            install_core(key, path)
            print("[内核] %s %s 已就绪" % (key, CORE_VERSIONS[key]), flush=True)
            inst.append(key)
        except Exception as exc:
            print("[内核] %s 下载失败：%s" % (key, exc), flush=True)

    return core_status(), bool(inst)


def _core_arch():
    import platform
    return ARCH_MAP.get(platform.machine().lower())


def _download(url, timeout=180):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "proxypool-radar"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _write_exec(path, data):
    tmp = path + ".new"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.chmod(tmp, 0o755)
    os.replace(tmp, path)


def install_core(key, path, force=False):
    """下载安装单个内核：优先本项目 Releases，失败回退上游官方 Release。

    key 为 mihomo / singbox；path 是落盘路径。不依赖调用方，install.sh
    也能通过 `python3 -c` 直接复用这份逻辑。
    """
    import gzip
    import io
    import tarfile

    arch = _core_arch()
    if not arch:
        import platform
        raise RuntimeError("未识别架构 %s" % platform.machine())
    ver = CORE_VERSIONS[key]
    os.makedirs(os.path.dirname(path), exist_ok=True)

    mirror_name = "ppr-%s-%s.%s" % (
        "mihomo" if key == "mihomo" else "singbox", arch,
        "gz" if key == "mihomo" else "tar.gz",
    )
    mirror_url = "%s/%s" % (MIRROR_RELEASE, mirror_name)
    upstream_repo = "MetaCubeX/mihomo" if key == "mihomo" else "SagerNet/sing-box"
    errors = []

    def extract(raw):
        if key == "mihomo":
            return gzip.decompress(raw)
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tf:
            member = next((m for m in tf.getmembers()
                           if m.isfile() and os.path.basename(m.name) == "sing-box"), None)
            if not member:
                raise RuntimeError("压缩包里找不到 sing-box 可执行文件")
            return tf.extractfile(member).read()

    # 1) 本项目镜像（固定版本、已校验，首选）
    try:
        print("[内核] 从项目镜像下载 %s %s（%s）…" % (key, ver, arch), flush=True)
        _write_exec(path, extract(_download(mirror_url)))
        return
    except Exception as exc:
        errors.append("镜像：%s" % exc)

    # 2) 上游官方 Release（镜像不可用时兜底，锁定同一版本，避免漂移）
    try:
        api = "https://api.github.com/repos/%s/releases/tags/%s" % (upstream_repo, ver)
        rel = json.loads(_download(api, timeout=25))
        plain = ver[1:] if ver.startswith("v") else ver
        if key == "mihomo":
            wanted = [
                "mihomo-linux-%s-%s.gz" % (arch, ver),
                "mihomo-linux-%s-v1-%s.gz" % (arch, ver),
                "mihomo-linux-%s-compatible-%s.gz" % (arch, ver),
            ]
        else:
            wanted = [
                "sing-box-%s-linux-%s.tar.gz" % (plain, arch),
                "sing-box-%s-linux-%s-glibc.tar.gz" % (plain, arch),
                "sing-box-%s-linux-%s-musl.tar.gz" % (plain, arch),
            ]
        names = [a.get("name", "") for a in rel.get("assets", [])]
        name = next((w for w in wanted if w in names), None)
        if not name:
            prefix = ("mihomo-linux-%s-" % arch) if key == "mihomo" else ("sing-box-%s-linux-%s" % (plain, arch))
            name = next((n for n in names if n.startswith(prefix) and n.endswith(".gz" if key == "mihomo" else ".tar.gz")), None)
        if not name:
            raise RuntimeError("上游没有适配 %s 的发行包" % arch)
        asset = next(a for a in rel["assets"] if a.get("name") == name)
        _write_exec(path, extract(_download(asset["browser_download_url"])))
        return
    except Exception as exc:
        errors.append("上游：%s" % exc)

    raise RuntimeError("；".join(errors))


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
    # alterId / cipher 是 VMess 专用字段；VLESS 协议没有这两个字段，
    # 一旦写进配置，mihomo 会判整个配置文件非法而拒绝启动，
    # 导致这一批所有节点的 listener 都起不来（表现为全部"启动超时"）。
    if proto == "vmess":
        lines.append('    alterId: %d' % int(params.get("aid") or 0))
        lines.append('    cipher: %s' % _yaml_quote(params.get("scy") or "auto"))
    if proto in ("vmess", "vless") and params.get("flow"):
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
    if proto == "hysteria":
        # mihomo 的 hysteria v1：auth 是字符串凭据，up/down 单位 Mbps
        up = params.get("upmbps") or params.get("up")
        down = params.get("downmbps") or params.get("down")
        if up:
            lines.append('    up: "%s Mbps"' % up)
        if down:
            lines.append('    down: "%s Mbps"' % down)
        if params.get("sni"):
            lines.append('    sni: %s' % _yaml_quote(params["sni"]))
        if params.get("alpn"):
            lines.append('    alpn: [%s]' % _yaml_quote(params["alpn"]))
        if params.get("insecure"):
            lines.append('    skip-cert-verify: true')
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
    """返回 (配置文本, 可用节点在原列表中的位置)。

    内核不认的节点不再产生 listener；调用方据此对齐等待端口与结果位置，
    避免为不存在的 listener 空等整个 deadline。
    """
    blocks = []
    listeners = []
    valid = []
    for i, node in enumerate(nodes):
        block = _proxy_block("n%d" % i, node)
        if not block:
            continue
        valid.append(i)
        blocks.append(block)
        listeners.append(
            '  - {name: "in%d", type: socks, listen: 127.0.0.1, port: %d, proxy: "n%d"}'
            % (i, base + i, i)
        )
    # listener 已用 proxy: 指定出口，不需要 global 模式（global 模式又没配全局
    # proxy 时，部分内核版本会直接拒载）。用默认 rule 模式 + MATCH,DIRECT 最稳。
    head = ["log-level: silent", "proxies:"]
    text = "\n".join(head + blocks + ["listeners:"] + listeners + ["rules:", "  - MATCH,DIRECT", ""])
    return text, valid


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


def _wait_ports(ports, deadline, proc=None, stop_event=None):
    for p in ports:
        while time.time() < deadline:
            if stop_event is not None and stop_event.is_set():
                return False
            # 配置非法时 mihomo 会立刻退出，没必要空等满 deadline
            if proc is not None and proc.poll() is not None:
                return False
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


def _tcp_probe_one(node, timeout):
    """连一个节点的 host:port。DNS 在本线程解析，外层 wait 负责兜底超时。"""
    host = node.get("server")
    try:
        port = int(node.get("port") or 0)
    except (TypeError, ValueError):
        return False
    if not host or not (0 < port < 65536):
        return False
    try:
        infos = socket.getaddrinfo(host, port, socket.AF_UNSPEC, socket.SOCK_STREAM)
    except Exception:
        return False
    for family, stype, proto, _canon, sa in infos:
        s = None
        try:
            s = socket.socket(family, stype, proto)
            s.settimeout(timeout)
            if s.connect_ex(sa) == 0:
                return True
        except Exception:
            pass
        finally:
            if s is not None:
                s.close()
    return False


def tcp_precheck(nodes, timeout=DEF_PRECHECK_TIMEOUT, workers=DEF_PRECHECK_WORKERS,
                 stop_event=None, stats=None, progress=None, budget=None):
    """高并发 TCP 预筛，返回与 nodes 等长的通过标记。

    UDP 协议（hysteria/tuic 等）一律放行：TCP 连不通不代表节点不可用。

    并发用固定窗口：在飞的探测数最多 workers*2，内存与节点数无关。老实现一次性
    submit 全部节点，60 万个节点光 Future 和队列就吃掉几百 MB，这是「预筛时内存飙高」的根因。

    时间预算按规模算（每节点最坏 timeout，workers 路并行），跑不完的按「没测到 = 本轮跳过」
    处理并记进 stats，避免一个卡死的 DNS 把整轮拖死。
    """
    flags = [True] * len(nodes)
    if not nodes:
        return flags
    from concurrent.futures import ThreadPoolExecutor, FIRST_COMPLETED, wait

    todo = [i for i, n in enumerate(nodes)
            if str(n.get("proto") or "").lower() not in UDP_PROTOS]
    if stats is not None:
        stats.update({"total": len(nodes), "tcp": len(todo), "tested": 0, "untested": 0})
    if not todo:
        return flags
    # 先按「不通」处理，测通再翻回 True；没测到的自然保持 False
    for i in todo:
        flags[i] = False

    workers = max(1, min(workers, len(todo)))
    window = max(64, workers * 2)
    if budget is None:
        waves = (len(todo) + workers - 1) // workers
        budget = max(30.0, min(1800.0, waves * (timeout + 0.1) * 1.3 + 10))
    deadline = time.time() + float(budget)
    t0 = time.time()

    tested = 0
    inflight = {}
    ex = ThreadPoolExecutor(max_workers=workers)
    try:
        pos = 0
        last_note = 0.0
        while inflight or pos < len(todo):
            while pos < len(todo) and len(inflight) < window:
                i = todo[pos]
                pos += 1
                inflight[ex.submit(_tcp_probe_one, nodes[i], timeout)] = i
            if not inflight:
                break
            remain = deadline - time.time()
            if remain <= 0:
                break
            done, _ = wait(inflight, timeout=min(remain, 1.0), return_when=FIRST_COMPLETED)
            for fut in done:
                i = inflight.pop(fut)
                tested += 1
                try:
                    if fut.result():
                        flags[i] = True
                except Exception:
                    pass
            if progress is not None and time.time() - last_note >= 5.0:
                last_note = time.time()
                try:
                    progress(tested, len(todo))
                except Exception:
                    pass
            if stop_event is not None and stop_event.is_set():
                raise StopRequested("用户手动停止")
    finally:
        # 不等待卡在 DNS 里的线程：它们到超时自己会退出，内核测活不跟着一起卡
        ex.shutdown(wait=False)

    if stats is not None:
        stats["tested"] = tested
        stats["untested"] = len(todo) - tested
        stats["elapsed_ms"] = int((time.time() - t0) * 1000)
    return flags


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
        proc.wait(timeout=0.8)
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


def _probe_chunk(chunk, results, offset, timeout, workers, mihomo, pp, depth=0,
                 stop_event=None, progress=None, indices=None):
    """启动一个 mihomo 进程探完 chunk；若内核拒载整份配置，对半拆开重试。

    results / indices 用节点列表中的全局位置寻址；progress 收到的是节点 id 与结果，
    这样拆分后的子集也不会把结果写到别的节点上。
    """
    global ACTIVE_PROC
    if not chunk:
        return
    if stop_event is not None and stop_event.is_set():
        raise StopRequested("用户手动停止")
    if indices is None:
        indices = list(range(offset, offset + len(chunk)))
    ids = [n.get("id", indices[i]) if isinstance(n, dict) else indices[i]
           for i, n in enumerate(chunk)]

    os.makedirs(RUN_DIR, exist_ok=True)
    base = _pick_base(len(chunk))
    cfg_path = os.path.join(RUN_DIR, "mihomo-%d.yaml" % os.getpid())
    proc = None
    log_path = os.path.join(RUN_DIR, "mihomo-launch.log")
    valid = []
    try:
        cfg_text, valid = _mihomo_config(chunk, base)
        with open(cfg_path, "w", encoding="utf-8") as f:
            f.write(cfg_text)
        invalid = [i for i in range(len(chunk)) if i not in valid]
        for i in invalid:
            results[indices[i]] = {"alive": False, "latency_ms": 0,
                                   "exit_ip": None, "error": "unsupported protocol"}
        if invalid and progress is not None:
            progress([ids[i] for i in invalid], [results[indices[i]] for i in invalid])
        if not valid:
            return

        with open(log_path, "w", encoding="utf-8", errors="replace") as logf:
            proc = subprocess.Popen(
                [mihomo, "-f", cfg_path],
                stdout=logf,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        with open(PID_FILE, "w") as f:
            f.write(str(proc.pid))
        with ACTIVE_LOCK:
            ACTIVE_PROC = proc
        ports = [base + i for i in valid]
        if not _wait_ports(ports, time.time() + KERNEL_WAIT_SEC, proc, stop_event):
            if stop_event is not None and stop_event.is_set():
                raise StopRequested("用户手动停止")
            detail = ""
            try:
                detail = open(log_path, encoding="utf-8", errors="replace").read().strip()
                detail = " ".join(detail.splitlines()[-3:])[:160]
            except Exception:
                pass
            err = ("内核拒绝配置: " + detail) if detail else "mihomo 启动超时"
            if len(valid) == 1:
                i = valid[0]
                results[indices[i]] = {"alive": False, "latency_ms": 0, "exit_ip": None, "error": err}
                if progress is not None:
                    progress([ids[i]], [results[indices[i]]])
                return
            mid = len(valid) // 2
            _stop(proc)
            proc = None
            for part in (valid[:mid], valid[mid:]):
                _probe_chunk([chunk[i] for i in part], results, offset, timeout, workers,
                             mihomo, pp, depth + 1, stop_event, progress,
                             [indices[i] for i in part])
            return

        proxies = [{"id": ids[i], "proto": "socks5", "host": "127.0.0.1", "port": base + i}
                   for i in valid]
        probed = pp.check_proxies_batch(proxies, timeout, workers=workers, stop_event=stop_event)
        if stop_event is not None and stop_event.is_set():
            raise StopRequested("用户手动停止")
        out = []
        for i in valid:
            res = probed.get(ids[i]) or {"alive": False, "latency_ms": 0,
                                         "exit_ip": None, "error": "timeout"}
            results[indices[i]] = res
            out.append(res)
        if progress is not None:
            progress([ids[i] for i in valid], out)
    except StopRequested:
        raise
    except Exception as exc:
        out = []
        for i in (valid or list(range(len(chunk)))):
            results[indices[i]] = {"alive": False, "latency_ms": 0,
                                   "exit_ip": None, "error": str(exc)[:120]}
            out.append(results[indices[i]])
        if progress is not None:
            progress([ids[i] for i in (valid or range(len(chunk)))], out)
    finally:
        with ACTIVE_LOCK:
            if ACTIVE_PROC is proc:
                ACTIVE_PROC = None
        _stop(proc)
        try:
            os.remove(cfg_path)
        except Exception:
            pass
        try:
            os.remove(PID_FILE)
        except Exception:
            pass


def probe_nodes(nodes, timeout=2.0, workers=80, batch=MAX_BATCH,
                stop_event=None, progress=None):
    """批量探测节点，返回与 nodes 等长的结果列表。

    每批启动一个 mihomo 进程，批内每节点一个 socks listener，
    再用 check_proxy 走真实 HTTP 请求拿延迟与出口 IP。
    内核拒载整份配置时对半拆分重试，隔离坏节点。
    stop_event 置位后立即终止内核并向上抛出停止请求；progress 每完成一小批回写一次进度。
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
        if stop_event is not None and stop_event.is_set():
            raise StopRequested("用户手动停止")
        chunk = nodes[start:start + batch]
        _probe_chunk(chunk, results, start, timeout, workers, mihomo, _pp,
                     stop_event=stop_event, progress=progress)
    return results


def stop_current_probe():
    """停止按钮立即调用：杀掉当前 mihomo 进程组，让探测 socket 马上结束。"""
    with ACTIVE_LOCK:
        proc = ACTIVE_PROC
    if proc is not None:
        _stop(proc)
        return
    try:
        pid = int(open(PID_FILE, "r").read().strip() or 0)
    except Exception:
        pid = 0
    if pid:
        try:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
        except Exception:
            pass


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
