#!/usr/bin/env bash
# Proxy Pool Radar · VPS 一键管理脚本
# 用法：bash install.sh
set -uo pipefail

APP_NAME="proxypool"
APP_DIR="/opt/proxypool"
SERVICE="/etc/systemd/system/${APP_NAME}.service"
CONF="${APP_DIR}/config.env"
PORT_DEFAULT=8787
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SRC_DIR}/.." && pwd)"
# shellcheck source=/dev/null
[ -f "${SRC_DIR}/caddy_cert.sh" ] && . "${SRC_DIR}/caddy_cert.sh"

C_RESET='\033[0m'; C_DIM='\033[2m'; C_OK='\033[32m'; C_WARN='\033[33m'; C_ERR='\033[31m'; C_ACC='\033[36m'

say()  { printf "%b\n" "$*"; }
ok()   { printf "${C_OK}✓${C_RESET} %s\n" "$*"; }
warn() { printf "${C_WARN}!${C_RESET} %s\n" "$*"; }
err()  { printf "${C_ERR}✗${C_RESET} %s\n" "$*"; }
hr()   { printf "${C_DIM}%s${C_RESET}\n" "------------------------------------------------------------"; }

need_root() {
  if [ "$(id -u)" -ne 0 ]; then
    err "请用 root 运行：sudo bash $0"
    exit 1
  fi
}

need_python() {
  if ! command -v python3 >/dev/null 2>&1; then
    err "缺少 python3，请先安装：apt install -y python3  或  yum install -y python3"
    exit 1
  fi
  local v
  v=$(python3 -c 'import sys;print("%d%02d"%sys.version_info[:2])')
  if [ "$v" -lt 308 ]; then
    err "Python 版本过低（需要 3.8+），当前：$(python3 -V)"
    exit 1
  fi
}

load_conf() {
  if [ -f "$CONF" ]; then
    # shellcheck disable=SC1090
    . "$CONF"
  fi
  PORT="${PORT:-$PORT_DEFAULT}"
  ADMIN_USER="${ADMIN_USER:-admin}"
}

write_conf() {
  cat > "$CONF" <<EOF
PORT=$PORT
ADMIN_USER=$ADMIN_USER
EOF
  chmod 600 "$CONF"
}

copy_files() {
  local here="$SRC_DIR"
  if [ ! -f "$here/proxypool.py" ]; then
    # 脚本被单独下载时，回退到同级目录 / 当前目录
    if [ -f "./proxypool.py" ]; then here="$(pwd)"; fi
  fi
  if [ ! -f "$here/proxypool.py" ] || [ ! -f "$here/ui_html.py" ] || [ ! -f "$here/nodes.py" ] || [ ! -f "$here/cores.py" ]; then
    err "找不到 proxypool.py / ui_html.py / nodes.py / cores.py。请在项目目录内运行本脚本。"
    exit 1
  fi
  install -m 644 "$here/proxypool.py" "$APP_DIR/proxypool.py"
  install -m 644 "$here/ui_html.py" "$APP_DIR/ui_html.py"
  install -m 644 "$here/nodes.py" "$APP_DIR/nodes.py"
  install -m 644 "$here/cores.py" "$APP_DIR/cores.py"
}

validate_deployed_code() {
  if ! python3 -m py_compile \
      "$APP_DIR/proxypool.py" "$APP_DIR/ui_html.py" \
      "$APP_DIR/nodes.py" "$APP_DIR/cores.py"; then
    err "代码自检失败，服务不会重启"
    return 1
  fi
  if ! python3 - "$APP_DIR" <<'PY'
import os, sys
app = sys.argv[1]
sys.path.insert(0, app)
import nodes, cores, proxypool
print("Python 导入自检通过：Proxy Pool Radar v%s" % proxypool.VERSION)
PY
  then
    err "模块导入失败，服务不会重启"
    return 1
  fi
}

show_service_failure() {
  err "服务启动失败，下面是实际错误日志："
  systemctl status "$APP_NAME" --no-pager -l 2>&1 || true
  say "最近 80 条日志："
  journalctl -u "$APP_NAME" -n 80 --no-pager -o cat 2>&1 || true
}

deployed_version() {
  grep -m1 '^VERSION = ' "${APP_DIR}/proxypool.py" 2>/dev/null | cut -d'"' -f2
}

make_service() {
  cat > "$SERVICE" <<EOF
[Unit]
Description=Proxy Pool Radar
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
Environment=PPR_HOME=${APP_DIR}
WorkingDirectory=${APP_DIR}
ExecStart=/usr/bin/env python3 ${APP_DIR}/proxypool.py --port ${PORT} --data ${APP_DIR}/data.db
Restart=always
RestartSec=5
LimitNOFILE=65535
StandardOutput=append:${APP_DIR}/service.log
StandardError=append:${APP_DIR}/service.log

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable "$APP_NAME" >/dev/null 2>&1
}

