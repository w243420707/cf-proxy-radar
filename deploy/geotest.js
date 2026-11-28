// 归属地接口连通性诊断：返回 ip-api / ipwho.is 的原始状态与响应片段。
export default {
  async fetch(request) {
    const url = new URL(request.url);
    const ips = (url.searchParams.get('ips') || '8.8.8.8,1.1.1.1').split(',').slice(0, 5);
    const out = { ipApi: null, ipWho: null, body: null };

    try {
      const res = await fetch('http://ip-api.com/batch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(ips.map((ip) => ({ query: ip, fields: 'status,country,countryCode,isp,query' }))),
      });
      out.ipApi = { status: res.status, rl: res.headers.get('X-Rl'), ttl: res.headers.get('X-Ttl') };
      out.body = (await res.text()).slice(0, 500);
    } catch (e) {
      out.ipApi = { error: String(e && e.message ? e.message : e) };
    }

    try {
      const res = await fetch('https://ipwho.is/' + ips[0]);
      out.ipWho = { status: res.status, body: (await res.text()).slice(0, 200) };
    } catch (e) {
      out.ipWho = { error: String(e && e.message ? e.message : e) };
    }

    return Response.json(out);
  },
};
