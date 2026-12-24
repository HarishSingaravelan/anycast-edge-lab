# Users are failing and the tool does not know why

Cause: `unexplained`. Every known check passed, but test users cannot reach us. Believe the users.

**First, move them:** if one PoP is affected, run `./edgectl drain` on it. Then follow one packet:

1. **Which PoP should it reach?** Run `show bgp ipv4 203.0.113.0/24` on the client's transit. The community `64500:1`, `:2` or `:3` names the PoP.
2. **Does it arrive?** Run `tcpdump -ni any host <client address>` on that edge router while the client pings.
3. **Does it reach the server, and does the server answer?** Run the same there.
4. **Does the reply find its way back?** Run `ip route get <client address>` on the server and on the edge router. A reply that takes a different way, or a blackhole route, looks exactly like a dead service.

The place where the packet stops is where the fault is.

**Afterwards:** add a rule to `edgelab/diagnose.py` and a fault to `edgelab/faults.py`, so that next time it has a name.
