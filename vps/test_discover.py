"""GitHub 自动搜集的离线回归测试，纯标准库，不需要网络。

运行：cd vps && python -m unittest test_discover -v
"""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import proxypool as P


class TestQueries(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(len(P.DEFAULT_DISCOVER_QUERIES), 15)
        for q in P.DEFAULT_DISCOVER_QUERIES:
            self.assertTrue(q.strip())
            self.assertIn("in:name,description,readme,topics", q)

    def test_normalize(self):
        text = (
            "  first query  \n\n# 注释行\nsecond query\nfirst query\n"
            + "x" * 200 + "\n" + "\n".join("line%d" % i for i in range(40))
        )
        out = P.normalize_queries(text)
        self.assertEqual(out[0], "first query")
        self.assertEqual(out[1], "second query")
        self.assertNotIn("# 注释行", out)
        self.assertEqual(len(out), len(set(out)))
        self.assertEqual(len(out), 30)
        # 超长行排在第一条 query、第二条 query 之后（linexxx 在它后面）
        self.assertEqual(len(out[2]), 120)

    def test_empty_falls_back(self):
        tmp = tempfile.mkdtemp(prefix="ppr-q-")
        conn = P.db_connect(os.path.join(tmp, "t.db"))
        P.init_db(conn)
        self.assertEqual(P.discover_queries(conn), list(P.DEFAULT_DISCOVER_QUERIES))
        P.set_setting(conn, "discover_queries", "\n\n# just a comment\n")
        self.assertEqual(P.discover_queries(conn), list(P.DEFAULT_DISCOVER_QUERIES))
        P.set_setting(conn, "discover_queries", "a\nb")
        self.assertEqual(P.discover_queries(conn), ["a", "b"])


class TestExtract(unittest.TestCase):
    def test_new_formats_hit(self):
        text = "\n".join([
            "sing-box 订阅：https://sub.example.com/sb/config.json",
            "Shadowrocket: https://sub.example.com/shadowrocket/a.conf",
            "https://sub.example.com/api/v1/profile/abc?token=1",
            "节点订阅 https://sub.example.com/abcd1234",
        ])
        links = P.extract_links(text)
        self.assertEqual(len(links), 4, links)

    def test_false_positives_skipped(self):
        text = "\n".join([
            "[badge](https://img.shields.io/badge/x-y)",
            "![img](https://raw.githubusercontent.com/a/b.png)",
            "https://github.com/foo/bar",
            "see https://registry.npmjs.org/package.json for details",
            "https://example.com/about page about proxy",
        ])
        self.assertEqual(P.extract_links(text), [])

    def test_screenshot_noise_skipped(self):
        """用户截图里那 20 条，一条都不该被当成订阅链接。"""
        noise = [
            "https://inboxesin.com/llms.txt",
            "https://tools.yukai.uk/llms.txt",
            "https://developer.clashofclans.com",
            "https://developer.clashroyale.com",
            "https://www.nps.gov/subjects/developer/",
            "https://aidevboard.com/openapi.yaml",
            "http://whatthecommit.com/index.txt",
            "http://hormuz.data-tracking.net/llms.txt",
            "http://www.haproxy.org/download/1.2/doc/architecture.txt",
            "https://leetcode.com/problems/insert-into-a-binary-search-tree/submissions/987660183/",
            "https://microsaas-agent-api.vercel.app/openapi.json",
            "https://appsecco.com/books/subdomain-enumeration/",
            "https://filezilla-project.org/specs/draft-ietf-secsh-filexfer-02.txt",
            "https://subrouter.ai/register?aff=13ri",
            "https://zoho.com/subscriptions",
            "https://chat.gravex.app/en/llms.txt",
            "https://substack.com",
            "https://subthaedit.net/",
            "https://submanager.app",
            "https://apps.apple.com/app/submanager-subscription-list/id1632853914?platform=mac",
        ]
        self.assertEqual(P.extract_links("\n".join(noise)), [])

    def test_strong_line_cannot_rescue_doc_artifact(self):
        text = "\n".join([
            "订阅地址 https://microsaas-agent-api.vercel.app/openapi.json",
            "免费订阅：https://inboxesin.com/llms.txt",
        ])
        self.assertEqual(P.extract_links(text), [])

    def test_strong_line_keeps_bare_subscription_url(self):
        links = P.extract_links("订阅地址：https://example.com/abcd1234")
        self.assertEqual(links, ["https://example.com/abcd1234"])

    def test_sub_path_shapes_hit(self):
        text = "\n".join([
            "https://example.com/sub/abcd1234",
            "https://example.com/subscribe?token=abc",
            "https://example.com/clash/config.yaml",
            "https://example.com/all.txt",
        ])
        self.assertEqual(len(P.extract_links(text)), 4)


class TestDiscoverOnce(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="ppr-once-")
        self.conn = P.db_connect(os.path.join(tmp, "t.db"))
        P.init_db(self.conn)
        P.set_setting(self.conn, "discover_queries", "q1\nq2\nq3")

    def _resp(self, payload, headers=None):
        r = mock.MagicMock()
        r.read.return_value = payload if isinstance(payload, bytes) else payload.encode()
        r.headers = headers or {}
        r.__enter__ = mock.Mock(return_value=r)
        r.__exit__ = mock.Mock(return_value=False)
        return r

    def test_sleep_pace_and_rate_limit(self):
        calls = []
        sleeps = []

        def fake_http(url, timeout=None):
            calls.append(url)
            if "api.github.com" in url:
                searches = [u for u in calls if "api.github.com" in u]
                if len(searches) >= 3:  # 第 3 次搜索触发限流
                    raise P.urllib.error.HTTPError(url, 429, "rate", {}, None)
                data = {"items": [{"full_name": "a/repo%d" % len(searches),
                                   "default_branch": "main", "stargazers_count": 1}]}
                return (json.dumps(data).encode(), {})
            return ("订阅地址：https://sub.example.com/clash/a.yaml".encode("utf-8"), {})

        with mock.patch.object(P, "_discover_http", side_effect=fake_http), \
             mock.patch.object(P.time, "sleep", side_effect=lambda s: sleeps.append(s)):
            links, status, note = P.discover_once(self.conn)

        # 三组关键词依次搜；第 3 次被限流后不再有第 4 次
        searches = [u for u in calls if "api.github.com" in u]
        self.assertEqual(len(searches), 3)
        self.assertIn("q3", searches[-1])
        # 限流后仍然抓已收集仓库的 README
        self.assertIn("a/repo1", " ".join(calls[2:]))
        self.assertTrue(links)
        self.assertEqual(status, "rate_limited")
        # 搜索阶段 7 秒，README 阶段 1.5 秒
        self.assertEqual(sleeps[0], P.DISCOVER_SEARCH_SLEEP)
        self.assertEqual(sleeps[-1], P.DISCOVER_README_SLEEP)
        self.assertTrue(all(s in (P.DISCOVER_SEARCH_SLEEP, P.DISCOVER_README_SLEEP) for s in sleeps))

    def test_pushed_within_three_days(self):
        calls = []

        def fake_http(url, timeout=None):
            calls.append(url)
            if "api.github.com" in url:
                return (b'{"items": []}', {})
            return ("订阅地址：https://sub.example.com/a.yaml".encode("utf-8"), {})

        with mock.patch.object(P, "_discover_http", side_effect=fake_http), \
             mock.patch.object(P.time, "sleep", return_value=None):
            P.discover_once(self.conn)

        searches = [u for u in calls if "api.github.com" in u]
        self.assertEqual(len(searches), 3)
        want = (P.datetime.now(P.timezone.utc).date() - P.timedelta(days=3)).isoformat()
        all_q = " ".join(P.urllib.parse.unquote(u) for u in searches)
        for word in ("q1", "q2", "q3"):
            self.assertIn(word, all_q)  # 自定义关键词保留
        self.assertIn("pushed:>=%s" % want, all_q)


class TestZeroNodePurge(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="ppr-purge-")
        self.conn = P.db_connect(os.path.join(tmp, "t.db"))
        P.init_db(self.conn)
        now = int(time.time() * 1000)
        for url, origin in (("https://auto.example.com/sub", "discover"),
                            ("https://manual.example.com/sub", "manual")):
            self.conn.execute(
                "INSERT INTO sources (url, enabled, created_at, origin, discovered_at, status) "
                "VALUES (?,1,?,?,?,'active')", (url, now, origin, now))
        self.conn.commit()
        self.auto = 1
        self.manual = 2
        self.conn.execute(
            "INSERT INTO nodes (fp, proto, server, port, secret, params, name_hint, source_id, first_seen, last_seen) "
            "VALUES ('fp1','ss','1.2.3.4',80,'x','{}','n',?,?,?)", (self.auto, now, now))
        self.conn.execute(
            "INSERT INTO proxies (proto, host, port, username, password, first_seen, last_seen, source_id) "
            "VALUES ('http','1.2.3.4',80,'','',?,?,?)", (now, now, self.auto))
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def sources(self):
        return {r["id"] for r in self.conn.execute("SELECT id FROM sources")}

    def test_one_round_only_marks(self):
        P.purge_zero_node_sources(self.conn, {self.auto: 0}, set())
        self.assertEqual(self.sources(), {self.auto, self.manual})
        self.assertEqual(P.get_setting(self.conn, "zero_streak:%d" % self.auto), "1")

    def test_two_rounds_delete_and_cascade(self):
        P.purge_zero_node_sources(self.conn, {self.auto: 0}, set())
        P.purge_zero_node_sources(self.conn, {self.auto: 0}, set())
        self.assertEqual(self.sources(), {self.manual})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) c FROM nodes").fetchone()["c"], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) c FROM proxies").fetchone()["c"], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) c FROM source_blacklist").fetchone()["c"], 1)
        self.assertEqual(P.get_setting(self.conn, "zero_streak:%d" % self.auto, ""), "")

    def test_failed_fetch_never_counts(self):
        P.purge_zero_node_sources(self.conn, {}, {self.auto})
        self.assertEqual(P.get_setting(self.conn, "zero_streak:%d" % self.auto, ""), "")
        P.purge_zero_node_sources(self.conn, {self.manual: 0}, set())
        self.assertEqual(self.sources(), {self.auto, self.manual})

    def test_nodes_reset_streak(self):
        P.purge_zero_node_sources(self.conn, {self.auto: 0}, set())
        P.purge_zero_node_sources(self.conn, {self.auto: 1}, set())
        self.assertEqual(P.get_setting(self.conn, "zero_streak:%d" % self.auto), "0")

    def test_immediate_cleanup_button(self):
        raw = ""
        with mock.patch.object(P, "fetch_sources", return_value=[
                ({"id": self.auto, "url": "https://auto.example.com/sub"}, "", True)]):
            self.assertTrue(P.cleanup_invalid_sources(self.conn))
            for _ in range(50):
                raw = P.get_setting(self.conn, "last_cleanup_invalid", "")
                if raw:
                    break
                time.sleep(0.02)
        result = json.loads(raw)
        self.assertEqual(result["checked"], 1)
        self.assertEqual(result["removed"], 1)
        self.assertEqual(self.sources(), {self.manual})