install_cores() {
  # 分享链接节点（vmess/vless/ss/SSR/…）必须靠 mihomo 起本地监听才能测活；
  # sing-box 只用于校验导出的配置。两者都放到 ${APP_DIR}/bin，跟 cores.py 的
  # PPR_HOME 默认路径一致。
  local bin_dir="${APP_DIR}/bin"
  local arch m_arch s_arch
  mkdir -p "$bin_dir" "$APP_DIR/run"
  arch="$(uname -m)"
  case "$arch" in
    x86_64|amd64) m_arch="amd64"; s_arch="amd64" ;;
    aarch64|arm64) m_arch="arm64"; s_arch="arm64" ;;
    armv7l|armv6l) m_arch="armv7"; s_arch="armv7" ;;
    *) warn "未识别架构 ${arch}，跳过内核下载；分享链接节点将无法测活"; return 0 ;;
  esac

  say "检查测活内核（mihomo / sing-box）…"
  python3 - "$bin_dir" "$m_arch" "$s_arch" <<'PY'
import io, json, os, subprocess, sys, tarfile, urllib.request

bin_dir, m_arch, s_arch = sys.argv[1], sys.argv[2], sys.argv[3]
changed = False

def api(repo):
    req = urllib.request.Request(
        "https://api.github.com/repos/%s/releases/latest" % repo,
        headers={"User-Agent": "proxypool-radar", "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.load(r)

def installed(path, args, needle):
    if not os.path.isfile(path) or not os.access(path, os.X_OK):
        return False
    try:
        p = subprocess.run([path] + args, capture_output=True, text=True, timeout=8)
        return needle in ((p.stdout or "") + (p.stderr or ""))
    except Exception:
        return False

def fetch(asset):
    req = urllib.request.Request(
        asset["browser_download_url"],
        headers={"User-Agent": "proxypool-radar"},
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        return r.read()

def write_exec(path, data):
    global changed
    tmp = path + ".new"
    with open(tmp, "wb") as f:
        f.write(data)
    os.chmod(tmp, 0o755)
    os.replace(tmp, path)
    changed = True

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
    path = os.path.join(bin_dir, "mihomo")
    if not name:
        print("  ! mihomo：没有适配 %s 的发行包" % m_arch)
    elif installed(path, ["-v"], tag):
        print("  ✓ mihomo 已是 %s" % tag)
    else:
        import gzip
        asset = next(a for a in assets if a["name"] == name)
        write_exec(path, gzip.decompress(fetch(asset)))
        print("  ✓ mihomo 已安装 %s" % tag)
except Exception as exc:
    print("  ! mihomo 安装失败：%s" % exc)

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
    path = os.path.join(bin_dir, "sing-box")
    if not name:
        print("  ! sing-box：没有适配 %s 的发行包" % s_arch)
    elif installed(path, ["version"], version):
        print("  ✓ sing-box 已是 %s" % version)
    else:
        asset = next(a for a in assets if a["name"] == name)
        with tarfile.open(fileobj=io.BytesIO(fetch(asset)), mode="r:gz") as tf:
            member = next((m for m in tf.getmembers()
                           if m.isfile() and os.path.basename(m.name) == "sing-box"), None)
            if not member:
                raise RuntimeError("压缩包里找不到 sing-box 可执行文件")
            data = tf.extractfile(member).read()
        write_exec(path, data)
        print("  ✓ sing-box 已安装 %s" % version)
except Exception as exc:
    print("  ! sing-box 安装失败：%s" % exc)

if changed:
    flag = os.path.join(os.path.dirname(bin_dir), "run", "cores-updated")
    with open(flag, "w") as f:
        f.write("1")
PY
  chmod 755 "$bin_dir"/mihomo "$bin_dir"/sing-box 2>/dev/null || true
}

setup_logrotate() {
  # copytruncate 不能省：systemd 用 append 重定向一直持有日志 fd，
  # 不截断文件而换 inode 的话，服务会继续往旧 inode 写，新日志全丢。
  cat > /etc/logrotate.d/proxypool <<EOF
${APP_DIR}/service.log {
  daily
  rotate 7
  maxsize 50M
  compress
  missingok
  notifempty
  copytruncate
  su root root
}
EOF
  chmod 644 /etc/logrotate.d/proxypool
  ok "已配置日志轮转（/etc/logrotate.d/proxypool）"
}

public_ip() {
  curl -s --max-time 4 https://api.ipify.org 2>/dev/null || hostname -I 2>/dev/null | awk '{print $1}'
}

do_install() {
  need_root; need_python; load_conf

  say "${C_ACC}安装 Proxy Pool Radar${C_RESET}"
  hr
  read -r -p "监听端口 [${PORT_DEFAULT}]: " input_port
  PORT="${input_port:-$PORT_DEFAULT}"
  if ! [[ "$PORT" =~ ^[0-9]+$ ]] || [ "$PORT" -lt 1 ] || [ "$PORT" -gt 65535 ]; then
    err "端口不合法"; return 1
  fi

  read -r -p "管理员用户名 [admin]: " input_user
  ADMIN_USER="${input_user:-admin}"

  read -r -s -p "管理员密码（留空自动生成）: " input_pass; echo
  [ -z "${input_pass:-}" ] && input_pass=$(python3 -c 'import secrets;print(secrets.token_urlsafe(9))')

  mkdir -p "$APP_DIR"
  copy_files
  install_cores
  write_conf

  say ""
  say "初始化数据库与管理员…"
  if ! python3 "$APP_DIR/proxypool.py" --data "$APP_DIR/data.db" --password "$input_pass" --init-only; then
    err "初始化失败"; return 1
  fi

  make_service
  setup_logrotate
  systemctl restart "$APP_NAME"
  sleep 2

  local ip; ip=$(public_ip)
  hr
  if systemctl is-active --quiet "$APP_NAME"; then
    ok "服务已启动"
  else
    err "服务启动失败，查看日志：journalctl -u ${APP_NAME} -n 50 --no-pager"
  fi

  # 域名 + HTTPS（Caddy 自动申请与续期）
  read -r -p "是否绑定域名并自动申请 HTTPS 证书？[Y/n]: " want_https
  local final_url="http://${ip:-服务器IP}:${PORT}"
  case "${want_https:-Y}" in
    n|N) warn "已跳过 HTTPS，仅内网/测试使用" ;;
    *)
      if setup_caddy; then
        final_url="https://${DOMAIN}"
      fi
      ;;
  esac

  say ""
  say "  访问地址 : ${C_ACC}${final_url}${C_RESET}"
  say "  用户名   : ${ADMIN_USER}"
  say "  密码     : ${input_pass}"
  say "  数据目录 : ${APP_DIR}"
  say "  配置文件 : ${CONF}"
  say ""
  warn "首次进入后建议：设置 → 检测参数 → 修改密码"
}

