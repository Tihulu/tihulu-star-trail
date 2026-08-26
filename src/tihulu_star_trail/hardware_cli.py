from __future__ import annotations

import argparse
import json
import sys

from .hardware import backend_status, detect_hardware_backend


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tihulu-hardware",
        description="Probe the actual acceleration backend visible to tihulu-star-trail.",
    )
    parser.add_argument(
        "--mode",
        choices=("auto", "cpu", "gpu", "hybrid"),
        default="auto",
        help="hardware policy to verify",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print machine-readable backend information",
    )
    args = parser.parse_args(argv)

    try:
        backend = detect_hardware_backend(args.mode)
    except Exception as error:
        if args.json:
            print(json.dumps({"ok": False, "requested": args.mode, "error": str(error)}))
        else:
            print(f"GPU probe failed: {error}", file=sys.stderr)
        return 1

    payload = {
        "ok": True,
        "requested": backend.requested,
        "kind": backend.kind,
        "provider": backend.provider,
        "label": backend.label,
        "accelerated": backend.accelerated,
        "status": backend_status(backend),
    }
    if args.json:
        print(json.dumps(payload))
    else:
        print(payload["status"])
        print(f"Provider: {backend.provider}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