class TestMergedProxyList(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="ppr-rows-")
        self.conn = P.db_connect(os.path.join(tmp, "t.db"))
        P.init_db(self.conn)
        now = int(time.time() * 1000)
        self.conn.execute(
            "INSERT INTO runs (started_at, phase, finished_at) VALUES (?, 'done', ?)", (now, now))
        self.rid = self.conn.execute("SELECT MAX(id) id FROM runs").fetchone()["id"]
        self.conn.execute(
            "INSERT INTO proxies (proto, host, port, username, password, first_seen, last_seen) "
            "VALUES ('http','1.1.1.1',80,'','',?,?)", (now, now))
        pid = self.conn.execute("SELECT MAX(id) id FROM proxies").fetchone()["id"]
        self.conn.execute(
            "INSERT INTO run_results (run_id, proxy_id, alive, latency_ms, exit_ip) "
            "VALUES (?,?,1,100,'8.8.8.8')", (self.rid, pid))
        self.conn.execute(
            "INSERT INTO nodes (fp, proto, server, port, secret, params, name_hint, source_id, first_seen, last_seen) "
            "VALUES ('fp-ss','ss','2.2.2.2',443,'pwd','{\"method\":\"aes-256-gcm\"}','节点A',0,?,?)",
            (now, now))
        nid = self.conn.execute("SELECT MAX(id) id FROM nodes").fetchone()["id"]
        self.conn.execute(
            "INSERT INTO node_results (run_id, node_id, alive, latency_ms, exit_ip) "
            "VALUES (?,?,1,50,'8.8.8.8')", (self.rid, nid))
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def rows(self, qs):
        h = object.__new__(P.Handler)
        h.conn = self.conn
        with mock.patch.object(P.Handler, "_session", return_value=True), \
             mock.patch.object(P.Handler, "_json", side_effect=lambda obj, code=200, headers=None: obj):
            return h._api_get("/api/proxies", qs)

    def test_all_protocols_in_one_table(self):
        d = self.rows({})
        self.assertEqual(d["total"], 2)
        protos = {r["proto"] for r in d["rows"]}
        self.assertEqual(protos, {"http", "ss"})
        node = [r for r in d["rows"] if r["proto"] == "ss"][0]
        self.assertTrue(node["share"].startswith("ss://"))
        self.assertEqual(node["name_hint"], "节点A")
        proxy = [r for r in d["rows"] if r["proto"] == "http"][0]
        self.assertEqual(proxy["share"], "http://1.1.1.1:80")

    def test_proto_filter_and_paging(self):
        d = self.rows({"proto": ["ss"], "page": ["1"], "size": ["10"]})
        self.assertEqual(d["total"], 1)
        self.assertEqual(d["rows"][0]["proto"], "ss")


