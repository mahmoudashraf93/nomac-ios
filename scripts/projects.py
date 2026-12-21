"""Offline project selection. Only reviewed iOS inputs enter the simulator sync."""
from pathlib import Path
import hashlib
import io
import json
import os
import re
import subprocess
import tarfile


SKIP = {".git", ".DS_Store", ".swiftpm", "build", ".build", "DerivedData", "xcuserdata", "Pods"}
BLOCK = {".p8", ".p12", ".pfx", ".pem", ".key", ".jks", ".mobileprovision", ".keystore",
         ".provisionprofile", ".sqlite", ".sqlite3", ".db", ".ipa", ".xcarchive"}
SENSITIVE = re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:sk-(?:proj-)?|nmk_|sb_secret_)[A-Za-z0-9_-]{22,}|\x22type\x22\s*:\s*\x22service_account\x22")
INLINE_MAX = 8 * 1024 * 1024


def source(args, list_files=False):
    root = args.repo
    project = Path(args.project)
    includes = [args.project, *args.include]
    for item in includes:
        path = Path(item)
        if path.is_absolute() or '..' in path.parts or not path.parts:
            raise ValueError("List specific relative paths, not the entire checkout")
    paths = subprocess.check_output(["git", "--literal-pathspecs", "ls-files", "-z", "--", *includes], cwd=root)
    files, entries = {}, []
    for name in sorted(set(os.fsdecode(paths).split("\0")) - {""}):
        path = root / name
        if SKIP.intersection(Path(name).parts) or name.endswith(".xcuserstate"):
            continue
        if path.resolve() != path or not path.resolve().is_relative_to(root):
            raise ValueError(f"Unsafe path: {name}")
        if not path.exists():
            raise ValueError("Missing tracked file")
        lower = path.name.lower()
        if (not path.is_file() or path.suffix.lower() in BLOCK
                or lower.startswith((".env", "id_rsa", "id_ed25519", ".netrc", "credentials", "secrets."))
                or (lower.startswith("googleservice-info"))):
            raise ValueError(f"Review excluded file before upload: {name}")
        data = path.read_bytes()
        if SENSITIVE.search(data) or data.startswith(b"version https://git-lfs.github.com/spec/v1"):
            raise ValueError(f"Review possible secret or unavailable LFS file: {name}")
        files[name] = data
        st = path.stat()
        entries.append(dict(path=name, size=len(data), mtime_ms=st.st_mtime_ns // 1000000,
                            sha256=hashlib.sha256(data).hexdigest(),
                            kind="executable" if st.st_mode & 0o111 else "file"))
        if list_files:
            print(name)
    required = {str(project / "project.pbxproj"), str(project / "xcshareddata" / "xcschemes" / (args.scheme + ".xcscheme"))}
    if required - files.keys():
        raise ValueError(f"Missing project files: {sorted(required - files.keys())}")
    return files, entries


def fingerprint(entries):
    return hashlib.sha256(json.dumps(entries, sort_keys=True).encode()).hexdigest()


def pack(files, entries, missing):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=4) as archive:
        for entry in entries:
            name = entry["path"]
            if name in missing:
                info = tarfile.TarInfo(name)
                info.size = entry["size"]
                info.mode = 0o755 if entry["kind"] == "executable" else 0o644
                info.mtime = entry["mtime_ms"] / 1000
                archive.addfile(info, io.BytesIO(files[name]))
    return buf.getvalue()


def pages(entries):
    result, size = [[]], 0
    for entry in entries:
        length = len(json.dumps(entry).encode()) + 2
        if size + length > 190 * 1024 or len(result[-1]) >= 1000:
            result.append([])
            size = 0
        result[-1].append(entry)
        size += length
    if len(result) > 256:
        raise ValueError("Source exceeds the simulator manifest limit")
    return result
