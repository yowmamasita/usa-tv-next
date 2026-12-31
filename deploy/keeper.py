#!/usr/bin/env python3
"""Watches and repairs the daily refresh (deploy/daily.sh). Standard library only.

    keeper.py status              what the job is doing, last outcome, age of the published data
    keeper.py check               one pass, from usatv-keeper.timer: repair what is safe, tell Ben
    keeper.py fix                 the same pass on request, ignoring the once-a-day alert limit
    keeper.py gate                refuse a refresh that lost too much against what is published
    keeper.py resolver [--restart] [--conf FILE]   does the resolver answer names it has not cached?
    keeper.py mark STATUS STEP [CODE]              used by daily.sh

This script does all the acting, from a fixed list with a daily limit. The text-only Hermes profile
`usatv` only turns the facts into a message: the job log holds names from public playlists written
by strangers, so nothing that reads it may have a shell. Alerts go out without the model as well.
"""
import argparse
import contextlib
import fcntl
import json
import os
import random
import re
import socket
import struct
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOME = Path.home()
STATE = Path(os.environ.get("USATV_STATE", HOME / ".local/state/usatv"))
LOG = HOME / "log/usatv-daily.log"
LOCK = "/tmp/usatv-daily.lock"
UNIT = "usatv-daily.service"
HERMES = HOME / ".hermes/hermes-agent"
RESOLVER_HOST = "ben@zen"

STALE_HOURS = 30  # a daily job plus its longest run
REMIND_HOURS = 24
LIMITS = {"restart_resolver": 3, "rerun": 1, "push": 2}  # per day
RETRY_HOURS = 1  # between two tries of the same repair
# A rerun gives the same answer when the code or the data is the problem.
NO_RERUN = {"tests", "gate", "commit"}
# Share of the published data that must survive. A normal day keeps 97% of channels and gains or loses a few
# percent of the streams.
KEEP_CHANNELS, KEEP_STREAMS = 0.85, 0.70


def now():
    return time.time()


def load(name, default):
    try:
        return json.loads((STATE / name).read_text())
    except (OSError, ValueError):
        return default


def save(name, data):
    STATE.mkdir(parents=True, exist_ok=True)
    tmp = STATE / f".{name}.tmp"
    tmp.write_text(json.dumps(data, indent=1))
    tmp.replace(STATE / name)


def run(*cmd, timeout=60, env=None):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=REPO,
                              stdin=subprocess.DEVNULL, env={**os.environ, **(env or {})})
    except (subprocess.TimeoutExpired, OSError) as e:
        return subprocess.CompletedProcess(cmd, 124, "", str(e))


# ---------- the resolver ----------

def nameserver(conf):
    for line in Path(conf).read_text().splitlines():
        if line.startswith("nameserver"):
            return line.split()[1]
    raise SystemExit(f"no nameserver in {conf}")


def answers(server, name, timeout=3.0, port=53):
    """True when server gives a real answer (NXDOMAIN counts) for name over UDP."""
    qid = random.randrange(65536)
    labels = b"".join(bytes([len(p)]) + p.encode() for p in name.split("."))
    packet = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0) + labels + b"\0\0\1\0\1"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        try:
            s.sendto(packet, (server, port))
            data = s.recv(4096)
        except OSError:
            return False
    return len(data) > 3 and data[:2] == packet[:2] and data[3] & 15 in (0, 3)


def resolver_ok(server, tries=10, port=53):
    """Random names, because a jammed unbound still answers from its cache."""
    good = 0
    for i in range(tries):
        good += answers(server, f"usatv-{random.getrandbits(64):x}.com", port=port)
        if good + tries - i - 1 < tries * 0.8:
            return False
    return True


def restart_resolver():
    r = run("ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", RESOLVER_HOST,
            "sudo -n systemctl restart unbound", timeout=60)
    time.sleep(3)
    return r.returncode == 0


def cmd_resolver(args):
    server = nameserver(args.conf)
    if args.restart and not restart_resolver():
        print("could not restart unbound; checking it as it is")
    for attempt in range(3):
        if resolver_ok(server):
            print(f"resolver {server} answers")
            return 0
        time.sleep(5)
    print(f"resolver {server} does not answer uncached names")
    return 1