class TestAiRetry(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="ppr-ai-")
        self.conn = P.db_connect(os.path.join(tmp, "t.db"))
        P.init_db(self.conn)

    def test_setting_clamped(self):
        self.assertEqual(P.ai_retries(self.conn), P.DEFAULT_AI_RETRIES)
        P.set_setting(self.conn, "ai_retries", "9")
        self.assertEqual(P.ai_retries(self.conn), P.MAX_AI_RETRIES)
        P.set_setting(self.conn, "ai_retries", "-3")
        self.assertEqual(P.ai_retries(self.conn), 0)
        P.set_setting(self.conn, "ai_retries", "abc")
        self.assertEqual(P.ai_retries(self.conn), P.DEFAULT_AI_RETRIES)

    def test_retry_until_success(self):
        sleeps = []
        seq = [
            (["x"], False, "HTTP 503 busy", True),
            (["x"], False, "超时：timed out", True),
            (["纽约"], True, "", False),
        ]
        with mock.patch.object(P, "_ai_translate_attempt", side_effect=seq), \
             mock.patch.object(P.time, "sleep", side_effect=lambda s: sleeps.append(s)):
            out, ok, err, attempts = P._geo_translate_request(
                ["New York"], "https://api.x/v1", "k", "m", retries=2
            )
        self.assertTrue(ok)
        self.assertEqual(out, ["纽约"])
        self.assertEqual(attempts, 3)
        self.assertEqual(len(sleeps), 2)
        self.assertLess(sleeps[0], sleeps[1])  # 指数退避

    def test_config_error_not_retried(self):
        sleeps = []
        with mock.patch.object(P, "_ai_translate_attempt",
                               return_value=(["A"], False, "HTTP 401 bad key", False)), \
             mock.patch.object(P.time, "sleep", side_effect=lambda s: sleeps.append(s)):
            out, ok, err, attempts = P._geo_translate_request(
                ["A"], "https://api.x/v1", "k", "m", retries=3
            )
        self.assertFalse(ok)
        self.assertEqual(attempts, 1)
        self.assertEqual(sleeps, [])
        self.assertIn("401", err)

    def test_zero_retries(self):
        with mock.patch.object(P, "_ai_translate_attempt",
                               return_value=(["A"], False, "HTTP 500 boom", True)):
            out, ok, err, attempts = P._geo_translate_request(
                ["A"], "https://api.x/v1", "k", "m", retries=0
            )
        self.assertFalse(ok)
        self.assertEqual(attempts, 1)
        self.assertNotIn("已重试", err)

    def test_exhausted_reports_attempts(self):
        with mock.patch.object(P, "_ai_translate_attempt",
                               return_value=(["A"], False, "HTTP 502 bad gateway", True)), \
             mock.patch.object(P.time, "sleep", return_value=None):
            out, ok, err, attempts = P._geo_translate_request(
                ["A"], "https://api.x/v1", "k", "m", retries=2
            )
        self.assertFalse(ok)
        self.assertEqual(attempts, 3)
        self.assertIn("已重试 2 次", err)

    def test_http_status_classification(self):
        def raise_http(code):
            def fake(req, timeout=None):
                raise P.urllib.error.HTTPError(req.full_url, code, "err", {}, None)
            return fake

        for code, want in ((503, True), (429, True), (408, True), (500, True),
                           (401, False), (403, False), (404, False), (400, False)):
            with mock.patch.object(P.urllib.request, "urlopen", side_effect=raise_http(code)):
                out, ok, err, retryable = P._ai_translate_attempt(
                    ["A"], "https://api.x/v1", "k", "m", 5
                )
            self.assertFalse(ok)
            self.assertEqual(retryable, want, "HTTP %d" % code)
            self.assertIn("HTTP %d" % code, err)

    def test_429_waits_longer(self):
        self.assertGreaterEqual(P._ai_retry_delay(0, "HTTP 429 too many"), 3.0)
        self.assertLessEqual(P._ai_retry_delay(9, "HTTP 500 x"), P.AI_RETRY_MAX_SLEEP)

    def test_votes_setting_clamped(self):
        self.assertEqual(P.ai_votes(self.conn), 1)
        P.set_setting(self.conn, "ai_votes", "9")
        self.assertEqual(P.ai_votes(self.conn), 5)
        P.set_setting(self.conn, "ai_votes", "0")
        self.assertEqual(P.ai_votes(self.conn), 1)
        P.set_setting(self.conn, "ai_votes", "x")
        self.assertEqual(P.ai_votes(self.conn), 1)

    def test_consensus_majority(self):
        chosen, agreed = P._consensus_places([
            ["纽约", "东京", "伦敦"],
            ["1. 纽约", "东京", "巴黎"],
            ["纽约", "Tokyo", "伦敦"],
        ])
        self.assertEqual(chosen, ["纽约", "东京", "伦敦"])
        self.assertEqual(agreed, 3)

    def test_consensus_no_majority_uses_first(self):
        chosen, agreed = P._consensus_places([["甲"], ["乙"], ["丙"]])
        self.assertEqual(chosen, ["甲"])
        self.assertEqual(agreed, 0)

    def test_consensus_two_samples_need_both(self):
        chosen, agreed = P._consensus_places([["甲"], ["乙"]])
        self.assertEqual(chosen, ["甲"])
        self.assertEqual(agreed, 0)

    def test_resolve_places_votes(self):
        for k, v in (("ai_base_url", "https://api.x/v1"), ("ai_api_key", "k"),
                     ("ai_model", "m"), ("ai_votes", "3"), ("ai_retries", "0")):
            P.set_setting(self.conn, k, v)
        seq = [(["纽约"], True, "", 1), (["紐約"], True, "", 1), (["纽约"], True, "", 1)]
        with mock.patch.object(P, "_geo_translate_request", side_effect=seq) as m:
            got = P._resolve_places(self.conn, [("US", "New York", "")])
        self.assertEqual(m.call_count, 3)  # 3 次采样
        self.assertEqual(got.get("New York"), "纽约")  # 2/3 一致
        row = self.conn.execute("SELECT zh FROM geo_zh WHERE src='New York'").fetchone()
        self.assertEqual(row["zh"], "纽约")

    def test_resolve_places_partial_samples(self):
        """采样 1 成功、第 2 次彻底失败：用已拿到的样本，不整批丢弃。"""
        for k, v in (("ai_base_url", "https://api.x/v1"), ("ai_api_key", "k"),
                     ("ai_model", "m"), ("ai_votes", "3"), ("ai_retries", "0")):
            P.set_setting(self.conn, k, v)
        seq = [(["东京"], True, "", 1), (["x"], False, "HTTP 502", 1)]
        with mock.patch.object(P, "_geo_translate_request", side_effect=seq):
            got = P._resolve_places(self.conn, [("JP", "Tokyo", "")])
        self.assertEqual(got.get("Tokyo"), "东京")


