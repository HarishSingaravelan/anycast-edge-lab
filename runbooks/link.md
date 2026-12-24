# A link is down, silent, losing packets, or too small

Causes: `link_down`, `silent_link`, `packet_loss`, `mtu_mismatch`.

**Users:** a dead link moves users to another PoP. A link that loses packets is worse, because BGP can stay up and keep sending users into it.

## Confirm

On the edge router (`docker exec -it clab-edge1-aus-edge sh`):

```sh
ip -s link show to-t1                      # is the port up, are errors or drops growing?
ping -c 100 -i 0.01 100.64.0.1             # loss to the far end
ping -c 5 -M do -s 1472 100.64.0.1         # does a full 1500-byte packet fit?
vtysh -c 'show bfd peers brief'
```

Small pings that pass while 1472-byte ones fail mean the two ends have different MTUs. No error comes back, because the far end simply drops what is too big.

## Act

1. If the link is lossy but not dead, take it out of use: `neighbor 100.64.0.1 shutdown` for a transit, or a high `isis metric` for a backbone link. Check first that the other paths are healthy.
2. Contact the other side with times, both port names, and the ping results. On real hardware, include light levels and error counters, and ask for the optic and fibre to be checked.
3. For an MTU mismatch, agree on one value, and set it on both ends.

## Finish

Bring it back when 1,000 pings pass with no loss, then run `./edgectl check`.
