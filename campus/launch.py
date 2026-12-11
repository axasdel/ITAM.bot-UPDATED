"""Start the local app, verify the public route, then start Telegram polling."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, build_opener, urlopen
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from bot.campus import public_url
from dotenv import dotenv_values

ORIGIN = "http://127.0.0.1:8080"
QUICK_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
RUN_DIR = ROOT / ".campus-run"
LOCAL_HTTP = build_opener(ProxyHandler({}))
PUBLIC_ASSETS = {"/": "text/html", "/app.js": "text/javascript", "/style.css": "text/css"}


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def start(stack, command, env, log=None):
    stream = stack.enter_context(log.open("wb")) if log else None
    process = subprocess.Popen(
        command, cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT if stream else None,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" and stream else 0,
    )
    stack.callback(stop, process)
    return process


def healthy(url, instance):
    open_url = LOCAL_HTTP.open if url == ORIGIN else urlopen
    with open_url(url.rstrip("/") + "/health", timeout=4) as response:
        if json.load(response) != {"app": "itam-campus", "instance": instance}:
            raise ValueError("The health response belongs to a different Campus instance.")
        return True


def asset_available(url, content_type, instance):
    with urlopen(url, timeout=6) as response:
        if response.headers.get("X-Campus-Instance") != instance:
            raise ValueError("The public response belongs to a different Campus instance.")
        actual_type = response.headers.get_content_type()
        if response.status != 200 or actual_type != content_type or not response.read():
            raise ValueError(f"Unexpected response: HTTP {response.status}, Content-Type {actual_type}.")
        return True


def verify_assets(url, instance, watched):
    with ThreadPoolExecutor(max_workers=len(PUBLIC_ASSETS)) as pool:
        checks = {
            path: pool.submit(wait_for, lambda path=path, mime=mime: asset_available(url + path, mime, instance),
                              watched, 30, f"Campus asset unavailable over public HTTPS: {path}")
            for path, mime in PUBLIC_ASSETS.items()
        }
        for check in checks.values():
            check.result()


def wait_for(check, processes, seconds, failure):
    deadline = time.monotonic() + seconds
    last_error = None
    while time.monotonic() < deadline:
        if any(process.poll() is not None for process in processes):
            break
        try:
            result = check()
            if result:
                return result
        except (OSError, ValueError) as error:
            last_error = error
        time.sleep(1)
    if last_error is not None:
        failure += f" Last check: {type(last_error).__name__}: {last_error}"
    raise SystemExit(failure)


def cloudflared_path():
    executable = shutil.which("cloudflared")
    if not executable:
        raise SystemExit("Install cloudflared and add it to PATH.")
    return executable


def start_quick_tunnel(stack, server, cloud_env, tunnel_log, instance):
    quick_config = RUN_DIR / "quick.yml"
    quick_config.write_text("{}\n", encoding="utf-8")
    executable = cloudflared_path()
    protocols = ("http2", "auto", "http2")
    for attempt, protocol in enumerate(protocols, 1):
        with ExitStack() as trial:
            command = [executable, "tunnel", "--config", str(quick_config),
                       "--protocol", protocol, "--edge-ip-version", "4", "--url", ORIGIN]
            tunnel = start(trial, command, cloud_env, tunnel_log)
            watched = [server, tunnel]
            try:
                match = wait_for(
                    lambda: QUICK_URL.search(tunnel_log.read_text(encoding="utf-8", errors="replace")),
                    watched, 45, "Cloudflare did not assign a Quick Tunnel URL. Check .campus-run/cloudflared.log."
                )
                url = public_url(match.group()).rstrip("/")
                wait_for(lambda: asset_available(url + "/", "text/html", instance), watched, 100,
                         "Quick Tunnel did not return this Campus page over HTTPS.")
            except SystemExit as error:
                if attempt == len(protocols) or server.poll() is not None:
                    raise
                print(f"{error} Requesting a fresh Quick Tunnel URL.", file=sys.stderr, flush=True)
                continue
            stack.enter_context(trial.pop_all())
            return tunnel, url


def main(probe=False):
    settings = {} if probe else dotenv_values(ROOT / ".env", encoding="utf-8-sig", interpolate=False)
    token = (settings.get("BOT_TOKEN") or "").strip()
    configured = (settings.get("CAMPUS_WEB_APP_URL") or "").strip()
    tunnel_token = (settings.get("CAMPUS_TUNNEL_TOKEN") or "").strip()
    if configured:
        try:
            public_url(configured)
        except ValueError as error:
            raise SystemExit(str(error)) from None
        parsed = urlsplit(configured)
        if parsed.path not in {"", "/"} or parsed.query:
            raise SystemExit("CAMPUS_WEB_APP_URL must point to the domain root.")
    if tunnel_token and not configured:
        raise SystemExit("Set CAMPUS_WEB_APP_URL for the dashboard-managed tunnel.")
    if not probe and not token:
        raise SystemExit("Paste the new @itam_campus_bot token into BOT_TOKEN in .env.")

    # A normal Windows shell may lack HTTPS_PROXY even while Campus has a
    # verified HTTP CONNECT endpoint. Use it for the public HTTPS check and
    # Cloudflare registration, keeping the loopback health check direct.
    campus_proxy = (os.environ.get("CAMPUS_TELEGRAM_PROXY", settings.get("CAMPUS_TELEGRAM_PROXY")) or "").strip()
    if urlsplit(campus_proxy).scheme == "http" and not os.environ.get("HTTPS_PROXY"):
        os.environ["HTTPS_PROXY"] = campus_proxy

    env = os.environ.copy()
    for key in ("CAMPUS_DEMO", "CAMPUS_DB", "CAMPUS_WEB_APP_URL", "CAMPUS_CURATORS", "TUNNEL_TOKEN"):
        env.pop(key, None)
    instance = uuid.uuid4().hex
    env.update(BOT_TOKEN=token or "local-health-probe", CAMPUS_PORT="8080",
               CAMPUS_INSTANCE=instance, CAMPUS_CURATORS=settings.get("CAMPUS_CURATORS") or "")
    if not probe:
        check = subprocess.run([sys.executable, "src/campus_bot.py", "--check-token"], env=env, cwd=ROOT)
        if check.returncode:
            raise SystemExit(check.returncode)

    RUN_DIR.mkdir(exist_ok=True)
    server_log = RUN_DIR / "server.log"
    tunnel_log = RUN_DIR / "cloudflared.log"
    with ExitStack() as stack:
        if probe:
            scratch = stack.enter_context(tempfile.TemporaryDirectory())
            env["CAMPUS_DB"] = str(Path(scratch) / "probe.sqlite3")
        server = start(stack, [sys.executable, "campus/server.py"], env, server_log)
        wait_for(lambda: healthy(ORIGIN, instance), [server], 15,
                 "Campus did not start on port 8080. Check .campus-run/server.log and free the port if occupied.")
        print(f"Campus origin verified: {ORIGIN}", flush=True)
        watched = [server]
        cloud_env = {key: value for key, value in env.items() if key != "BOT_TOKEN"}
        if not configured:
            tunnel, base = start_quick_tunnel(stack, server, cloud_env, tunnel_log, instance)
            watched.append(tunnel)
        else:
            if tunnel_token:
                tunnel_env = {**cloud_env, "TUNNEL_TOKEN": tunnel_token}
                tunnel = start(stack, [cloudflared_path(), "tunnel", "--protocol", "http2", "--edge-ip-version", "4", "run"],
                               tunnel_env, tunnel_log)
                watched.append(tunnel)
            base = public_url(configured).rstrip("/")
            wait_for(lambda: asset_available(base + "/", "text/html", instance), watched, 100,
                     "Public HTTPS did not return this Campus page. Check the Cloudflare connector and hostname route.")
        if probe:
            verify_assets(base, instance, watched)
            print(f"Campus HTTPS page, JavaScript and CSS verified: {base}", flush=True)
            return
        print(f"Campus HTTPS verified: {base}", flush=True)
        env["CAMPUS_WEB_APP_URL"] = base
        bot = start(stack, [sys.executable, "src/campus_bot.py"], env)
        print("Keep this window open. Press Ctrl+C to stop.", flush=True)
        while bot.poll() is None and all(process.poll() is None for process in watched):
            time.sleep(1)
        if bot.poll() is not None:
            raise SystemExit(bot.returncode)
        if server.poll() is not None:
            raise SystemExit(f"Campus server exited with status {server.returncode}. See .campus-run/server.log.")
        raise SystemExit(f"cloudflared exited with status {tunnel.returncode}. See .campus-run/cloudflared.log.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe", action="store_true", help="Verify HTTPS without Telegram or student data.")
    try:
        main(parser.parse_args().probe)
    except KeyboardInterrupt:
        pass
