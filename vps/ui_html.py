# -*- coding: utf-8 -*-
"""内联页面：登录页 + 三视图单页应用。样式与脚本全部内联，无外部依赖。"""

TOKENS = r"""
:root{
  color-scheme:dark;
  --bg:#0b0b0c; --surface:#141416; --surface-2:#1c1c1f; --border:#33333a;
  --text:#f2f2f3; --muted:#a2a2aa; --accent:#8b7cf6; --accent-soft:#241f45;
  --ok:#5cc98a; --warn:#e8b05c; --bad:#ef7a70;
  --radius:10px; --radius-lg:14px;
  --mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
  --sans:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
}
html[data-theme="light"]{
  color-scheme:light;
  --bg:#f6f6f7; --surface:#ffffff; --surface-2:#f0f0f2; --border:#dcdce0;
  --text:#141416; --muted:#5c5c63; --accent:#5b4cd6; --accent-soft:#ece9ff;
  --ok:#2f7d4f; --warn:#a86a12; --bad:#b83c33;
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font-family:var(--sans);font-size:14px;line-height:1.55;-webkit-font-smoothing:antialiased}
button,input,select,textarea{font-family:inherit;font-size:13px;color:var(--text)}
::placeholder{color:var(--muted);opacity:1}
button{cursor:pointer;border:1px solid var(--border);background:var(--surface-2);border-radius:8px;padding:7px 12px;transition:border-color .15s,background .15s}
button:hover{border-color:var(--accent)}
button.primary{background:var(--accent);border-color:var(--accent);color:#fff;font-weight:500}
button.stop{border-color:var(--bad);color:var(--bad);font-weight:500}
button.stop:not(:disabled):hover{background:color-mix(in srgb,var(--bad) 14%,transparent)}
button.ghost{background:transparent}
button:disabled{opacity:.45;cursor:not-allowed}
input,select,textarea{background:var(--surface-2);border:1px solid var(--border);border-radius:8px;padding:7px 10px;outline:none}
input:focus,select:focus,textarea:focus{border-color:var(--accent)}
textarea{font-family:var(--mono);font-size:12px;line-height:1.6}
a{color:var(--accent)}
.mono{font-family:var(--mono);font-size:12.5px}
.muted{color:var(--muted)}
"""

LOGIN_CSS = r"""
.wrap{min-height:100vh;display:grid;grid-template-columns:1.05fr .95fr}
@media(max-width:820px){.wrap{grid-template-columns:1fr}.side{display:none}}
.side{position:relative;padding:56px;display:flex;flex-direction:column;justify-content:space-between;border-right:1px solid var(--border);overflow:hidden}
.side:before{content:"";position:absolute;inset:0;background-image:linear-gradient(var(--border) 1px,transparent 1px),linear-gradient(90deg,var(--border) 1px,transparent 1px);background-size:44px 44px;opacity:.35;mask-image:radial-gradient(circle at 30% 40%,#000 0%,transparent 72%)}
.brand{position:relative;display:flex;align-items:center;gap:10px;font-weight:500;letter-spacing:.02em}
.dot{width:9px;height:9px;border-radius:50%;background:var(--accent);box-shadow:0 0 0 4px var(--accent-soft)}
.headline{position:relative;font-size:34px;line-height:1.25;font-weight:500;letter-spacing:-.02em;max-width:15em}
.headline span{color:var(--muted)}
.meta{position:relative;color:var(--muted);font-size:12.5px}
.form-side{display:flex;align-items:center;justify-content:center;padding:40px 24px}
.card{width:100%;max-width:340px}
.card h1{font-size:19px;font-weight:500;margin:0 0 6px}
.card p{margin:0 0 22px;color:var(--muted);font-size:13px}
.field{margin-bottom:12px}
.field label{display:block;font-size:12px;color:var(--muted);margin-bottom:5px}
.field input{width:100%}
.submit{width:100%;margin-top:6px;padding:9px 12px}
.err{margin-top:12px;color:var(--bad);font-size:12.5px;min-height:18px}
.foot{margin-top:26px;font-size:12px;color:var(--muted)}
"""

APP_CSS = r"""
header{position:sticky;top:0;z-index:30;background:color-mix(in srgb,var(--bg) 90%,transparent);backdrop-filter:blur(10px);border-bottom:1px solid var(--border)}
.hd{max-width:1240px;margin:0 auto;padding:13px 22px;display:flex;align-items:center;gap:12px}
.hd .brand{display:flex;align-items:center;gap:9px;font-weight:500}
.ver-tag{font-size:11px;color:var(--muted);border:1px solid var(--border);border-radius:6px;padding:1px 6px;
  font-family:var(--mono);letter-spacing:.02em;white-space:nowrap}
.hd .sp{flex:1}
.pill{display:inline-flex;align-items:center;gap:6px;font-size:11.5px;color:var(--muted);border:1px solid var(--border);border-radius:99px;padding:2px 9px}
.pill .led{width:6px;height:6px;border-radius:50%;background:var(--muted)}
.pill.run .led{background:var(--accent);animation:pulse 1.4s infinite}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.35}}
.layout{display:block}
.nav{display:flex;gap:2px;margin-left:4px}
.nav button{border:none;background:transparent;padding:7px 12px;border-radius:8px;color:var(--muted);font-size:13.5px}
.nav button:hover{background:var(--surface-2);color:var(--text)}
.nav button.on{background:var(--accent-soft);color:var(--text);font-weight:500}
.content{max-width:1240px;margin:0 auto;padding:26px 26px 90px;min-width:0}
@media(max-width:820px){
  .hd{flex-wrap:wrap;row-gap:8px}
  .nav{order:3;width:100%;margin:0;overflow:auto}
  .nav button{white-space:nowrap;padding:7px 10px}
  .content{padding:18px 14px 70px}
}
h1{font-size:20px;font-weight:500;margin:0 0 4px;letter-spacing:-.01em}
h2{font-size:14px;font-weight:500;margin:24px 0 10px;display:flex;align-items:center;gap:8px}
h2 .n{color:var(--muted);font-weight:400;font-size:12px}
.sub{color:var(--muted);font-size:12.5px;margin:0 0 18px}
.ver{color:var(--muted);font-size:11.5px;margin:26px 0 0;text-align:center;opacity:.75}
.card{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius-lg);padding:14px 16px}
.status{display:flex;flex-wrap:wrap;align-items:center;gap:14px}
.status .grow{flex:1;min-width:220px}
.track{height:6px;border-radius:99px;background:var(--surface-2);overflow:hidden;margin-top:8px}
.fill{height:100%;background:var(--accent);width:0;transition:width .5s}
.line{display:flex;justify-content:space-between;gap:12px;font-size:12.5px;color:var(--muted)}
.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin-top:12px}
@media(max-width:900px){.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}}
.kpi{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);padding:12px 14px}
.kpi .k{font-size:12px;color:var(--muted)}
.kpi .v{font-size:23px;font-weight:500;letter-spacing:-.01em;margin-top:2px}
.kpi .v.sm{font-size:13.5px;font-weight:400;padding-top:6px}
/* 上下留白取整行高（21px），滚到底时顶行刚好对齐，不会露出半截字 */
.logbox{height:212px;overflow-y:auto;background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);
  padding:21px 12px 0;font-family:var(--mono);font-size:12px;line-height:21px;scrollbar-width:thin}
.logbox .empty{color:var(--muted);font-family:var(--sans);font-size:12.5px}
.logline{display:flex;gap:8px;white-space:pre-wrap;word-break:break-all}
.logline .t{color:var(--muted);flex:none}
.logline .m{flex:1;min-width:0}
.logline.ok .m{color:var(--ok)}
.logline.bad .m{color:var(--bad)}
.logline.warn .m{color:var(--warn)}
.logline.info .m{color:var(--text)}
.loghead{display:flex;align-items:baseline;gap:10px;margin:16px 0 8px}
.loghead h2{margin:0}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(158px,1fr));gap:10px}
.cc{position:relative;background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);padding:11px 12px;cursor:pointer;transition:border-color .15s,transform .15s}
.cc:hover{border-color:var(--accent);transform:translateY(-1px)}
.cc .top{display:flex;align-items:center;gap:7px;font-size:13px;padding-right:34px}
.cc .n{font-size:21px;font-weight:500;margin-top:5px}
.cc .sub2{font-size:11.5px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.cc .url{position:absolute;top:9px;right:9px;font-size:10.5px;padding:2px 6px;border-radius:6px;border:1px solid var(--border);background:var(--surface-2);color:var(--muted)}
.cc .url:hover{border-color:var(--accent);color:var(--accent)}
.toolbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:12px 0 0}
.toolbar input[type=search]{min-width:170px;flex:1}
.tbl-wrap{overflow:auto;border:1px solid var(--border);border-radius:var(--radius);background:var(--surface);margin-top:10px}
table{border-collapse:collapse;width:100%;font-size:13px}
th{text-align:left;font-weight:500;font-size:11.5px;color:var(--muted);padding:9px 12px;border-bottom:1px solid var(--border);white-space:nowrap;background:var(--surface)}
td{padding:9px 12px;border-bottom:1px solid var(--border);white-space:nowrap}
tr:last-child td{border-bottom:none}
tr:hover td{background:var(--surface-2)}
.badge{display:inline-block;padding:1px 7px;border-radius:99px;font-size:11px;border:1px solid var(--border);color:var(--muted)}
.badge.http{color:#6ea8fe;border-color:#2f4a72}
.badge.https{color:#7c6cf0;border-color:#3a3168}
.badge.socks4{color:#e0a34a;border-color:#5c4520}
.badge.socks5{color:#4fb477;border-color:#255039}
.badge.vmess,.badge.vless,.badge.trojan,.badge.ss,.badge.ssr,.badge.hysteria,.badge.hysteria2,.badge.tuic,.badge.anytls,.badge.snell{color:#c792ea;border-color:#4b3a5c}
.lat{font-family:var(--mono);font-size:12px}
.lat.g{color:var(--ok)}.lat.y{color:var(--warn)}.lat.r{color:var(--bad)}
.place{max-width:262px;overflow:hidden;text-overflow:ellipsis}
.pager{display:flex;gap:8px;align-items:center;justify-content:flex-end;margin-top:10px;font-size:12.5px;color:var(--muted)}
.empty{padding:26px 12px;text-align:center;color:var(--muted);font-size:13px}
.seg{display:flex;gap:4px;border-bottom:1px solid var(--border);margin:18px 0 0}
.seg button{border:none;background:none;border-bottom:2px solid transparent;border-radius:0;padding:8px 12px;color:var(--muted)}
.seg button.on{color:var(--text);border-bottom-color:var(--accent)}
.panel{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius-lg);padding:16px;margin-top:12px}
.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.row+.row{margin-top:10px}
.row .lab{width:150px;color:var(--muted);font-size:12.5px}
.src{display:flex;gap:10px;align-items:center;padding:9px 0;border-bottom:1px solid var(--border);font-size:12.5px}
.src:last-child{border-bottom:none}
.src .u{flex:1;font-family:var(--mono);font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.hide{display:none!important}
.toast{position:fixed;left:50%;transform:translateX(-50%);bottom:26px;background:var(--surface);border:1px solid var(--accent);color:var(--text);padding:9px 16px;border-radius:99px;font-size:12.5px;opacity:0;transition:opacity .2s;pointer-events:none;z-index:60}
.toast.on{opacity:1}
.sub-head{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin:24px 0 2px}
.sub-head h2{margin:0}
.sub-btns{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.sub-btns button{display:inline-flex;flex-direction:column;align-items:flex-start;gap:2px;padding:9px 13px;line-height:1.35;text-align:left;max-width:100%}
.sub-btns button .t{font-size:13px;font-weight:500;word-break:break-word}
.sub-btns button .d{font-family:var(--mono);font-size:11px;color:var(--muted)}
"""

