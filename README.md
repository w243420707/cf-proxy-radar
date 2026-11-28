# Proxy Pool Radar · Cloudflare Worker

## 项目概述
在 Cloudflare Workers (Free) 上部署的自动代理检测 + 分组展示工具。每分钟 cron 驱动，串行逐条检测，按出口 IP 归属国家分组展示。

## 快速开始

1. 部署（Python stdlib，不需安装任何东西）：
   ```bash
   python deploy.py --password <你的密码>
   ```
   部署完成后：
   - 访问 `https://proxytest.114431.xyz`
   - 用户名 `admin`、密码你设的
   - 页面自动展示可用代理、国家分布、延迟排序、单条复制、导出列表

2. 管理员改密：
   - 登录后 → 设置 → 修改密码 → 输入原密码 + 新密码（≥8位）

3. 添加自定义代理源：
   - 设置 → 添加源 → 输入 URL（如 `https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/all/data.txt`）
   - 每日检测时会自动拉取

4. 检测参数：
   - 设置 → 超时时间（默认 3000ms），默认每日 UTC 18:00（北京 02:00）启动

## 架构要点
- **Worker**：单模块入口 + 7 个 ES module（路由、API、检测、归属地、DB、状态机、UI），全在 D1 中持久化数据
- **检测**：4 种协议（HTTP/HTTPS/SOCKS4a/SOCKS5），3s 超时，https 先明文后 `secureTransport:"on"`，目标 `ifconfig.me`/`api.ipify.org`（绕过 CF IP 段）
- **归属地**：先 D1 缓存 → ip-api 批量（每 tick 1 批 ≤100 IP）→ ipwho.is 降级 → ip_geo 缓存跨轮复用
- **状态机**：每分钟 cron → 租约 CAS → ingest → check → geo → finalize → done。中断可续、重跑幂等。
- **限额**：出站并发 6（串行安全），CPU 10ms/次（Free） → 每 tick ≤45 条探测，每分钟接力，整轮 4-11 小时（取决超时与代理池大小）

## 文件结构
```
proxy-test/
├─ worker/
│  ├─ src/
│  │  ├─ index.js      入口 + UI
│  ├─ api.js          REST API
│  ├─ auth.js         sha256(盐+椒) / HMAC 会话
│  ├─ checker.js      四协议探测 + 超时/close
│  ├─ geo.js          归属地批量 + 降级
│  ├─ db.js           D1 封装 / 批量 upsert
│  └─ tick.js         状态机 & 租约
├─ deploy/
│  ├─ schema.sql      D1 建表语句
│  ├─ deploy.py       一键部署脚本（Python stdlib）
│  ├─ cf.py           CF API 客户端
│  ├─ probe.js/.py    探针（诊断用）
├─ wrangler.toml      本地开发配置（仅用于 reference）
├─ README.md          本文件
├─ .gitignore
└─ CF.TXT             邮箱 + Global API Key（.gitignore 排除）
```

## 更新日志
- **v1.0.1**（2026-11-28）：修复检测中看不到结果（改为实时聚合当前轮）；修复归属地写入时机（挪到 tick 开头，避免撞 6 连接上限）；结果改多行合并写入，避免超免费版 50 子请求上限；死代理握手失败即判定，检测吞吐从 6 条/分钟提升到 ~38 条/分钟。
- **v1.0.0**（2026-11-28）：首次公开版。部署、登录、检测、分组展示、改密、源管理、历史、导出、明暗主题。