"""Cloud iOS Simulator controls. The check command never contacts NoMac."""
import argparse
import base64
import hashlib
import os
from pathlib import Path
import re
import select
import signal
import sys
import time
import uuid

from projects import fingerprint, INLINE_MAX, source, pages, pack
import transport


def api(method, path, body=None):
    return transport.request(method, path, body, operation=method in ("POST", "PUT"))


def sync(phone, app, bundle, storage_host):
    files, entries = bundle
    path = phone + "/sync"
    sync_id = "cli-" + uuid.uuid4().hex
    project = "prj_" + hashlib.sha256(("nomac-ios/v1/" + app).encode()).hexdigest()[:32]
    book, missing = pages(entries), set()
    for index, part in enumerate(book):
        result = api("POST", path, dict(op="manifest", sync=sync_id, project=project,
                                        page=index, pages=len(book), entries=part))
        requested = {v if isinstance(v, str) else v["path"] for v in result["missing"]}
        if not requested.issubset({item["path"] for item in part}):
            raise ValueError("Unexpected path in sync response")
        missing.update(requested)
    place = dict(op="place", sync=sync_id)
    if missing:
        data = pack(files, entries, missing)
        digest = hashlib.sha256(data).hexdigest()
        if len(data) <= INLINE_MAX:
            chunk = 256 * 1024
            for offset in range(0, len(data), chunk):
                api("PUT", f"{path}/blobs/{digest}?size={len(data)}&offset={offset}", data[offset:offset+chunk])
            place["archive"] = {"blob": digest}
        else:
            if not storage_host:
                raise RuntimeError("The changed files require approved large-file storage")
            upload = api("POST", path + "/upload", {"size": len(data), "sha256": digest})
            transport.put_archive(upload["upload_url"], data, storage_host)
            place["archive"] = upload["archive"]
    for _ in range(60):
        result = api("POST", path, place)
        if result["state"] == "done":
            print(f"Synced {len(missing)} of {len(entries)} files")
            return result.get("result", result)["root"]
        if result["state"] != "running":
            break
        time.sleep(1)
    raise RuntimeError("Simulator sync failed or timed out")


def tool(phone, name, **params):
    result = api("POST", f"{phone}/tools/{name}", params)
    deadline = time.monotonic() + 1200
    while result.get("state") in ("running", "queued", "pending"):
        if time.monotonic() >= deadline:
            raise TimeoutError(name)
        time.sleep(4)
        result = api("GET", f"{phone}/calls/{result['id']}")
    reply = result.get("result", result)
    for block in reply.get("content", []):
        if block["type"] == "text":
            print(re.sub(r"(?i)https?://\S+|n(?:mk|mp)_\S+|bearer\s+\S+|[a-z0-9_-]{36,}\.[a-z0-9_.-]+|[\w.+-]+@[\w.-]+", "[private]", block["text"]))
    if "content" not in reply or reply.get("isError"):
        raise RuntimeError(f"{name} did not succeed. Check the screen before further input.")
    return reply["content"]


def look(phone, output):
    blocks = tool(phone, "ui_look", screenshot=True)
    for block in blocks:
        if block["type"] == "image":
            image = base64.b64decode(block["data"], validate=True)
            if image.startswith(b"\xff\xd8"):
                suffix = ".jpg"
            elif image.startswith(b"\x89PNG"):
                suffix = ".png"
            else:
                raise ValueError("Unexpected screenshot format")
            path = output / (str(time.time_ns()) + suffix)
            with path.open("xb") as stream:
                stream.write(image)
            print("Inspect", path)
            return
    raise RuntimeError("Missing screenshot")


def build(phone, args, bundle):
    root = sync(phone, args.app, bundle, args.storage_host)
    options = dict(path=str(Path(root) / Path(args.project).parent), scheme=args.scheme,
                   configuration="Debug", permissions="ask")
    blocks = tool(phone, "app_run", **options)
    for _ in range(30):
        status = " ".join(block.get("text", "") for block in blocks)
        job = re.search(r"\bjob_[a-zA-Z0-9-]+\b", status)
        if not job or "job_status" not in status:
            return
        blocks = tool(phone, "job_status", job_id=job.group())
    raise TimeoutError("Build job did not finish")


