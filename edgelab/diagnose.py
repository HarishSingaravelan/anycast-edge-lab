"""Turns evidence into a cause and a place. It works from the bottom layer up, so that a
broken cable is not reported as a BGP problem. No commands are run here, so it can be tested
with recorded evidence."""

from dataclasses import dataclass
from ipaddress import ip_network


@dataclass(frozen=True)
class Finding:
    cause: str
    place: str
    evidence: str

    @property
    def runbook(self):
        return f"runbooks/{RUNBOOKS[self.cause]}.md"


RUNBOOKS = {
    "link_down": "link",
    "silent_link": "link",
    "packet_loss": "link",
    "mtu_mismatch": "link",
    "isis_down": "backbone",
    "admin_down": "bgp-session",
    "wrong_asn": "bgp-session",
    "prefix_limit": "bgp-session",
    "session_down": "bgp-session",
    "ibgp_down": "backbone",
    "export_filter": "not-announced",
    "dead_service": "service",
    "service_withdrawn": "service",
    "port_filter": "service",
    "hijack": "hijack",
    "unexplained": "unexplained",
}


def diagnose(m, seen):
    found = []
    for pop, e in m.edges.items():
        for l in e["backbone"] + e["transits"]:
            f = check_link(m, pop, l, seen["edges"][pop])
            if f:
                found.append(f)
        found += check_sessions(pop, e, seen["edges"][pop], found)
        found += check_service(pop, e, seen["edges"][pop])
    found += check_outside(m, seen)
    found += check_ports(m, seen, found)
    if not found:
        found += check_users(m, seen)
    unique = {}  # a backbone link is seen from both ends
    for f in found:
        unique.setdefault((f.cause, f.place), f)
    return list(unique.values())


def link_name(m, pop, peer):
    if peer in m.edges:
        order = list(m.edges)
        return "-".join(sorted((pop, peer), key=order.index))
    return f"{pop}-{peer}"


def check_link(m, pop, link, e):
    """Layers 1 to 3 of one link: is it up, does it lose packets, do full-size ones fit?"""
    peer, port = link["peer"], e["links"].get(link["ifname"], {"up": False})
    place = link_name(m, pop, peer)
    loss, big = e["loss"][peer], e["big_loss"][peer]
    if not port["up"]:
        return Finding("link_down", place, f"{pop} {link['ifname']} is missing or has no carrier")
    if loss == 100:
        return Finding("silent_link", place, "the port is up but the far end never answers")
    if loss >= 3:
        return Finding("packet_loss", place, f"{loss}% of 100 pings lost")
    if big == 100:
        return Finding("mtu_mismatch", place, "small pings pass and every 1500-byte one is lost")
    if peer in m.edges and link["ifname"] not in e["isis"]:
        return Finding("isis_down", place, "the link is fine, but IS-IS has no neighbour on it")
    return None


def check_sessions(pop, e, seen, found):
    broken = {f.place for f in found}
    for t in e["transits"]:
        n = seen["bgp"].get(t["peer_ip"])
        place = f"{pop}-{t['peer']}"
        if n is None or n["state"] == "Established" or place in broken:
            continue
        if n["limit_hit"]:
            # The transit sent too much, so the fault is theirs and not one link's.
            yield Finding("prefix_limit", t["peer"], f"{pop} closed the session: {n['last_error']}")
        elif n["admin_down"]:
            yield Finding("admin_down", place, "the session is shut down in our own config")
        elif "Bad Peer AS" in n["last_error"]:
            yield Finding("wrong_asn", place, f"the link is fine, but: {n['last_error']}")
        else:
            yield Finding("session_down", place, f"{n['state']}, last error: {n['last_error']}")
    for p in e["ibgp"]:
        n, place = seen["bgp"][p["ip"]], f"{pop} to {p['name']}"
        if n["state"] != "Established":
            yield Finding("ibgp_down", place, f"{n['state']}, last error: {n['last_error']}")
    up = [seen["bgp"].get(t["peer_ip"], {}) for t in e["transits"]]
    up = [n for n in up if n.get("state") == "Established"]
    if up and all(n["sent"] == 0 for n in up):
        yield Finding("export_filter", pop, "sessions are up, but no prefix is sent on any of them")


def check_service(pop, e, seen):
    if seen["service"]:
        return
    if seen["bgp"][e["server_ip"]]["accepted"]:
        yield Finding("dead_service", pop, "the server does not answer but still attracts traffic")
    else:
        yield Finding("service_withdrawn", pop, "the server is down and its route is withdrawn")


def check_outside(m, seen):
    ours = ip_network(m.inv["anycast"])
    for transit, view in seen["outside"].items():
        for r in view["routes"]:
            origin = int(r["path"].split()[-1])
            if origin != m.inv["asn"] and ip_network(r["prefix"]).subnet_of(ours):
                seen_at = f"{transit} has {r['prefix']} from AS{origin}"
                yield Finding("hijack", f"AS{origin}", seen_at)


def check_users(m, seen):
    """The last resort: users are failing and no rule knows why. Never call that healthy."""
    for name, c in seen["clients"].items():
        if not all(c["http"]) or c["ping_loss"] == 100:
            yield Finding("unexplained", name, "its users cannot reach us, and no rule says why")


def check_ports(m, seen, found):
    """Pings arrive and the server is fine, but web requests from outside are lost."""
    if any(f.cause == "hijack" for f in found):
        return
    for name, c in seen["clients"].items():
        pop = seen["outside"][name]["pop"]
        if pop and c["ping_loss"] == 0 and not any(c["http"]) and seen["edges"][pop]["service"]:
            yield Finding("port_filter", pop, f"{name}'s pings pass but its web requests do not")
