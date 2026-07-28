#!/usr/bin/env python
"""
run_api.py — Start the Ooumph BMS FastAPI server.

Usage:
    python run_api.py              # production mode
    python run_api.py --reload     # hot-reload for development (auto-enables DEBUG)

Environment:
    Set DEBUG=true in .env for hot-reload and API docs at /docs.
    Set BMS_API_KEY in .env to require Bearer token auth on all endpoints.
    Set ALLOWED_ORIGINS to a comma-separated list of allowed CORS origins.
"""
import sys
import os
import argparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.core.config import validate_config, settings

validate_config()

import uvicorn


def main():
    parser = argparse.ArgumentParser(description="Ooumph BMS API Server")
    parser.add_argument(
        "--reload",
        action="store_true",
        default=settings.DEBUG,
        help="Enable hot-reload (development only)",
    )
    parser.add_argument("--host", default=settings.HOST)
    parser.add_argument("--port", type=int, default=settings.PORT)
    args = parser.parse_args()

    uvicorn.run(
        "app.api.server:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level="debug" if args.reload else "info",
    )


if __name__ == "__main__":
    main()
