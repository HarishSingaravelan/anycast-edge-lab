"""Starts and stops the lab, and runs commands on its nodes."""

import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from . import model

LAB = int(os.environ.get("LAB", "1"))  # a second lab can run beside the first


def sh(*args, check=True, timeout=120, stdin=None):
    r = subprocess.run([str(a) for a in args], capture_output=True, text=True, timeout=timeout, input=stdin)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(map(str, args))}\n{r.stdout}{r.stderr}")
    return r.stdout


def run(node, command, check=True, timeout=60, stdin=None):
    flags = ["-i"] if stdin is not None else []
    name = f"clab-edge{LAB}-{node}"
    return sh("docker", "exec", *flags, name, "sh", "-c", command, check=check, timeout=timeout, stdin=stdin)


def start(node, command):
    """Run something in the background."""
    sh("docker", "exec", "-d", f"clab-edge{LAB}-{node}", "sh", "-c", command)


def show(node, command):
    """A router's `show ... json` output."""
    return json.loads(run(node, f"vtysh -c 'show {command} json'") or "{}")


def configure(node, *lines):
    args = " ".join(f"-c '{line}'" for line in ("configure terminal", *lines))
    run(node, f"vtysh {args}")


def apply_config(node, text):
    """Move a router to a new config. Only the lines that differ are touched."""
    run(node, "cat > /tmp/new.conf", stdin=text)
    for step in ("--test", "--reload"):
        command = f"python3 /usr/lib/frr/frr-reload.py {step} /tmp/new.conf"
        run(node, f"{command} >/tmp/log 2>&1 || {{ cat /tmp/log; exit 1; }}")


def parallel(fn, items):
    items = list(items)
    with ThreadPoolExecutor(max(1, min(12, len(items)))) as pool:
        return list(pool.map(fn, items))


def up(m):
    topology = model.write(m, LAB)
    sh("docker", "build", "-q", "-t", model.IMAGE, model.ROOT / "image", timeout=300)
    sh("containerlab", "deploy", "-t", topology, "--reconfigure", timeout=300)
    for pop in m.servers:
        start_service(m, pop)
    start("rogue", f"exec python3 /service.py web rogue {m.inv['service_ip']}")


def start_service(m, pop, health=True):
    for role in ("web", "health") if health else ("web",):
        start(f"{pop}-srv", f"exec python3 /service.py {role} {pop} {m.inv['service_ip']}")


def down():
    path = model.ROOT / "build" / str(LAB) / "lab.clab.yml"
    sh("containerlab", "destroy", "-t", path, "--cleanup", timeout=120)


def wait_for(test, seconds, what):
    """Poll until test() is true. Returns how long it took."""
    began = time.monotonic()
    while True:
        try:
            if test():
                return time.monotonic() - began
        except (RuntimeError, KeyError, json.JSONDecodeError):
            pass  # a router that is still starting
        if time.monotonic() - began > seconds:
            raise TimeoutError(f"gave up after {seconds} s waiting for {what}")
        time.sleep(0.5)