LOGIN_HTML = (
    '<!doctype html><html lang="zh" data-theme="dark"><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width,initial-scale=1"><title>登录 · 代理池雷达</title>'
    "<style>" + TOKENS + LOGIN_CSS + "</style></head><body><div class=\"wrap\">"
    '<div class="side"><div class="brand"><span class="dot"></span>代理池雷达</div>'
    '<div><div class="headline">每天扫一遍免费代理，<span>只留下真正能用的。</span></div>'
    '<div class="meta" style="margin-top:18px">四协议并发探测 · 按出口地区归组</div></div>'
    '<div class="meta">VPS · SQLite · systemd · v__APP_VERSION__</div></div>'
    '<div class="form-side"><form class="card" id="f">'
    "<h1>管理登录</h1><p>仅授权账号可查看检测结果。</p>"
    '<div class="field"><label>用户名</label><input id="u" autocomplete="username" required></div>'
    '<div class="field"><label>密码</label><input id="p" type="password" autocomplete="current-password" required></div>'
    '<button class="primary submit" type="submit" id="go">登录</button>'
    '<div class="err" id="e"></div>'
    '<div class="foot">密码在安装时生成，可在后台修改。<br><span class="mono muted">v__APP_VERSION__</span></div>'
    "</form></div></div>"
    "<script>"
    'var f=document.getElementById("f"),e=document.getElementById("e"),go=document.getElementById("go");'
    'f.addEventListener("submit",function(ev){ev.preventDefault();go.disabled=true;e.textContent="";'
    'fetch("/api/login",{method:"POST",credentials:"include",headers:{"Content-Type":"application/json"},'
    'body:JSON.stringify({username:document.getElementById("u").value,password:document.getElementById("p").value})})'
    ".then(function(r){return r.json().then(function(d){return {ok:r.ok,d:d};});})"
    '.then(function(x){if(x.ok){location.href="/";}else{e.textContent=x.d.error||"登录失败";go.disabled=false;}})'
    '.catch(function(){e.textContent="网络异常";go.disabled=false;});});'
    "</script></body></html>"
)

