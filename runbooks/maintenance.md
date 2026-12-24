# Planned work on a PoP

## Before

- `./edgectl check` is clean.
- No other PoP is drained. The tool refuses if one is, or if another PoP has a fault.
- The other PoPs can carry the extra load. **The tool does not check this.** Look at the traffic graphs.
- You know how to go back, and who to tell.

## Work by hand

```sh
./edgectl drain aus      # transits move users away, and the old path keeps working until they have
# ... do the work ...
./edgectl check --wait 30
./edgectl undrain aus
```

Long downloads that were running are cut when they move, because the new PoP's server does not know them. Drain at a quiet hour.

## Config change on all PoPs

Edit `inventory.yml`, then:

```sh
./edgectl render build/change --drained
ansible-playbook -i ansible/inventory.yml ansible/rollout.yml
```

It changes one PoP at a time. If the check fails, it puts the old config back on that PoP and stops.

## If it goes wrong

Leave the PoP drained. Users are safe elsewhere, so there is time to think.