class TestSerialFetch(unittest.TestCase):
    def test_iter_sources_one_at_a_time(self):
        state = {"now": 0, "peak": 0}
        order = []

        def fake_fetch(source):
            state["now"] += 1
            state["peak"] = max(state["peak"], state["now"])
            order.append(source["id"])
            time.sleep(0.01)  # 有耗时才能暴露并发
            state["now"] -= 1
            return source, "x", True

        sources = [{"id": i, "url": "https://e.com/%d" % i} for i in range(5)]
        with mock.patch.object(P, "fetch_source", side_effect=fake_fetch):
            out = list(P.iter_fetched_sources(sources))
        self.assertEqual(state["peak"], 1)  # 任何时刻只有一个在拉
        self.assertEqual(order, [0, 1, 2, 3, 4])
        self.assertEqual(len(out), 5)

    def test_short_url(self):
        self.assertEqual(P.short_url("https://a.com/sub/x"), "a.com/sub/x")
        long = P.short_url("https://a.com/" + "x" * 200)
        self.assertLessEqual(len(long), 68)
        self.assertTrue(long.endswith("…"))


class TestRunLog(unittest.TestCase):
    def test_ring_keeps_tail(self):
        start = P.LOG_SEQ
        for i in range(170):
            P.push_log("line %d" % i, "ok")
        seq, rows = P.recent_logs(0)
        self.assertEqual(seq, start + 170)
        self.assertEqual(len(rows), 100)         # 固定上限，永不膨胀
        self.assertEqual(rows[-1]["msg"], "line 169")
        self.assertEqual(rows[0]["msg"], "line 70")
        self.assertEqual(rows[0]["kind"], "ok")
        self.assertGreater(rows[-1]["seq"], rows[0]["seq"])

    def test_incremental_after(self):
        P.push_log("first")
        seq, _ = P.recent_logs(0)
        P.push_log("second")
        seq2, rows = P.recent_logs(seq)
        self.assertGreater(seq2, seq)
        self.assertEqual([r["msg"] for r in rows], ["second"])

    def test_message_truncated(self):
        P.push_log("x" * 1000)
        _seq, rows = P.recent_logs(0)
        self.assertEqual(len(rows[-1]["msg"]), 400)


