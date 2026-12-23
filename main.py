#!/usr/bin/env python3
"""Deterministic Make Fun sandbox entrypoint for the bind receipt."""
import json
import os
import stat
import sys


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
RECEIPT = os.path.join(SCRIPT_DIR, "PREDICTED.json")
OUTPUT_DIR = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
OUTPUT = os.path.join(OUTPUT_DIR, "PREDICTED.json")


def main():
    with open(RECEIPT, "rb") as source:
        payload = source.read()
    try:
        document = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("PREDICTED.json is not valid JSON") from exc
    if not all(key in document for key in ("handle", "order", "receipt")):
        raise RuntimeError("PREDICTED.json requires handle, order, and receipt")
    order = document["order"]
    client_id = order.get("client_order_id") if isinstance(order, dict) else None
    if not isinstance(client_id, str) or not client_id.startswith("mf1:"):
        raise RuntimeError("bind order client_order_id must start with mf1:")
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with open(OUTPUT, "wb") as destination:
        destination.write(payload)
    os.chmod(OUTPUT, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)
    with open(RECEIPT, "rb") as source:
        if source.read() != payload:
            raise RuntimeError("receipt changed while copying")
    print("copied %d bytes" % len(payload))
    return 0


if __name__ == "__main__":
    sys.exit(main())
