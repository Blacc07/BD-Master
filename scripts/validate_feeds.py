"""Live, read-only smoke test for the configured public RSS/Atom feeds."""
from __future__ import annotations

import json
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET

from bd_master.discovery.config import load_feeds


def main() -> int:
    feeds = [feed for feed in load_feeds("config/sources.toml") if feed.enabled]
    results = []
    for index, feed in enumerate(feeds):
        if index:
            time.sleep(2)
        try:
            request = urllib.request.Request(
                feed.url,
                headers={"User-Agent": "BD-Master/0.1 (+https://github.com/Blacc07/BD-Master; feed health check)"},
            )
            with urllib.request.urlopen(request, timeout=20) as response:
                status = response.status
                payload = response.read(2_000_001)
                content_type = response.headers.get("Content-Type", "")
            if len(payload) > 2_000_000:
                raise ValueError("response exceeds 2 MB limit")
            root = ET.fromstring(payload)
            entries = sum(
                1 for node in root.iter()
                if node.tag.rsplit("}", 1)[-1].lower() in {"item", "entry"}
            )
            if entries == 0:
                raise ValueError("valid XML but no RSS items or Atom entries found")
            results.append({
                "feed": feed.name, "pipeline": feed.pipeline.value,
                "status": status, "content_type": content_type,
                "entries": entries, "result": "ok",
            })
        except Exception as exc:
            results.append({
                "feed": feed.name, "pipeline": feed.pipeline.value,
                "result": "error", "error": f"{type(exc).__name__}: {exc}",
            })
    print(json.dumps(results, indent=2))
    failed = sum(item["result"] != "ok" for item in results)
    print(f"Validated {len(results)} enabled feeds; failures: {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