APP_BODY = r"""
<header><div class="hd">
  <div class="brand"><span class="dot" style="width:8px;height:8px;border-radius:50%;background:var(--accent);display:inline-block"></span>代理池雷达</div>
  <span class="ver-tag" title="当前运行的版本，更新后这里会变">v__APP_VERSION__</span>
  <span class="pill" id="phasePill"><span class="led"></span><span id="phaseText">空闲</span></span>
  <nav class="nav">
    <button data-view="dashboard" class="on">仪表盘</button>
    <button data-view="proxies">可用代理</button>
    <button data-view="settings">设置</button>
  </nav>
  <div class="sp"></div>
  <button class="ghost" id="themeBtn">明/暗</button>
  <button class="ghost" id="logoutBtn">退出</button>
</div></header>

<div class="layout">
  <main class="content">
    <section class="view" id="view-dashboard">
      <h1>仪表盘</h1>
      <p class="sub">每天定时跑一轮，按出口 IP 归属地（国家 / 省份 / 城市）归组。</p>
      <div class="card status">
        <div class="grow">
          <div class="line"><span id="runLine">尚未运行</span><span id="runPct" class="mono"></span></div>
          <div class="track"><div class="fill" id="runFill"></div></div>
        </div>
        <button class="primary" id="runBtn">立即检测</button>
        <button class="stop" id="stopBtn" disabled>停止</button>
        <button id="refreshBtn">刷新</button>
      </div>
      <div class="kpis">
        <div class="kpi"><div class="k">可用代理</div><div class="v" id="kAlive">—</div></div>
        <div class="kpi"><div class="k">本轮检测</div><div class="v" id="kChecked">—</div></div>
        <div class="kpi"><div class="k">可用率</div><div class="v" id="kRate">—</div></div>
        <div class="kpi"><div class="k">上次完成</div><div class="v sm" id="kLast">—</div></div>
      </div>
      <div class="loghead">
        <h2>运行日志</h2>
        <span class="muted" style="font-size:12px">最近 100 条，只在内存里、不写库，服务重启即清空</span>
      </div>
      <div class="logbox" id="logBox"><span class="empty">暂无日志</span></div>
      <h2>按地区分布 <span class="n" id="ccCount"></span></h2>
      <div class="grid" id="countries"><div class="muted">加载中…</div></div>
    </section>

    <section class="view hide" id="view-proxies">
      <h1>可用代理 <span class="n" id="tblCount" style="font-size:13px;color:var(--muted);font-weight:400"></span></h1>
      <p class="sub">最近一轮检测通过的节点，含普通代理与订阅节点（V2ray / Clash 等），按延迟升序。</p>
      <div class="toolbar">
        <input type="search" id="q" name="ppr_search_box" autocomplete="new-password" spellcheck="false" placeholder="搜索 IP 或端口" data-lpignore="true" data-form-type="other">
        <select id="proto">
          <option value="">全部协议</option>
          <option value="http">HTTP</option>
          <option value="https">HTTPS</option>
          <option value="socks4">SOCKS4</option>
          <option value="socks5">SOCKS5</option>
          <option value="vmess">VMESS</option>
          <option value="vless">VLESS</option>
          <option value="trojan">TROJAN</option>
          <option value="ss">SS</option>
          <option value="ssr">SSR</option>
          <option value="hysteria">HYSTERIA</option>
          <option value="hysteria2">HYSTERIA2</option>
          <option value="tuic">TUIC</option>
          <option value="anytls">ANYTLS</option>
          <option value="snell">SNELL</option>
        </select>
        <select id="country" style="min-width:150px"><option value="">全部地区</option></select>
        <select id="region" class="hide" style="min-width:132px"><option value="">全部省份</option></select>
        <button id="exportBtn">导出全部</button>
      </div>
      <div class="sub-head"><h2>订阅地址</h2><span class="muted" style="font-size:12px">点按钮会打开内容新标签页，并复制地址</span></div>
      <div class="sub-btns">
        <button id="copyV2raySub"><span class="t">V2rayN 订阅</span><span class="d">/sub/v2ray · BASE64</span></button>
        <button id="copySingboxSub"><span class="t">sing-box 订阅</span><span class="d">/sub/singbox · JSON</span></button>
        <button id="copyClashSub"><span class="t">Clash 订阅</span><span class="d">/sub/clash · YAML</span></button>
        <button id="copyBasicTxt"><span class="t">ALL-http-https-socks4-socks5</span><span class="d">/all-basic.txt · 一行一个</span></button>
      </div>
      <div class="tbl-wrap">
        <table>
          <thead><tr><th>协议</th><th>地址</th><th>区域</th><th>延迟</th><th>出口 IP</th><th></th></tr></thead>
          <tbody id="tbody"><tr><td colspan="6" class="empty">加载中…</td></tr></tbody>
        </table>
      </div>
      <div class="pager"><span id="pageInfo"></span><button id="prev">上一页</button><button id="next">下一页</button></div>
    </section>

    <section class="view hide" id="view-settings">
      <h1>设置</h1>
      <p class="sub">代理源、检测参数与登录密码。</p>
      <div class="seg">
        <button class="on" data-tab="sources">代理源</button>
        <button data-tab="params">检测参数</button>
        <button data-tab="runs">运行历史</button>
      </div>
      <div class="panel" id="tab-sources">
        <h2 style="margin-top:0">手动添加</h2>
        <div class="row">
          <input id="srcUrl" name="ppr_source_box" autocomplete="new-password" spellcheck="false" data-lpignore="true" data-form-type="other" placeholder="https://cdn.jsdelivr.net/gh/.../data.txt" style="flex:1;min-width:240px">
          <button class="primary" id="srcAdd">添加源</button>
        </div>
        <div class="bulk" style="margin-top:14px;padding-top:14px;border-top:1px solid var(--border)">
          <div class="muted" style="font-size:12.5px;margin-bottom:7px">批量导入：一行一个链接，空行和 # 开头的行会跳过</div>
          <textarea id="srcBulk" name="ppr_source_bulk" autocomplete="new-password" spellcheck="false" data-lpignore="true" data-form-type="other" rows="4" placeholder="https://example.com/sub/1&#10;https://example.com/sub/2&#10;https://example.com/all.txt" style="width:100%;resize:vertical"></textarea>
          <div class="row" style="margin-top:8px"><button id="srcBulkAdd">批量导入</button><span class="muted" style="font-size:12px">已存在的链接会自动跳过，不会重复添加</span></div>
        </div>
        <div id="srcList" style="margin-top:14px;padding-top:12px;border-top:1px solid var(--border)"></div>

        <div class="sub-head" style="margin-top:22px;padding-top:16px;border-top:1px solid var(--border)">
          <h2>自动搜集</h2>
          <span class="muted" id="discoverSummary" style="font-size:12px">加载中…</span>
          <button id="cleanupInvalid">清理无效源</button>
          <button id="discoverNow" style="margin-left:auto">立即搜集一次</button>
        </div>
        <div class="muted" style="font-size:12px;margin-top:4px">每天按设定时刻从 GitHub 搜集，只看近 3 天有 push 的仓库；连续 2 次解析不到节点的自动源会直接删除并拉黑，手动添加的源不受影响。</div>
        <div id="discoverList" style="margin-top:10px"></div>

        <div class="sub-head" style="margin-top:20px;padding-top:14px;border-top:1px solid var(--border)">
          <h2>已淘汰</h2>
          <span class="muted" style="font-size:12px">长期无可用节点，已从检测中移除且不再自动录用；点「复用」可恢复</span>
        </div>
        <div id="prunedList" style="margin-top:10px"></div>
      </div>
      <div class="panel hide" id="tab-params">
        <div class="row"><span class="lab">单条超时 (ms)</span><input id="timeoutMs" type="number" min="1" step="100" autocomplete="new-password" spellcheck="false" data-lpignore="true" data-form-type="other" style="width:110px"><button id="saveTimeout">保存</button><span class="muted" style="font-size:12px">最低 1，不设上限</span></div>
        <div class="row"><span class="lab">并发数</span><input id="checkWorkers" type="number" min="1" step="1" autocomplete="new-password" spellcheck="false" data-lpignore="true" data-form-type="other" style="width:110px"><button id="saveWorkers">保存</button><span class="muted" id="workersHint" style="font-size:12px">同时探测的代理数，最低 1、不设上限；越大越快但更耗资源</span></div>
        <div class="row"><span class="lab">每批代理数</span><input id="checkBatch" type="number" min="1" step="1" autocomplete="new-password" spellcheck="false" data-lpignore="true" data-form-type="other" style="width:110px"><button id="saveCheckBatch">保存</button><span class="muted" style="font-size:12px">每批落库、刷进度的条数；默认 400，最低 1、不设上限；调小进度更细，调大写库更少</span></div>
        <div class="row"><span class="lab">TCP 预筛</span><select id="precheckEnabled"><option value="1">开启（推荐）</option><option value="0">关闭</option></select><button id="savePrecheckEnabled">保存</button><span class="muted" style="font-size:12px">先用高并发连节点的地址和端口，连不通的本轮直接跳过；关掉则回到老行为</span></div>
        <div class="row"><span class="lab">预筛并发数</span><input id="precheckWorkers" type="number" min="1" step="1" autocomplete="new-password" spellcheck="false" data-lpignore="true" data-form-type="other" style="width:110px"><button id="savePrecheckWorkers">保存</button><span class="muted" style="font-size:12px">默认 256，最低 1、不设上限；预筛有总时间预算，跑不完的按跳过处理并在日志里注明</span></div>
        <div class="row"><span class="lab">内核每批节点数</span><input id="nodeBatch" type="number" min="1" step="1" autocomplete="new-password" spellcheck="false" data-lpignore="true" data-form-type="other" style="width:110px"><button id="saveNodeBatch">保存</button><span class="muted" style="font-size:12px">默认 32，最低 1、不设上限；越大越快，坏节点多时反而更慢</span></div>
        <div class="row"><span class="lab">运行间隔（分钟）</span><input id="runIntervalMin" type="number" min="1" step="1" autocomplete="new-password" spellcheck="false" data-lpignore="true" data-form-type="other" style="width:110px"><button id="saveInterval">保存</button><span class="muted" style="font-size:12px">从上轮跑完开始计时，最低 1 分钟、不设上限</span></div>
        <div class="row" style="margin-top:16px;padding-top:14px;border-top:1px solid var(--border)"><span class="lab">GitHub 自动搜集</span><select id="discoverEnabled"><option value="1">开启</option><option value="0">关闭</option></select><button id="saveDiscoverEnabled">保存</button></div>
        <div class="row"><span class="lab">搜集时刻</span><input id="discoverTime" type="time" autocomplete="new-password" spellcheck="false" data-lpignore="true" data-form-type="other" style="width:110px"><button id="saveDiscoverTime">保存</button><span class="muted" style="font-size:12px">本地时区，24 小时制，每天到点搜一次</span></div>
        <div class="row"><span class="lab">每日新增上限</span><input id="discoverDailyCap" type="number" min="1" step="1" autocomplete="new-password" spellcheck="false" data-lpignore="true" data-form-type="other" style="width:110px"><button id="saveDiscoverCap">保存</button><span class="muted" style="font-size:12px">防止一次搜到太多低质量源拖慢检测；最低 1、不设上限</span></div>
        <div class="row"><span class="lab">淘汰天数</span><input id="discoverStaleDays" type="number" min="1" step="1" autocomplete="new-password" spellcheck="false" data-lpignore="true" data-form-type="other" style="width:110px"><button id="saveDiscoverStale">保存</button><span class="muted" style="font-size:12px">自动源连续这么多天没有可用节点就淘汰；最低 1 天、不设上限</span></div>
        <div class="row" style="margin-top:12px;padding-top:12px;border-top:1px solid var(--border)">
          <span class="lab" style="align-self:flex-start">搜集关键词</span>
          <textarea id="discoverQueries" name="ppr_discover_queries" autocomplete="new-password" spellcheck="false" data-lpignore="true" data-form-type="other" rows="7" maxlength="4096" placeholder="一行一个，留空恢复默认（15 组）" style="flex:1;min-width:260px;resize:vertical"></textarea>
          <button id="saveDiscoverQueries" style="align-self:flex-start">保存</button>
          <button id="resetDiscoverQueries" style="align-self:flex-start">恢复默认</button>
        </div>
        <div class="muted" style="font-size:12px;margin-top:4px">一行一个关键词，默认 15 组；组数越多每轮越久（每组间隔 7 秒，建议不超过 20 组，上限 30 组）。搜索自动限定近 3 天有 push 的仓库；带上 in:name,description,readme,topics 命中更稳；# 开头是注释，重复行自动去掉；留空 = 恢复默认。</div>
        <div class="row" style="margin-top:16px;padding-top:14px;border-top:1px solid var(--border)">
          <span class="lab">AI 翻译</span>
          <input id="aiBaseUrl" name="ppr_ai_base" autocomplete="new-password" spellcheck="false" data-lpignore="true" data-form-type="other" placeholder="https://api.example.com/v1" style="flex:1;min-width:220px">
          <input id="aiApiKey" name="ppr_ai_key" type="password" autocomplete="new-password" spellcheck="false" data-lpignore="true" data-form-type="other" placeholder="密钥（留空不改）" style="width:180px">
          <input id="aiModel" name="ppr_ai_model" autocomplete="new-password" spellcheck="false" data-lpignore="true" data-form-type="other" placeholder="模型名" style="width:150px">
          <button id="saveAi">保存</button>
          <button id="testAi">测试</button>
        </div>
        <div class="row">
          <span class="lab">翻译重试</span>
          <input id="aiRetries" type="number" min="0" max="5" step="1" autocomplete="new-password" spellcheck="false" data-lpignore="true" data-form-type="other" style="width:80px">
          <button id="saveAiRetries">保存</button>
          <span class="muted" style="font-size:12px">失败后重试几次（0–5，默认 2）。只重试超时、断连、429、5xx，间隔 1/2/4 秒；401/403/404 不重试。</span>
        </div>
        <div class="row">
          <span class="lab">结果校验</span>
          <input id="aiVotes" type="number" min="1" max="5" step="1" autocomplete="new-password" spellcheck="false" data-lpignore="true" data-form-type="other" style="width:80px">
          <button id="saveAiVotes">保存</button>
          <span class="muted" style="font-size:12px">成功几次再比对（1–5，默认 1 = 不校验）。3 = 调 3 次，取 ≥2 次一致的译法，无过半用首次结果；越多越慢越费额度。</span>
        </div>
        <div class="muted" style="font-size:12px;margin-top:4px">用 OpenAI 兼容接口把英文省/市翻成中文（如 <code>/v1/chat/completions</code>）。填了才会翻译，留空则保持英文；同一个地名只翻一次，结果缓存在本地。密钥只写不读，页面上不会回显。</div>
        <div class="row" style="margin-top:16px;padding-top:14px;border-top:1px solid var(--border)">
          <input id="oldPw" type="password" autocomplete="new-password" spellcheck="false" data-lpignore="true" data-form-type="other" placeholder="原密码" style="width:140px">
          <input id="newPw" type="password" autocomplete="new-password" spellcheck="false" data-lpignore="true" data-form-type="other" placeholder="新密码（≥8 位）" style="width:170px">
          <button id="savePw">修改密码</button>
        </div>
      </div>
      <div class="panel hide" id="tab-runs"><div id="runsList" class="muted">加载中…</div></div>
      <p class="ver">Proxy Pool Radar v__APP_VERSION__ · 顶栏徽标、登录页左下角都是这个号，对不上就是没更新成功</p>
    </section>
  </main>
</div>
<div class="toast" id="toast"></div>
"""