do_update() {
  need_root; need_python; load_conf

  local local_only=0
  [ "${2:-}" = "--local" ] && local_only=1

  if [ "${PPR_REEXEC:-}" != "1" ]; then
    say "${C_ACC}更新 Proxy Pool Radar${C_RESET}"
    hr
  fi

  # 只有 vps/ 的上一级才是 git 仓库；APP_DIR(/opt/proxypool) 只是部署目标目录，
  # 所以不能拿 APP_DIR 判断——那样永远判定为「非 git 仓库」，更新等于原地复制旧文件。
  #
  # 关键：bash 会把运行中的脚本读进内存。git pull 若更新了 install.sh 本身，
  # 当前进程仍在执行旧代码（2026-11-29 就因此漏掉了内核安装）。pull 完成后
  # 重新 exec 新脚本；PPR_REEXEC 标记防止死循环。
  if [ "${PPR_REEXEC:-}" != "1" ] && [ "$local_only" = "0" ] && [ -d "${REPO_DIR}/.git" ]; then
    say "拉取源码：git -C ${REPO_DIR} pull --ff-only"
    if ! git -C "$REPO_DIR" pull --ff-only; then
      err "git pull 失败，代码没有更新（私有仓库需要凭据，或本地有未提交改动）"
      say "  排查：git -C ${REPO_DIR} status && git -C ${REPO_DIR} remote -v"
      say "  确认无误后可用本地代码覆盖：bash $0 update --local"
      exit 1
    fi
    say "${C_DIM}源码已更新，重新载入更新脚本…${C_RESET}"
    PPR_REEXEC=1 exec bash "${SRC_DIR}/install.sh" update
  fi

  if [ "$local_only" = "1" ]; then
    warn "已指定 --local：跳过 git pull，直接部署当前目录的代码"
  elif [ ! -d "${REPO_DIR}/.git" ]; then
    warn "未找到 git 仓库（${REPO_DIR}/.git），直接部署当前目录的代码"
  fi

  local before
  before="$(deployed_version)"
  copy_files
  if ! validate_deployed_code; then
    exit 1
  fi
  install_cores
  setup_logrotate
  if ! systemctl restart "$APP_NAME"; then
    show_service_failure
    exit 1
  fi
  sleep 2
  if systemctl is-active --quiet "$APP_NAME"; then
    say "版本：${before:-无} → ${C_OK}$(deployed_version)${C_RESET}"
    ok "已更新并重启（数据保留）"
    say "${C_DIM}打开设置页，最底部应显示对应版本号；对不上说明没更新成功${C_RESET}"
    if [ -f "${APP_DIR}/run/cores-updated" ]; then
      python3 - "${APP_DIR}/data.db" <<'PY'
import sqlite3, sys
conn = sqlite3.connect(sys.argv[1])
conn.execute("INSERT OR REPLACE INTO settings (k, v) VALUES ('last_finish_ts', '0')")
conn.commit()
conn.close()
PY
      rm -f "${APP_DIR}/run/cores-updated"
      say "${C_DIM}测活内核有更新，已安排下一轮检测（约 30 秒内自动开始）${C_RESET}"
    fi
  else
    show_service_failure
    exit 1
  fi
}

