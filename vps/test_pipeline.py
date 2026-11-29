"""预筛 / 入库的离线回归测试，纯标准库，不需要网络。

运行：cd vps && python -m unittest test_pipeline -v
"""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cores as C
import proxypool as P


def _conn():
    tmp = tempfile.mkdtemp(prefix="ppr-pipe-")
    conn = P.db_connect(os.path.join(tmp, "t.db"))
    P.init_db(conn)
    return conn


class TestSaveSourceItems(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()

    def test_proxies_upsert_not_duplicate(self):
        a = [(None, {"proto": "http", "host": "1.1.1.1", "port": 80, "username": "", "password": "a"})]
        b = [(None, {"proto": "http", "host": "1.1.1.1", "port": 80, "username": "", "password": "b"})]
        self.assertEqual(P.save_source_items(self.conn, 7, "list", a, 1000), 1)
        self.assertEqual(P.save_source_items(self.conn, 8, "list", b, 2000), 1)
        rows = self.conn.execute("SELECT * FROM proxies").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["password"], "b")
        self.assertEqual(rows[0]["last_seen"], 2000)
        self.assertEqual(rows[0]["source_id"], 8)

    def test_sub_dedup_and_params(self):
        n = {"proto": "vmess", "server": "a.example.com", "port": "443",
             "secret": "uuid", "params": {"net": "ws"}, "name_hint": "HK 01"}
        items = [("fp1", dict(n)), ("fp1", dict(n))]
        self.assertEqual(P.save_source_items(self.conn, 3, "sub", items, 1500), 1)
        row = self.conn.execute("SELECT * FROM nodes WHERE fp='fp1'").fetchone()
        self.assertEqual(row["port"], 443)
        self.assertEqual(row["name_hint"], "HK 01")
        self.assertIn('"net": "ws"', row["params"])

    def test_load_nodes_by_ids_and_since(self):
        now = int(time.time() * 1000)
        P.save_source_items(self.conn, 1, "sub", [("f1", {"proto": "ss", "server": "a", "port": 1})], now)
        P.save_source_items(self.conn, 1, "sub", [("f2", {"proto": "ss", "server": "b", "port": 2})], now)
        self.assertEqual(len(P.load_nodes(self.conn, since=now)), 2)
        one = self.conn.execute("SELECT id FROM nodes WHERE fp='f2'").fetchone()["id"]
        got = P.load_nodes(self.conn, [one])
        self.assertEqual([n["fp"] for n in got], ["f2"])
        self.assertEqual(got[0]["params"], {})


class TestTcpPrecheck(unittest.TestCase):
    def setUp(self):
        self._orig = C._tcp_probe_one

    def tearDown(self):
        C._tcp_probe_one = self._orig

    def test_all_probed_within_budget(self):
        C._tcp_probe_one = lambda node, timeout: True
        nodes = [{"proto": "vmess", "server": "x", "port": 443}] * 300
        stats = {}
        flags = C.tcp_precheck(nodes, timeout=0.5, workers=16, stats=stats)
        self.assertEqual(sum(flags), 300)
        self.assertEqual(stats["tested"], 300)
        self.assertEqual(stats["untested"], 0)

    def test_udp_passes_without_probe(self):
        calls = []
        C._tcp_probe_one = lambda node, timeout: calls.append(node) or False
        nodes = [{"proto": "hysteria2", "server": "x", "port": 443},
                 {"proto": "vmess", "server": "y", "port": 443}]
        stats = {}
        flags = C.tcp_precheck(nodes, timeout=0.5, workers=4, stats=stats)
        self.assertEqual(flags, [True, False])
        self.assertEqual(len(calls), 1)
        self.assertEqual(stats["tcp"], 1)

    def test_budget_stops_and_marks_untested_false(self):
        def slow(node, timeout):
            time.sleep(0.3)
            return True
        C._tcp_probe_one = slow
        nodes = [{"proto": "vmess", "server": "x", "port": 443}] * 400
        stats = {}
        t0 = time.time()
        flags = C.tcp_precheck(nodes, timeout=0.5, workers=8, stats=stats, budget=0.4)
        elapsed = time.time() - t0
        self.assertLess(elapsed, 3.0)
        self.assertGreater(stats["untested"], 0)
        # 没测到的一律按「本轮跳过」处理，不能悄悄当成通
        self.assertEqual(sum(flags), stats["tested"])

    def test_window_keeps_inflight_small(self):
        """在飞的 Future 应被窗口限制，不能一次提交几十万个（内存根因）。"""
        peak = {"max": 0, "now": 0}
        lock = __import__("threading").Lock()

        def probe(node, timeout):
            with lock:
                peak["now"] += 1
                peak["max"] = max(peak["max"], peak["now"])
            time.sleep(0.01)
            with lock:
                peak["now"] -= 1
            return True

        C._tcp_probe_one = probe
        nodes = [{"proto": "vmess", "server": "x", "port": 443}] * 2000
        flags = C.tcp_precheck(nodes, timeout=0.5, workers=8)
        self.assertEqual(sum(flags), 2000)
        self.assertLessEqual(peak["max"], 8)


if __name__ == "__main__":
    unittest.main()
