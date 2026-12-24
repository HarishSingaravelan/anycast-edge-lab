"""Safe operations on a PoP."""

from . import collect, lab
from .diagnose import diagnose


def findings(m):
    return diagnose(m, collect.evidence(m))


def wait_healthy(m, seconds=60):
    return lab.wait_for(lambda: not findings(m), seconds, "the network to be healthy")


def set_drained(m, pop, drained):
    """Tag, or stop tagging, what this PoP announces with GRACEFUL_SHUTDOWN (RFC 8326).

    Transits then prefer every other path, while this one keeps working until they have moved.
    Only this tag is changed, so a drain never pushes some other pending config change."""
    e = m.edges[pop]
    lines = []
    for t in e["transits"]:
        tag = f"set community {m.inv['asn']}:{e['tag']}" + (" graceful-shutdown" if drained else "")
        lines += [f"route-map TO-{t['peer'].upper()} permit 10", tag, "exit"]
    lab.configure(e["name"], *lines)


def serving(m):
    """Which PoP answers each client now."""
    answers = lab.parallel(lambda t: (t, collect.http(f"{t}-client", m.inv["service_ip"])), m.transits)
    return dict(answers)


def blockers(m, pop):
    """Reasons not to take this PoP out. The others must be able to carry everything."""
    seen = collect.evidence(m)
    out = [f"{p} is already drained" for p, e in seen["edges"].items() if e["drained"] and p != pop]
    for f in diagnose(m, seen):
        if pop not in f.place.replace("-", " ").split():
            out.append(f"{f.cause} at {f.place}: {f.evidence}")
    return out


def drain(m, pop, force=False):
    problems = blockers(m, pop)
    if problems and not force:
        raise SystemExit(f"refusing to drain {pop}:\n  " + "\n  ".join(problems))
    set_drained(m, pop, True)
    return lab.wait_for(
        lambda: all(s and s != pop for s in serving(m).values()), 30, f"clients to leave {pop}"
    )


def undrain(m, pop):
    set_drained(m, pop, False)
    homes = [t for t, x in m.inv["transits"].items() if x["home"] == pop]
    return lab.wait_for(
        lambda: all(serving(m)[t] == pop for t in homes), 30, f"clients to come back to {pop}"
    )


def handover(m, now):
    """A shift handover note, built only from evidence."""
    seen = collect.evidence(m)
    problems = diagnose(m, seen)
    lines = [f"# Handover, {now:%Y-%m-%d %H:%M} UTC", "", "## Open problems", ""]
    for f in problems:
        lines.append(f"- **{f.cause}** at **{f.place}**: {f.evidence}. See {f.runbook}.")
    if not problems:
        lines.append("None found.")
    lines += [
        "",
        "## PoPs",
        "",
        "| PoP | State | Transit sessions up | Clients served now |",
        "|---|---|---|---|",
    ]
    for pop, e in m.edges.items():
        s = seen["edges"][pop]
        up = [t["peer"] for t in e["transits"] if s["bgp"][t["peer_ip"]]["state"] == "Established"]
        users = [t for t, c in seen["clients"].items() if pop in c["http"]]
        state = "**drained**" if s["drained"] else "in service"
        lines.append(f"| {pop} | {state} | {', '.join(up) or 'none'} | {', '.join(users) or 'none'} |")
    lines += [
        "",
        "## For the next person",
        "",
        "- Work in progress:",
        "- Waiting for a reply from:",
        "- Watch out for:",
    ]
    return "\n".join(lines)
