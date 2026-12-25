#!/usr/bin/python3 -I
"""Root-owned entrypoint. SSH forced commands supply the service, never the caller."""
import fcntl
import gzip
import shutil
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

ROOT = Path("/srv/huetaste")
SHARED = ROOT / "shared"
STATE = ROOT / "releases"
BACKUPS = ROOT / "backups"
SITE = "https://huetaste.duckdns.org"
IMAGES = {"api": "ghcr.io/dothanhbao1805/huetaste-be", "web": "ghcr.io/dothanhbao1805/huetaste-fe"}


def run(*args, capture=False, **options):
    result = subprocess.run(args, check=True, text=True, capture_output=capture, **options)
    return result.stdout.strip() if capture else None


def dc(*args, **options):
    return run("docker", "compose", "--env-file", str(SHARED / "compose.env"),
               "--env-file", str(SHARED / "versions.env"), "-f", "compose.production.yml",
               *args, **options)


def write(path, text):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        f.write(text)
    os.replace(f.name, path)


def log(message):
    line = f"{datetime.now(timezone.utc).isoformat()} {message}"
    print(line, flush=True)
    with (ROOT / "logs/deploy.log").open("a") as f:
        print(line, file=f)


def backup(kind):
    folder = BACKUPS / kind
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = folder / (stamp + (".sql.gz" if kind == "mysql" else ".tar.gz"))
    tmp = path.with_suffix(".part")
    try:
        with tmp.open("xb") as output:
            if kind == "mysql":
                cmd = ["docker", "exec", dc("ps", "-q", "db", capture=True), "sh", "-c",
                       'MYSQL_PWD="$MYSQL_PASSWORD" mysqldump -u huetaste --single-transaction '
                       '--no-tablespaces --set-gtid-purged=OFF --default-character-set=utf8mb4 huetaste']
                with subprocess.Popen(cmd, stdout=subprocess.PIPE) as dump:
                    with gzip.GzipFile(fileobj=output, mode="wb") as compressed:
                        shutil.copyfileobj(dump.stdout, compressed)
                    if dump.wait():
                        raise RuntimeError("MySQL backup failed")
            else:
                dc("exec", "-T", "api", "tar", "-czf", "-", "-C", "/app/uploads", ".", stdout=output)
        run("gzip", "-t", str(tmp))
        tmp.rename(path)
    finally:
        tmp.unlink(missing_ok=True)
    log(f"backup {path.name}")
    for old in folder.glob("*.gz"):
        if time.time() - old.stat().st_mtime > 7 * 86400:
            old.unlink()


def fetch(path):
    return run("curl", "--fail", "--silent", "--show-error", "--max-time", "7",
               "--resolve", "huetaste.duckdns.org:443:127.0.0.1", SITE + path, capture=True)


def check(service):
    for _ in range(10):
        try:
            if service == "api":
                if json.loads(fetch("/health")).get("status") == "ok" and isinstance(
                        json.loads(fetch("/api/v1/danh-muc")), list):
                    return
            else:
                asset = re.search(r'src="(/assets/[^"]+\.js)"', fetch("/"))
                if asset and fetch(asset[1]):
                    return
        except (subprocess.CalledProcessError, ValueError, AttributeError):
            pass
        time.sleep(3)
    raise RuntimeError(f"{service} HTTPS check failed")


def revision():
    return dc("exec", "-T", "db", "sh", "-c",
              'MYSQL_PWD="$MYSQL_PASSWORD" mysql -N -u huetaste huetaste -e "SELECT version_num FROM alembic_version"',
              capture=True)


def pull(image, request):
    with tempfile.TemporaryDirectory(dir="/run") as tmp:
        run("docker", "--config", tmp, "login", "ghcr.io", "-u", request["actor"],
            "--password-stdin", input=request["token"])
        run("docker", "--config", tmp, "pull", image, timeout=300)


def replace(service, image):
    env = dict(os.environ, **{service.upper() + "_IMAGE": image})
    services = ("api", "worker-dich") if service == "api" else (service,)
    dc("up", "-d", "--no-deps", "--no-build", "--pull", "never", "--wait",
       "--wait-timeout", "100", *services, env=env)
    check(service)