# ---------- the size gate ----------

def count(docs):
    channels = streams = named = 0
    for doc in docs:
        urls = [s["url"] for s in doc["streams"]]
        channels += bool(urls)
        streams += len(urls)
        named += sum(not re.fullmatch(r"[\d.]+", urllib.parse.urlparse(u).hostname or "") for u in urls)
    return {"channels": channels, "streams": streams, "named_hosts": named}


def count_tree():
    return count(json.loads(p.read_text()) for p in sorted((REPO / "stream/tv").glob("*.json")))


def count_commit(ref):
    r = subprocess.run(["git", "archive", ref, "stream/tv"], capture_output=True, cwd=REPO, check=True)
    import io
    import tarfile
    with tarfile.open(fileobj=io.BytesIO(r.stdout)) as tar:
        return count(json.load(tar.extractfile(m)) for m in tar if m.name.endswith(".json"))


def gate_problems(old, new):
    out = []
    for key, keep in (("channels", KEEP_CHANNELS), ("streams", KEEP_STREAMS), ("named_hosts", KEEP_STREAMS)):
        if new[key] < old[key] * keep:
            out.append(f"{key} fell from {old[key]} to {new[key]}")
    return out


def cmd_gate(args):
    old, new = count_commit("origin/main"), count_tree()  # HEAD can hold an unpublished refresh
    print(f"published {old}\nrefreshed {new}")
    problems = gate_problems(old, new)
    if problems and os.environ.get("USATV_FORCE_PUBLISH") == "1":
        print("forced: " + "; ".join(problems))
        return 0
    if problems:
        print("refusing to publish: " + "; ".join(problems))
    return bool(problems)


# ---------- what is going on ----------

def cmd_mark(args):
    last = load("last.json", {})
    if args.status == "running" and args.step == "pull":  # the first step of a run
        last = {"started": now()}
    last.update(status=args.status, step=args.step, at=now())
    if args.status == "failed":
        last["code"] = args.code
    if args.status == "ok" and args.step == "push":
        save("published.json", {"at": now()})
    save("last.json", last)
    return 0


