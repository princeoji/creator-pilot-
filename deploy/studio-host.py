#!/usr/bin/env python3
"""Initialize and verify Creator Pilot on its Linux host."""
import argparse
import base64
from getpass import getpass
import hashlib
from http.client import HTTPConnection, HTTPSConnection, HTTPException
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
from tempfile import NamedTemporaryFile
import time
from urllib.parse import urlsplit


PROJECT = Path(__file__).resolve().parents[1]
LOCAL_ORIGIN = "http://127.0.0.1:3000"
LOOPBACK = {"localhost", "127.0.0.1"}


def parse_origin(value):
    url = urlsplit(value)
    try:
        port = url.port
    except ValueError as error:
        raise argparse.ArgumentTypeError("Invalid origin port") from error
    if (
        not url.hostname or url.username or url.password or url.path or url.query or url.fragment
        or value != f"{url.scheme}://{url.netloc}"
        or (url.scheme != "https" and not (url.scheme == "http" and url.hostname in LOOPBACK))
        or not re.fullmatch(r"[A-Za-z0-9.:-]+", url.hostname)
        or port == 0
    ):
        raise argparse.ArgumentTypeError("Use an HTTPS origin or a loopback HTTP origin without a path")
    return url


def init_environment(origin, destination, from_stdin):
    if destination.exists():
        raise FileExistsError("The environment file already exists")
    if not from_stdin and not sys.stdin.isatty():
        raise ValueError("Use a terminal to enter the workspace password or pass it on standard input")
    if from_stdin:
        password = sys.stdin.readline(252).rstrip("\r\n")
    else:
        password = getpass("Workspace password: ")
        if not secrets.compare_digest(password.encode(), getpass("Confirm password: ").encode()):
            raise ValueError("The passwords differ")
    if not password or len(password) > 250 or password != password.strip():
        raise ValueError("Use a password of 1–250 characters without surrounding whitespace")

    salt = secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=salt.encode(), n=32768, r=8, p=1, maxmem=64 * 1024**2)
    token_key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    configuration = {
        "STUDIO_ORIGIN": origin.geturl(),
        "STUDIO_DATA": "/data",
        "STUDIO_MODELS": "/models",
        "STUDIO_WHISPER_MODEL": "/models/whisper-tiny",
        "STUDIO_PASSWORD_HASH": f"'scrypt:32768:8:1${salt}${digest.hex()}'",
        "STUDIO_SESSION_KEY": secrets.token_urlsafe(48),
        "STUDIO_TOKEN_KEY": token_key,
        "ENABLE_PUBLISHING": "false",
    }
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent, prefix=".studio-", delete=False) as env:
        temporary = Path(env.name)
        try:
            for name, value in configuration.items():
                env.write(f"{name}={value}\n")
            env.flush()
            os.fsync(env.fileno())
            os.link(temporary, destination)
        finally:
            temporary.unlink()
    print(f"Initialized {destination} with publishing disabled.")


def verify(origin, wait):
    connection_type = HTTPSConnection if origin.scheme == "https" else HTTPConnection
    deadline = time.monotonic() + wait
    while True:
        connection = connection_type(origin.hostname, port=origin.port, timeout=5)
        try:
            connection.request("GET", "/health")
            response = connection.getresponse()
            payload = response.read(4097)
            if response.status != 200 or len(payload) > 4096:
                raise ValueError("Health endpoint did not return a valid response")
            health = json.loads(payload)
            if not isinstance(health, dict) or health.get("web") != "ok" or health.get("worker") is not True:
                raise ValueError("The web service or worker is still starting")
            connection.request("GET", "/api/studio")
            access = connection.getresponse().status
            if access != 401:
                raise RuntimeError(f"Expected HTTP 401 for unauthenticated studio access, got {access}")
            break
        except (OSError, HTTPException, ValueError) as error:
            if time.monotonic() >= deadline:
                raise RuntimeError(f"Studio health verification failed ({error})") from error
        finally:
            connection.close()
        time.sleep(2)
    print(f"Verified web, worker and private dashboard at {origin.geturl()}.")


def release(use_built_image):
    environment = PROJECT / ".env"
    if not environment.is_file() or environment.stat().st_mode & 0o077:
        raise ValueError("Create a private .env file with the init command or set its mode to 600")
    command = ["docker", "compose", "up", "-d", "--wait", "--wait-timeout", "90"]
    command.append("--no-build" if use_built_image else "--build")
    subprocess.run(command, cwd=PROJECT, check=True)
    verify(parse_origin(LOCAL_ORIGIN), wait=40)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="initialize an exclusive, private environment file")
    init.add_argument("--origin", type=parse_origin, required=True)
    init.add_argument("--env-file", type=Path, default=PROJECT / ".env")
    init.add_argument("--password-stdin", action="store_true")

    deploy = commands.add_parser("release", help="start the Compose release and verify its local health")
    deploy.add_argument("--use-built-image", action="store_true")

    check = commands.add_parser("verify", help="check the live web service, worker and dashboard protection")
    check.add_argument("--origin", type=parse_origin, required=True)
    check.add_argument("--wait", type=int, choices=range(0, 121), default=0, metavar="SECONDS")

    args = parser.parse_args()
    try:
        if args.command == "init":
            init_environment(args.origin, args.env_file, args.password_stdin)
        elif args.command == "release":
            release(args.use_built_image)
        else:
            verify(args.origin, args.wait)
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
