"""Turns inventory.yml into addresses, router configs and the containerlab topology."""

import json
from dataclasses import dataclass, field
from ipaddress import ip_network
from pathlib import Path

import jinja2
import yaml

ROOT = Path(__file__).resolve().parent.parent
IMAGE = "anycast-edge-lab:1"


@dataclass
class Model:
    inv: dict
    edges: dict = field(default_factory=dict)
    transits: dict = field(default_factory=dict)
    servers: dict = field(default_factory=dict)
    clients: dict = field(default_factory=dict)
    rogue: dict = field(default_factory=dict)
    links: list = field(default_factory=list)


def load(path=ROOT / "inventory.yml", **changes):
    inv = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    for key, value in changes.items():
        if key in inv["timers"]:
            inv["timers"][key] = value
        else:
            inv[key] = value
    return build(inv)


def build(inv):
    check(inv)
    m = Model(inv)
    for i, (pop, p) in enumerate(inv["pops"].items(), 1):
        m.edges[pop] = {
            "name": f"{pop}-edge",
            "site": pop,
            "tag": p["tag"],
            "loopback": f"10.255.0.{i}",
            "net": f"49.0001.0102.5500.000{i}.00",
            "server_gw": f"10.1.{i}.1",
            "server_ip": f"10.1.{i}.10",
            "server_asn": 65000 + i,
            "backbone": [],
            "transits": [],
        }
        m.servers[pop] = {
            "name": f"{pop}-srv",
            "ip": f"10.1.{i}.10",
            "gw": f"10.1.{i}.1",
            "asn": 65000 + i,
        }
        m.links.append((f"{pop}-edge:to-srv", f"{pop}-srv:to-edge"))
    for e in m.edges.values():
        e["ibgp"] = [{"name": o["name"], "ip": o["loopback"]} for o in m.edges.values() if o is not e]
    for i, l in enumerate(inv["backbone"]):
        ends = [(l["a"], l["b"], f"10.0.{i}.0"), (l["b"], l["a"], f"10.0.{i}.1")]
        for (me, peer, ip), (_, _, peer_ip) in zip(ends, reversed(ends), strict=True):
            m.edges[me]["backbone"].append(
                {
                    "ifname": f"to-{peer}",
                    "peer": peer,
                    "ip": ip,
                    "peer_ip": peer_ip,
                    "metric": l["metric"],
                }
            )
        m.links.append((f"{l['a']}-edge:to-{l['b']}", f"{l['b']}-edge:to-{l['a']}"))

    n = 0  # numbers the /31 networks between companies
    for name, t in inv["transits"].items():
        net = ip_network(t["client"])
        m.transits[name] = {
            "name": name,
            "asn": t["asn"],
            "client": t["client"],
            "client_gw": str(net[1]),
            "links": [],
        }
        m.clients[name] = {"name": f"{name}-client", "ip": str(net[10]), "gw": str(net[1])}
        m.links.append((f"{name}:to-client", f"{name}-client:to-transit"))
        for pop, med in ((t["home"], 10), (t["backup"], 100)):
            ours, theirs = f"100.64.{n}.0", f"100.64.{n}.1"
            n += 1
            m.edges[pop]["transits"].append(
                {
                    "ifname": f"to-{name}",
                    "peer": name,
                    "asn": t["asn"],
                    "ip": ours,
                    "peer_ip": theirs,
                    "med": med,
                }
            )
            m.transits[name]["links"].append(
                transit_link(pop, inv["asn"], theirs, ours, customer=True, edge=True)
            )
            m.links.append((f"{pop}-edge:to-{name}", f"{name}:to-{pop}"))
    names = list(m.transits)
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            left, right = f"100.64.{n}.0", f"100.64.{n}.1"
            n += 1
            m.transits[a]["links"].append(transit_link(b, m.transits[b]["asn"], left, right))
            m.transits[b]["links"].append(transit_link(a, m.transits[a]["asn"], right, left))
            m.links.append((f"{a}:to-{b}", f"{b}:to-{a}"))
    r = inv["rogue"]
    t = m.transits[r["transit"]]
    m.rogue = {
        "name": "rogue",
        "asn": r["asn"],
        "prefix": r["prefix"],
        "transit_asn": t["asn"],
        "ifname": f"to-{t['name']}",
        "ip": f"100.64.{n}.1",
        "peer_ip": f"100.64.{n}.0",
    }
    t["links"].append(transit_link("rogue", r["asn"], f"100.64.{n}.0", f"100.64.{n}.1", customer=True))
    m.links.append((f"{t['name']}:to-rogue", f"rogue:to-{t['name']}"))
    return m


