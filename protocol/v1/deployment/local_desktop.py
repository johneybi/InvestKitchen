"""Private child-process entry point for the Windows desktop host."""

import argparse
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading

from protocol.v1.deployment.local_web import init_profile, profile_path, running_lock, web_app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("init", "serve"))
    parser.add_argument("--profile", required=True, type=Path)
    parser.add_argument("--web-dist", type=Path)
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("Windows desktop service required")
    try:
        profile = profile_path(args.profile)
        if args.operation == "init":
            password = json.loads(sys.stdin.read(4096))
            if not isinstance(password, str):
                raise ValueError("invalid password")
            if profile.exists():
                raise ValueError("profile exists")
            with tempfile.TemporaryDirectory(prefix=".desktop-init-", dir=profile.parent) as scratch:
                candidate = Path(scratch) / "profile"
                init_profile(candidate, password)
                # Windows rename fails if another process created the destination.
                candidate.rename(profile)
            return

        if args.web_dist is None:
            raise ValueError("web build required")
        import uvicorn

        with running_lock(profile / "web.lock"), socket.socket() as listener:
            # The child retains the bound socket. Another listener cannot seize its port.
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            app = web_app(profile, port, args.web_dist.resolve())
            server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                                   proxy_headers=False, ws="none", access_log=False,
                                                   log_level="warning"))

            def parent_lifetime():
                # The parent owns the only writer. EOF also handles an abnormal app exit.
                sys.stdin.buffer.read(1)
                server.should_exit = True

            threading.Thread(target=parent_lifetime, daemon=True).start()
            print(json.dumps({"port": port}), flush=True)
            server.run(sockets=[listener])
    except (OSError, ValueError, RuntimeError):
        parser.exit(1, "Could not initialize or start the desktop profile.\n")


if __name__ == "__main__":
    main()