class TestProbeCallback(unittest.TestCase):
    def test_on_result_fires_per_proxy(self):
        def fake_check(p, timeout, targets):
            return {"alive": p["id"] % 2 == 0, "latency_ms": 10, "exit_ip": None, "error": None}

        seen = []
        batch = [{"id": i, "host": "h%d" % i, "port": 8000 + i} for i in range(1, 5)]
        with mock.patch.object(P, "check_proxy", side_effect=fake_check):
            res = P.check_proxies_batch(batch, 1, workers=2, on_result=lambda p, r: seen.append(p["id"]))
        self.assertEqual(sorted(seen), [1, 2, 3, 4])
        self.assertEqual(set(res), {1, 2, 3, 4})

    def test_callback_error_does_not_break_batch(self):
        def fake_check(p, timeout, targets):
            return {"alive": True, "latency_ms": 5, "exit_ip": None, "error": None}

        def boom(_p, _r):
            raise RuntimeError("log failed")

        with mock.patch.object(P, "check_proxy", side_effect=fake_check):
            res = P.check_proxies_batch([{"id": 1, "host": "h", "port": 1}], 1, on_result=boom)
        self.assertEqual(res[1]["alive"], True)


class TestNumericSettingsUncapped(unittest.TestCase):
    """检测参数的数值项：最低 1、不设上限，脏数据回落默认值。"""

    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="ppr-num-")
        self.conn = P.db_connect(os.path.join(tmp, "t.db"))
        P.init_db(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_parse_pos_int(self):
        self.assertEqual(P.parse_pos_int("0", 7), 1)
        self.assertEqual(P.parse_pos_int(-5, 7), 1)
        self.assertEqual(P.parse_pos_int("0.4", 7), 1)
        self.assertEqual(P.parse_pos_int("", 7), 7)
        self.assertEqual(P.parse_pos_int("abc", 7), 7)
        self.assertEqual(P.parse_pos_int(None, 7), 7)
        self.assertEqual(P.parse_pos_int("2000000", 7), 2000000)
        self.assertEqual(P.parse_pos_int(3.9, 7), 3)

    def test_no_upper_bound_roundtrip(self):
        for key, store, getter in (
            ("timeoutMs", "timeout_ms", lambda c: P.parse_pos_int(
                P.get_setting(c, "timeout_ms", "1"), 1)),
            ("checkWorkers", "check_workers", lambda c: P.parse_pos_int(
                P.get_setting(c, "check_workers", "1"), 1)),
            ("checkBatch", "check_batch", lambda c: P.parse_pos_int(
                P.get_setting(c, "check_batch", "1"), 1)),
            ("precheckWorkers", "precheck_workers", lambda c: P.parse_pos_int(
                P.get_setting(c, "precheck_workers", "1"), 1)),
            ("nodeBatch", "node_batch", lambda c: P.parse_pos_int(
                P.get_setting(c, "node_batch", "1"), 1)),
            ("discoverDailyCap", "discover_daily_cap", P.discover_daily_cap),
            ("discoverStaleDays", "discover_stale_days", P.discover_stale_days),
            ("runIntervalMin", "run_interval_min", P.run_interval_min),
        ):
            with self.subTest(key=key):
                P.set_setting(self.conn, store, "999999")
                self.assertEqual(getter(self.conn), 999999)
                P.set_setting(self.conn, store, "0")
                self.assertEqual(getter(self.conn), 1)


    def test_ui_exposes_check_batch(self):
        import ui_html
        html = ui_html.APP_HTML
        self.assertIn('id="checkBatch"', html)
        self.assertIn('id="saveCheckBatch"', html)
        self.assertIn('id="checkBatch" type="number" min="1"', html)
        self.assertIn('id="workersHint"', html)


class TestFdLimit(unittest.TestCase):
    """句柄上限：并发超过 fd 上限时按上限收敛，读不到就不干预。"""

    def test_cap_by_soft_limit(self):
        with mock.patch.object(P, "fd_soft_limit", return_value=1024):
            self.assertEqual(P.fd_worker_cap(5000), (1024 - P.FD_RESERVE, 1024))
            self.assertEqual(P.fd_worker_cap(100), (100, 1024))
        with mock.patch.object(P, "fd_soft_limit", return_value=0):
            self.assertEqual(P.fd_worker_cap(5000), (5000, 0))
        with mock.patch.object(P, "fd_soft_limit", return_value=512):
            self.assertEqual(P.fd_worker_cap(5000), (512 - P.FD_RESERVE, 512))
        # 上限小到连预留都不够时不动，免得把并发压成个位数
        with mock.patch.object(P, "fd_soft_limit", return_value=P.FD_RESERVE):
            self.assertEqual(P.fd_worker_cap(5000), (5000, P.FD_RESERVE))

    def test_raise_fd_limit_shape(self):
        old, now, hard = P.raise_fd_limit()
        for v in (old, now, hard):
            self.assertIsInstance(v, int)
            self.assertGreaterEqual(v, 0)
        if now and hard:
            self.assertLessEqual(now, hard)


class TestHumanError(unittest.TestCase):
    """运行日志里的失败原因必须是中文，原始 errno 附在括号里。"""

    def test_errno_mapping(self):
        self.assertIn("主机不可达", P.human_error("[Errno 113] No route to host"))
        self.assertIn("连接超时", P.human_error("[Errno 110] Connection timed out"))
        self.assertIn("端口拒绝", P.human_error("[Errno 111] Connection refused"))
        self.assertIn("连接被重置", P.human_error("[Errno 104] Connection reset by peer"))
        self.assertIn("句柄用尽", P.human_error("[Errno 24] Too many open files"))
        # 原始 errno 要留在文案里，方便和系统文档对照
        self.assertIn("113", P.human_error("[Errno 113] No route to host"))

    def test_internal_messages(self):
        self.assertIn("不回数据", P.human_error("timeout:read"))
        self.assertIn("测试站点被拦", P.human_error("target http 403"))
        self.assertIn("认证失败", P.human_error("socks5 auth rejected"))
        self.assertIn("不是 SOCKS", P.human_error("not socks5"))
        self.assertIn("拒绝建隧道", P.human_error("proxy refused tunnel"))
        self.assertIn("取不到出口 IP", P.human_error("no ip in body"))
        self.assertIn("解析失败", P.human_error("[Errno -2] Name or service not known"))

    def test_plain_chinese_passthrough_and_fallback(self):
        self.assertEqual(P.human_error("用户手动停止"), "用户手动停止")
        self.assertEqual(P.human_error(""), "未知原因")
        self.assertIn("其他错误", P.human_error("something weird happened"))
        # 原始系统原文不能原样漏进日志
        zh = P.human_error("[Errno 113] No route to host")
        self.assertNotIn("No route to host", zh)
        self.assertTrue(zh.startswith("主机不可达"))


if __name__ == "__main__":
    unittest.main()
