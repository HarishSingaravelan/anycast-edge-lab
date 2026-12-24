# The network is fine, but a PoP's service is not

Causes: `dead_service`, `service_withdrawn`, `port_filter`.

**Users:**

- `dead_service`: everyone sent to this PoP fails. **Act at once.**
- `port_filter`: the same, but pings still work, so a check that only pings will miss it.
- `service_withdrawn`: users are fine. The health check removed the route, and traffic goes over the backbone to another PoP.

## Confirm

```sh
curl -m 2 http://10.1.1.10/                    # from the edge router: does the server answer?
vtysh -c 'show bgp ipv4 203.0.113.1/32'        # does the server still announce the address?
iptables -L FORWARD -n -v                      # is a filter dropping port 80, and is it counting?
```

## Act

1. For `dead_service` and `port_filter`, move users away first: `./edgectl drain aus`. Then look for the reason.
2. Restart the service **and its health check**. A dead server that still announces means that the health check failed too, which is the more serious fault.
3. For a filter, find the change that added it before you remove it.

## Finish

Test with a real web request from outside, not a ping. Then `./edgectl undrain aus`.
