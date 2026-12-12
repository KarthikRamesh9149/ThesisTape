"""Test process guard. Activate only by explicitly adding this directory to PYTHONPATH."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
DENY = {str(ROOT / ".env.local"), str(Path.cwd() / ".env.local")}
os.environ.pop("OPENAI_API_KEY", None)


def deny(event, args):
    if event in {
        "socket.connect",
        "socket.getaddrinfo",
        "socket.sendto",
        "socket.sendmsg",
    }:
        raise PermissionError("Offline rehearsal denies network")
    if event == "open" and isinstance(args[0], (str, bytes)):
        path = os.fsdecode(args[0])
        if path.endswith(".env.local") and os.path.realpath(path) in DENY:
            raise PermissionError("Offline rehearsal denies project credentials")


sys.addaudithook(deny)
sys.thesistape_offline = True
