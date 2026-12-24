# Someone else announces our addresses

Cause: `hijack`.

**Users:** some or all of them reach a stranger's network. A more specific prefix wins wherever it is accepted, however good our own routing is. **Treat it as a security incident.**

## Confirm

Look from the outside. Our own routers reject these routes, so they show nothing wrong.

```sh
docker exec clab-edge1-t3 vtysh -c 'show bgp ipv4 203.0.113.0/24 longer-prefixes'
```

Note the prefix, the origin AS, the network that gave it its first transit, and the time. On the real Internet, use RIPEstat, public looking glasses, or [bgp-watch](https://github.com/HarishSingaravelan/bgp-watch).

## Act

1. Tell the incident lead and security.
2. Check that our ROA is correct. If it is, networks that validate RPKI already drop the false route.
3. Contact the origin AS **and its transit**. The transit can filter it, even if the origin does not answer.
4. If the false prefix is not longer than a /24, we can announce the same length to win some users back. Most networks drop anything longer than /24, so there is no more specific prefix left to use against a hijacked /24.
5. Turn off peering with any network that passes the false route on.

## Finish

Several outside views show only our origin. Record how long it lasted, and who was slow to filter.
