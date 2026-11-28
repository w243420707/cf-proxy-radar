"""GitHub 自动搜集的离线回归测试，纯标准库，不需要网络。

运行：cd vps && python -m unittest test_discover -v
"""
import json
import os
import sys
import tempfile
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


if __name__ == "__main__":
    unittest.main()
