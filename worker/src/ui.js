// 两个页面：登录页 + 三视图单页应用（仪表盘 / 可用代理 / 设置）。样式内联，无构建、无外部依赖。

const TOKENS = `
:root{
  --bg:#0b0b0c; --surface:#141416; --surface-2:#1c1c1f; --border:#2a2a2e;
  --text:#ececec; --muted:#8a8a90; --accent:#7c6cf0; --accent-soft:#241f45;
  --ok:#4fb477; --warn:#e0a34a; --bad:#e2655c;
  --radius:10px; --radius-lg:14px;
  --mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
  --sans:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
}
html[data-theme="light"]{
  --bg:#f6f6f7; --surface:#ffffff; --surface-2:#f0f0f2; --border:#dcdce0;
  --text:#141416; --muted:#5c5c63; --accent:#5b4cd6; --accent-soft:#ece9ff;
  --ok:#2f7d4f; --warn:#a86a12; --bad:#b83c33;
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font-family:var(--sans);font-size:14px;line-height:1.55;-webkit-font-smoothing:antialiased}
button,input,select{font-family:inherit;font-size:13px;color:var(--text)}
button{cursor:pointer;border:1px solid var(--border);background:var(--surface-2);border-radius:8px;padding:7px 12px;transition:border-color .15s,background .15s}
button:hover{border-color:var(--accent)}
button.primary{background:var(--accent);border-color:var(--accent);color:#fff;font-weight:500}
button.ghost{background:transparent}
button:disabled{opacity:.45;cursor:not-allowed}
input,select{background:var(--surface-2);border:1px solid var(--border);border-radius:8px;padding:7px 10px;outline:none}
input:focus,select:focus{border-color:var(--accent)}
a{color:var(--accent)}
.mono{font-family:var(--mono);font-size:12.5px}
.muted{color:var(--muted)}
`;

const LOGIN_CSS = `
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
`;

export const LOGIN_HTML = '<!doctype html><html lang="zh" data-theme="dark"><head><meta charset="utf-8">'
  + '<meta name="viewport" content="width=device-width,initial-scale=1"><title>登录 · 代理池雷达</title>'
  + '<style>' + TOKENS + LOGIN_CSS + '</style></head><body><div class="wrap">'
  + '<div class="side"><div class="brand"><span class="dot"></span>代理池雷达</div>'
  + '<div><div class="headline">每天扫一遍免费代理，<span>只留下真正能用的。</span></div>'
  + '<div class="meta" style="margin-top:18px">串行探测 · 3 秒超时 · 按出口地区归组</div></div>'
  + '<div class="meta">Cloudflare Workers · D1 · Cron</div></div>'
  + '<div class="form-side"><form class="card" id="f">'
  + '<h1>管理登录</h1><p>仅授权账号可查看检测结果。</p>'
  + '<div class="field"><label>用户名</label><input id="u" autocomplete="username" required></div>'
  + '<div class="field"><label>密码</label><input id="p" type="password" autocomplete="current-password" required></div>'
  + '<button class="primary submit" type="submit" id="go">登录</button>'
  + '<div class="err" id="e"></div>'
  + '<div class="foot">密码由部署脚本生成，可在后台修改。</div>'
  + '</form></div></div>'
  + '<script>'
  + 'var f=document.getElementById("f"),e=document.getElementById("e"),go=document.getElementById("go");'
  + 'f.addEventListener("submit",function(ev){ev.preventDefault();go.disabled=true;e.textContent="";'
  + 'fetch("/api/login",{method:"POST",credentials:"include",headers:{"Content-Type":"application/json"},'
  + 'body:JSON.stringify({username:document.getElementById("u").value,password:document.getElementById("p").value})})'
  + '.then(function(r){return r.json().then(function(d){return {ok:r.ok,d:d};});})'
  + '.then(function(x){if(x.ok){location.href="/";}else{e.textContent=x.d.error||"登录失败";go.disabled=false;}})'
  + '.catch(function(){e.textContent="网络异常";go.disabled=false;});});'
  + '</script></body></html>';

