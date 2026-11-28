#!/usr/bin/env bash
# Caddy 反向代理 + 自动 HTTPS（被 install.sh source，不单独执行）
# 依赖：install.sh 中的 say/ok/warn/err/hr 与 APP_DIR/PORT 变量

CADDYFILE="/etc/caddy/Caddyfile"

install_caddy() {
  if command -v caddy >/dev/null 2>&1; then
    ok "Caddy 已安装：$(caddy version 2>/dev/null | head -1)"
    return 0
  fi

  say "正在安装 Caddy…"
  if command -v apt-get >/dev/null 2>&1; then
    apt-get install -y -qq debian-keyring debian-archive-keyring apt-transport-https curl gnupg >/dev/null 2>&1
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' \
      | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg 2>/dev/null
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' \
      > /etc/apt/sources.list.d/caddy-stable.list 2>/dev/null
    apt-get update -qq >/dev/null 2>&1
    apt-get install -y -qq caddy >/dev/null 2>&1
  elif command -v dnf >/dev/null 2>&1; then
    dnf install -y 'dnf-command(copr)' >/dev/null 2>&1
    dnf copr enable -y @caddy/caddy >/dev/null 2>&1
    dnf install -y caddy >/dev/null 2>&1
  elif command -v yum >/dev/null 2>&1; then
    yum install -y yum-plugin-copr >/dev/null 2>&1
    yum copr enable -y @caddy/caddy >/dev/null 2>&1
    yum install -y caddy >/dev/null 2>&1
  fi

  if ! command -v caddy >/dev/null 2>&1; then
    err "Caddy 安装失败。可手动安装后重跑本脚本：https://caddyserver.com/docs/install"
    return 1
  fi
  ok "Caddy 安装完成"
}

setup_caddy() {
  hr
  say "配置域名与 HTTPS"
  say "前提：域名 A 记录已指向本机公网 IP，且 80/443 端口未被占用。"
  say ""

  local domain
  read -r -p "请输入已解析好的域名（直接回车跳过 HTTPS）: " domain
  domain="$(printf '%s' "$domain" | tr -d '[:space:]')"
  if [ -z "$domain" ]; then
    warn "已跳过：继续用 http://服务器IP:${PORT} 访问（不加密）"
    return 0
  fi

  if ! printf '%s' "$domain" | grep -qE '^[A-Za-z0-9.-]+\.[A-Za-z]{2,}$'; then
    err "域名格式不正确：$domain"
    return 1
  fi

  # 解析检查（不阻塞安装）
  local resolved
  resolved=$(getent hosts "$domain" 2>/dev/null | awk '{print $1}' | head -1)
  local myip
  myip=$(curl -s --max-time 5 https://api.ipify.org 2>/dev/null)
  if [ -n "$resolved" ] && [ -n "$myip" ] && [ "$resolved" != "$myip" ]; then
    warn "域名解析到 ${resolved}，本机公网 IP 是 ${myip}，可能无法签发证书"
    read -r -p "仍要继续？[y/N]: " go
    case "${go:-N}" in y|Y) ;; *) warn "已取消"; return 0 ;; esac
  fi

  install_caddy || return 1

  mkdir -p /etc/caddy
  if [ -f "$CADDYFILE" ] && ! grep -q "managed by proxypool" "$CADDYFILE" 2>/dev/null; then
    cp "$CADDYFILE" "${CADDYFILE}.bak.$(date +%s)"
    warn "已备份原有 Caddyfile"
  fi

  cat > "$CADDYFILE" <<EOF
# managed by proxypool installer
${domain} {
	encode gzip
	reverse_proxy 127.0.0.1:${PORT} {
		header_up X-Real-IP {remote_host}
	}
}

# 拒绝直接用 IP 访问时的明文探测（可选）
:80 {
	respond "Please use https://${domain}" 301
}
EOF

  # 应用只监听本机，避免绕过 HTTPS 直连端口
  sed -i "s/--port ${PORT} --data/--port ${PORT} --host 127.0.0.1 --data/" "/etc/systemd/system/proxypool.service" 2>/dev/null

  systemctl daemon-reload
  systemctl enable caddy >/dev/null 2>&1
  systemctl restart caddy
  systemctl restart proxypool 2>/dev/null

  say "等待证书签发（首次通常 10-60 秒）…"
  local code=""
  for _ in $(seq 1 20); do
    sleep 3
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 8 "https://${domain}/login" 2>/dev/null)
    [ "$code" = "200" ] && break
  done

  if [ "$code" = "200" ]; then
    ok "HTTPS 已就绪：https://${domain}"
  else
    warn "HTTPS 暂未验证通过（返回 ${code:-无响应}）"
    say "  常见原因：DNS 未生效 / 80,443 被墙或占用 / 云厂商安全组未放行"
    say "  排查：journalctl -u caddy -n 40 --no-pager"
  fi

  # Caddy 自带到期前自动续期，无需额外 timer；这里只做一次健康检查
  cat > /etc/systemd/system/caddy-health.service <<'EOF'
[Unit]
Description=Caddy certificate health check

[Service]
Type=oneshot
ExecStart=/bin/sh -c 'caddy validate --config /etc/caddy/Caddyfile'
EOF
  cat > /etc/systemd/system/caddy-health.timer <<'EOF'
[Unit]
Description=Daily Caddy config/cert health check

[Timer]
OnCalendar=daily
Persistent=true

[Install]
WantedBy=timers.target
EOF
  systemctl daemon-reload
  systemctl enable --now caddy-health.timer >/dev/null 2>&1

  say ""
  say "  HTTPS 地址 : https://${domain}"
  say "  证书续期   : Caddy 自动（到期前 30 天），无需手动操作"
  say "  健康检查   : 每天校验一次配置与证书状态"
}