def transit_link(peer, asn, ip, peer_ip, customer=False, edge=False):
    return {
        "ifname": f"to-{peer}",
        "peer": peer,
        "asn": asn,
        "ip": ip,
        "peer_ip": peer_ip,
        "customer": customer,
        "edge": edge,
    }


def check(inv):
    """Reject mistakes that would only show up later as a broken network."""
    pops = set(inv["pops"])
    tags = [p["tag"] for p in inv["pops"].values()]
    if len(set(tags)) != len(tags):
        raise ValueError("two PoPs share a community tag")
    for name, t in inv["transits"].items():
        if not {t["home"], t["backup"]} <= pops:
            raise ValueError(f"{name} connects to a PoP that does not exist")
        if t["home"] == t["backup"]:
            raise ValueError(f"{name} has the same PoP as home and backup")
        if ip_network(t["client"]).prefixlen > 24:
            raise ValueError(f"{name}: our own filters drop prefixes longer than /24")
    if ip_network(inv["anycast"]).prefixlen > 24:
        raise ValueError("the Internet drops prefixes longer than /24")
    if inv["timers"]["bgp_hold"] < 3 * inv["timers"]["bgp_keepalive"]:
        raise ValueError("the hold time must cover three keepalives")


def rpki_ip(lab):
    return f"172.30.{lab}.250"


def config(m, kind, node, lab=1, drained=False):
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(ROOT / "templates"),
        trim_blocks=True,
        lstrip_blocks=True,
        undefined=jinja2.StrictUndefined,
    )
    return env.get_template(f"{kind}.conf.j2").render(
        n=node, inv=m.inv, timers=m.inv["timers"], rpki_ip=rpki_ip(lab), drained=drained
    )


def routers(m):
    """Every node that runs routing software, as (kind, node)."""
    yield from (("edge", e) for e in m.edges.values())
    yield from (("transit", t) for t in m.transits.values())
    yield from (("server", s) for s in m.servers.values())
    yield "rogue", m.rogue


def write(m, lab=1):
    """Write everything containerlab needs to build/<lab>, and return the topology file."""
    out = ROOT / "build" / str(lab)
    out.mkdir(parents=True, exist_ok=True)
    nodes = {}
    # Docker gives every container a default route out through the management network.
    no_default = "ip route del default"
    for kind, n in routers(m):
        path = out / f"{n['name']}.conf"
        path.write_text(config(m, kind, n, lab), encoding="utf-8", newline="\n")
        nodes[n["name"]] = {
            "kind": "linux",
            "image": IMAGE,
            "binds": [f"{path}:/etc/frr/frr.conf"],
            "exec": [no_default],
        }
    for c in m.clients.values():
        nodes[c["name"]] = {
            "kind": "linux",
            "image": IMAGE,
            "entrypoint": "sleep",
            "cmd": "infinity",
            "exec": [
                f"ip addr add {c['ip']}/24 dev to-transit",
                f"ip route replace default via {c['gw']}",
            ],
        }
    roas = out / "roas.json"
    roas.write_text(json.dumps(roa_file(m), indent=1), encoding="utf-8")
    nodes["rpki"] = {
        "kind": "linux",
        "image": "rpki/stayrtr:latest",
        "mgmt-ipv4": rpki_ip(lab),
        "binds": [f"{roas}:/roas.json"],
        "cmd": "-cache /roas.json -checktime=false -bind :8282",
    }
    topology = {
        "name": f"edge{lab}",
        "mgmt": {"network": f"edge{lab}", "ipv4-subnet": f"172.30.{lab}.0/24"},
        "topology": {"nodes": nodes, "links": [{"endpoints": list(l), "mtu": 1500} for l in m.links]},
    }
    path = out / "lab.clab.yml"
    path.write_text(yaml.safe_dump(topology, sort_keys=False), encoding="utf-8")
    return path


def roa_file(m):
    owners = [(m.inv["anycast"], m.inv["asn"])]
    owners += [(t["client"], t["asn"]) for t in m.transits.values()]
    owners.append((m.rogue["prefix"], m.rogue["asn"]))
    return {"roas": [{"prefix": p, "maxLength": ip_network(p).prefixlen, "asn": f"AS{a}"} for p, a in owners]}
