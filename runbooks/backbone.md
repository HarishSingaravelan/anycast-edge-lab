# Routing between our own PoPs is broken

Causes: `isis_down`, `ibgp_down`.

**Users:** usually nothing yet. But a PoP that is cut off cannot use another PoP's servers, and the next failure will hurt.

## Confirm

```sh
vtysh -c 'show isis neighbor' -c 'show isis interface'
vtysh -c 'show ip route 10.255.0.2'        # can we reach the other router's loopback?
vtysh -c 'show bgp ipv4 summary'
```

iBGP runs between loopbacks, and IS-IS is what makes them reachable. So if both are down, fix IS-IS first.

## Act

1. If the port is missing from `show isis interface`, its IS-IS config is gone. Compare with `inventory.yml` and roll the config out again.
2. If the port is there but has no neighbour, check the link, then the level, area and network type on both ends.

## Finish

Both links show a neighbour that is `Up`, both iBGP sessions are `Established`, and `./edgectl check` is clean.
