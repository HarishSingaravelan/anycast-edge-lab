"""Experiments. Each one returns plain numbers, which the command line saves in results/."""

import json
import random
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from . import faults, lab, model, ops

PROBE = (model.ROOT / "edgelab" / "probe.py").read_text(encoding="utf-8")


def summarize(sent_at, answered):
    """The outage runs from the first request lost to the next one answered."""
    ok, longest, start = set(answered), 0.0, None
    for i, t in enumerate(sent_at):
        if i in ok:
            start = None
        else:
            start = t if start is None else start
            end = sent_at[i + 1] if i + 1 < len(sent_at) else t
            longest = max(longest, end - start)
    return {
        "sent": len(sent_at),
        "lost": len(sent_at) - len(ok),
        "outage_ms": round(longest * 1000),
        "recovered": start is None,
    }


def probe(m, client, seconds):
    command = f"python3 - {m.inv['service_ip']} {seconds}"
    out = lab.run(f"{client}-client", command, timeout=seconds + 30, stdin=PROBE)
    return summarize(**json.loads(out))


def reconfigure(m):
    """Bring every edge and transit to the config that m describes."""
    todo = [(k, n) for k, n in model.routers(m) if k in ("edge", "transit")]
    lab.parallel(lambda x: lab.apply_config(x[1]["name"], model.config(m, *x, lab.LAB)), todo)


def home_links(m):
    return [f"{t['home']}-{name}" for name, t in m.inv["transits"].items()]


def failover(m, fault, rounds, seconds):
    """Break every client's main link at the same moment. Each has a different backup, so the
    three clients are three separate trials."""
    _, cause, undo = faults.FAULTS[fault]
    trials = []
    for _ in range(rounds):
        ops.wait_healthy(m)
        with ThreadPoolExecutor(3) as pool:
            running = [pool.submit(probe, m, c, seconds) for c in m.transits]
            time.sleep(1.5)
            lab.parallel(lambda place: cause(m, place), home_links(m))
            trials += [r.result() for r in running]
        lab.parallel(lambda place: undo(m, place), home_links(m))
    return trials


def leaving(m, pop, graceful):
    """What the home client of a PoP notices when the PoP is taken out of service."""
    ops.wait_healthy(m)
    client = next(n for n, t in m.inv["transits"].items() if t["home"] == pop)
    edge = m.edges[pop]
    with ThreadPoolExecutor(2) as pool:
        probes = pool.submit(probe, m, client, 10)
        long_download = pool.submit(
            subprocess.run,
            ["docker", "exec", f"clab-edge{lab.LAB}-{client}-client"]
            + ["curl", "-s", "-o", "/dev/null", "-m", "25", f"http://{m.inv['service_ip']}/slow"],
        )
        time.sleep(1.5)
        if graceful:
            ops.set_drained(m, pop, True)
        else:
            stop = [f"neighbor {t['peer_ip']} shutdown" for t in edge["transits"]]
            lab.configure(edge["name"], f"router bgp {m.inv['asn']}", *stop)
        result = probes.result()
        moved_to = ops.serving(m)[client]
        result |= {"pop": pop, "moved_to": moved_to}
        result["long_download_survived"] = long_download.result().returncode == 0
    faults.restore_config(m, pop)
    return result


def hijack(m):
    """How many of the three clients reach the rogue network, by whether transits check RPKI."""
    out = {}
    for rov in (False, True):
        changed = model.load(transit_rov=rov)
        reconfigure(changed)
        ops.wait_healthy(changed)
        faults.hijack(changed)
        time.sleep(5)
        out["transits check RPKI" if rov else "transits do not check"] = ops.serving(changed)
        faults.hijack(changed, no="no ")
    reconfigure(m)
    ops.wait_healthy(m)
    return out


def silent_without_bfd(m):
    changed = model.load(bfd=False)
    reconfigure(changed)
    trials = failover(changed, "silent_link", 2, 40)
    reconfigure(m)
    ops.wait_healthy(m)
    return trials


EXPERIMENTS = {
    "link_down": lambda m: failover(m, "link_down", 3, 5),
    "silent_with_bfd": lambda m: failover(m, "silent_link", 3, 6),
    "silent_without_bfd": silent_without_bfd,
    "drain": lambda m: [leaving(m, p, True) for p in m.edges],
    "shutdown": lambda m: [leaving(m, p, False) for p in m.edges],
    "hijack": hijack,
}


def jobs(m, rng, rounds, hard):
    """The faults to cause, as lists of (label, cause, place, how to break, how to undo)."""
    out = []

    def one(label, cause, places, act, undo):
        return (label, cause, rng.choice(places(m)), act, undo)

    for _ in range(rounds):
        if not hard:
            out += [[one(n, n, *f)] for n, f in faults.FAULTS.items()] + [[]]
            continue
        out += [[one(n, *f)] for n, f in faults.HARD.items()]
        while len(out) % 7:  # and four pairs of ordinary faults
            pair = [one(n, n, *faults.FAULTS[n]) for n in rng.sample(list(faults.FAULTS), 2)]
            if pair[0][2] != pair[1][2]:
                out.append(pair)
    rng.shuffle(out)
    return out


def evaluate(m, rounds, seed, hard=False):
    """Cause faults in random order and places, and score the diagnosis of each."""
    trials = []
    for job in jobs(m, random.Random(seed), rounds, hard):
        ops.wait_healthy(m)
        for _, _, place, act, _ in job:
            act(m, place)
        time.sleep(8)
        began = time.monotonic()
        found = ops.findings(m)
        took = time.monotonic() - began
        for _, _, place, _, undo in reversed(job):
            undo(m, place)
        truth = {(cause, place) for _, cause, place, _, _ in job}
        got = {(f.cause, f.place) for f in found}
        trials.append(
            {
                "fault": " + ".join(label for label, *_ in job) or "none",
                "truth": sorted(f"{c} at {p}" for c, p in truth),
                "found": [f"{f.cause} at {f.place}" for f in found],
                "missed": len(truth - got),
                "extra": len(got - truth),
                "seconds": round(took, 1),
            }
        )
        print("ok   " if got == truth else "WRONG", trials[-1], flush=True)
    return trials