APP_JS = r"""
var S={runId:0,page:1,size:50,country:'',region:'',total:0,summary:[],view:'dashboard',active:null,logSeq:0};
function el(id){return document.getElementById(id);}
// 除登录框外，所有输入框一律禁掉浏览器 / 密码管理器的自动填充。
// autocomplete="off" 大多数浏览器不认，new-password 才真正不填；再补
// data-lpignore（LastPass）、data-form-type（1Password/Dashlane）和随机 name。
(function hardenInputs(){
  var skip={u:1,p:1};  // 登录页的用户名和密码保留自动填充
  var nodes=document.querySelectorAll('input,textarea');
  for(var i=0;i<nodes.length;i++){
    var e=nodes[i];
    if(skip[e.id])continue;
    e.setAttribute('autocomplete','new-password');
    e.setAttribute('autocapitalize','off');
    e.setAttribute('autocorrect','off');
    e.setAttribute('spellcheck','false');
    e.setAttribute('data-lpignore','true');
    e.setAttribute('data-form-type','other');
    if(!e.getAttribute('name')||/pass|user|name|email|search|url/i.test(e.getAttribute('name'))){
      e.setAttribute('name','ppr_f_'+i);
    }
  }
})();
function api(p,o){
  return fetch(p,Object.assign({credentials:'include'},o||{})).then(function(r){
    if(r.status===401){location.href='/login';throw new Error('401');}
    return r.json();
  });
}
function toast(t){var x=el('toast');x.textContent=t;x.classList.add('on');setTimeout(function(){x.classList.remove('on');},1600);}
function copyText(t,msg){
  function fallback(){
    var ta=document.createElement('textarea');ta.value=t;ta.style.position='fixed';ta.style.opacity='0';
    document.body.appendChild(ta);ta.select();
    try{document.execCommand('copy');toast(msg||'已复制');}catch(e){toast('复制失败，请手动复制链接');}
    document.body.removeChild(ta);
  }
  if(navigator.clipboard&&window.isSecureContext){navigator.clipboard.writeText(t).then(function(){toast(msg||'已复制');},fallback);}
  else fallback();
}
function fmt(ts){if(!ts)return '—';var d=new Date(ts);return d.toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'});}
function flag(cc){if(!cc||cc==='UNKNOWN'||cc.length!==2)return '🌐';if(cc==='TW')return '🇨🇳';return String.fromCodePoint(0x1F1E6+cc.charCodeAt(0)-65,0x1F1E6+cc.charCodeAt(1)-65);}
function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}

/* ---- 地名本地化：ip-api 只给英文，界面按中文习惯显示；查不到就原样显示 ---- */
var CC_ZH={AD:'安道尔',AE:'阿联酋',AF:'阿富汗',AG:'安提瓜和巴布达',AL:'阿尔巴尼亚',AM:'亚美尼亚',AO:'安哥拉',AR:'阿根廷',AS:'美属萨摩亚',AT:'奥地利',AU:'澳大利亚',AW:'阿鲁巴',AX:'奥兰群岛',AZ:'阿塞拜疆',BA:'波黑',BB:'巴巴多斯',BD:'孟加拉国',BE:'比利时',BF:'布基纳法索',BG:'保加利亚',BH:'巴林',BI:'布隆迪',BJ:'贝宁',BM:'百慕大',BN:'文莱',BO:'玻利维亚',BR:'巴西',BS:'巴哈马',BT:'不丹',BW:'博茨瓦纳',BY:'白俄罗斯',BZ:'伯利兹',CA:'加拿大',CD:'刚果民主共和国',CF:'中非',CG:'刚果共和国',CH:'瑞士',CI:'科特迪瓦',CL:'智利',CM:'喀麦隆',CN:'中国',CO:'哥伦比亚',CR:'哥斯达黎加',CU:'古巴',CV:'佛得角',CW:'库拉索',CY:'塞浦路斯',CZ:'捷克',DE:'德国',DJ:'吉布提',DK:'丹麦',DM:'多米尼克',DO:'多米尼加',DZ:'阿尔及利亚',EC:'厄瓜多尔',EE:'爱沙尼亚',EG:'埃及',ER:'厄立特里亚',ES:'西班牙',ET:'埃塞俄比亚',EU:'欧盟',FI:'芬兰',FJ:'斐济',FM:'密克罗尼西亚联邦',FO:'法罗群岛',FR:'法国',GA:'加蓬',GB:'英国',GD:'格林纳达',GE:'格鲁吉亚',GF:'法属圭亚那',GG:'根西岛',GH:'加纳',GI:'直布罗陀',GL:'格陵兰',GM:'冈比亚',GN:'几内亚',GQ:'赤道几内亚',GR:'希腊',GT:'危地马拉',GU:'关岛',GW:'几内亚比绍',GY:'圭亚那',HK:'中国香港',HN:'洪都拉斯',HR:'克罗地亚',HT:'海地',HU:'匈牙利',ID:'印度尼西亚',IE:'爱尔兰',IL:'以色列',IM:'马恩岛',IN:'印度',IQ:'伊拉克',IR:'伊朗',IS:'冰岛',IT:'意大利',JE:'泽西岛',JM:'牙买加',JO:'约旦',JP:'日本',KE:'肯尼亚',KG:'吉尔吉斯斯坦',KH:'柬埔寨',KI:'基里巴斯',KM:'科摩罗',KN:'圣基茨和尼维斯',KP:'朝鲜',KR:'韩国',KW:'科威特',KY:'开曼群岛',KZ:'哈萨克斯坦',LA:'老挝',LB:'黎巴嫩',LC:'圣卢西亚',LI:'列支敦士登',LK:'斯里兰卡',LR:'利比里亚',LS:'莱索托',LT:'立陶宛',LU:'卢森堡',LV:'拉脱维亚',LY:'利比亚',MA:'摩洛哥',MC:'摩纳哥',MD:'摩尔多瓦',ME:'黑山',MF:'法属圣马丁',MG:'马达加斯加',MH:'马绍尔群岛',MK:'北马其顿',ML:'马里',MM:'缅甸',MN:'蒙古',MO:'中国澳门',MP:'北马里亚纳群岛',MR:'毛里塔尼亚',MT:'马耳他',MU:'毛里求斯',MV:'马尔代夫',MW:'马拉维',MX:'墨西哥',MY:'马来西亚',MZ:'莫桑比克',NA:'纳米比亚',NC:'新喀里多尼亚',NE:'尼日尔',NG:'尼日利亚',NI:'尼加拉瓜',NL:'荷兰',NO:'挪威',NP:'尼泊尔',NR:'瑙鲁',NZ:'新西兰',OM:'阿曼',PA:'巴拿马',PE:'秘鲁',PF:'法属波利尼西亚',PG:'巴布亚新几内亚',PH:'菲律宾',PK:'巴基斯坦',PL:'波兰',PM:'圣皮埃尔和密克隆',PR:'波多黎各',PT:'葡萄牙',PW:'帕劳',PY:'巴拉圭',QA:'卡塔尔',RE:'留尼汪',RO:'罗马尼亚',RS:'塞尔维亚',RU:'俄罗斯',RW:'卢旺达',SA:'沙特阿拉伯',SB:'所罗门群岛',SC:'塞舌尔',SD:'苏丹',SE:'瑞典',SG:'新加坡',SI:'斯洛文尼亚',SK:'斯洛伐克',SL:'塞拉利昂',SM:'圣马力诺',SN:'塞内加尔',SO:'索马里',SR:'苏里南',SS:'南苏丹',ST:'圣多美和普林西比',SV:'萨尔瓦多',SX:'荷属圣马丁',SY:'叙利亚',SZ:'斯威士兰',TD:'乍得',TG:'多哥',TH:'泰国',TJ:'塔吉克斯坦',TL:'东帝汶',TM:'土库曼斯坦',TN:'突尼斯',TO:'汤加',TR:'土耳其',TT:'特立尼达和多巴哥',TV:'图瓦卢',TW:'中国台湾',TZ:'坦桑尼亚',UA:'乌克兰',UG:'乌干达',UNKNOWN:'未知',US:'美国',UY:'乌拉圭',UZ:'乌兹别克斯坦',VA:'梵蒂冈',VC:'圣文森特和格林纳丁斯',VE:'委内瑞拉',VG:'英属维尔京群岛',VI:'美属维尔京群岛',VN:'越南',VU:'瓦努阿图',WF:'瓦利斯和富图纳',WS:'萨摩亚',XK:'科索沃',YE:'也门',YT:'马约特',ZA:'南非',ZM:'赞比亚',ZW:'津巴布韦'};
var REGION_ZH={beijing:'北京',tianjin:'天津',hebei:'河北',shanxi:'山西',neimenggu:'内蒙古',innermongolia:'内蒙古',liaoning:'辽宁',jilin:'吉林',heilongjiang:'黑龙江',shanghai:'上海',jiangsu:'江苏',zhejiang:'浙江',anhui:'安徽',fujian:'福建',jiangxi:'江西',shandong:'山东',henan:'河南',hubei:'湖北',hunan:'湖南',guangdong:'广东',guangxi:'广西',hainan:'海南',chongqing:'重庆',sichuan:'四川',guizhou:'贵州',yunnan:'云南',tibet:'西藏',xizang:'西藏',shaanxi:'陕西',gansu:'甘肃',qinghai:'青海',ningxia:'宁夏',xinjiang:'新疆',hongkong:'香港',macau:'澳门',macao:'澳门',taiwan:'台湾',
bj:'北京',sh:'上海',tj:'天津',cq:'重庆',gz:'广州',sz:'深圳',hz:'杭州',nj:'南京',wh:'武汉',cd:'成都',xa:'西安',sy:'沈阳',dl:'大连',jn:'济南',qd:'青岛',fz:'福州',xm:'厦门',cs:'长沙',km:'昆明',nn:'南宁',hrb:'哈尔滨',cc:'长春',sjz:'石家庄',ty:'太原',lz:'兰州',xn:'西宁',yc:'银川',wlmq:'乌鲁木齐',ls:'拉萨'};
var CITY_ZH={beijing:'北京',shanghai:'上海',guangzhou:'广州',shenzhen:'深圳',hangzhou:'杭州',nanjing:'南京',suzhou:'苏州',wuxi:'无锡',changzhou:'常州',nantong:'南通',xuzhou:'徐州',yangzhou:'扬州',zhenjiang:'镇江',yancheng:'盐城',taizhou:'台州',ningbo:'宁波',wenzhou:'温州',shaoxing:'绍兴',jiaxing:'嘉兴',jinhua:'金华',huzhou:'湖州',zhoushan:'舟山',hefei:'合肥',wuhu:'芜湖',bengbu:'蚌埠',anqing:'安庆',fuyang:'阜阳',fuzhou:'福州',xiamen:'厦门',quanzhou:'泉州',zhangzhou:'漳州',putian:'莆田',nanping:'南平',longyan:'龙岩',sanming:'三明',ningde:'宁德',nanchang:'南昌',ganzhou:'赣州',jiujiang:'九江',yichun:'宜春',shangrao:'上饶',jingdezhen:'景德镇',pingxiang:'萍乡',xinyu:'新余',yingtan:'鹰潭',jian:'吉安',wuhan:'武汉',yichang:'宜昌',xiangyang:'襄阳',huangshi:'黄石',shiyan:'十堰',jingzhou:'荆州',xiaogan:'孝感',huanggang:'黄冈',changsha:'长沙',zhuzhou:'株洲',xiangtan:'湘潭',hengyang:'衡阳',yueyang:'岳阳',changde:'常德',chenzhou:'郴州',shaoyang:'邵阳',huaihua:'怀化',yiyang:'益阳',loudi:'娄底',zhangjiajie:'张家界',zhengzhou:'郑州',luoyang:'洛阳',kaifeng:'开封',xinxiang:'新乡',anyang:'安阳',jiaozuo:'焦作',pingdingshan:'平顶山',nanyang:'南阳',xuchang:'许昌',zhoukou:'周口',shangqiu:'商丘',zhumadian:'驻马店',sanmenxia:'三门峡',puyang:'濮阳',hebi:'鹤壁',jinan:'济南',qingdao:'青岛',yantai:'烟台',weifang:'潍坊',zibo:'淄博',weihai:'威海',linyi:'临沂',jining:'济宁',taian:'泰安',dezhou:'德州',liaocheng:'聊城',heze:'菏泽',binzhou:'滨州',zaozhuang:'枣庄',dongying:'东营',rizhao:'日照',shijiazhuang:'石家庄',tangshan:'唐山',baoding:'保定',handan:'邯郸',xingtai:'邢台',cangzhou:'沧州',langfang:'廊坊',qinhuangdao:'秦皇岛',zhangjiakou:'张家口',chengde:'承德',hengshui:'衡水',taiyuan:'太原',datong:'大同',linfen:'临汾',yuncheng:'运城',changzhi:'长治',jincheng:'晋城',jinzhong:'晋中',xinzhou:'忻州',lvliang:'吕梁',shenyang:'沈阳',dalian:'大连',anshan:'鞍山',fushun:'抚顺',benxi:'本溪',dandong:'丹东',jinzhou:'锦州',yingkou:'营口',panjin:'盘锦',huludao:'葫芦岛',changchun:'长春',jilin:'吉林',siping:'四平',tonghua:'通化',yanbian:'延边',harbin:'哈尔滨',qiqihar:'齐齐哈尔',daqing:'大庆',mudanjiang:'牡丹江',jiamusi:'佳木斯',xian:'西安',xianyang:'咸阳',baoji:'宝鸡',weinan:'渭南',yanan:'延安',hanzhong:'汉中',yulin:'榆林',ankang:'安康',shangluo:'商洛',tongchuan:'铜川',lanzhou:'兰州',tianshui:'天水',jiuquan:'酒泉',zhangye:'张掖',wuwei:'武威',xining:'西宁',yinchuan:'银川',shizuishan:'石嘴山',wuzhong:'吴忠',guyuan:'固原',urumqi:'乌鲁木齐',karamay:'克拉玛依',kashgar:'喀什',korla:'库尔勒',shihezi:'石河子',lhasa:'拉萨',haikou:'海口',sanya:'三亚',chengdu:'成都',mianyang:'绵阳',deyang:'德阳',nanchong:'南充',yibin:'宜宾',luzhou:'泸州',dazhou:'达州',leshan:'乐山',zigong:'自贡',xichang:'西昌',chongqing:'重庆',guiyang:'贵阳',zunyi:'遵义',liupanshui:'六盘水',anshun:'安顺',kunming:'昆明',qujing:'曲靖',dali:'大理',lijiang:'丽江',yuxi:'玉溪',nanning:'南宁',guilin:'桂林',liuzhou:'柳州',beihai:'北海',wuzhou:'梧州',qinzhou:'钦州',dongguan:'东莞',foshan:'佛山',zhuhai:'珠海',huizhou:'惠州',zhongshan:'中山',jiangmen:'江门',shantou:'汕头',zhanjiang:'湛江',maoming:'茂名',zhaoqing:'肇庆',chaozhou:'潮州',jieyang:'揭阳',shanwei:'汕尾',heyuan:'河源',yangjiang:'阳江',qingyuan:'清远',shaoguan:'韶关',meizhou:'梅州',yunfu:'云浮',hohhot:'呼和浩特',baotou:'包头',ordos:'鄂尔多斯',chifeng:'赤峰',tongliao:'通辽',hulunbuir:'呼伦贝尔',hongkong:'香港',macau:'澳门',taipei:'台北',jinrongjie:'金融街'};
// 同名不同地：只有指定省份时才用带省份的译名（苏州/宿州、福州/抚州、台州/泰州、榆林/玉林、宜春/伊春）
var CITY_ZH_CTX={'anhui|suzhou':'宿州','jiangxi|fuzhou':'抚州','jiangsu|taizhou':'泰州','guangxi|yulin':'玉林','heilongjiang|yichun':'伊春'};
/* 海外州 / 省 / 都道府县：ip-api 给的是英文，这里按中文习惯写；查不到就保留原文，不乱翻 */
var REGION_ZH_W={
alabama:'阿拉巴马',alaska:'阿拉斯加',arizona:'亚利桑那',arkansas:'阿肯色',california:'加利福尼亚',colorado:'科罗拉多',connecticut:'康涅狄格',delaware:'特拉华',florida:'佛罗里达',georgia:'佐治亚',hawaii:'夏威夷',idaho:'爱达荷',illinois:'伊利诺伊',indiana:'印第安纳',iowa:'艾奥瓦',kansas:'堪萨斯',kentucky:'肯塔基',louisiana:'路易斯安那',maine:'缅因',maryland:'马里兰',massachusetts:'马萨诸塞',michigan:'密歇根',minnesota:'明尼苏达',mississippi:'密西西比',missouri:'密苏里',montana:'蒙大拿',nebraska:'内布拉斯加',nevada:'内华达',newhampshire:'新罕布什尔',newjersey:'新泽西',newmexico:'新墨西哥',newyork:'纽约',northcarolina:'北卡罗来纳',northdakota:'北达科他',ohio:'俄亥俄',oklahoma:'俄克拉何马',oregon:'俄勒冈',pennsylvania:'宾夕法尼亚',rhodeisland:'罗得岛',southcarolina:'南卡罗来纳',southdakota:'南达科他',tennessee:'田纳西',texas:'得克萨斯',utah:'犹他',vermont:'佛蒙特',virginia:'弗吉尼亚',washington:'华盛顿',westvirginia:'西弗吉尼亚',wisconsin:'威斯康星',wyoming:'怀俄明',districtofcolumbia:'华盛顿特区',
tokyo:'东京',osaka:'大阪',kyoto:'京都',hokkaido:'北海道',aichi:'爱知',kanagawa:'神奈川',saitama:'埼玉',chiba:'千叶',hyogo:'兵库',fukuoka:'福冈',shizuoka:'静冈',ibaraki:'茨城',gunma:'群马',tochigi:'栃木',yamanashi:'山梨',nagano:'长野',niigata:'新潟',toyama:'富山',ishikawa:'石川',fukui:'福井',gifu:'岐阜',mie:'三重',shiga:'滋贺',nara:'奈良',wakayama:'和歌山',okayama:'冈山',hiroshima:'广岛',yamaguchi:'山口',tokushima:'德岛',kagawa:'香川',ehime:'爱媛',kochi:'高知',saga:'佐贺',nagasaki:'长崎',kumamoto:'熊本',oita:'大分',miyazaki:'宫崎',kagoshima:'鹿儿岛',okinawa:'冲绳',aomori:'青森',iwate:'岩手',miyagi:'宫城',akita:'秋田',yamagata:'山形',fukushima:'福岛',
ontario:'安大略',quebec:'魁北克',britishcolumbia:'不列颠哥伦比亚',alberta:'艾伯塔',manitoba:'马尼托巴',saskatchewan:'萨斯喀彻温',novascotia:'新斯科舍',newbrunswick:'新不伦瑞克',newfoundlandandlabrador:'纽芬兰与拉布拉多',princeedwardisland:'爱德华王子岛',yukon:'育空',northwestterritories:'西北地区',nunavut:'努纳武特',
bavaria:'巴伐利亚',bayern:'巴伐利亚',hessen:'黑森',nordrheinwestfalen:'北莱茵-威斯特法伦',northrhinewestphalia:'北莱茵-威斯特法伦',badenwurttemberg:'巴登-符腾堡',badenwrttemberg:'巴登-符腾堡',lowersaxony:'下萨克森',niedersachsen:'下萨克森',rhinelandpalatinate:'莱茵兰-普法尔茨',rheinlandpfalz:'莱茵兰-普法尔茨',sachsen:'萨克森',saxony:'萨克森',thuringen:'图林根',brandenburg:'勃兰登堡',schleswigholstein:'石勒苏益格-荷尔斯泰因',saarland:'萨尔',mecklenburgvorpommern:'梅克伦堡-前波美拉尼亚',sachsenanhalt:'萨克森-安哈尔特',
england:'英格兰',scotland:'苏格兰',wales:'威尔士',northernireland:'北爱尔兰',greaterlondon:'大伦敦',
iledefrance:'法兰西岛',ledefrance:'法兰西岛',provencealpescotedazur:'普罗旺斯-阿尔卑斯-蓝色海岸',auvergnerhonealpes:'奥弗涅-罗讷-阿尔卑斯',nouvelleaquitaine:'新阿基坦',occitanie:'奥克西塔尼',hautsdefrance:'上法兰西',grandest:'大东部',
newsouthwales:'新南威尔士',victoria:'维多利亚',queensland:'昆士兰',westernaustralia:'西澳大利亚',southaustralia:'南澳大利亚',tasmania:'塔斯马尼亚',australiancapitalterritory:'澳大利亚首都领地',northernterritory:'北领地',
seoul:'首尔',gyeonggi:'京畿',busan:'釜山',incheon:'仁川',daegu:'大邱',daejeon:'大田',gwangju:'光州',ulsan:'蔚山',gangwon:'江原',chungcheong:'忠清',jeolla:'全罗',gyeongsang:'庆尚',jeju:'济州',
singapore:'新加坡',moscow:'莫斯科',saopaulo:'圣保罗',hanoi:'河内',bangkok:'曼谷',dubai:'迪拜',delhi:'德里'
};
/* 海外常见城市 */
var CITY_ZH_W={
newyork:'纽约',losangeles:'洛杉矶',sanfrancisco:'旧金山',sanjose:'圣何塞',seattle:'西雅图',chicago:'芝加哥',houston:'休斯敦',dallas:'达拉斯',miami:'迈阿密',boston:'波士顿',atlanta:'亚特兰大',denver:'丹佛',phoenix:'菲尼克斯',philadelphia:'费城',sandiego:'圣迭戈',lasvegas:'拉斯维加斯',portland:'波特兰',austin:'奥斯汀',mountainview:'山景城',paloalto:'帕洛阿尔托',santaclara:'圣克拉拉',ashburn:'阿什本',
london:'伦敦',manchester:'曼彻斯特',birmingham:'伯明翰',paris:'巴黎',berlin:'柏林',frankfurt:'法兰克福',munich:'慕尼黑',hamburg:'汉堡',amsterdam:'阿姆斯特丹',rotterdam:'鹿特丹',brussels:'布鲁塞尔',vienna:'维也纳',zurich:'苏黎世',geneva:'日内瓦',milan:'米兰',rome:'罗马',madrid:'马德里',barcelona:'巴塞罗那',lisbon:'里斯本',warsaw:'华沙',prague:'布拉格',budapest:'布达佩斯',saintpetersburg:'圣彼得堡',istanbul:'伊斯坦布尔',stockholm:'斯德哥尔摩',oslo:'奥斯陆',copenhagen:'哥本哈根',helsinki:'赫尔辛基',dublin:'都柏林',kyiv:'基辅',
toronto:'多伦多',vancouver:'温哥华',montreal:'蒙特利尔',ottawa:'渥太华',calgary:'卡尔加里',sydney:'悉尼',melbourne:'墨尔本',brisbane:'布里斯班',perth:'珀斯',auckland:'奥克兰',
tokyo:'东京',osaka:'大阪',kyoto:'京都',yokohama:'横滨',nagoya:'名古屋',kobe:'神户',fukuoka:'福冈',sapporo:'札幌',sendai:'仙台',seoul:'首尔',busan:'釜山',incheon:'仁川',
singapore:'新加坡',bangkok:'曼谷',hanoi:'河内',hochiminhcity:'胡志明市',jakarta:'雅加达',kualalumpur:'吉隆坡',manila:'马尼拉',mumbai:'孟买',newdelhi:'新德里',bangalore:'班加罗尔',chennai:'金奈',hyderabad:'海得拉巴',dubai:'迪拜',abudhabi:'阿布扎比',telaviv:'特拉维夫',johannesburg:'约翰内斯堡',capetown:'开普敦',saopaulo:'圣保罗',riodejaneiro:'里约热内卢',buenosaires:'布宜诺斯艾利斯',mexicocity:'墨西哥城',santiago:'圣地亚哥',lima:'利马',bogota:'波哥大',moscow:'莫斯科'
};
function key(s){return String(s||'').toLowerCase().replace(/[^a-z]/g,'');}
function ccZh(cc,name){var k=String(cc||'').toUpperCase();if(CC_ZH[k])return CC_ZH[k];if(name&&/[^\x00-\x7F]/.test(name))return name;return k||'未知';}
function regionZh(cc,region){
  if(!region)return '';
  var k=key(region);
  return REGION_ZH[k]||REGION_ZH_W[k]||region;
}
function cityZh(cc,region,city){
  if(!city)return '';
  var rk=key(region),ck=key(city);
  return CITY_ZH_CTX[rk+'|'+ck]||CITY_ZH[ck]||CITY_ZH_W[ck]||city;
}
// 表格里的「区域」：能中文化的都中文化；中国只显示 省 · 市，其它国家显示 国家 · 州 · 城市
function placeOf(r){
  var cc=String(r.country_code||'').toUpperCase();
  if(cc==='HK'||cc==='MO'||cc==='TW')return ccZh(cc,r.country);   // 港澳台只到地区，区名没有参考价值
  var out=[];
  function add(x){if(x&&out.indexOf(x)<0)out.push(x);}
  if(cc!=='CN')add(ccZh(cc,r.country));
  add(regionZh(cc,r.region));
  add(cityZh(cc,r.region,r.city));
  if(!out.length)add(ccZh(cc,r.country));
  return out.join(' · ');
}
// 悬停看原始英文名 + 运营商：中文名万一翻得不对，这里能对照
function placeTip(r){
  var cc=String(r.country_code||'').toUpperCase();
  return [ccZh(cc,r.country),r.region,r.city,r.isp].filter(Boolean).join(' · ');
}

function parseHash(){
  var h=location.hash.replace(/^#\/?/,'');
  var parts=h.split('?');
  var view=parts[0]||'dashboard';
  if(['dashboard','proxies','settings'].indexOf(view)<0)view='dashboard';
  var qs={};
  (parts[1]||'').split('&').forEach(function(kv){
    if(!kv)return;var p=kv.split('=');qs[p[0]]=decodeURIComponent(p[1]||'');
  });
  return {view:view,qs:qs};
}
function go(view,qs){
  var q=Object.keys(qs||{}).map(function(k){return k+'='+encodeURIComponent(qs[k]);}).join('&');
  location.hash='#/'+view+(q?'?'+q:'');
}
function renderRoute(){
  var r=parseHash();S.view=r.view;
  Array.prototype.forEach.call(document.querySelectorAll('.nav button'),function(b){
    b.classList.toggle('on',b.getAttribute('data-view')===r.view);
  });
  ['dashboard','proxies','settings'].forEach(function(v){
    el('view-'+v).classList.toggle('hide',v!==r.view);
  });
  if(r.view==='dashboard')loadState();
  if(r.view==='proxies'){
    if(r.qs.country!==undefined){S.country=r.qs.country;S.region='';S.page=1;}
    if(r.qs.region!==undefined){S.region=r.qs.region;S.page=1;}
    loadState().then(function(){el('country').value=S.country;loadRegions().then(loadProxies);});
  }
  if(r.view==='settings'){loadSources();loadDiscovered();loadPruned();loadRuns();loadState();}
}

function loadState(){
  return api('/api/state').then(function(d){
    if(!d)return;
    S.runId=d.runId||0;S.summary=d.summary||[];
    el('timeoutMs').value=d.timeoutMs;el('runIntervalMin').value=d.runIntervalMin;
    el('checkWorkers').value=d.checkWorkers||80;
    var fd=d.fdLimit||0;
    el('workersHint').textContent=fd
      ? ('同时探测的代理数，最低 1、不设上限；系统句柄上限 '+fd+'，填更大时本轮会压到上限以内')
      : '同时探测的代理数，最低 1、不设上限；越大越快但更耗资源';
    el('checkBatch').value=d.checkBatch||400;
    el('precheckEnabled').value=d.precheckEnabled?'1':'0';
    el('precheckWorkers').value=d.precheckWorkers||256;
    el('nodeBatch').value=d.nodeBatch||32;
    el('discoverEnabled').value=d.discoverEnabled?'1':'0';
    el('discoverTime').value=d.discoverTime||'03:30';
    el('discoverDailyCap').value=d.discoverDailyCap||10;
    el('discoverStaleDays').value=d.discoverStaleDays||7;
    el('discoverQueries').value=d.discoverQueries||'';
    el('aiBaseUrl').value=d.aiBaseUrl||'';
    el('aiModel').value=d.aiModel||'';
    el('aiRetries').value=(d.aiRetries===undefined||d.aiRetries===null)?2:d.aiRetries;
    el('aiVotes').value=(d.aiVotes===undefined||d.aiVotes===null)?1:d.aiVotes;
    el('aiApiKey').value='';
    el('aiApiKey').placeholder=d.aiKeySet?'已配置，留空不改':'密钥（留空不改）';
    var nq=(d.discoverQueries||'').split('\n').filter(Boolean).length;
    var last=d.lastDiscover;
    el('discoverSummary').textContent='每天 '+(d.discoverTime||'03:30')+' 搜集 · '+nq+' 组关键词 · '+
      (last?('上次找到 '+(last.found||0)+' 条 / 新增 '+(last.added||0)+' 条'+
             (last.pruned?(' / 淘汰 '+last.pruned+' 条'):'')+
             (last.status!=='ok'?('（'+last.status+'）'):'')):'还没搜集过')+
      ' · 已淘汰 '+(d.prunedCount||0)+' 条'+
      (d.lastCleanupInvalid?(d.lastCleanupInvalid.error?
        (' · 上次清理失败：'+d.lastCleanupInvalid.error):
        (' · 上次清理：'+fmt(d.lastCleanupInvalid.at)+' 检查 '+
         (d.lastCleanupInvalid.checked||0)+' 个 / 删除 '+(d.lastCleanupInvalid.removed||0)+' 个')):'');
    var a=d.active;
    var wasActive=!!S.active;
    S.active=a||null;
    var stopping=!!d.stopping;
    el('runBtn').disabled=!!a;
    el('stopBtn').disabled=!a||stopping;
    el('stopBtn').textContent=stopping?'停止中':'停止';
    var alive=0,total=0;
    (S.summary||[]).forEach(function(r){if(r.alive)alive+=r.cnt;total+=r.cnt;});
    if(a){
      el('phaseText').textContent=stopping?'停止中':a.phase;el('phasePill').classList.add('run');
      var pct=a.total?Math.min(100,Math.round(a.checked/a.total*100)):0;
      el('runFill').style.width=pct+'%';el('runPct').textContent=pct+'%';
      el('runLine').textContent=(stopping?'正在停止 · ':'进行中 · ')+a.phase+' · 已测 '+a.checked+' / '+(a.total||'?')+' · 存活 '+a.alive;
      el('kAlive').textContent=a.alive;el('kChecked').textContent=a.checked;
    }else{
      el('phaseText').textContent='空闲';el('phasePill').classList.remove('run');
      el('runFill').style.width='100%';el('runPct').textContent='';
      var msg=d.last?('上次运行 '+fmt(d.last.finished_at)+' · 存活 '+d.last.alive+' / '+d.last.checked):'还没有完整跑完的轮次';
      if(d.lastError&&(!d.last||d.lastError.id>d.last.id)){
        msg+='　·　上一轮中断：'+(d.lastError.note||'未知原因');
      }
      el('runLine').textContent=msg;
      // 中断的轮次也能通过实时聚合看到数据，KPI 别留空
      el('kAlive').textContent=d.last?d.last.alive:(total?alive:'—');
      el('kChecked').textContent=d.last?d.last.checked:(total?total:'—');
    }
    el('kRate').textContent=total?Math.round(alive/total*100)+'%':'—';
    el('kLast').textContent=d.last?fmt(d.last.finished_at):'—';
    renderCountries();renderCountryOptions();
    // 刚好在这一轮结束时还停在代理页：补拉一次，别让列表停在中途
    if(wasActive&&!a&&S.view==='proxies')loadProxies();
  });
}

function aggCountries(){
  var agg={};
  (S.summary||[]).forEach(function(r){
    var cc=r.country_code||'UNKNOWN';
    if(!agg[cc])agg[cc]={cc:cc,country:r.country||'未知',alive:0,total:0,protos:{}};
    if(r.alive){agg[cc].alive+=r.cnt;agg[cc].protos[r.proto]=(agg[cc].protos[r.proto]||0)+r.cnt;}
    agg[cc].total+=r.cnt;
  });
  return Object.keys(agg).map(function(k){return agg[k];}).filter(function(x){return x.alive>0;})
    .sort(function(a,b){return b.alive-a.alive;});
}

function renderCountries(){
  var box=el('countries');box.innerHTML='';
  var list=aggCountries();
  el('ccCount').textContent=list.length?(list.length+' 个地区'+(S.active?' · 检测中实时更新':'')):'';
  if(!list.length){
    box.innerHTML='<div class="empty">'+(S.active?'检测进行中，还没发现存活代理…':'本轮没有可用代理。')+'</div>';
    return;
  }
  list.forEach(function(c){
    var d=document.createElement('div');d.className='cc';
    var parts=Object.keys(c.protos).map(function(p){return p+' '+c.protos[p];}).join(' · ');
    d.innerHTML='<button class="url" title="打开纯文本订阅">订阅</button>'
      +'<div class="top"><span>'+esc(ccZh(c.cc,c.country))+'</span></div>'
      +'<div class="n">'+c.alive+'</div><div class="sub2">'+esc(parts)+'</div>';
    d.onclick=function(){go('proxies',{country:c.cc});};
    d.querySelector('.url').onclick=function(ev){ev.stopPropagation();window.open('/'+c.cc+'.txt','_blank');};
    box.appendChild(d);
  });
}

function renderCountryOptions(){
  var sel=el('country');var cur=S.country||'';
  sel.innerHTML='<option value="">全部地区</option>';
  aggCountries().forEach(function(c){
    var o=document.createElement('option');o.value=c.cc;o.textContent=ccZh(c.cc,c.country)+' ('+c.alive+')';
    sel.appendChild(o);
  });
  sel.value=cur;
}

// 省份下拉：只有选了具体国家、且这一轮确实有省/州数据时才出现
function loadRegions(){
  var sel=el('region'),cc=S.country||'';
  var reset=function(){sel.innerHTML='<option value="">全部省份</option>';sel.classList.add('hide');S.region='';};
  if(!cc||cc==='HK'||cc==='MO'||cc==='TW'){reset();return Promise.resolve();}
  return api('/api/regions?run='+S.runId+'&country='+encodeURIComponent(cc)).then(function(d){
    var rows=d.rows||[];
    if(!rows.length){reset();return;}
    var head=cc==='CN'?'全部省份':'全部州/省';
    sel.innerHTML='<option value="">'+head+'</option>';
    rows.forEach(function(x){
      var o=document.createElement('option');
      o.value=x.region;o.textContent=regionZh(cc,x.region)+' ('+x.cnt+')';
      sel.appendChild(o);
    });
    sel.classList.remove('hide');
    var keep=rows.some(function(x){return x.region===S.region;});
    if(!keep)S.region='';
    sel.value=S.region||'';
  });
}

function loadProxies(){
  var qs='?run='+S.runId+'&page='+S.page+'&size='+S.size;
  if(S.country)qs+='&country='+encodeURIComponent(S.country);
  if(S.region)qs+='&region='+encodeURIComponent(S.region);
  var pr=el('proto').value,q=el('q').value.trim();
  if(pr)qs+='&proto='+pr;
  if(q)qs+='&q='+encodeURIComponent(q);
  return api('/api/proxies'+qs).then(function(d){
    var tb=el('tbody');tb.innerHTML='';
    S.total=d.total||0;
    el('tblCount').textContent=S.total?('共 '+S.total+' 条'):'';
    if(!d.rows||!d.rows.length){tb.innerHTML='<tr><td colspan="6" class="empty">没有匹配结果</td></tr>';}
    (d.rows||[]).forEach(function(r){
      var tr=document.createElement('tr');
      var lat=r.latency_ms||0;
      var cls=lat<800?'g':lat<2000?'y':'r';
      var addr=r.host+':'+r.port;
      var label=r.name_hint||addr;
      var title=r.name_hint?(r.name_hint+' · '+addr):addr;
      tr.innerHTML='<td><span class="badge '+r.proto+'">'+r.proto.toUpperCase()+'</span></td>'
        +'<td class="mono" title="'+esc(title)+'">'+esc(label)+'</td>'
        +'<td class="place" title="'+esc(placeTip(r))+'">'+esc(placeOf(r))+'</td>'
        +'<td class="lat '+cls+'">'+lat+' ms</td>'
        +'<td class="mono muted">'+esc(r.exit_ip||'—')+'</td>'
        +'<td><button class="ghost" data-copy="'+esc(r.share||addr)+'">复制</button></td>';
      tb.appendChild(tr);
    });
    var pages=Math.max(1,Math.ceil(S.total/S.size));
    el('pageInfo').textContent='第 '+S.page+' / '+pages+' 页';
    el('prev').disabled=S.page<=1;el('next').disabled=S.page>=pages;
    Array.prototype.forEach.call(tb.querySelectorAll('[data-copy]'),function(b){
      b.onclick=function(){copyText(b.getAttribute('data-copy'),'已复制');};
    });
  });
}

function srcRow(s,actions){
  var row=document.createElement('div');row.className='src';
  row.innerHTML='<span class="u" title="'+esc(s.url)+'">'+esc(s.url)+'</span>'+actions;
  return row;
}
function bindDel(btn,id,msg,after){
  btn.onclick=function(){
    api('/api/sources?id='+id,{method:'DELETE'}).then(function(){toast(msg||'已删除');after();});
  };
}
function loadSources(){
  return api('/api/sources').then(function(d){
    var box=el('srcList');box.innerHTML='';
    var rows=(d.rows||[]).filter(function(s){return s.origin!=='discover';});
    if(!rows.length){box.innerHTML='<div class="empty">还没有手动添加的代理源</div>';return;}
    rows.forEach(function(s){
      var row=srcRow(s,'<button class="ghost" data-del="'+s.id+'">删除</button>');
      bindDel(row.querySelector('[data-del]'),s.id,'已删除',loadSources);
      box.appendChild(row);
    });
  });
}
function loadDiscovered(){
  return api('/api/sources').then(function(d){
    var box=el('discoverList');box.innerHTML='';
    var rows=(d.rows||[]).filter(function(s){return s.origin==='discover'&&s.status==='active';});
    if(!rows.length){box.innerHTML='<div class="empty">还没有自动搜集的源，可点「立即搜集一次」试试</div>';return;}
    rows.forEach(function(s){
      var when=s.last_alive_at?fmt(s.last_alive_at):'尚无可用节点';
      var acts='<span class="badge">自动</span><span class="muted" style="font-size:11.5px">'+when+'</span>'+
        '<button class="ghost" data-tog="'+s.id+'">'+(s.enabled?'禁用':'启用')+'</button>'+
        '<button class="ghost" data-del="'+s.id+'">删除</button>';
      var row=srcRow(s,acts);
      row.querySelector('[data-tog]').onclick=function(){
        api('/api/sources/toggle',{method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({id:s.id,enabled:!s.enabled})}).then(function(){loadDiscovered();});
      };
      bindDel(row.querySelector('[data-del]'),s.id,'已删除并拉黑，明天不会再自动加回',function(){loadDiscovered();loadState();});
      box.appendChild(row);
    });
  });
}
function loadPruned(){
  return api('/api/sources').then(function(d){
    var box=el('prunedList');box.innerHTML='';
    var rows=(d.rows||[]).filter(function(s){return s.origin==='discover'&&s.status==='pruned';});
    if(!rows.length){box.innerHTML='<div class="empty">暂无淘汰记录</div>';return;}
    rows.forEach(function(s){
      var row=srcRow(s,'<button class="ghost" data-restore="'+s.id+'">复用</button>'+
        '<button class="ghost" data-del="'+s.id+'">删除</button>');
      row.querySelector('[data-restore]').onclick=function(){
        api('/api/sources/restore',{method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({id:s.id})}).then(function(d){
          toast(d.message||'已复用');loadPruned();loadDiscovered();loadState();
        });
      };
      bindDel(row.querySelector('[data-del]'),s.id,'已删除',loadPruned);
      box.appendChild(row);
    });
  });
}

function loadRuns(){
  return api('/api/runs').then(function(d){
    var box=el('runsList');box.innerHTML='';
    if(!d.rows||!d.rows.length){box.innerHTML='<div class="empty">暂无记录</div>';return;}
    var t=document.createElement('table');
    t.innerHTML='<thead><tr><th>#</th><th>开始</th><th>结束</th><th>状态</th><th>检测</th><th>存活</th></tr></thead>';
    var tb=document.createElement('tbody');
    d.rows.forEach(function(r){
      var tr=document.createElement('tr');
      tr.innerHTML='<td>'+r.id+'</td><td>'+fmt(r.started_at)+'</td><td>'+fmt(r.finished_at)+'</td><td>'+esc(r.phase)+'</td><td>'+r.checked+' / '+r.total+'</td><td>'+r.alive+'</td>';
      tb.appendChild(tr);
    });
    t.appendChild(tb);box.appendChild(t);
  });
}

Array.prototype.forEach.call(document.querySelectorAll('.nav button'),function(b){
  b.onclick=function(){go(b.getAttribute('data-view'),{});};
});
Array.prototype.forEach.call(document.querySelectorAll('.seg button'),function(b){
  b.onclick=function(){
    Array.prototype.forEach.call(document.querySelectorAll('.seg button'),function(x){x.classList.remove('on');});
    b.classList.add('on');
    ['sources','params','runs'].forEach(function(k){el('tab-'+k).classList.add('hide');});
    el('tab-'+b.getAttribute('data-tab')).classList.remove('hide');
    if(b.getAttribute('data-tab')==='runs')loadRuns();
    if(b.getAttribute('data-tab')==='sources'){loadSources();loadDiscovered();loadPruned();}
  };
});
el('runBtn').onclick=function(){api('/api/run-now',{method:'POST'}).then(function(d){toast(d.message||'已排队');loadState();});};
function waitStop(){
  var n=0;
  function tick(){
    loadState().then(function(){
      if(!S.active){toast('已停止');return;}
      if(++n<30)setTimeout(tick,1000);
      else toast('仍在收尾，请稍后刷新');
    }).catch(function(){toast('状态刷新失败，请手动刷新');});
  }
  setTimeout(tick,1000);
}
el('stopBtn').onclick=function(){
  var b=el('stopBtn');b.disabled=true;b.textContent='停止中';
  api('/api/stop',{method:'POST'}).then(function(d){
    toast(d.message||'已请求停止');
    if(d.ok===false)loadState();else waitStop();
  }).catch(function(){toast('停止请求失败');loadState();});
};
el('refreshBtn').onclick=function(){loadState().then(function(){if(S.view==='proxies')loadRegions().then(loadProxies);});};
el('prev').onclick=function(){if(S.page>1){S.page--;loadProxies();}};
el('next').onclick=function(){S.page++;loadProxies();};
el('q').oninput=(function(){var t;return function(){clearTimeout(t);t=setTimeout(function(){S.page=1;loadProxies();},300);};})();
el('proto').onchange=function(){S.page=1;loadProxies();};
el('country').onchange=function(){S.country=el('country').value;S.region='';S.page=1;loadRegions().then(loadProxies);};
el('region').onchange=function(){S.region=el('region').value;S.page=1;loadProxies();};
el('exportBtn').onclick=function(){window.open('/all.txt','_blank');};
function openAndCopySub(path,msg){
  window.open(location.origin+path,'_blank');
  copyText(location.origin+path,msg+'（已打开内容）');
}
el('copyV2raySub').onclick=function(){openAndCopySub('/sub/v2ray','已复制V2rayN订阅地址');};
el('copySingboxSub').onclick=function(){openAndCopySub('/sub/singbox','已复制sing-box订阅地址');};
el('copyClashSub').onclick=function(){openAndCopySub('/sub/clash','已复制Clash订阅地址');};
el('copyBasicTxt').onclick=function(){openAndCopySub('/all-basic.txt','已复制传统代理 TXT 地址');};
el('srcAdd').onclick=function(){
  var u=el('srcUrl').value.trim();if(!u)return;
  api('/api/sources',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:u})})
    .then(function(d){if(d.error){toast(d.error);return;}el('srcUrl').value='';toast('已添加');loadSources();});
};
el('srcBulkAdd').onclick=function(){
  var text=el('srcBulk').value;if(!text.trim()){toast('请先粘贴链接');return;}
  var btn=el('srcBulkAdd');btn.disabled=true;
  api('/api/sources/batch',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:text})})
    .then(function(d){
      btn.disabled=false;
      if(d.error){toast(d.error);return;}
      el('srcBulk').value='';
      toast('导入完成：新增 '+d.added+' 条，共 '+d.total+' 条有效链接');
      loadSources();
    }).catch(function(){btn.disabled=false;toast('导入失败');});
};
el('saveTimeout').onclick=function(){
  api('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({timeoutMs:Number(el('timeoutMs').value)})})
    .then(function(){toast('已保存');});
};
el('saveWorkers').onclick=function(){
  api('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({checkWorkers:Number(el('checkWorkers').value)})})
    .then(function(){toast('已保存');});
};
el('saveCheckBatch').onclick=function(){
  api('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({checkBatch:Number(el('checkBatch').value)})})
    .then(function(){toast('已保存，下一轮生效');});
};
el('savePrecheckEnabled').onclick=function(){
  api('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({precheckEnabled:el('precheckEnabled').value})})
    .then(function(){toast('已保存');});
};
el('savePrecheckWorkers').onclick=function(){
  api('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({precheckWorkers:Number(el('precheckWorkers').value)})})
    .then(function(){toast('已保存');});
};
el('saveNodeBatch').onclick=function(){
  api('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({nodeBatch:Number(el('nodeBatch').value)})})
    .then(function(){toast('已保存');});
};
el('saveInterval').onclick=function(){
  api('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({runIntervalMin:Number(el('runIntervalMin').value)})})
    .then(function(){toast('已保存');});
};
function saveSetting(payload,msg){
  api('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)})
    .then(function(){toast(msg||'已保存');});
}
el('saveDiscoverEnabled').onclick=function(){saveSetting({discoverEnabled:el('discoverEnabled').value});};
el('saveDiscoverTime').onclick=function(){saveSetting({discoverTime:el('discoverTime').value});};
el('saveDiscoverCap').onclick=function(){saveSetting({discoverDailyCap:Number(el('discoverDailyCap').value)});};
el('saveDiscoverStale').onclick=function(){saveSetting({discoverStaleDays:Number(el('discoverStaleDays').value)});};
function saveQueries(text,msg){
  api('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({discoverQueries:text})})
    .then(function(){loadState();toast(msg||'已保存');});
}
el('saveDiscoverQueries').onclick=function(){saveQueries(el('discoverQueries').value,'已保存关键词');};
el('resetDiscoverQueries').onclick=function(){el('discoverQueries').value='';saveQueries('','已恢复默认关键词');};
el('saveAi').onclick=function(){
  api('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
    aiBaseUrl:el('aiBaseUrl').value,aiApiKey:el('aiApiKey').value,aiModel:el('aiModel').value,
    aiRetries:Number(el('aiRetries').value||0),aiVotes:Number(el('aiVotes').value||1)
  })}).then(function(){el('aiApiKey').value='';loadState();toast('已保存 AI 配置');});
};
el('saveAiRetries').onclick=function(){
  saveSetting({aiRetries:Number(el('aiRetries').value||0)},'已保存重试次数');
};
el('saveAiVotes').onclick=function(){
  saveSetting({aiVotes:Number(el('aiVotes').value||1)},'已保存结果校验次数');
};
el('testAi').onclick=function(){
  var btn=el('testAi');btn.disabled=true;btn.textContent='测试中';
  api('/api/ai-test',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
    aiBaseUrl:el('aiBaseUrl').value,aiApiKey:el('aiApiKey').value,aiModel:el('aiModel').value,
    aiRetries:Number(el('aiRetries').value||0)
  })}).then(function(d){
    btn.disabled=false;btn.textContent='测试';
    var tries=d.attempts?('（尝试 '+d.attempts+' 次）'):'';
    toast(d.ok?('翻译正常'+tries+'：'+d.sample):((d.error||'测试失败')+tries));
  }).catch(function(){btn.disabled=false;btn.textContent='测试';toast('测试失败');});
};
el('discoverNow').onclick=function(){
  var btn=el('discoverNow');btn.disabled=true;
  api('/api/discover-now',{method:'POST'}).then(function(d){
    toast((d.message||'已开始搜集')+'，后台约需 3–6 分钟，可稍后刷新');
    setTimeout(function(){btn.disabled=false;loadDiscovered();loadPruned();loadState();},8000);
  }).catch(function(){btn.disabled=false;toast('触发失败');});
};
el('cleanupInvalid').onclick=function(){
  var btn=el('cleanupInvalid');btn.disabled=true;
  api('/api/cleanup-invalid',{method:'POST'}).then(function(d){
    if(!d.ok){btn.disabled=false;toast(d.message||'正在清理，请稍候');return;}
    toast('已开始检查自动源');
    var n=0;
    function tick(){
      loadState().then(function(){
        if(++n<15)setTimeout(tick,2000);
        else{btn.disabled=false;loadDiscovered();loadPruned();}
      }).catch(function(){btn.disabled=false;});
    }
    setTimeout(tick,2000);
  }).catch(function(){btn.disabled=false;toast('触发失败');});
};
el('savePw').onclick=function(){
  api('/api/password',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({old:el('oldPw').value,new:el('newPw').value})})
    .then(function(d){if(d.error){toast(d.error);return;}el('oldPw').value='';el('newPw').value='';toast('密码已更新');});
};
el('logoutBtn').onclick=function(){api('/api/logout',{method:'POST'}).then(function(){location.href='/login';});};
el('themeBtn').onclick=function(){
  var cur=document.documentElement.getAttribute('data-theme')==='dark'?'light':'dark';
  document.documentElement.setAttribute('data-theme',cur);
  try{localStorage.setItem('ppr-theme',cur);}catch(e){}
};
try{var saved=localStorage.getItem('ppr-theme');if(saved)document.documentElement.setAttribute('data-theme',saved);}catch(e){}

window.addEventListener('hashchange',renderRoute);
renderRoute();
// 浏览器 / 密码管理器常把登录账号塞进普通文本输入框。autocomplete 之外再兜底：
// 页面就绪 500ms 内清空一次，这时人还没来得及输入。
window.addEventListener('load',function(){setTimeout(function(){
  ['q','srcUrl','srcBulk'].forEach(function(id){var e=el(id);if(e)e.value='';});
},500);});
function schedulePoll(){
  setTimeout(function(){
    if(S.view==='dashboard')loadState();
    // 检测中停在代理页：第一页静默跟随刷新，边测边能看到新结果（翻页查看时不打扰）
    else if(S.view==='proxies'&&S.active&&S.page===1)loadState().then(loadProxies);
    schedulePoll();
  },S.active?5000:20000);
}
schedulePoll();

// 运行日志：只在内存里，页面保留最近 100 条；日志窗口和状态轮询互相独立，
// 检测在后台跑、页面在别的标签页也能接着看。
function clk(ts){var d=new Date(ts);function p(n){return n<10?'0'+n:''+n;}return p(d.getHours())+':'+p(d.getMinutes())+':'+p(d.getSeconds());}
function clearLog(){el('logBox').innerHTML='<span class="empty">暂无日志</span>';}
function renderLogs(rows){
  var box=el('logBox'),empty=box.querySelector('.empty');
  if(empty)box.innerHTML='';
  // 用户往上翻看旧日志时不要硬拽回底部，只有本来就贴着底部才自动跟随
  var stick=box.scrollHeight-box.scrollTop-box.clientHeight<40;
  rows.forEach(function(r){
    var line=document.createElement('div');line.className='logline '+(r.kind||'info');
    var t=document.createElement('span');t.className='t';t.textContent=clk(r.ts);
    var m=document.createElement('span');m.className='m';m.textContent=r.msg;
    line.appendChild(t);line.appendChild(m);box.appendChild(line);
  });
  while(box.children.length>100)box.removeChild(box.firstChild);
  if(stick)box.scrollTop=box.scrollHeight;
}
function pollLog(){
  if(document.hidden)return;
  api('/api/log?after='+S.logSeq).then(function(d){
    if(!d)return;
    if(d.seq<S.logSeq){S.logSeq=0;clearLog();}   // 服务重启过，seq 归零
    S.logSeq=d.seq;
    if(d.rows&&d.rows.length)renderLogs(d.rows);
  }).catch(function(){});
}
setInterval(pollLog,1200);
pollLog();
"""

APP_HTML = (
    '<!doctype html><html lang="zh" data-theme="dark"><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width,initial-scale=1"><title>代理池雷达</title>'
    "<style>" + TOKENS + APP_CSS + "</style></head><body>"
    + APP_BODY
    + "<script>" + APP_JS + "</script></body></html>"
)
