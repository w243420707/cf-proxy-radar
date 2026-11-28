# Proxy Pool Radar · 代理池雷达

每天自动扫一遍公开代理池，并发逐条验证，按**出口 IP 的真实归属国家**分组展示。
两套部署方式，同一套界面与数据结构：

| 方式 | 适合 | 状态 |
|---|---|---|
| **VPS 版（推荐）** | 有台 Linux 小鸡，想跑全量、想稳 | v2.0.2，单文件 Python，零第三方依赖 |
| Cloudflare Worker 版 | 没有服务器，只想白嫖 | v1.0.2，受免费额度限制，见下方说明 |

---

## 一、VPS 版（推荐）

### 一键安装

把仓库拉到服务器（或只上传 `vps/` 目录），然后：

```bash
cd vps
sudo bash install.sh
```

出现菜单：

```
1) 安装   2) 更新   3) 卸载   4) 清理缓存   5) 查看状态   0) 退出
```

选 **1** 后依次会问：

| 提示 | 说明 |
|---|---|
| 监听端口 | 默认 `8787`，被占用就换一个 |
| 管理员用户名 | 默认 `admin` |
| 管理员密码 | 留空自动生成强密码，装完会打印出来 |
| 是否绑定域名并申请 HTTPS | 输入**已经解析到本机的域名**，自动装 Caddy、签证书、配反代；回车跳过则用 `http://IP:8787` |

装完会打印访问地址、账号、密码。首次登录后建议在「设置 → 检测参数」改密码。

### 四个操作分别做什么

| 操作 | 行为 |
|---|---|
| **安装** | 建 `/opt/proxypool`、初始化 SQLite、写 systemd 服务、开机自启、（可选）配 Caddy 证书 |
| **更新** | 先 `git pull` 拉源码，再覆盖程序文件、重启服务，**数据库和密码保留** |
| **卸载** | 停服务、删 systemd 单元；会单独问是否连数据一起删 |
| **清理缓存** | 清空归属地缓存、删 14 轮以前的历史结果、`VACUUM` 收缩数据库，然后重启服务 |

也可以不交互，直接跑单条命令：

```bash
sudo bash install.sh install | update | uninstall | clean | status
```

`update` 会在**仓库根目录**（`vps/` 的上一级）执行 `git pull --ff-only`；拉不到就报错退出，不再假装成功。确实想用本地现有代码覆盖时加 `--local`：

```bash
sudo bash install.sh update            # 先拉源码，再部署
sudo bash install.sh update --local    # 跳过 git，直接部署当前目录
```

更新完打开「设置」页，最底部有一行 `Proxy Pool Radar vX.Y.Z`——**版本号变了才算真的更新了**。

### HTTPS 与证书续期

- 输入域名后自动写 `/etc/caddy/Caddyfile`，反代到 `127.0.0.1:8787`（此时服务只监听本机，外部绕不过 HTTPS）
- 证书由 Caddy 自动申请（Let's Encrypt / ZeroSSL），**到期前 30 天自动续期，不需要 cron、不需要手动**
- 额外挂了一个 `caddy-health.timer`，每天校验一次配置与证书状态
- 前提：域名 A 记录已指向本机、80/443 没被占用、云厂商安全组放行

### 常用命令

```bash
systemctl status proxypool        # 服务状态
journalctl -u proxypool -n 50     # 最近日志
systemctl restart proxypool       # 重启
python3 /opt/proxypool/proxypool.py --data /opt/proxypool/data.db --reset-password
```

### 订阅链接（给代理客户端用）

登录后每个国家卡片右上角有 **URL** 按钮，直接打开对应纯文本列表：

```
https://你的域名/all.txt     # 全部可用
https://你的域名/US.txt      # 只要美国
https://你的域名/JP.txt      # 只要日本
```

每行一个 `协议://[账号:密码@]IP:端口`，可直接粘进 Clash / v2rayN 等客户端。
**这些链接是公开的**（客户端带不了登录态），只暴露「可用」结果，不含任何管理数据。

---

## 二、Cloudflare Worker 版

```bash
cd deploy
python deploy.py --password 你的密码
```

脚本会用 `CF.TXT`（邮箱 + Global API Key）建 D1、建表、上传 Worker、设 cron、绑自定义域名，全程不装 wrangler。

**免费额度的硬限制**（实际踩过的坑）：

| 限制 | 后果 |
|---|---|
| D1 每天 500 万行读 | 轮询 `/api/state` 时全表 `COUNT(*)` 会很快跑爆，爆了之后连登录都会 1101 |
| 每次调用 CPU 10ms | 解析、序列化都要切片，13k 条入库要 26 分钟 |
| 子请求 50/次、并发连接 6 | 每分钟只能测几十条，全量一轮 4–11 小时 |

所以：**量大就上 VPS 版**。Worker 版适合小池子（几千条以内）或只做展示。

---

## 三、检测逻辑（VPS 版；Worker 版思路相同但受免费额度限制）