do_uninstall() {
  need_root
  say "${C_ACC}卸载 Proxy Pool Radar${C_RESET}"
  hr
  systemctl stop "$APP_NAME" 2>/dev/null
  systemctl disable "$APP_NAME" 2>/dev/null
  rm -f "$SERVICE"
  systemctl daemon-reload

  read -r -p "是否同时删除数据（${APP_DIR}，含数据库与密码）？[y/N]: " del
  if [ "${del:-N}" = "y" ] || [ "${del:-N}" = "Y" ]; then
    rm -rf "$APP_DIR"
    ok "已卸载并删除数据"
  else
    ok "已卸载服务，数据保留在 ${APP_DIR}"
  fi
}

do_clean() {
  need_root; need_python; load_conf
  say "${C_ACC}清理缓存${C_RESET}"
  hr
  say "将清理：过期代理与归属地缓存（30 天）、历史轮次（保留最近 10 条）、登录失败记录（24 小时）、SQLite 空闲页（每周一次）。"
  read -r -p "确认执行？[y/N]: " go
  if [ "${go:-N}" != "y" ] && [ "${go:-N}" != "Y" ]; then
    warn "已取消"; return 0
  fi

  systemctl stop "$APP_NAME" 2>/dev/null
  python3 - "$APP_DIR" <<'PY'
import os, sys
app = sys.argv[1]
db = os.path.join(app, "data.db")
if not os.path.exists(db):
    print("数据库不存在，跳过"); raise SystemExit
sys.path.insert(0, app)
import proxypool
conn = proxypool.db_connect(db)
proxypool.cleanup_all(conn)
conn.close()
print("清理完成")
PY

  systemctl start "$APP_NAME"
  sleep 1
  ok "清理完成，服务已重启"
}

do_status() {
  load_conf
  hr
  if systemctl is-active --quiet "$APP_NAME" 2>/dev/null; then
    ok "运行中 · 端口 ${PORT}"
    say "  最近日志：journalctl -u ${APP_NAME} -n 20 --no-pager"
  else
    warn "未运行"
  fi
  if [ -f "${APP_DIR}/data.db" ]; then
    python3 - "$APP_DIR" <<'PY'
import os, sqlite3, sys
db = os.path.join(sys.argv[1], "data.db")
conn = sqlite3.connect(db); conn.row_factory = sqlite3.Row
p = conn.execute("SELECT COUNT(*) c FROM proxies").fetchone()["c"]
r = conn.execute("SELECT phase, checked, total, alive FROM runs ORDER BY id DESC LIMIT 1").fetchone()
print("  代理总数：%d" % p)
if r:
    print("  最近一轮：%s · %d/%d · 存活 %d" % (r["phase"], r["checked"], r["total"], r["alive"]))
PY
  fi
}

menu() {
  while true; do
    load_conf
    say ""
    say "${C_ACC}Proxy Pool Radar${C_RESET} ${C_DIM}v2.1.0${C_RESET}"
    hr
    say "  1) 安装"
    say "  2) 更新"
    say "  3) 卸载"
    say "  4) 清理缓存"
    say "  5) 查看状态"
    say "  0) 退出"
    hr
    read -r -p "请选择: " choice
    case "$choice" in
      1) do_install ;;
      2) do_update ;;
      3) do_uninstall ;;
      4) do_clean ;;
      5) do_status ;;
      0) exit 0 ;;
      *) warn "无效选项" ;;
    esac
  done
}

if [ $# -gt 0 ]; then
  case "$1" in
    install) do_install ;;
    update) do_update "$@" ;;
    uninstall) do_uninstall ;;
    clean) do_clean ;;
    status) do_status ;;
    *) err "未知命令：$1（可用：install / update / uninstall / clean / status）"; exit 1 ;;
  esac
else
  menu
fi
