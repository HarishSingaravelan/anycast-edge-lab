# anycast-edge-lab

A small content network that runs on one laptop: three data centres (PoPs) that announce the same address with BGP, three transit providers, and test users behind each. With **anycast**, users reach the nearest PoP, and when one fails, the others take over.

The lab is for the work that comes after "it is configured": finding faults, moving users away safely, changing routers without anyone noticing, and writing down what happened.

- **Diagnose:** one command names the cause and place of a fault, with evidence and a runbook.
- **Drain:** move users off a PoP, unless that would be unsafe.
- **Roll out:** Ansible changes one PoP at a time, and undoes the change if a check fails.
- **Measure:** how long users are cut off in each kind of failure.

```mermaid
flowchart TB
  c1([t1's users]) --- t1[t1 AS64510]
  c2([t2's users]) --- t2[t2 AS64520]
  c3([t3's users]) --- t3[t3 AS64530]
  t1 --- t2 --- t3 --- t1
  r[rogue AS64666] --- t3
  t1 ==>|main| aus[aus edge]
  t2 ==>|main| iad[iad edge]
  t3 ==>|main| ams[ams edge]
  t1 -.->|backup| iad
  t2 -.->|backup| ams
  t3 -.->|backup| aus
  subgraph AS64500 [our network, AS64500: every PoP announces 203.0.113.0/24]
    aus --- iad --- ams --- aus
    aus --- s1[server]
    iad --- s2[server]
    ams --- s3[server]
  end
```

The routers run [FRR](https://frrouting.org/) 10.7.1 in containers, connected by [containerlab](https://containerlab.dev/). Inside our network, IS-IS finds the paths, iBGP shares the routes, and BFD notices dead links. At the border, BGP filters drop bogons, prefixes longer than /24, our own addresses, and RPKI-invalid routes, and cap the number of prefixes.

## Results

### How long are users cut off?

Each user sends 100 requests a second. The outage is the time from the first one lost to the next one answered.

| What happens | Trials | Outage |
|---|---|---|
| The port goes down | 9 | 10 to 70 ms |
| The link dies silently, with BFD | 9 | 0.91 to 1.22 s |
| The link dies silently, **without** BFD | 6 | **22.2 to 30.0 s** |
| The PoP is drained | 3 | none |
| The PoP's BGP sessions are shut down with no drain | 3 | none |

- **BFD matters when a link fails without telling anyone.** BGP alone waits for its 30-second hold timer.
- **Draining was no better than a plain shutdown here.** The transits already know the backup route, and three routers agree at once. On the real Internet that takes longer. In this lab, the benefit of a drain is its safety checks.
- **Long downloads always broke**, in 6 of 6 trials. The new PoP's server does not know the connection. Anycast suits short requests, and needs extra work for long ones.

### Who does a hijack reach?

The rogue network announces `203.0.113.0/25`, which is more specific than our /24.

| | Users who reach the rogue |
|---|---|
| Transits do not check RPKI | 3 of 3 |
| Transits drop RPKI-invalid routes | 0 of 3 |

Our own routers could not have prevented it. That depends on what other networks accept.

### Does the diagnosis find the right cause?

Faults were caused at random places, on five copies of the lab. An answer counts only if it names the right cause **and** place, and nothing else.

| Test | Exactly right |
|---|---|
| One of 13 known faults, or none | 70 of 70 |
| Two faults at once | 20 of 20 |
| Mild loss, 5% | 4 of 5 |
| Mild loss, 2% | 2 of 5 |
| A fault with no rule (should say `unexplained`) | 5 of 5 |

**The first test is easier than real life.** I wrote both the faults and the rules, so it shows that the rules work, not that they cover everything. The harder tests say more:

- **Mild loss is missed.** The tool sends 100 pings per link and needs 3 lost. At 2% loss that is often luck. Finding it needs more pings, or port counters watched over time.
- **It never blamed the wrong thing** in these 105 trials.

### Changing every router

A new prefix limit went to all three PoPs with Ansible while users sent 100 requests a second. They lost 0 of 45,000. A second change had a typo in the filter that announces our address. The check caught it at the first PoP, the old config went back, and the other two were never touched. CI repeats both.

## Three real problems it had

- **[Users of ams could not connect, while all routing looked perfect.](docs/postmortem.md)** Replies left through the wrong network. That is why the tool now reports `unexplained`, and never "healthy", when users fail and no rule knows why.
- **A dead server kept attracting users.** The tool said `dead_service` where I expected `service_withdrawn`, and the tool was right. On 5 of 12 servers, the routing software missed that the address was gone, because of a race at start-up. I changed how the server announces the address, and then 15 of 15 servers withdrew it in 2.3 to 3.4 seconds, twice each.
- **The rollback did not work.** The bad change was caught, but going back failed, because the router prints a header above its saved config that its own reload tool rejects. The PoP was already drained, so no users were on it. Now the rollout tests the saved config before it changes anything.

My first outage numbers were also wrong, by about half. `ping` slows down when replies stop, so counting lost pings made outages look shorter. [probe.py](edgelab/probe.py) sends on a fixed schedule instead.

## Run it

You need Linux or WSL 2, Docker, [containerlab](https://containerlab.dev/install/) and Python 3.10 or newer. The images are a download of about 110 MB. One lab uses about 0.5 GB of memory.

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
ansible-galaxy collection install -r ansible/requirements.yml

./edgectl up                          # start, and wait until healthy: about 45 seconds
./edgectl break wrong_asn iad-t2      # cause a fault
./edgectl check                       # find it
./edgectl drain ams                   # refused, because iad has a fault
./edgectl fix wrong_asn iad-t2
./edgectl drain ams && ./edgectl undrain ams
./edgectl handover                    # a shift note, from what is true now
./edgectl down
```

| Command | |
|---|---|
| `pytest` | unit tests, without a lab |
| `tests/lab_test.sh` | the whole lab, about 5 minutes; CI runs it too |
| `./edgectl measure results/failover.json` | the outage and hijack numbers, about 5 minutes |
| `./edgectl evaluate out.json --seed 1`, or `--hard` | the diagnosis scores |

`LAB=2 ./edgectl up` starts a second copy beside the first.

## Where things are

| | |
|---|---|
| [inventory.yml](inventory.yml) | the one place to describe the network; all configs come from it |
| [templates/](templates) | router configs |
| [edgelab/diagnose.py](edgelab/diagnose.py) | the rules, from the cable up to the service |
| [ansible/rollout.yml](ansible/rollout.yml) | the safe rollout |
| [runbooks/](runbooks) | what to do for each kind of fault |
| [docs/postmortem.md](docs/postmortem.md) | what went wrong on the first start |

## Limits

- **It is a simulation.** Distances, link speeds and real traffic are missing. The times show how the protocols behave, not how a global network would.
- **One vendor.** FRR is also the routing software in SONiC, but there is no Junos, IOS XR or EOS here.
- **IPv4 only, and no MPLS or segment routing.**
- **The drain does not check capacity.** It checks that the other PoPs are healthy, not that they can carry the load.
- **Trials in one round are not fully independent.** Three links fail at the same moment on the same machine.
- **Nearest means lowest BGP cost here**, set by hand with MED. Real anycast often sends users to a PoP that is not the closest.

The raw numbers behind the tables are in [results/](results).
