"""TCP 预筛与内核提速的离线回归测试，纯标准库，不需要网络。

运行：cd vps && python -m unittest test_precheck -v
"""
import os
import socket
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cores as C
import proxypool as P


class _FakeSocket:
    def __init__(self, result=0):
        self.result = result
        self.closed = False

    def settimeout(self, _timeout):
        pass

    def connect_ex(self, _sa):
        return self.result

    def close(self):
        self.closed = True


def _node(proto="vmess", server="1.2.3.4", port=443, nid=1):
    return {"id": nid, "proto": proto, "server": server, "port": port, "secret": "uuid"}


class TestTcpPrecheck(unittest.TestCase):
    def test_udp_protos_skipped(self):
        nodes = [_node("hysteria2", nid=1), _node("tuic", nid=2)]
        with mock.patch.object(C.socket, "getaddrinfo", side_effect=AssertionError("不该解析")):
            self.assertEqual(C.tcp_precheck(nodes), [True, True])

    def test_tcp_hit_and_miss(self):
        nodes = [_node(server="ok.example", nid=1), _node(server="bad.example", nid=2)]
        results = {"ok.example": 0, "bad.example": 111}
        made = []

        def socket_for(_family, _stype, _proto):
            s = _FakeSocket(results[_host_holder[0]])
            made.append(s)
            return s

        _host_holder = [None]

        def gai(host, port, family, stype):
            _host_holder[0] = host
            return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("1.2.3.4", port))]

        with mock.patch.object(C.socket, "getaddrinfo", side_effect=gai), \
             mock.patch.object(C.socket, "socket", side_effect=socket_for):
            self.assertEqual(C.tcp_precheck(nodes), [True, False])
        self.assertTrue(all(s.closed for s in made))

    def test_dns_failure_fails_closed(self):
        with mock.patch.object(C.socket, "getaddrinfo", side_effect=OSError("dns down")):
            self.assertEqual(C.tcp_precheck([_node()]), [False])

    def test_stop_event_short_circuits(self):
        ev = threading.Event()
        ev.set()
        with mock.patch.object(C.socket, "getaddrinfo", return_value=[]):
            with self.assertRaises(C.StopRequested):
                C.tcp_precheck([_node()], stop_event=ev)


class TestConfigIndices(unittest.TestCase):
    def test_unsupported_protocol_excluded_from_ports(self):
        nodes = [_node(nid=101), {"id": 102, "proto": "unknown", "server": "x", "port": 1},
                 _node(nid=103)]
        text, valid = C._mihomo_config(nodes, 39000)
        self.assertEqual(valid, [0, 2])
        self.assertIn("port: 39000", text)
        self.assertIn("port: 39002", text)
        self.assertNotIn("port: 39001", text)

    def test_probe_chunk_writes_by_node_id(self):
        nodes = [_node(nid=101), {"id": 102, "proto": "unknown", "server": "x", "port": 1},
                 _node(nid=103)]
        results = [None] * 3
        progress_calls = []

        class FakePP:
            def check_proxies_batch(self, proxies, timeout, workers=80, stop_event=None):
                self.seen = proxies
                return {p["id"]: {"alive": True, "latency_ms": 9,
                                  "exit_ip": "1.1.1.1", "error": None} for p in proxies}

        pp = FakePP()
        proc = mock.MagicMock()
        proc.pid = 12345
        proc.poll.return_value = None
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(C, "RUN_DIR", tmp), \
                 mock.patch.object(C, "PID_FILE", os.path.join(tmp, "mihomo.pid")), \
                 mock.patch.object(C, "_pick_base", return_value=39000), \
                 mock.patch.object(C.subprocess, "Popen", return_value=proc), \
                 mock.patch.object(C, "_wait_ports", return_value=True), \
                 mock.patch.object(C, "_stop"), \
                 mock.patch.object(C, "ACTIVE_LOCK", mock.MagicMock()):
                C._probe_chunk(nodes, results, 0, 1.0, 8, "/bin/true", pp,
                               progress=lambda ids, rs: progress_calls.append((ids, rs)))
        self.assertEqual([p["id"] for p in pp.seen], [101, 103])
        self.assertTrue(results[0]["alive"])
        self.assertEqual(results[1]["error"], "unsupported protocol")
        self.assertTrue(results[2]["alive"])
        self.assertEqual(progress_calls[0][0], [102])
        self.assertEqual(progress_calls[1][0], [101, 103])


class TestHandshakeDeadline(unittest.TestCase):
    def test_recv_exact_assembles_short_reads(self):
        class Sock:
            def __init__(self):
                self.parts = [b"a", b"bc"]

            def settimeout(self, _timeout):
                pass

            def recv(self, _n):
                return self.parts.pop(0)

        self.assertEqual(P._recv_exact(Sock(), 3, __import__("time").time() + 1), b"abc")

    def test_recv_exact_honors_deadline(self):
        class Sock:
            def settimeout(self, _timeout):
                pass

            def recv(self, _n):
                raise socket.timeout("timed out")

        with self.assertRaises(RuntimeError) as ctx:
            P._recv_exact(Sock(), 4, __import__("time").time() + 1)
        self.assertIn("timeout:read", str(ctx.exception))

    def test_timeout_read_is_dead_error(self):
        self.assertIn("timeout:read", P.DEAD_ERRORS)


if __name__ == "__main__":
    unittest.main()
