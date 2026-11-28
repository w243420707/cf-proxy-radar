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


if __name__ == "__main__":
    unittest.main()