export const APP_HTML = '<!doctype html><html lang="zh" data-theme="dark"><head><meta charset="utf-8">'
  + '<meta name="viewport" content="width=device-width,initial-scale=1"><title>代理池雷达</title>'
  + '<style>' + TOKENS + APP_CSS() + '</style></head><body>' + APP_BODY() + '<script>' + APP_JS() + '</script></body></html>';

function APP_CSS() {
  return `
header{position:sticky;top:0;z-index:30;background:color-mix(in srgb,var(--bg) 90%,transparent);backdrop-filter:blur(10px);border-bottom:1px solid var(--border)}
.hd{max-width:1240px;margin:0 auto;padding:13px 22px;display:flex;align-items:center;gap:12px}
.hd .brand{display:flex;align-items:center;gap:9px;font-weight:500}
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
.lat{font-family:var(--mono);font-size:12px}
.lat.g{color:var(--ok)}.lat.y{color:var(--warn)}.lat.r{color:var(--bad)}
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
`;
}

function APP_BODY() {
  return `
<header><div class="hd">
  <div class="brand"><span class="dot" style="width:8px;height:8px;border-radius:50%;background:var(--accent);display:inline-block"></span>代理池雷达</div>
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
      <p class="sub">每分钟推进一次检测，按出口 IP 归属国家归组。</p>

      <div class="card status">
        <div class="grow">
          <div class="line"><span id="runLine">尚未运行</span><span id="runPct" class="mono"></span></div>
          <div class="track"><div class="fill" id="runFill"></div></div>
        </div>
        <button class="primary" id="runBtn">立即检测</button>
        <button id="refreshBtn">刷新</button>
      </div>

      <div class="kpis">
        <div class="kpi"><div class="k">可用代理</div><div class="v" id="kAlive">—</div></div>
        <div class="kpi"><div class="k">本轮检测</div><div class="v" id="kChecked">—</div></div>
        <div class="kpi"><div class="k">可用率</div><div class="v" id="kRate">—</div></div>
        <div class="kpi"><div class="k">上次完成</div><div class="v sm" id="kLast">—</div></div>
      </div>

      <h2>按地区分布 <span class="n" id="ccCount"></span></h2>
      <div class="grid" id="countries"><div class="muted">加载中…</div></div>
    </section>

    <section class="view hide" id="view-proxies">
      <h1>可用代理 <span class="n" id="tblCount" style="font-size:13px;color:var(--muted);font-weight:400"></span></h1>
      <p class="sub">只显示最近一轮检测通过的代理，按延迟升序。</p>

      <div class="toolbar">
        <input type="search" id="q" placeholder="搜索 IP 或端口">
        <select id="proto">
          <option value="">全部协议</option>
          <option value="http">HTTP</option>
          <option value="https">HTTPS</option>
          <option value="socks4">SOCKS4</option>
          <option value="socks5">SOCKS5</option>
        </select>
        <select id="country" style="min-width:150px"><option value="">全部地区</option></select>
        <button id="exportBtn">导出全部</button>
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
        <div class="row">
          <input id="srcUrl" placeholder="https://cdn.jsdelivr.net/gh/.../data.txt" style="flex:1;min-width:240px">
          <button class="primary" id="srcAdd">添加源</button>
        </div>
        <div id="srcList" style="margin-top:6px"></div>
      </div>

      <div class="panel hide" id="tab-params">
        <div class="row"><span class="lab">单条超时 (ms)</span><input id="timeoutMs" type="number" min="1000" max="10000" step="500" style="width:110px"><button id="saveTimeout">保存</button></div>
        <div class="row"><span class="lab">运行间隔（分钟）</span><input id="runIntervalMin" type="number" min="1" step="1" style="width:110px"><button id="saveInterval">保存</button><span class="muted" style="font-size:12px">从上轮跑完开始计时，最小 1 分钟</span></div>
        <div class="row" style="margin-top:16px;padding-top:14px;border-top:1px solid var(--border)">
          <input id="oldPw" type="password" placeholder="原密码" style="width:140px">
          <input id="newPw" type="password" placeholder="新密码（≥8 位）" style="width:170px">
          <button id="savePw">修改密码</button>
        </div>
      </div>

      <div class="panel hide" id="tab-runs"><div id="runsList" class="muted">加载中…</div></div>
    </section>

  </main>
</div>

<div class="toast" id="toast"></div>`;
}

