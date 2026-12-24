# A BGP session with a transit is down, but the link is fine

Causes: `admin_down`, `wrong_asn`, `prefix_limit`, `session_down`.

**Users:** those who arrived over this session now use another path. Nobody should be cut off while one session is left.

## Confirm

```sh
vtysh -c 'show bgp ipv4 summary'
vtysh -c 'show bgp neighbors 100.64.0.1' | grep -iE 'state|reset|notification|maximum'
```

| What you see | Meaning | Who acts |
|---|---|---|
| `Idle (Admin)` | shut down in our config | Us. Find out who did it and why before removing it. |
| `Bad Peer AS` | the AS number is wrong on one side | Compare with `inventory.yml`, then ask the peer. |
| `Reached received prefix count` | they sent more routes than we accept | The peer. This is often a route leak. |
| `Hold Timer Expired` | packets stopped arriving | Go to [link](link.md). |

## Act

- **Wrong AS or shutdown by mistake:** put back what `inventory.yml` says, with a [rollout](maintenance.md).
- **Prefix limit:** do not simply raise it. It protects us from carrying someone else's leak. Ask the peer what changed. When they have fixed it, run `clear bgp ipv4 unicast 100.64.0.1`.

## Finish

The session is `Established`, the number of prefixes is normal, and `./edgectl check` is clean.
