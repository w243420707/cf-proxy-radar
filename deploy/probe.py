"""部署诊断探针：验证 connect() 是否能出站（不依赖 wrangler）。"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

from cf import CF, load_credentials

ROOT = Path(__file__).resolve().parent.parent
NAME = "proxypool-probe"


def main():
    email, key = load_credentials(str(ROOT / "CF.TXT"))
    cf = CF(email, key)
    cf.resolve_account()
    print("account:", cf.account_id)

    src = (Path(__file__).resolve().parent / "probe.js").read_text(encoding="utf-8")
    metadata = {
        "main_module": "probe.js",
        "compatibility_date": "2026-11-01",
        "bindings": [],
        "observability": {"enabled": True},
    }
    cf.upload_script(NAME, {"probe.js": src}, metadata)
    print("uploaded:", NAME)
    cf.set_subdomain(NAME, True)
    sub = cf.workers_subdomain()
    url = "https://%s.%s.workers.dev" % (NAME, sub)
    print("url:", url)

    for path in ("/", "/socks?host=208.102.51.6&port=58208"):
        try:
            with urllib.request.urlopen(url + path, timeout=40) as r:
                body = r.read().decode("utf-8", "replace")
            print(path, "->", body[:400])
        except Exception as e:
            print(path, "-> ERROR", e)


if __name__ == "__main__":
    sys.exit(main())
