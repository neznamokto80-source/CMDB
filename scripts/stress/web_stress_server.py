"""Временный HTTPS-сервер для стресс-теста CMDB.

Запускается только на копии базы с отдельными настройками:
HTTPS с самоподписанным сертификатом, без ежедневной копии в фоне.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import uvicorn  # noqa: E402

from web.main import create_app  # noqa: E402
from web.security import WebSettings  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Временный сервер CMDB")
    parser.add_argument("--db", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--secret", required=True)
    parser.add_argument("--cert", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--iterations", type=int, default=600_000)
    parser.add_argument("--quota-mb", type=int, default=1024)
    args = parser.parse_args()

    settings = WebSettings(
        secret=args.secret,
        password_iterations=max(1, int(args.iterations)),
        https_only=True,
        session_secure=True,
        ssl_certfile=args.cert,
        ssl_keyfile=args.key,
        backup_daily=False,
        backup_encrypt=True,
        backup_encryption="aes",
        attachments_quota_mb=max(0, int(args.quota_mb)),
    )
    app = create_app(args.db, settings=settings)
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=args.port,
        ssl_certfile=args.cert,
        ssl_keyfile=args.key,
        log_level="warning",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
