# Postmortem: users of ams could not connect, and routing looked perfect

A real fault, on the lab's first start on 24 December 2026. I did not cause it on purpose.

**Impact:** every request from t3's users failed, from the start of the lab until it was rebuilt. Users of aus and iad were not affected.

**Cause:** the ams server sent its replies out through Docker's management network, and not to its edge router. A start-up command was meant to set the server's default route. It ran before the routing software had given the port its address, so it failed. On aus and iad the order happened to be right.

## Timeline (UTC)

| Time | |
|---|---|
| 15:15:57 | Routers up |
| about 15:16:15 | First test: aus and iad answer, and ams does not |
| 15:16:41 | `mtr` from t3's client: hops 1 and 2 answer, hop 3 does not. So the packets reach the ams edge router |
| 15:16:54 | From the ams edge router, the server answers a ping |
| 15:16:55 | `tcpdump` on that router: requests go in and out towards the server, and no reply comes back |
| 15:16:55 | `ip route` on the server: the default route points to `172.30.1.1`, the management network |

## Why it was confusing

- All BGP sessions were up, and ams announced the service correctly.
- The server answered its own router. The two share a network, so that reply does not need the default route. Only users further away were affected.

## What went well

Following one packet hop by hop found it in minutes. Restarting things would have hidden it, because the order would probably have been right the next time.

## What changed

| | |
|---|---|
| The routing software now sets the default route itself, so the order no longer matters | [server.conf.j2](../templates/server.conf.j2) |
| Testing from the router next door is not enough, so the check also asks from each client | [collect.py](../edgelab/collect.py) |
| If users fail and no rule knows why, the tool reports `unexplained` and never "healthy" | [diagnose.py](../edgelab/diagnose.py) |
| That case has its own runbook, which is the method used here | [unexplained.md](../runbooks/unexplained.md) |
