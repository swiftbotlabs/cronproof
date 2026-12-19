#!/usr/bin/env python3
"""Ask real cronie the differential run's questions, two ways (Linux only, needs bwrap, gcc, apt-get, dpkg).

    python3 tools/cronie/run.py setup WORK        # download cronie + libfaketime .debs from the Ubuntu archive, unpack
    python3 tools/cronie/run.py run WORK OUT.json  # then: python3 tools/compare_libs.py report RUN.json OUT.md

1. cronnext, the tool cronie ships to print when its jobs will next run. Same corpus and same question as the
   Python libraries: the next 6 runs after each start.
2. crond, the daemon itself, on a fake clock. For each zone and DST change, one crond runs the 12 schedules of the
   corpus from 6 hours before the change until 30 hours later, with libfaketime making its clock run 120 times
   faster than real time (so 30 hours take 15 minutes). tools/cronie/shim.c, preloaded next to libfaketime,
   writes down the fake time at which crond starts each job. This is the real daemon making its real DST decisions,
   with nothing changed but the clock. Its runs are compared with the oracle inside that window.

Both run inside bwrap with no network and nothing of this machine visible but /usr (read-only), the unpacked
packages (read-only) and one scratch folder per run, because they are third-party binaries.
"""

import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

UTC = timezone.utc
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import compare_libs as cl  # noqa: E402

PACKAGES = ["cronie", "libfaketime"]
# crond asks PAM before every job; inside the sandbox there is no user database to ask, so allow everything
PAM = "".join(f"{k} sufficient pam_permit.so\n" for k in ("auth", "account", "session", "password"))
RATE = 120                      # fake seconds per real second
WINDOW = timedelta(hours=float(os.environ.get("CRONIE_WINDOW_HOURS", 30)))  # from each start (6 h before the change)
BASE = ["bwrap", "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
        "--symlink", "usr/bin", "/bin", "--symlink", "usr/sbin", "/sbin", "--unshare-all", "--die-with-parent",
        "--clearenv", "--new-session"]


def setup(work):
    debs, root = os.path.join(work, "debs"), os.path.join(work, "root")
    os.makedirs(debs, exist_ok=True)
    subprocess.run(["apt-get", "download", *PACKAGES], cwd=debs, check=True)
    versions = {}
    for name in sorted(os.listdir(debs)):
        if name.endswith(".deb"):
            subprocess.run(["dpkg-deb", "-x", os.path.join(debs, name), root], check=True)
            pkg = subprocess.run(["dpkg-deb", "-f", os.path.join(debs, name), "Package", "Version"], check=True,
                                 capture_output=True, text=True).stdout.split("\n")
            versions[pkg[0].split(": ")[1]] = pkg[1].split(": ")[1]
    subprocess.run(["gcc", "-shared", "-fPIC", "-O2", "-Wall", "-o", os.path.join(root, "shim.so"),
                    os.path.join(HERE, "shim.c")], check=True)
    with open(os.path.join(work, "versions.json"), "w") as fh:
        json.dump(versions, fh)
    print("ready:", versions)


def _epoch(dt):
    return int(dt.timestamp())


def cronnext(work, expr, zone, start, horizon):
    scratch = os.path.join(work, "cronnext")
    os.makedirs(scratch, exist_ok=True)
    tab = os.path.join(scratch, f"{os.getpid()}.tab")
    with open(tab, "w") as fh:
        fh.write(f"{expr} J\n")
    cmd = BASE + ["--ro-bind", os.path.join(work, "root"), "/cr", "--ro-bind", tab, "/w/tab", "--setenv", "TZ", zone,
                  "/cr/usr/bin/cronnext", "-s", "-f", "-t", str(_epoch(start)), "-q", str(_epoch(horizon)), "/w/tab"]
    out = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=60).stdout
    runs = sorted({int(line.split(":")[1]) for line in out.splitlines() if line.strip().startswith("next:")})
    return [datetime.fromtimestamp(t, UTC) for t in runs if t > _epoch(start)][:cl.N]


