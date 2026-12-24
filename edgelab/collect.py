"""Gathers evidence that a network operator could get: from our own routers and servers, from
test clients, and from the transits' public looking glasses. It never asks what was broken."""

import json
import re

from . import lab


def ping(node, target, size, count):
    """Percent lost. On a dead port ping can hang for a minute, so it is stopped after 3 seconds."""
    flags = f"-n -q -M do -s {size} -c {count} -i 0.01 -W 1"
    out = lab.run(node, f"timeout -s INT 3 ping {flags} {target} 2>&1", check=False)
    got = re.search(r"(\d+) received", out)
    return 100 - 100 * int(got[1]) // count if got else 100


def http(node, target):
    return lab.run(node, f"curl -s -m 2 http://{target}/", check=False).strip()


def neighbors(edge):
    out = {}
    for ip, n in lab.show(edge["name"], "bgp neighbors").items():
        sent = n.get("addressFamilyInfo", {}).get("ipv4Unicast", {})
        out[ip] = {
            "state": n["bgpState"],
            "admin_down": bool(n.get("adminShutDown")),
            "limit_hit": bool(n.get("prefixesConfigExceedMax")),
            "last_error": n.get("lastNotificationReason") or n.get("lastResetDueTo", ""),
            "accepted": sent.get("acceptedPrefixCounter", 0),
            "sent": sent.get("sentPrefixCounter", 0),
        }
    return out


def links(edge):
    out = {}
    for l in json.loads(lab.run(edge["name"], "ip -j link")):
        up = "LOWER_UP" in l["flags"] and "UP" in l["flags"]
        out[l["ifname"]] = {"up": up, "mtu": l["mtu"]}
    return out


def isis(edge):
    """The ports that have a working IS-IS neighbour."""
    text = lab.run(edge["name"], "vtysh -c 'show isis neighbor'")
    rows = [line.split() for line in text.splitlines()]
    return [r[1] for r in rows if len(r) >= 4 and r[3] == "Up"]


def drained(edge):
    config = lab.run(edge["name"], "vtysh -c 'show running-config bgpd'")
    return "graceful-shutdown" in config


def outside(m, transit):
    """What a transit's looking glass shows for our addresses."""
    show = lab.show(transit, f"bgp ipv4 unicast {m.inv['anycast']} longer-prefixes")
    routes = []
    for prefix, paths in show.get("routes", {}).items():
        for p in paths:
            if p.get("bestpath"):
                routes.append({"prefix": prefix, "path": p["path"]})
    detail = lab.show(transit, f"bgp ipv4 unicast {m.inv['anycast']}")
    tags = {p["tag"]: pop for pop, p in m.inv["pops"].items()}
    pop = None
    for p in detail.get("paths", []):
        if p.get("bestpath", {}).get("overall"):
            for asn, tag in (c.split(":") for c in p["community"]["list"] if ":" in c):
                if int(asn) == m.inv["asn"]:
                    pop = tags.get(int(tag))
    return {"routes": routes, "pop": pop}


def client(m, name):
    node, ip = f"{name}-client", m.inv["service_ip"]
    return {"http": [http(node, ip) for _ in range(3)], "ping_loss": ping(node, ip, 56, 20)}


def evidence(m):
    tasks = {}
    for pop, e in m.edges.items():
        tasks[pop, "bgp"] = lambda e=e: neighbors(e)
        tasks[pop, "links"] = lambda e=e: links(e)
        tasks[pop, "isis"] = lambda e=e: isis(e)
        tasks[pop, "drained"] = lambda e=e: drained(e)
        tasks[pop, "service"] = lambda e=e: http(e["name"], e["server_ip"]) == e["site"]
        for l in e["backbone"] + e["transits"]:
            ip, name = l["peer_ip"], e["name"]
            tasks[pop, "loss", l["peer"]] = lambda n=name, ip=ip: ping(n, ip, 56, 100)
            tasks[pop, "big_loss", l["peer"]] = lambda n=name, ip=ip: ping(n, ip, 1472, 20)
    for t in m.transits:
        tasks["outside", t] = lambda t=t: outside(m, t)
        tasks["clients", t] = lambda t=t: client(m, t)
    results = lab.parallel(lambda key: (key, tasks[key]()), tasks)
    out = {}
    for (first, *rest), value in results:
        place = out.setdefault(first, {})
        for key in rest[:-1]:
            place = place.setdefault(key, {})
        place[rest[-1]] = value
    return {
        "edges": {pop: out[pop] for pop in m.edges},
        "outside": out["outside"],
        "clients": out["clients"],
    }