def release(service, request):
    number = int(request["run"])
    state_file = STATE / f"{service}.json"
    state = json.loads(state_file.read_text())
    if number <= state["run"]:
        raise RuntimeError("Stale or repeated workflow. Dispatch a fresh run.")
    state["run"] = number
    write(state_file, json.dumps(state))
    current = state["history"][-1]
    if request["operation"] == "rollback":
        target = request["target"]
        candidates = [item for item in state["history"][:-1] if not target or item["sha"] == target]
        if not candidates:
            raise RuntimeError("No previous release matching this SHA")
        selected = candidates[-1]
    else:
        selected = {"sha": request["sha"], "image": IMAGES[service] + "@" + request["digest"]}
    image = selected["image"]
    log(f"{service} {request['operation']} {number} {image}")
    if image.startswith("ghcr.io/"):
        pull(image, request)
        sha = run("docker", "image", "inspect", "--format",
                  '{{index .Config.Labels "org.opencontainers.image.revision"}}', image, capture=True)
        if sha != selected["sha"]:
            raise RuntimeError("Revision label mismatch")
    if service == "api":
        before = revision()
        if before != current["schema"]:
            raise RuntimeError("Unexpected database revision; inspect before proceeding")
        if request["operation"] == "rollback":
            if selected["schema"] != before:
                raise RuntimeError("Rollback crosses a migration; manual review required")
        else:
            head = dc("run", "--rm", "-T", "--no-deps", "--pull", "never", "api", "alembic", "heads",
                      env=dict(os.environ, API_IMAGE=image), capture=True)
            if not re.fullmatch(r"\w+ \(head\)", head):
                raise RuntimeError("Expected a single Alembic head")
            selected["schema"] = head.split()[0]
            if selected["schema"] != before:
                backup("mysql")
                dc("run", "--rm", "-T", "--no-deps", "--pull", "never", "api",
                   "alembic", "upgrade", "head", env=dict(os.environ, API_IMAGE=image))
                if revision() != selected["schema"]:
                    raise RuntimeError("Migration verification failed")
    try:
        replace(service, image)
    except Exception:
        if service == "web" or revision() == current["schema"]:
            log(f"restoring {service} {current['image']}")
            replace(service, current["image"])
        else:
            log("Schema changed. Manual recovery required; database left untouched.")
        raise
    state["history"].append(selected)
    versions = SHARED / "versions.env"
    lines = versions.read_text().splitlines()
    key = service.upper() + "_IMAGE="
    write(versions, "\n".join([line for line in lines if not line.startswith(key)] + [key + image]) + "\n")
    write(state_file, json.dumps(state))
    log(f"healthy {service} {image}")
    for old in state["history"][:-3]:
        if old["image"].startswith("ghcr.io/") and old not in state["history"][-3:]:
            subprocess.run(["docker", "image", "rm", old["image"]], stderr=subprocess.DEVNULL)


def validate(req):
    if req["operation"] not in ("deploy", "rollback") or not re.fullmatch(r"[0-9]{1,20}", req["run"]):
        raise ValueError("Invalid operation")
    if not re.fullmatch(r"[a-zA-Z0-9_.\[\]-]{1,100}", req["actor"]):
        raise ValueError("Invalid actor")
    if req["operation"] == "deploy" and not (re.fullmatch(r"sha256:[0-9a-f]{64}", req["digest"])
                                             and re.fullmatch(r"[0-9a-f]{40}", req["sha"])):
        raise ValueError("Invalid digest or commit")


def main():
    os.umask(0o077)
    os.chdir(ROOT / "app/be")
    service = sys.argv[1]
    with (STATE / "deploy.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if service == "backup":
            backup("mysql")
            backup("uploads")
        elif service == "init":
            for name in IMAGES:
                path = STATE / f"{name}.json"
                if not path.exists():
                    check(name)
                    cid = dc("ps", "-q", name, capture=True)
                    image = run("docker", "inspect", "-f", "{{.Image}}", cid, capture=True)
                    tag = "huetaste-" + name + ":bootstrap"
                    run("docker", "tag", image, tag)
                    item = {"image": tag, "sha": "bootstrap"}
                    if name == "api":
                        item["schema"] = revision()
                    write(path, json.dumps({"run": 0, "history": [item]}))
        elif service in IMAGES:
            req = json.loads(sys.stdin.buffer.readline(32768))
            validate(req)
            release(service, req)
        else:
            raise ValueError("Unknown service")


if __name__ == "__main__":
    main()