def crond(work, group, zone, start):
    """Run the real daemon over [start, start + WINDOW) on a fake clock; return {schedule: [fire instants]}."""
    d = os.path.join(work, "crond", group)
    shutil.rmtree(d, ignore_errors=True)
    for sub in ("etc/cron.d", "spool", "out"):
        os.makedirs(os.path.join(d, sub))
    files = {"etc/passwd": "root:x:0:0:root:/root:/bin/sh\n", "etc/group": "root:x:0:\n",
             "etc/nsswitch.conf": "passwd: files\ngroup: files\nshadow: files\n", "etc/crontab": "",
             "etc/pam.d/crond": PAM, "etc/pam.d/other": PAM,
             "spool/root": "".join(f"{e} : J{i}\n" for i, e in enumerate(cl.SCHEDULES))}
    for rel, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
        with open(os.path.join(d, rel), "w") as fh:
            fh.write(text)
    os.chmod(os.path.join(d, "spool/root"), 0o600)
    fake0 = start + timedelta(seconds=30)  # half a minute in, so a fire time never sits on a minute boundary
    cmd = BASE + ["--ro-bind", os.path.join(work, "root"), "/cr", "--bind", os.path.join(d, "etc"), "/etc",
                  "--bind", os.path.join(d, "spool"), "/var/spool/cron/crontabs", "--bind", os.path.join(d, "out"),
                  "/out", "--tmpfs", "/run", "--tmpfs", "/tmp", "--tmpfs", "/root", "--proc", "/proc", "--dev", "/dev",
                  "--uid", "0", "--gid", "0", "--setenv", "TZ", zone,
                  "--setenv", "LD_PRELOAD", "/cr/shim.so:/cr/usr/lib/x86_64-linux-gnu/faketime/libfaketime.so.1",
                  # libfaketime reads an "@" start time as a wall time in the zone of TZ
                  "--setenv", "FAKETIME", "@" + fake0.astimezone(ZoneInfo(zone)).strftime("%Y-%m-%d %H:%M:%S")
                  + f" x{RATE}",
                  "--setenv", "FAKETIME_DONT_RESET", "1", "--setenv", "CRONIE_FIRES", "/out/fires",
                  "/cr/usr/sbin/crond", "-n", "-p"]
    real = WINDOW.total_seconds() / RATE + 5
    proc = subprocess.Popen(cmd + (["-x", "sch,proc"] if os.environ.get("CRONIE_DEBUG") else []), stdout=None if os.environ.get("CRONIE_DEBUG") else subprocess.DEVNULL, stderr=subprocess.STDOUT)
    time.sleep(real)
    proc.terminate()
    proc.wait(timeout=10)
    fires = {e: [] for e in cl.SCHEDULES}
    late = 0
    with open(os.path.join(d, "out", "fires")) as fh:
        for line in fh:
            t, _, label = line.split()
            t = int(t)
            if t % 60 >= 20:  # crond starts jobs within a few seconds of the minute; later means it fell behind
                late += 1
            fires[cl.SCHEDULES[int(label[1:])]].append(datetime.fromtimestamp(t - t % 60, UTC).isoformat())
    return fires, late


def run(work, out_path, jobs=4):
    cl._paths(None)
    from cronproof import Cron
    from oracle import fires_between
    with open(os.path.join(work, "versions.json")) as fh:
        versions = json.load(fh)
    cases = cl.corpus()
    groups = sorted({(c["zone"], c["start"]) for c in cases})
    print(f"crond: {len(groups)} windows of {WINDOW} at x{RATE}, {jobs} at a time, "
          f"about {len(groups) / jobs * WINDOW.total_seconds() / RATE / 60:.0f} minutes")
    with ThreadPoolExecutor(jobs) as pool:
        daemon = dict(zip(groups, pool.map(
            lambda g: crond(work, f"{g[0].replace('/', '_')}_{g[1][:13]}", g[0], datetime.fromisoformat(g[1])),
            groups)))
    results = []
    for case in cases:
        start = datetime.fromisoformat(case["start"])
        ref = Cron(case["expr"], tz=case["zone"])
        horizon = ref.take(start, cl.N + 2)[-1].astimezone(UTC) + timedelta(minutes=1)
        end = start + WINDOW - timedelta(minutes=10)  # leave out the last minutes, where crond may be stopping
        fires, late = daemon[(case["zone"], case["start"])]
        got_window = [t for t in fires[case["expr"]] if datetime.fromisoformat(t) < end]
        row = dict(case, cronnext=[t.isoformat() for t in cronnext(work, case["expr"], case["zone"], start, horizon)],
                   crond={"window_end": end.isoformat(), "utc": got_window, "late_fires": late},
                   window_truth={f"{g}/{o}": [t.isoformat() for t in fires_between(ref.fields, ref.tz, start, end, g, o)]
                                 for g, o in cl.POLICIES})
        results.append(row)
    with open(out_path, "w") as fh:
        json.dump({"versions": versions, "rate": RATE, "window_hours": WINDOW.total_seconds() / 3600,
                   "results": results}, fh, indent=1)
    print(f"{len(results)} cases -> {out_path}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["setup"] and len(a) == 2:
        setup(a[1])
    elif a[:1] == ["run"] and len(a) >= 3:
        run(a[1], a[2], int(a[3]) if len(a) > 3 else 4)
    else:
        sys.exit(__doc__)