function APP_JS() {
  return `
var S={runId:0,page:1,size:50,country:'',total:0,summary:[],view:'dashboard'};
function el(id){return document.getElementById(id);}
function api(p,o){
  return fetch(p,Object.assign({credentials:'include'},o||{})).then(function(r){
    if(r.status===401){location.href='/login';throw new Error('401');}
    return r.json();
  });
}
function toast(t){var x=el('toast');x.textContent=t;x.classList.add('on');setTimeout(function(){x.classList.remove('on');},1600);}
function fmt(ts){if(!ts)return '—';var d=new Date(ts);return d.toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'});}
function flag(cc){if(!cc||cc==='UNKNOWN'||cc.length!==2)return '🌐';if(cc==='HK'||cc==='MO'||cc==='TW')return '🇨🇳';return String.fromCodePoint(0x1F1E6+cc.charCodeAt(0)-65,0x1F1E6+cc.charCodeAt(1)-65);}
var CC_ZH={AD:'安道尔',AE:'阿联酋',AF:'阿富汗',AG:'安提瓜和巴布达',AL:'阿尔巴尼亚',AM:'亚美尼亚',AO:'安哥拉',AR:'阿根廷',AS:'美属萨摩亚',AT:'奥地利',AU:'澳大利亚',AW:'阿鲁巴',AX:'奥兰群岛',AZ:'阿塞拜疆',BA:'波黑',BB:'巴巴多斯',BD:'孟加拉国',BE:'比利时',BF:'布基纳法索',BG:'保加利亚',BH:'巴林',BI:'布隆迪',BJ:'贝宁',BM:'百慕大',BN:'文莱',BO:'玻利维亚',BR:'巴西',BS:'巴哈马',BT:'不丹',BW:'博茨瓦纳',BY:'白俄罗斯',BZ:'伯利兹',CA:'加拿大',CD:'刚果民主共和国',CF:'中非',CG:'刚果共和国',CH:'瑞士',CI:'科特迪瓦',CL:'智利',CM:'喀麦隆',CN:'中国',CO:'哥伦比亚',CR:'哥斯达黎加',CU:'古巴',CV:'佛得角',CW:'库拉索',CY:'塞浦路斯',CZ:'捷克',DE:'德国',DJ:'吉布提',DK:'丹麦',DM:'多米尼克',DO:'多米尼加',DZ:'阿尔及利亚',EC:'厄瓜多尔',EE:'爱沙尼亚',EG:'埃及',ER:'厄立特里亚',ES:'西班牙',ET:'埃塞俄比亚',EU:'欧盟',FI:'芬兰',FJ:'斐济',FM:'密克罗尼西亚联邦',FO:'法罗群岛',FR:'法国',GA:'加蓬',GB:'英国',GD:'格林纳达',GE:'格鲁吉亚',GF:'法属圭亚那',GG:'根西岛',GH:'加纳',GI:'直布罗陀',GL:'格陵兰',GM:'冈比亚',GN:'几内亚',GQ:'赤道几内亚',GR:'希腊',GT:'危地马拉',GU:'关岛',GW:'几内亚比绍',GY:'圭亚那',HK:'中国香港',HN:'洪都拉斯',HR:'克罗地亚',HT:'海地',HU:'匈牙利',ID:'印度尼西亚',IE:'爱尔兰',IL:'以色列',IM:'马恩岛',IN:'印度',IQ:'伊拉克',IR:'伊朗',IS:'冰岛',IT:'意大利',JE:'泽西岛',JM:'牙买加',JO:'约旦',JP:'日本',KE:'肯尼亚',KG:'吉尔吉斯斯坦',KH:'柬埔寨',KI:'基里巴斯',KM:'科摩罗',KN:'圣基茨和尼维斯',KP:'朝鲜',KR:'韩国',KW:'科威特',KY:'开曼群岛',KZ:'哈萨克斯坦',LA:'老挝',LB:'黎巴嫩',LC:'圣卢西亚',LI:'列支敦士登',LK:'斯里兰卡',LR:'利比里亚',LS:'莱索托',LT:'立陶宛',LU:'卢森堡',LV:'拉脱维亚',LY:'利比亚',MA:'摩洛哥',MC:'摩纳哥',MD:'摩尔多瓦',ME:'黑山',MF:'法属圣马丁',MG:'马达加斯加',MH:'马绍尔群岛',MK:'北马其顿',ML:'马里',MM:'缅甸',MN:'蒙古',MO:'中国澳门',MP:'北马里亚纳群岛',MR:'毛里塔尼亚',MT:'马耳他',MU:'毛里求斯',MV:'马尔代夫',MW:'马拉维',MX:'墨西哥',MY:'马来西亚',MZ:'莫桑比克',NA:'纳米比亚',NC:'新喀里多尼亚',NE:'尼日尔',NG:'尼日利亚',NI:'尼加拉瓜',NL:'荷兰',NO:'挪威',NP:'尼泊尔',NR:'瑙鲁',NZ:'新西兰',OM:'阿曼',PA:'巴拿马',PE:'秘鲁',PF:'法属波利尼西亚',PG:'巴布亚新几内亚',PH:'菲律宾',PK:'巴基斯坦',PL:'波兰',PM:'圣皮埃尔和密克隆',PR:'波多黎各',PT:'葡萄牙',PW:'帕劳',PY:'巴拉圭',QA:'卡塔尔',RE:'留尼汪',RO:'罗马尼亚',RS:'塞尔维亚',RU:'俄罗斯',RW:'卢旺达',SA:'沙特阿拉伯',SB:'所罗门群岛',SC:'塞舌尔',SD:'苏丹',SE:'瑞典',SG:'新加坡',SI:'斯洛文尼亚',SK:'斯洛伐克',SL:'塞拉利昂',SM:'圣马力诺',SN:'塞内加尔',SO:'索马里',SR:'苏里南',SS:'南苏丹',ST:'圣多美和普林西比',SV:'萨尔瓦多',SX:'荷属圣马丁',SY:'叙利亚',SZ:'斯威士兰',TD:'乍得',TG:'多哥',TH:'泰国',TJ:'塔吉克斯坦',TL:'东帝汶',TM:'土库曼斯坦',TN:'突尼斯',TO:'汤加',TR:'土耳其',TT:'特立尼达和多巴哥',TV:'图瓦卢',TW:'中国台湾',TZ:'坦桑尼亚',UA:'乌克兰',UG:'乌干达',UNKNOWN:'未知',US:'美国',UY:'乌拉圭',UZ:'乌兹别克斯坦',VA:'梵蒂冈',VC:'圣文森特和格林纳丁斯',VE:'委内瑞拉',VG:'英属维尔京群岛',VI:'美属维尔京群岛',VN:'越南',VU:'瓦努阿图',WF:'瓦利斯和富图纳',WS:'萨摩亚',XK:'科索沃',YE:'也门',YT:'马约特',ZA:'南非',ZM:'赞比亚',ZW:'津巴布韦'};
function ccZh(cc,name){var k=String(cc||'').toUpperCase();if(CC_ZH[k])return CC_ZH[k];if(name&&/[^\x00-\x7F]/.test(name))return name;return k||'未知';}
function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}

/* ---------- 路由 ---------- */
function parseHash(){
  var h=location.hash.replace(/^#\\/?/,'');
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
  var r=parseHash();
  S.view=r.view;
  Array.prototype.forEach.call(document.querySelectorAll('.nav button'),function(b){
    b.classList.toggle('on',b.getAttribute('data-view')===r.view);
  });
  ['dashboard','proxies','settings'].forEach(function(v){
    el('view-'+v).classList.toggle('hide',v!==r.view);
  });
  if(r.view==='dashboard')loadState();
  if(r.view==='proxies'){
    if(r.qs.country!==undefined){S.country=r.qs.country;S.page=1;el('country').value=r.qs.country;}
    loadState().then(loadProxies);
  }
  if(r.view==='settings'){loadSources();loadRuns();loadState();}
}

/* ---------- 仪表盘 ---------- */
function loadState(){
  return api('/api/state').then(function(d){
    if(!d)return;
    S.runId=d.runId||0;S.summary=d.summary||[];
    el('timeoutMs').value=d.timeoutMs;el('runIntervalMin').value=d.runIntervalMin;
    var a=d.active;
    if(a){
      el('phaseText').textContent=a.phase;el('phasePill').classList.add('run');
      var pct=a.total?Math.min(100,Math.round(a.checked/a.total*100)):0;
      el('runFill').style.width=pct+'%';el('runPct').textContent=pct+'%';
      el('runLine').textContent='进行中 · '+a.phase+' · 已测 '+a.checked+' / '+(a.total||'?')+' · 存活 '+a.alive;
      el('kAlive').textContent=a.alive;el('kChecked').textContent=a.checked;
    }else{
      el('phaseText').textContent='空闲';el('phasePill').classList.remove('run');
      el('runFill').style.width='100%';el('runPct').textContent='';
      el('runLine').textContent=d.last?('上次运行 '+fmt(d.last.finished_at)+' · 存活 '+d.last.alive+' / '+d.last.checked):'尚未运行';
      el('kAlive').textContent=d.last?d.last.alive:'—';
      el('kChecked').textContent=d.last?d.last.checked:'—';
    }
    var alive=0,total=0;
    (S.summary||[]).forEach(function(r){if(r.alive)alive+=r.cnt;total+=r.cnt;});
    el('kRate').textContent=total?Math.round(alive/total*100)+'%':'—';
    el('kLast').textContent=d.last?fmt(d.last.finished_at):'—';
    renderCountries();
    renderCountryOptions();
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
  el('ccCount').textContent=list.length?list.length+' 个地区':'';
  if(!list.length){box.innerHTML='<div class="empty">本轮还没有可用代理，等检测跑完再看。</div>';return;}
  list.forEach(function(c){
    var d=document.createElement('div');
    d.className='cc';
    var parts=Object.keys(c.protos).map(function(p){return p+' '+c.protos[p];}).join(' · ');
    d.innerHTML='<button class="url" title="打开纯文本订阅">URL</button>'
      +'<div class="top"><span>'+flag(c.cc)+'</span><span>'+esc(ccZh(c.cc,c.country))+'</span></div>'
      +'<div class="n">'+c.alive+'</div><div class="sub2">'+esc(parts)+'</div>';
    d.onclick=function(){go('proxies',{country:c.cc});};
    d.querySelector('.url').onclick=function(ev){
      ev.stopPropagation();
      window.open('/'+c.cc+'.txt','_blank');
    };
    box.appendChild(d);
  });
}

function renderCountryOptions(){
  var sel=el('country');var cur=S.country||'';
  sel.innerHTML='<option value="">全部地区</option>';
  aggCountries().forEach(function(c){
    var o=document.createElement('option');o.value=c.cc;o.textContent=flag(c.cc)+' '+c.country+' ('+c.alive+')';
    sel.appendChild(o);
  });
  sel.value=cur;
}

/* ---------- 可用代理 ---------- */
function loadProxies(){
  var qs='?run='+S.runId+'&page='+S.page+'&size='+S.size;
  if(S.country)qs+='&country='+encodeURIComponent(S.country);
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
      var auth=r.username?r.username+':'+r.password+'@':'';
      var addr=r.host+':'+r.port;
      tr.innerHTML='<td><span class="badge '+r.proto+'">'+r.proto.toUpperCase()+'</span></td>'
        +'<td class="mono">'+esc(addr)+'</td>'
        +'<td>'+flag(r.country_code)+' '+esc(ccZh(r.country_code,r.country))+'</td>'
        +'<td class="lat '+cls+'">'+lat+' ms</td>'
        +'<td class="mono muted">'+esc(r.exit_ip||'—')+'</td>'
        +'<td><button class="ghost" data-copy="'+esc(r.proto+'://'+auth+addr)+'">复制</button></td>';
      tb.appendChild(tr);
    });
    var pages=Math.max(1,Math.ceil(S.total/S.size));
    el('pageInfo').textContent='第 '+S.page+' / '+pages+' 页';
    el('prev').disabled=S.page<=1;el('next').disabled=S.page>=pages;
    Array.prototype.forEach.call(tb.querySelectorAll('[data-copy]'),function(b){
      b.onclick=function(){
        var t=b.getAttribute('data-copy');
        if(navigator.clipboard){navigator.clipboard.writeText(t).then(function(){toast('已复制');});}
        else toast(t);
      };
    });
  });
}

/* ---------- 设置 ---------- */
function loadSources(){
  return api('/api/sources').then(function(d){
    var box=el('srcList');box.innerHTML='';
    if(!d.rows||!d.rows.length){box.innerHTML='<div class="empty">还没有代理源</div>';return;}
    d.rows.forEach(function(s){
      var row=document.createElement('div');row.className='src';
      row.innerHTML='<span class="u">'+esc(s.url)+'</span><button class="ghost" data-del="'+s.id+'">删除</button>';
      row.querySelector('[data-del]').onclick=function(){
        api('/api/sources?id='+s.id,{method:'DELETE'}).then(function(){toast('已删除');loadSources();});
      };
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

/* ---------- 事件 ---------- */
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
    if(b.getAttribute('data-tab')==='sources')loadSources();
  };
});
el('runBtn').onclick=function(){
  api('/api/run-now',{method:'POST'}).then(function(){toast('已排队，下一分钟开始');loadState();});
};
el('refreshBtn').onclick=function(){loadState().then(function(){if(S.view==='proxies')loadProxies();});};
el('prev').onclick=function(){if(S.page>1){S.page--;loadProxies();}};
el('next').onclick=function(){S.page++;loadProxies();};
el('q').oninput=(function(){var t;return function(){clearTimeout(t);t=setTimeout(function(){S.page=1;loadProxies();},300);};})();
el('proto').onchange=function(){S.page=1;loadProxies();};
el('country').onchange=function(){S.country=el('country').value;S.page=1;loadProxies();};
el('exportBtn').onclick=function(){location.href='/all.txt';};
el('srcAdd').onclick=function(){
  var u=el('srcUrl').value.trim();if(!u)return;
  api('/api/sources',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:u})})
    .then(function(d){if(d.error){toast(d.error);return;}el('srcUrl').value='';toast('已添加');loadSources();});
};
el('saveTimeout').onclick=function(){
  api('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({timeoutMs:Number(el('timeoutMs').value)})})
    .then(function(){toast('已保存');});
};
el('saveInterval').onclick=function(){
  api('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({runIntervalMin:Number(el('runIntervalMin').value)})})
    .then(function(){toast('已保存');});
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
setInterval(function(){
  if(S.view==='dashboard')loadState();
},20000);
`;
}
