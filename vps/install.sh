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
  if [ ! -f "$here/proxypool.py" ] || [ ! -f "$here/ui_html.py" ]; then
    err "找不到 proxypool.py / ui_html.py。请在项目目录内运行本脚本。"
    exit 1
  fi
  install -m 644 "$here/proxypool.py" "$APP_DIR/proxypool.py"
  install -m 644 "$here/ui_html.py" "$APP_DIR/ui_html.py"
}

make_service() {
  cat > "$SERVICE" <<EOF
[Unit]
Description=Proxy Pool Radar
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=${APP_DIR}
ExecStart=/usr/bin/env python3 ${APP_DIR}/proxypool.py --port ${PORT} --data ${APP_DIR}/data.db
Restart=always
RestartSec=5
StandardOutput=append:${APP_DIR}/service.log
StandardError=append:${APP_DIR}/service.log

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable "$APP_NAME" >/dev/null 2>&1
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
  write_conf

  say ""
  say "初始化数据库与管理员…"
  if ! python3 "$APP_DIR/proxypool.py" --data "$APP_DIR/data.db" --password "$input_pass" --init-only; then
    err "初始化失败"; return 1
  fi

  make_service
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
  say "${C_ACC}更新 Proxy Pool Radar${C_RESET}"
  hr

  if [ -d "${APP_DIR}/.git" ]; then
    say "检测到 git 仓库，执行 git pull…"
    git -C "$APP_DIR" pull --ff-only || warn "git pull 失败，改用本地文件覆盖"
  fi

  copy_files
  systemctl restart "$APP_NAME"
  sleep 2
  if systemctl is-active --quiet "$APP_NAME"; then
    ok "已更新并重启（数据保留）"
  else
    err "重启失败：journalctl -u ${APP_NAME} -n 50 --no-pager"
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
  say "将清理：归属地缓存、14 轮以前的历史结果、SQLite 空闲页。"
  read -r -p "确认执行？[y/N]: " go
  if [ "${go:-N}" != "y" ] && [ "${go:-N}" != "Y" ]; then
    warn "已取消"; return 0
  fi

  systemctl stop "$APP_NAME" 2>/dev/null
  python3 - "$APP_DIR" <<'PY'
import os, sqlite3, sys
app = sys.argv[1]
db = os.path.join(app, "data.db")
if not os.path.exists(db):
    print("数据库不存在，跳过"); raise SystemExit
conn = sqlite3.connect(db)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

cur.execute("DELETE FROM ip_geo")
geo = cur.rowcount

rows = cur.execute("SELECT id FROM runs WHERE phase='done' ORDER BY id DESC LIMIT 100 OFFSET 14").fetchall()
ids = [r["id"] for r in rows]
for rid in ids:
    cur.execute("DELETE FROM run_results WHERE run_id=?", (rid,))
    cur.execute("DELETE FROM run_summary WHERE run_id=?", (rid,))
cur.execute("DELETE FROM login_attempts")
conn.commit()
cur.execute("VACUUM")
conn.commit()
conn.close()
print("已清理归属地缓存 %d 条，历史轮次 %d 个" % (geo, len(ids)))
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
    say "${C_ACC}Proxy Pool Radar${C_RESET} ${C_DIM}v2.0.1${C_RESET}"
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
    update) do_update ;;
    uninstall) do_uninstall ;;
    clean) do_clean ;;
    status) do_status ;;
    *) err "未知命令：$1（可用：install / update / uninstall / clean / status）"; exit 1 ;;
  esac
else
  menu
fi
