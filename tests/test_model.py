import copy
import json

import pytest

from edgelab import model


@pytest.fixture
def inv():
    return copy.deepcopy(model.load().inv)


def edge(m, pop="aus", **kw):
    return model.config(m, "edge", m.edges[pop], **kw)


def test_no_address_is_used_twice():
    m = model.load()
    ips = [l["ip"] for e in m.edges.values() for l in e["backbone"] + e["transits"]]
    ips += [l["ip"] for t in m.transits.values() for l in t["links"]] + [m.rogue["ip"]]
    assert len(ips) == len(set(ips))


def test_port_names_fit_in_linux():
    ports = [end.split(":")[1] for link in model.load().links for end in link]
    assert max(map(len, ports)) <= 15


@pytest.mark.parametrize(
    "change",
    [
        lambda i: i["transits"]["t1"].update(home="lhr"),
        lambda i: i["transits"]["t1"].update(backup="aus"),
        lambda i: i["transits"]["t1"].update(client="198.51.100.0/25"),
        lambda i: i["pops"]["iad"].update(tag=1),
        lambda i: i["timers"].update(bgp_hold=20),
        lambda i: i.update(anycast="203.0.113.0/25"),
    ],
)
def test_bad_inventory_is_rejected(inv, change):
    change(inv)
    with pytest.raises(ValueError):
        model.build(inv)


def test_draining_changes_only_the_community():
    m = model.load()
    before, after = edge(m).splitlines(), edge(m, drained=True).splitlines()
    changed = [(a, b) for a, b in zip(before, after, strict=True) if a != b]
    assert len(before) == len(after) and len(changed) == 2
    assert all(b == a + " graceful-shutdown" for a, b in changed)


def test_every_transit_session_is_filtered():
    m = model.load()
    for pop, e in m.edges.items():
        text = edge(m, pop)
        for t in e["transits"]:
            for line in (
                "route-map FROM-TRANSIT in",
                f"route-map TO-{t['peer'].upper()} out",
                "maximum-prefix 50",
            ):
                assert f"  neighbor {t['peer_ip']} {line}\n" in text


def test_bfd_can_be_turned_off():
    assert "bfd profile fast" in edge(model.load())
    assert "bfd profile fast" not in edge(model.load(bfd=False))


def test_roas_stop_at_the_announced_length():
    roas = {r["prefix"]: r for r in model.roa_file(model.load())["roas"]}
    assert roas["203.0.113.0/24"] == {"prefix": "203.0.113.0/24", "maxLength": 24, "asn": "AS64500"}
    json.dumps(roas)
