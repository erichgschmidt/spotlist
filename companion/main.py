"""Main entrypoint for the Spotlist local companion + macOS Menu Bar app."""

from __future__ import annotations

import argparse
import signal
import sys
import threading
import traceback

from companion.config import ConfigStore
from companion.macos_bridge import send_notification
from companion.menubar import run_menubar_app
from companion.queue_manager import Job, QueueManager
from companion.server import create_server
from companion.sync_manager import SyncManager


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Spotlist companion service for spotDL")
    parser.add_argument("--host", default=None, help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=None, help="Bind port (default: 47321)")
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run only the local HTTP server without the macOS Menu Bar icon",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    config_store = ConfigStore()
    cfg = config_store.load()
    host = args.host or cfg.host
    port = args.port or cfg.port

    sync_manager = SyncManager()

    def notify_complete(job: Job) -> None:
        current_cfg = config_store.load()
        if not current_cfg.notify_on_complete:
            return
        if job.status == "completed":
            send_notification("Spotlist Download Complete", job.title)
        elif job.status == "failed":
            send_notification("Spotlist Download Failed", f"{job.title}: {job.error[:80]}")

    queue_manager = QueueManager(
        config_store=config_store,
        sync_manager=sync_manager,
        on_job_finished=notify_complete,
    )
    queue_manager.start()

    server = create_server(
        host=host,
        port=port,
        config_store=config_store,
        queue_manager=queue_manager,
        sync_manager=sync_manager,
    )
    dashboard_url = f"http://{host}:{port}"

    server_thread = threading.Thread(
        target=server.serve_forever, name="spotlist-http", daemon=True
    )
    server_thread.start()
    print(f"Spotlist companion listening on {dashboard_url}", flush=True)

    def shutdown(*_: object) -> None:
        server.shutdown()
        queue_manager.stop()

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    try:
        if not args.headless and sys.platform == "darwin":
            try:
                started = run_menubar_app(
                    config_store=config_store,
                    queue_manager=queue_manager,
                    sync_manager=sync_manager,
                    dashboard_url=dashboard_url,
                )
                if started:
                    return 0
            except Exception:
                print(
                    "Menu Bar UI encountered an error; continuing in background HTTP companion mode.",
                    file=sys.stderr,
                    flush=True,
                )
                traceback.print_exc(file=sys.stderr)
        server_thread.join()
    except KeyboardInterrupt:
        pass
    finally:
        shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