def interact(phone, args):
    print("Commands: look, act <one action>, rebuild <fingerprint>, stop")
    while True:
        print("phone>", flush=True)
        if not select.select([sys.stdin], [], [], 360)[0]:
            return
        line = sys.stdin.readline().strip()
        if not line or line == "stop":
            return
        command, _, value = line.partition(" ")
        try:
            if command == "act" and value:
                tool(phone, "ui_act", steps=[value])
            elif command == "rebuild" and value:
                updated = source(args)
                if fingerprint(updated[1]) != value:
                    print("Run check and review the new manifest first")
                    continue
                build(phone, args, updated)
            elif line != "look":
                print("Unknown command")
                continue
            time.sleep(0.7)
            look(phone, args.output)
        except (RuntimeError, ValueError, TimeoutError) as error:
            print(error)


def start(args, bundle):
    label = "codex-ios-" + args.app
    if api("GET", f"sessions?state=live&label={label}")["sessions"]:
        raise RuntimeError("This profile already has a live phone. Check the dashboard.")
    if transport.credits() < 60:
        raise RuntimeError("No spendable minute available")
    limits = dict(max_duration_seconds=2700, idle_timeout_seconds=600,
                  spend_cap_microunits=str(args.cents * 10000))
    result = api("POST", "sessions", dict(label=label, device="iphone", limits=limits))
    session = result["session"]
    phone = "sessions/" + session["id"]
    try:
        print("https://nomac.app/dash/simulators/" + session["id"], flush=True)
        deadline = time.monotonic() + 350
        while session["state"] != "ready":
            if time.monotonic() >= deadline or session["state"] in ("stopping", "failed", "stopped"):
                raise RuntimeError("Phone unavailable")
            time.sleep(2)
            session = api("GET", phone)["session"]
        build(phone, args, bundle)
        look(phone, args.output)
        interact(phone, args)
    finally:
        session = api("DELETE", phone)["session"]
        for _ in range(16):
            if session["state"] in ("failed", "stopped") and session.get("cleanup_confirmed") is not False:
                print("Final state:", session["state"], "cleanup confirmed:", session.get("cleanup_confirmed"))
                print("Charge in USD microunits:", session.get("cost", {}).get("accrued_microunits"))
                transport.credits()
                break
            time.sleep(2)
            session = api("GET", phone)["session"]
        else:
            raise RuntimeError("Confirm shutdown in the NoMac dashboard before another rental")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "credits", "start"])
    parser.add_argument("--project")
    parser.add_argument("--scheme")
    parser.add_argument("--include", action="append", default=[])
    parser.add_argument("--reviewed")
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--list-files", action="store_true")
    parser.add_argument("--cents", type=int)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--storage-host", help="Exact approved NoMac upload hostname for large archives")
    args = parser.parse_args()
    if args.action == "credits":
        transport.credits()
        return
    if not args.project or not args.project.endswith(".xcodeproj") or not args.include:
        parser.error("Specify --project and at least one --include")
    if not args.scheme or "/" in args.scheme:
        parser.error("Specify a shared --scheme")
    args.app = hashlib.sha256((args.project + "/" + args.scheme).encode()).hexdigest()[:16]
    args.repo = args.repo.resolve()
    bundle = source(args, args.list_files)
    files, entries = bundle
    size = len(pack(files, entries, files))
    print(len(files), "files,", size, "bytes. Fingerprint:", fingerprint(entries))
    if args.action == "start" and args.reviewed != fingerprint(entries):
        parser.error("Review check --list-files first and pass --reviewed FINGERPRINT")
    if size > INLINE_MAX:
        print("Large upload requires an approved signed storage host.")
    if args.action == "check":
        return
    if not sys.stdin.isatty() or not args.output or args.cents is None or not 2 <= args.cents <= 100:
        parser.error("Use a PTY, --output DIRECTORY and an explicit --cents cap between 2 and 100")
    if size > INLINE_MAX and not args.storage_host:
        parser.error("Set --storage-host only after verifying the NoMac storage host and Cloud access")
    if args.storage_host and not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", args.storage_host):
        parser.error("Use a single exact lowercase DNS hostname")
    os.umask(0o077)
    args.output.mkdir(parents=True, exist_ok=False)
    args.output = args.output.resolve()
    if args.output.is_relative_to(args.repo):
        parser.error("Keep screenshots outside the repository")

    def terminate(*_):
        raise SystemExit(143)

    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, terminate)
    start(args, bundle)


if __name__ == "__main__":
    main()