1. 拉取所有启用的代理源（并发拉，源挂一个不拖累其他），按行解析：支持 `http/https/socks4/socks5`、`user:pass@host:port`、裸 `ip:port`、`ip:port:user:pass`
2. 入库前去重（`协议+IP+端口+账号` 唯一），过滤私网、`127.x`、`169.254.x`、25 端口
3. 分批并发探测（默认 80 并发、每批 400 条落库），单条 1.5 秒超时；只打 `ifconfig.me` 和 `checkip.amazonaws.com` 两个目标，`ip-api` 那条慢线路不进批量路径
4. 严格校验返回体必须是合法 IPv4 且状态码 2xx，防止代理伪造响应
5. 连续失败 3 次的代理按失败次数拉长复测间隔（3→7 轮错开），不再每天全量重测死号；一旦复活立即回到每轮必测
6. 用出口 IP 批量查归属地（ip-api 100 个/批、批间限速 4.2 秒），结果写缓存，跨轮不再重复请求
7. 汇总成「国家 × 协议 × 存活」的预聚合表，界面只查这张小表

---

## 四、目录结构

```
proxy-test/
├─ vps/                    # VPS 版（推荐）
│  ├─ proxypool.py         单文件服务：HTTP + SQLite + 调度 + 探测 + API
│  ├─ ui_html.py           内联页面（仪表盘 / 可用代理 / 设置）
│  ├─ install.sh           交互式管理脚本（安装/更新/卸载/清理/状态）
│  └─ caddy_cert.sh        域名 + Caddy 自动 HTTPS
├─ worker/src/             # Cloudflare Worker 版
│  ├─ index.js  api.js  auth.js  checker.js
│  ├─ geo.js  db.js  tick.js  ui.js
├─ deploy/                 # Worker 部署工具
│  ├─ schema.sql  deploy.py  cf.py  probe.js  probe.py
├─ wrangler.toml
├─ 验收清单.html            图形化验收步骤
└─ CF.TXT                  凭据（.gitignore 已排除，不会进仓库）
```

---

## 五、常见问题

**装完打不开？**
`systemctl status proxypool` 看服务，`journalctl -u proxypool -n 50` 看日志；再确认云厂商安全组放行了端口。

**HTTPS 一直签不下来？**
多半是域名没解析到本机，或 80/443 被占用。`journalctl -u caddy -n 40` 会写清楚 ACME 失败原因。修好后 `systemctl restart caddy`。

**检测一轮要多久？**
默认 80 并发 + 1.5 秒超时，1.3 万条大约 5–10 分钟（旧版串行要 4–7 小时）。死代理通常几十毫秒就被拒，不会吃满超时；连续失败的还会按 3–7 轮错开复测，第二轮起更快。机器弱或带宽小就把并发降到 30–50，别指望调大能一直线性加速——瓶颈会转移到本机 CPU 和出口带宽。

**结果里很多「未知」？**
归属地接口被限流了，下一轮会自动补齐（缓存命中后不再请求）。

**忘记密码？**
```bash
python3 /opt/proxypool/proxypool.py --data /opt/proxypool/data.db --reset-password
```

---

## 更新日志

- **v2.0.2**（2026-11-29）：修两个让「更新」失效的坑。① `install.sh update` 原来判断 `APP_DIR/.git`（`/opt/proxypool` 是部署目录、不是仓库），条件永远为假，`git pull` 从来没执行过，更新只是把旧文件原地复制了一遍；现改为在 `vps/` 的上一级仓库目录拉取，拉取失败直接报错退出，并新增 `--local` 显式跳过 git。② 上一版把导航挪进 header 时漏改 VPS 版样式（仍是 `206px + 1fr` 两列、`flex-direction:column`），导航仍竖排在左、正文被挤进窄列；现与 Worker 版对齐为顶部横向导航。设置页底部新增版本号，用来一眼确认更新是否生效。
- **v2.0.1**（2026-11-29）：检测全面提速。串行探测改为分批并发（默认 80 并发 / 每批 400 条），单条超时 3s→1.5s，批量路径只打两个快目标；入库前先去重、结果与失败计数改成批量写库；连续失败 3 次的死号按 3–7 轮错开复测。实测 60 条真实代理一轮 12 秒（含归属地），并发机制本身对串行是 59.8×。设置页新增「并发数」，超时下限放宽到 500ms。
- **v2.0.0**（2026-11-28）：新增 VPS 版。单文件 Python 服务（零第三方依赖）+ 交互式管理脚本（安装/更新/卸载/清缓存/状态）+ Caddy 自动 HTTPS 与自动续期 + 按国家导出纯文本订阅（`/all.txt`、`/US.txt`）。界面拆成仪表盘 / 可用代理 / 设置三页。
- **v1.0.2**（2026-11-28）：Worker 版适配 CSV/JSON/API 多种代理源格式，新增 `parsers.js`。
- **v1.0.1**（2026-11-28）：修复检测中看不到结果（改为实时聚合当前轮）；修复归属地写入时机（避免撞 6 连接上限）；结果改多行合并写入，避免超免费版 50 子请求上限；死代理握手失败即判定，吞吐从 6 条/分钟提升到约 38 条/分钟。
- **v1.0.0**（2026-11-28）：首次公开版。部署、登录、检测、分组展示、改密、源管理、历史、导出、明暗主题。
