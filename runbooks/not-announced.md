# A PoP announces nothing

Cause: `export_filter`.

**Users:** they are served by other PoPs, so they are further away, and those PoPs carry more load. If the same change reaches every PoP, the service disappears from the Internet.

## Confirm

```sh
vtysh -c 'show bgp ipv4 203.0.113.0/24'                                # do we have the route?
vtysh -c 'show bgp ipv4 neighbors 100.64.0.1 advertised-routes'       # do we send it?
vtysh -c 'show ip prefix-list ANYCAST' -c 'show route-map TO-T1'
```

If we have the route but do not send it, the filter on the way out is wrong.

## Act

1. **Stop any rollout that is running.** This is the first thing to do.
2. Go back to the last good config on this PoP.
3. Check the other PoPs for the same change.

## Finish

Look from the outside as well as from our router: a transit's looking glass must show the route from this PoP.
