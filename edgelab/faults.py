"""Breaks the lab in known ways. Each fault has the cause and place that a diagnosis should
name, which only the scoring code compares."""

from . import lab, model


def far_end(m, place):
    """The other side of a link, which is where we break it, as an outsider would."""
    pop, peer = place.split("-")
    return (f"{peer}-edge" if peer in m.edges else peer), f"to-{pop}"


def links(m):
    backbone = [f"{l['a']}-{l['b']}" for l in m.inv["backbone"]]
    return backbone + sessions(m)


def sessions(m):
    return [f"{pop}-{t['peer']}" for pop, e in m.edges.items() for t in e["transits"]]


def pops(m):
    return list(m.edges)


def on_link(command):
    def act(m, place):
        node, port = far_end(m, place)
        lab.run(node, command.format(port=port))

    return act


def on_session(line):
    def act(m, place):
        pop, peer = place.split("-")
        t = next(t for t in m.edges[pop]["transits"] if t["peer"] == peer)
        lab.configure(f"{pop}-edge", f"router bgp {m.inv['asn']}", line.format(ip=t["peer_ip"]))

    return act


def stop_isis(m, place):
    a, b = place.split("-")
    lab.configure(f"{a}-edge", f"interface to-{b}", "no ip router isis core")


def restore_config(m, place):
    pop = place.split("-")[0]
    lab.apply_config(f"{pop}-edge", model.config(m, "edge", m.edges[pop], lab.LAB))


def silent(m, place):
    """Drop everything both ways while the port stays up."""
    pop, peer = place.split("-")
    node, port = far_end(m, place)
    for n, p in ((node, port), (f"{pop}-edge", f"to-{peer}")):
        lab.run(n, f"tc qdisc replace dev {p} root netem loss 100%")


def unsilent(m, place):
    pop, peer = place.split("-")
    node, port = far_end(m, place)
    for n, p in ((node, port), (f"{pop}-edge", f"to-{peer}")):
        lab.run(n, f"tc qdisc del dev {p} root")


def leak_prefixes(m, place, no=""):
    nets = [f"198.19.{i}.0/24" for i in range(60)]
    routes = [f"{no}ip route {n} blackhole" for n in nets]
    asn = m.transits[place]["asn"]
    bgp = [f"router bgp {asn}", "address-family ipv4 unicast", *(f"{no}network {n}" for n in nets)]
    lab.run(place, "vtysh", stdin="\n".join(["configure terminal", *routes, *bgp, "end"]) + "\n")


def stop_leak(m, place):
    leak_prefixes(m, place, no="no ")
    for e in m.edges.values():
        for t in e["transits"]:
            if t["peer"] == place:  # a person would do this after the transit fixes its side
                lab.run(e["name"], f"vtysh -c 'clear bgp ipv4 unicast {t['peer_ip']}'")


def typo_in_filter(m, place):
    # 203.0.112.0 instead of 203.0.113.0
    lab.configure(
        f"{place}-edge",
        f"no ip prefix-list ANYCAST seq 5 permit {m.inv['anycast']}",
        "ip prefix-list ANYCAST seq 5 permit 203.0.112.0/24",
    )


def kill(*roles):
    def act(m, place):
        for role in roles:
            lab.run(f"{place}-srv", f"pkill -f 'service.py {role}'")

    return act


def restart_service(m, place):
    lab.run(f"{place}-srv", "pkill -f service.py", check=False)
    lab.start_service(m, place)


def block_web(action):
    def act(m, place):
        lab.run(f"{place}-edge", f"iptables {action} FORWARD -p tcp --dport 80 -j DROP")

    return act


def hijack(m, place=None, no=""):
    """The rogue network announces half of our /24. The more specific route wins."""
    half = str(m.inv["anycast"]).replace("/24", "/25")
    lab.run("rogue", f"ip addr {'del' if no else 'replace'} {m.inv['service_ip']}/32 dev lo")
    lab.configure("rogue", f"{no}ip route {half} blackhole")
    lab.configure(
        "rogue", f"router bgp {m.rogue['asn']}", "address-family ipv4 unicast", f"{no}network {half}"
    )


# name: (where it can happen, how to cause it, how to undo it)
FAULTS = {
    "link_down": (links, on_link("ip link set {port} down"), on_link("ip link set {port} up")),
    "silent_link": (links, silent, unsilent),
    "packet_loss": (
        links,
        on_link("tc qdisc replace dev {port} root netem loss 20%"),
        on_link("tc qdisc del dev {port} root"),
    ),
    "mtu_mismatch": (
        links,
        on_link("ip link set {port} mtu 1400"),
        on_link("ip link set {port} mtu 1500"),
    ),
    "isis_down": (
        lambda m: [f"{l['a']}-{l['b']}" for l in m.inv["backbone"]],
        stop_isis,
        restore_config,
    ),
    "admin_down": (sessions, on_session("neighbor {ip} shutdown"), restore_config),
    "wrong_asn": (sessions, on_session("neighbor {ip} remote-as 64999"), restore_config),
    "prefix_limit": (lambda m: list(m.transits), leak_prefixes, stop_leak),
    "export_filter": (pops, typo_in_filter, restore_config),
    "dead_service": (pops, kill("health", "web"), restart_service),
    "service_withdrawn": (pops, kill("web"), restart_service),
    "port_filter": (pops, block_web("-I"), block_web("-D")),
    "hijack": (
        lambda m: [f"AS{m.rogue['asn']}"],
        hijack,
        lambda m, place: hijack(m, no="no "),
    ),
}


def stray_route(m, place, no=""):
    """Someone left a static route that throws away replies to one client network."""
    pop = m.inv["transits"][place]["home"]
    lab.configure(f"{pop}-edge", f"{no}ip route {m.inv['transits'][place]['client']} blackhole")


def loss(percent):
    return on_link(f"tc qdisc replace dev {{port}} root netem loss {percent}%")


# Harder cases for scoring. The truth is the first item. "unexplained" is the best answer for
# a stray route, because the tool has no rule for it on purpose.
HARD = {
    "loss of 5%": ("packet_loss", links, loss(5), on_link("tc qdisc del dev {port} root")),
    "loss of 2%": ("packet_loss", links, loss(2), on_link("tc qdisc del dev {port} root")),
    "stray route": (
        "unexplained",
        lambda m: list(m.transits),
        stray_route,
        lambda m, place: stray_route(m, place, no="no "),
    ),
}
