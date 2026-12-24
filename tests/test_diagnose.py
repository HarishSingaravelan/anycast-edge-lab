"""Starts from evidence recorded on the healthy lab, changes it the way a fault would, and
checks what the diagnosis says."""

import copy
import json
from pathlib import Path

import pytest

from edgelab import model
from edgelab.diagnose import RUNBOOKS, diagnose

M = model.load()
HEALTHY = json.loads(Path(__file__).with_name("healthy.json").read_text())
T1 = "100.64.0.1"  # t1, as aus sees it


def names(seen):
    return [(f.cause, f.place) for f in diagnose(M, seen)]


def aus(s):
    return s["edges"]["aus"]


def session(**changes):
    return lambda s: aus(s)["bgp"][T1].update(state="Idle", **changes)


def port_down(s):
    aus(s)["links"]["to-t1"]["up"] = False
    aus(s)["loss"]["t1"] = aus(s)["big_loss"]["t1"] = 100
    aus(s)["bgp"][T1]["state"] = "Idle"  # a result of the cable, not a second fault


def no_routes_sent(s):
    for n in aus(s)["bgp"].values():
        n["sent"] = 0


def server_dead(route_left):
    def act(s):
        aus(s)["service"] = False
        aus(s)["bgp"]["10.1.1.10"]["accepted"] = route_left

    return act


def user_failing(name, **changes):
    return lambda s: s["clients"][name].update(http=["", "", ""], **changes)


def hijacked(s):
    s["outside"]["t2"]["routes"].append({"prefix": "203.0.113.0/25", "path": "64530 64666"})


@pytest.mark.parametrize(
    "change, want",
    [
        (lambda s: None, []),
        (port_down, [("link_down", "aus-t1")]),
        (lambda s: aus(s)["links"].pop("to-t1"), [("link_down", "aus-t1")]),
        (lambda s: aus(s)["loss"].update(t1=100), [("silent_link", "aus-t1")]),
        (lambda s: aus(s)["loss"].update(t1=20), [("packet_loss", "aus-t1")]),
        (lambda s: aus(s)["big_loss"].update(t1=100), [("mtu_mismatch", "aus-t1")]),
        (lambda s: aus(s).update(isis=["to-iad"]), [("isis_down", "aus-ams")]),
        (session(admin_down=True), [("admin_down", "aus-t1")]),
        (session(last_error="OPEN Message Error/Bad Peer AS"), [("wrong_asn", "aus-t1")]),
        (session(limit_hit=True), [("prefix_limit", "t1")]),
        (session(last_error="Hold Timer Expired"), [("session_down", "aus-t1")]),
        (no_routes_sent, [("export_filter", "aus")]),
        (server_dead(1), [("dead_service", "aus")]),
        (server_dead(0), [("service_withdrawn", "aus")]),
        (user_failing("t1", ping_loss=0), [("port_filter", "aus")]),
        (user_failing("t1", ping_loss=100), [("unexplained", "t1")]),
        (hijacked, [("hijack", "AS64666")]),
    ],
)
def test_one_fault(change, want):
    seen = copy.deepcopy(HEALTHY)
    change(seen)
    assert names(seen) == want


def test_a_backbone_link_seen_from_both_ends_is_one_fault():
    seen = copy.deepcopy(HEALTHY)
    seen["edges"]["aus"]["loss"]["iad"] = 100
    seen["edges"]["iad"]["loss"]["aus"] = 100
    assert names(seen) == [("silent_link", "aus-iad")]


def test_every_cause_has_a_runbook():
    folder = model.ROOT / "runbooks"
    assert {f"{r}.md" for r in RUNBOOKS.values()} <= {p.name for p in folder.iterdir()}