@contextlib.contextmanager
def job_lock():
    """True while we hold the daily job's lock, False when a run has it."""
    with open(LOCK, "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield True
        except BlockingIOError:
            yield False


def log_errors(step):
    """The end of the failed step's log, without URLs. Probe output names strangers' channels, so
    for those steps only the final exception line is kept."""
    try:
        with open(LOG, "rb") as f:
            f.seek(max(0, LOG.stat().st_size - 200_000))
            text = f.read().decode(errors="replace")
    except OSError:
        return []
    text = text.rsplit("\n== ", 1)[-1]
    lines = [line.strip() for line in text.splitlines()[1:] if line.strip()]
    if step in ("prune", "harvest+inject"):
        lines = [line for line in lines if re.match(r"(Error: |[\w.]*(Error|Exception)\b)", line)]
    elif step == "tests":
        lines = [line for line in lines if re.match(r"(FAIL|ERROR|FAILED|Ran|\w*Error)\b", line)]
    return [re.sub(r"\S+://\S+", "<url>", line)[:200] for line in lines[-8:]]


def facts(conf="deploy/resolv-kids.conf"):
    fetch = run("git", "fetch", "-q", "origin", "main")
    refreshed = run("git", "log", "-1", "--format=%ct", "--grep=^feat: daily refresh", "origin/main").stdout.strip()
    published = max(float(refreshed or 0), load("published.json", {}).get("at", 0))
    with job_lock() as idle:  # read under the lock, or a run that just started looks killed
        last, running = load("last.json", {}), not idle
    if last.get("status") == "running" and not running:
        last = {**last, "status": "failed", "code": "killed"}
    return {
        "running": running,
        "last": last,
        "published_hours_ago": round((now() - published) / 3600, 1),
        "unpushed_commits": int(run("git", "rev-list", "--count", "origin/main..HEAD").stdout.strip() or 0),
        "github_reachable": fetch.returncode == 0,
        "resolver_ok": resolver_ok(nameserver(REPO / conf)),
        "timer": run("systemctl", "--user", "is-active", "usatv-daily.timer").stdout.strip() or "unknown",
        "disk_free_gb": round(os.statvfs(REPO).f_bavail * os.statvfs(REPO).f_frsize / 1e9),
        "errors": log_errors(last.get("step")) if last.get("status") == "failed" else [],
    }


def problem(f):
    """Name of what is wrong, or "" when nothing needs doing."""
    last = f["last"]
    if f["running"]:
        # TimeoutStartSec ends a hung run, so being stale here means the limit is not working.
        return "running but nothing published" if f["published_hours_ago"] > STALE_HOURS + 6 else ""
    if last.get("status") == "failed":
        return f"failed at {last.get('step')}"
    if f["published_hours_ago"] > STALE_HOURS:
        return "nothing published"
    if f["timer"] != "active":
        return "the daily timer is off"
    return ""


def plan(f, what):
    """Repairs worth trying, in order."""
    if not what or f["running"]:
        return []
    step = f["last"].get("step") if f["last"].get("status") == "failed" else None
    if step == "push" and f["unpushed_commits"] and str(f["last"].get("code")) != "3":
        return ["push"]  # git does not use the resolver
    steps = [] if f["resolver_ok"] else ["restart_resolver"]
    if step not in NO_RERUN and what != "the daily timer is off":
        steps.append("rerun")
    return steps


def act(name):
    """(worked, what happened)"""
    if name == "restart_resolver":
        with job_lock() as idle:
            if not idle:
                return False, "left the resolver alone because a run had just started"
            restart_resolver()
        ok = resolver_ok(nameserver(REPO / "deploy/resolv-kids.conf"))
        return ok, "restarted unbound on zen, " + ("it answers again" if ok else "it still does not answer")
    if name == "push":
        r = run("flock", "-n", "-E", "75", LOCK, "deploy/daily.sh", timeout=300, env={"PUSH_ONLY": "1"})
        return r.returncode == 0, "pushed the finished refresh" if r.returncode == 0 else "pushing the finished refresh failed again"
    r = run("systemctl", "--user", "start", "--no-block", UNIT)
    return r.returncode == 0, "started a new run, it takes 2 to 3 hours" if r.returncode == 0 else "could not start a new run"


def repair(f, what, keeper):
    """Do what is due. Runs on every pass, so the limits here are what stops it repeating."""
    day = datetime.now().strftime("%F")
    used = keeper.setdefault("used", {})
    if used.get("day") != day:
        used.clear()
        used["day"] = day
    done = []
    for name in plan(f, what):
        if used.get(name, 0) >= LIMITS[name]:
            done.append(f"did not {name.replace('_', ' ')} again, today's limit is used up")
            break
        if now() - keeper.get("tried", {}).get(name, 0) < RETRY_HOURS * 3600:
            break
        used[name] = used.get(name, 0) + 1
        keeper.setdefault("tried", {})[name] = now()
        save("keeper.json", keeper)  # booked before acting
        ok, text = act(name)
        done.append(text)
        if not ok:
            break
    return done


# ---------- telling Ben ----------

def telegram(text):
    """DM through @sarmiento_bot (send only; its own gateway keeps polling)."""
    try:
        env = (HOME / ".hermes/.env").read_text()
        token = re.search(r"^TELEGRAM_BOT_TOKEN=(\S+)", env, re.M).group(1).strip("\"'")
        conf = (HOME / ".hermes/config.yaml").read_text()
        chat = re.search(r"^TELEGRAM_HOME_CHANNEL:\s*'?(-?\d+)", conf, re.M).group(1)
        body = urllib.parse.urlencode({"chat_id": chat, "text": text, "disable_web_page_preview": "true"}).encode()
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", body, timeout=20) as r:
            return json.load(r).get("ok", False)
    except Exception as e:  # never print it: the URL holds the token
        print(f"telegram failed: {type(e).__name__}")
        return False


def discord(text):
    try:
        hook = (HOME / ".platform-alerts-webhook").read_text().strip()
        req = urllib.request.Request(hook, json.dumps({"content": text[:1900]}).encode(),
                                     {"Content-Type": "application/json", "User-Agent": "usatv-keeper"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status < 300
    except Exception as e:
        print(f"discord failed: {type(e).__name__}")
        return False


def tell(text):
    sent = telegram(text)
    if not sent:
        sent = discord(text)
    print(("sent: " if sent else "NOT SENT: ") + text)
    return sent


def explain(f, what, done):
    """The Hermes profile's reading of the facts, or "" when it has none."""
    prompt = STATE / "prompt.txt"
    prompt.write_text("The daily refresh has a problem. Facts:\n<facts>\n"
                      + json.dumps({"problem": what, "facts_before_repair": f, "done_by_script_since": done}, indent=1)
                      + "\n</facts>\nAnswer with the JSON object.")
    r = subprocess.run([str(HERMES / "venv/bin/python"), "-m", "hermes_cli.main", "--profile", "usatv", "chat",
                        "-Q", "--max-turns", "1", "--source", "usatv", "--query-file", str(prompt)],
                       capture_output=True, text=True, timeout=300, cwd=HERMES, stdin=subprocess.DEVNULL)
    m = re.search(r"\{.*\}", r.stdout, re.S)
    out = json.loads(m.group(0))
    return f"{out['cause']}\n\nNext: {out['next']}"[:1500]


def message(f, what, done):
    head = f"⚠️ USA TV Next: {what}. Last published {f['published_hours_ago']:g} h ago."
    if done:
        head += "\nI " + ", then ".join(done) + "."
    try:
        why = explain(f, what, done)
    except Exception as e:
        print(f"no text from Hermes: {type(e).__name__}")
        why = "\n".join(f["errors"][-3:])
    return head + ("\n\n" + why if why else "") + "\n\nAsk me \"usatv status\" or \"fix usatv\"."


def cmd_check(args):
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / "keeper.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # the timer and "fix" must not both repair
        return check(args.now)


def check(asked):
    keeper = load("keeper.json", {})
    f = facts()
    what = problem(f)
    incident = keeper.get("incident")
    if not what:
        print("ok" + (", running" if f["running"] else ""))
        if incident and not f["running"] and \
                tell(f"✅ USA TV Next is updating again. Last published {f['published_hours_ago']:g} h ago."):
            keeper.pop("incident")
            save("keeper.json", keeper)
        return 0
    key = f"{what} {f['last'].get('started')}"
    done = repair(f, what, keeper)
    if asked or not incident or incident["key"] != key or now() - incident["told"] > REMIND_HOURS * 3600:
        # Not delivered: keep the old state, so the next pass tries again.
        if tell(message(f, what, done)):
            keeper["incident"] = {"key": key, "told": now()}
    save("keeper.json", keeper)
    return 0


def cmd_status(args):
    f = facts()
    for name in ("started", "at"):
        if name in f["last"]:
            f["last"][name] = datetime.fromtimestamp(f["last"][name]).strftime("%F %H:%M")
    print(json.dumps({"problem": problem(f) or "none", **f}, indent=1))
    return 0


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("check").set_defaults(fn=cmd_check, now=False)
    sub.add_parser("fix").set_defaults(fn=cmd_check, now=True)
    sub.add_parser("gate").set_defaults(fn=cmd_gate)
    r = sub.add_parser("resolver")
    r.add_argument("--restart", action="store_true")
    r.add_argument("--conf", default="deploy/resolv-kids.conf")
    r.set_defaults(fn=cmd_resolver)
    m = sub.add_parser("mark")
    m.add_argument("status", choices=["running", "ok", "failed"])
    m.add_argument("step")
    m.add_argument("code", nargs="?")
    m.set_defaults(fn=cmd_mark)
    args = p.parse_args()
    sys.exit(args.fn(args))


if __name__ == "__main__":
    main()
