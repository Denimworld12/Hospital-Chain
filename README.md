<p align="center">
  <img src="assets/svg/banner.svg" alt="MedChain: decentralized learning for hospitals. One heart-disease model, trained along a chain of hospitals; only signed model updates travel and patient data stays home." width="100%">
</p>

<p align="center">
  <a href="https://github.com/Denimworld12/Hospital-Chain/actions/workflows/ci.yml"><img src="https://github.com/Denimworld12/Hospital-Chain/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.12-234386" alt="Python 3.12">
  <img src="https://img.shields.io/badge/runs%20on-Docker%20Compose%20v2-234386" alt="Runs on Docker Compose v2">
</p>

**MedChain lets hospitals train one heart-disease model together without
sharing a single patient record.** Each hospital learns only from its own
patients and passes signed model updates to its neighbours in a chain, so no
central server ever sees the data or runs the training. Hospitals can join or
leave while training keeps going, and a live dashboard shows every update as it
crosses the network.

**Watch it run:** <https://medchain-demo-hub.onrender.com/demo>, the hosted public
demo hub: a recorded training run on public data, played on a loop in the real
dashboard. Nothing in it is live.

<p align="center">
  <img src="docs/screenshots/join-code-topology.png" alt="MedChain dashboard, network topology page: four hospitals in a chain, all alive, the fourth (Leeds General) enrolled with a join code" width="860">
</p>

<p align="center"><i>The real dashboard after a Q-GADMM run on the demo stack: Hospitals A, B and C, plus
Leeds General, which joined with a one-time join code. The run reached consensus at round 96
(<a href="#what-it-looks-like">more screenshots</a>).</i></p>

## Contents

- [Quick start](#quick-start)
- [Overview](#overview)
- **Get started**
  - [What it looks like](#what-it-looks-like)
  - [Requirements](#requirements)
  - [Running it](#running-it)
    - [1. Start the backend](#1-start-the-backend)
    - [2. Open the dashboard](#2-open-the-dashboard)
    - [3. Assess a patient (optional)](#3-assess-a-patient-optional)
    - [Kill-and-rejoin demo (optional)](#kill-and-rejoin-demo-optional)
    - [Stop](#stop)
- **How it works**
  - [How it fits together](#how-it-fits-together)
  - [Joining and leaving](#joining-and-leaving)
    - [The directory](#the-directory)
    - [Security between nodes](#security-between-nodes)
  - [Engines](#engines)
  - [Honest accounting](#honest-accounting)
  - [Compare the engines](#compare-the-engines)
  - [Does every hospital gain? (benchmark)](#does-every-hospital-gain-benchmark)
  - [How MedChain differs from Flower and NVIDIA FLARE](#how-medchain-differs-from-flower-and-nvidia-flare)
- **Deploy and reference**
  - [Running on separate machines](#running-on-separate-machines)
    - [Install a hospital natively (no Docker)](#install-a-hospital-natively-no-docker)
    - [The deployment: one file per laptop](#the-deployment-one-file-per-laptop)
    - [Provision one kit per hospital](#provision-one-kit-per-hospital)
    - [Join with a code instead of a kit](#join-with-a-code-instead-of-a-kit)
    - [Bring your own data](#bring-your-own-data)
    - [Proof of origin on the dashboard](#proof-of-origin-on-the-dashboard)
    - [Prove it](#prove-it)
  - [Layout](#layout)
  - [Tests](#tests)
  - [License](#license)

## Quick start

**1. Install what you need.** The installer checks and tells you if something is missing.

- **Docker**: [Docker Desktop](https://www.docker.com/products/docker-desktop/) on
  Windows or Mac, [Docker Engine](https://docs.docker.com/engine/install/) on Linux, started
  and left running. (Once your organiser's release offers native downloads, the native
  installer needs nothing else for MedChain itself: it brings its own Python, no Docker.)
- **Tailscale**, which connects the laptops to each other: [download it](https://tailscale.com/download),
  then log in.
  - **Windows or Mac:** click the Tailscale icon (system tray or menu bar), choose **Log
    in**, and finish in the browser it opens.
  - **Linux:** run `sudo tailscale up` and open the link it prints.
  - Accept the organiser's invite to their tailnet. You are done when `tailscale ip -4`
    prints an address like `100.x.y.z`.

**2. Join a network** (a hospital's laptop). There is nothing to download or unzip: the
command fetches everything it needs. The same steps are on the dashboard's public
**Join as a hospital** page (`/join`, e.g. <http://localhost:8080/join>;
[screenshot](docs/screenshots/join.png)), for the organiser to show or send to a hospital.

1. Ask the organiser for a **join code** and the **command** shown under it on their
   dashboard. Their hub address is already filled in.
2. Open a terminal.
   - **Windows:** Start menu, type `PowerShell`, press Enter.
   - **Mac:** open **Terminal**.
   - **Linux:** open your terminal.
3. Paste the command and press Enter. The dashboard shows one per system, for the release
   the organiser's hub runs (`v1.2.0` below):
   - **Mac or Linux:**

     ```sh
     curl -fsSL https://raw.githubusercontent.com/Denimworld12/Hospital-Chain/v1.2.0/deploy/install/install.sh | MEDCHAIN_HUB=100.x.y.z bash
     ```

   - **Windows:**

     ```powershell
     $env:MEDCHAIN_HUB = "100.x.y.z:8100"; irm https://raw.githubusercontent.com/Denimworld12/Hospital-Chain/v1.2.0/deploy/install/install.ps1 | iex
     ```

     Running it again on a laptop that already joined failed with the `v1.1.0` installer
     ([#11](https://github.com/Denimworld12/Hospital-Chain/issues/11)); the `v1.2.0` installer fixes it.

   **When your organiser's release offers native downloads** (no Docker; the dashboard
   then shows these first; `v1.1.0` and `v1.2.0` have none, see
   [Install a hospital natively](#install-a-hospital-natively-no-docker)), the command
   names `install-native.sh` (macOS and Linux) or `install-native.ps1` (Windows) instead:

   ```sh
   curl -fsSL https://raw.githubusercontent.com/Denimworld12/Hospital-Chain/<release>/deploy/install/install-native.sh | MEDCHAIN_HUB=100.x.y.z bash
   ```

   ```powershell
   $env:MEDCHAIN_HUB = "100.x.y.z:8100"; irm https://raw.githubusercontent.com/Denimworld12/Hospital-Chain/<release>/deploy/install/install-native.ps1 | iex
   ```

   It checks Tailscale, the hub and disk space (and Docker, for the Docker installer), then
   starts the hospital.
4. Type the hospital's name, then paste the join code.
5. Wait until it says `Done`: a few minutes the first time (the Docker image is about
   2 GB; the native download 250 to 400 MB depending on the system). There is
   nothing else to set up. If it ends with `Started, but not connected yet` instead (exit
   code 2), the hospital runs but the hub has not placed it: send the organiser the line
   after `The hospital says:`.

**3. Or run the whole network on one computer** (to try it, or as the organiser).

1. Download the code: [Hospital-Chain-1.2.0.zip](https://github.com/Denimworld12/Hospital-Chain/archive/refs/tags/v1.2.0.zip).
   Unzip it.
2. Open a terminal in the unzipped folder.
   - **Windows:** open the folder, then type `powershell` in the address bar and press Enter.
   - **Mac:** right-click the folder and choose **New Terminal at Folder**.
   - **Linux:** right-click inside the folder and choose **Open in Terminal**.
3. Choose the dashboard's admin password (at least 10 characters). This is the only
   setting you need.
   - **Windows:** `$env:MEDCHAIN_ADMIN_PASSWORD = 'choose-at-least-10-characters'`
   - **Mac or Linux:** `export MEDCHAIN_ADMIN_PASSWORD='choose-at-least-10-characters'`
4. Start it: `docker compose up -d --build --wait` (or `make up`). This starts three
   hospitals, the directory, the observer, Postgres and the dashboard.
5. Open <http://localhost:8080>, press **SIGN IN**, log in as `admin` with that password,
   open **RUNS**, press **START RUN**, then confirm in the dialog. `docker compose down` stops it.

**Next:** [Running it](#running-it) explains each step. [Windows step by step](#windows-step-by-step-docker-and-tailscale-only)
sets up a hub that hospitals on other laptops join. [Running on separate machines](#running-on-separate-machines)
and [Provision one kit per hospital](#provision-one-kit-per-hospital) cover the rest.

## Overview

MedChain is a simulation of decentralized collaborative learning for hospitals.
A chain of hospital nodes trains one heart-disease model together on real UCI
data. The chain can be any length, odd or even: the demo stack starts three
hospitals (A - B - C), a fourth (D, the Swiss hospitals' data) can join while a
run is going, and a hospital can leave on purpose with its two neighbours
bridging the gap. Each hospital trains only on its own patients, and only model
updates travel, between chain neighbours, over TLS, each one signed by its
sender. Patient rows never leave the node that holds them. No server ever sees
or coordinates training; a small directory service decides chain membership (who
joins where, who bridges when someone leaves) and nothing else. See
[Joining and leaving](#joining-and-leaving).

The training engine is **Q-GADMM** (Elgabli et al., "Q-GADMM: Quantized Group
ADMM for Communication-Efficient Decentralized Machine Learning," IEEE Trans.
Commun. 69(1), 2021). Full-precision GADMM and the original **naive gossip
baseline** (each node averages its weights with its neighbours') stay in the
codebase as selectable comparisons behind the same swappable `Engine` interface
(`node/engine.py`). See [Engines](#engines).

Each hospital node also serves a separate **per-patient risk assessment**: a
RandomForest + XGBoost heart-risk ensemble and a ResNet18 ECG image classifier,
ported from [HEALIGRAM](https://github.com/avdhoot-hande/HEALIGRAM)'s approach
and trained fresh in this repository. It is an inference tool only. It is not
part of federated training, and the patients it scores are never stored. Both
models are trained on public, **non-Indian** datasets (see
[Risk assessment](#3-assess-a-patient-optional)).

## What it looks like

These screenshots come from a real stack running this repository's code. Each
one was taken while a real training round ran through the dashboard. Most were
captured on the earlier three-hospital gossip-baseline MVP dashboard, so they
predate the consensus panel, the network-loss panel, the engine chip, the
32-bit comparison and dynamic membership described below.

### A hospital joins, another leaves (live)

These four are from the dynamic-membership dashboard, on this repository's
compose stack (TLS, signed updates, the directory), during two Q-GADMM b=2 runs.
They were captured when the stack started four hospitals and `hospital-e` was
the joiner. Today it starts A - B - C and `hospital-d` joins.

1. Four hospitals were training (A - B - C - D) when `hospital-e` was started. The
   directory appended it from round 24 (membership epoch 11): every member
   switched on that round, and D and E each fetched the other's full snapshot
   (384 bytes each way) before any quantized packet crossed the new link. The
   five-hospital chain reached consensus at round 182.

![Topology after hospital-e joined: five hospitals in chain order, alternating head and tail](docs/screenshots/dynamic-join-topology.png)

2. On the next run, `hospital-b` announced a planned departure at round 21
   (`python -m node.leave`). From round 24 (epoch 12) A and C bridged with a new
   link (again one full snapshot each way), C and D flipped from head/tail to
   tail/head, and B stopped after round 23. The chain A - C - D - E reached
   consensus at round 200, with the network training loss settling at 0.447
   (the centralized optimum for those four hospitals' data is 0.4475). Neither
   run had a single degraded round.

![Topology after hospital-b left: A - C - D - E, roles flipped after the gap, B listed as left the chain](docs/screenshots/dynamic-leave-topology.png)

The consensus panel shows only the current links (A - C, C - D, D - E), says
when the chain changed and that the consensus check restarted, and the network
loss now averages over the four hospitals in the chain:

![Training monitor after the leave: three pair lines falling below epsilon, consensus reached, network loss over 4 hospitals](docs/screenshots/dynamic-training-monitor.png)

Bytes per round step down from 8 packets to 6 at round 24, when the chain went
from five hospitals (four links) to four (three links):

![Communication page after the leave: 4 hospitals, 3 links, bytes per round drop at round 24](docs/screenshots/dynamic-communication.png)

The same sequence (the starting hospitals, D joining, a middle hospital leaving,
consensus, and each dashboard page following it) is an automated test against
the live stack (`tests/integration/test_stack.py`).

### Signed check-ins: proof of origin

The signed check-ins (today the signed check-ins list on the Security tab; the screenshot is the old
Nodes page from the same run as the screenshot at the top, which also showed each computer's host facts:
those are now the hospital's own business and not shown to the organiser). Each hospital's signed
status message is checked against the key the directory has on record. Leeds General
joined with a join code. The others were started by the compose stack, so they show what
their containers see.

![Nodes page: four hospitals, each SIGNATURE VERIFIED with its key fingerprint, computer, operating system, uptime, round trip to neighbours and data rows](docs/screenshots/nodes.png)

### Topology

The animated topology is now the read-only demo's home page (`/demo`). In the organiser console the
**NETWORK** tab draws the same chain as a quiet training-order diagram: each hospital with its status in words,
and a hospital that is not online, and the links to it, dashed orange.

![Network topology: three hospital nodes in a chain, all alive (gossip-baseline MVP dashboard)](docs/screenshots/topology.png)

This shows the hospitals in chain order. Each node has a status dot: green means
the node sent a heartbeat recently, gold means it is reconnecting (7 to 60 seconds
without one), and orange means it is offline. Under each
hospital is its patient count and the last round it finished. The current
dashboard draws whatever chain the nodes report (any number of hospitals, in
chain order, each labelled with its position; its head/tail group is a tooltip), lists
hospitals that left the chain separately, and animates an envelope along an edge on
each `/update`. On a phone it lists the chain top to bottom, one hospital a row. (Screenshot from the
three-hospital gossip-baseline MVP.)

### Training monitor

![Training monitor: loss and accuracy curves for each hospital (gossip-baseline MVP dashboard)](docs/screenshots/training-monitor.png)

Each hospital has its own card with live validation loss and accuracy. Every
hospital measures these on its own held-out split, round by round. The current
dashboard adds a network training loss panel and the consensus panel
("disagreement between neighbours": primal residual per edge vs round, with a
**CONSENSUS REACHED** pill once every edge is below epsilon). (Screenshot from
the gossip-baseline MVP, before those panels existed.)

### Communication

![Communication panel: bytes sent this round and per round (gossip-baseline MVP dashboard)](docs/screenshots/communication.png)

This panel shows the bytes that crossed the network this round and in total
for the run, measured from the `payload_bytes` each node logs for every model
update. The current dashboard shows an engine chip (`GOSSIP`, `GADMM FP` or
`Q-GADMM b=2/4/8`) and compares what was sent against a 32-bit reference,
`4 x d x messages` (see [Honest accounting](#honest-accounting)). (Screenshot
from the gossip-baseline MVP, which sent plain float64 weights and had no
32-bit comparison or engine chip.)

### Security and the audit log

The organiser's **SECURITY** tab is the activity log in sentences ("St Mary's Hospital
joined with an invite", "admin started a run while St Mary's Hospital was offline"),
newest first, with one entry per fact however many hospitals logged it, a count for a
refusal that repeats every round, and a **Check** tag on what someone should look at
(refused updates or check-ins, a forced start, a changed certificate). Routine traffic
(every received update) stays out of the sentences; **DOWNLOAD LOG** saves the raw rows
as CSV. Beside it: what the hub can and can never see, and each hospital's signed
check-ins. A safety pause (two hospitals holding different member lists) shows as an
alarm at the top while the run stays paused.

![Audit log: one row per model update with sender, receiver, payload bytes and SHA-256 checksum](docs/screenshots/audit-log.png)

The raw audit log (the demo's audit page, and the download) has one row for every `/update` a node receives. Each row shows
the timestamp, round, sender, receiver, payload size and SHA-256 checksum of
the payload. Run lifecycle events are logged here too, along with the ADMM
engines' `round_degraded`, `consensus_detected`, `snapshot_resync` (with its
byte cost) and `rejoined_from_checkpoint` events. (Screenshot from the
gossip-baseline MVP.)

## Requirements

A **hospital's computer** that joins a network with the native installer needs only
Tailscale: macOS 14+ on Apple Silicon or 13+ on Intel, Windows 10/11 on x64, or Linux with
glibc 2.28+ on x64 or arm64, and about 3 GB free
([Install a hospital natively](#install-a-hospital-natively-no-docker)). Running the whole
stack, the organiser's hub, or a hospital with the Docker installer needs:

- **Docker** with the **Docker Compose v2** plugin (`docker compose ...`).
  Everything else runs inside containers: Python 3.12 with CPU-only PyTorch for
  the nodes, Node 22 for the dashboard build, and Postgres 16.
- **Free host ports:** `5432` (on loopback), `8001` to `8005`, `8080`, `8100`
  and `8200`.
- **Free container names:** `hospital-a` to `hospital-e`, `directory`,
  `observer`, `dashboard`, `medchain-pki` and `medchain-postgres`. The compose file sets
  fixed `container_name`s, so only one copy of the stack can run on a machine at
  a time.
- **Internet access on the first build**, to pull the base images and install
  the pip and npm packages (the node image installs CPU-only PyTorch from the
  PyTorch wheel index). The data slices ship in `data/slices/`, so the dataset
  does not need to be downloaded. The first node build also trains the
  tabular risk model from `data/cardio/cardio_train.csv`, which adds about a
  minute.
- To run the tests or `experiments/compare_engines.py` outside Docker, you need
  **Python 3.12** and `pip install -r requirements-dev.txt`, which includes
  PyTorch and matplotlib (see [Tests](#tests)).

## Running it

The system has two parts: the **backend** (three hospital nodes, the membership
directory, the observer that takes the nodes' telemetry, and Postgres) and the
**dashboard** (an observer UI). One compose file starts both.

### 1. Start the backend

From the repository root:

```sh
make up              # = docker compose up -d --build --wait
docker compose ps
```

`--wait` returns when every service is healthy. These services come up:

| Service | Host port | What it is |
| --- | --- | --- |
| `pki` (container `medchain-pki`) | - | Runs once on start: `scripts/pki.py` issues the demo network CA, each node's, the directory's and the observer's TLS certificate, each node's Ed25519 update-signing key and each hospital's directory credential into `./.pki/` (gitignored). Later starts keep what exists. |
| `directory` | 8100 | The membership directory (`directory/`): decides where a hospital sits in the chain and tells hospitals who to connect to when one joins or leaves. Its own SQLite store, not Postgres. See [The directory](#the-directory). |
| `hospital-a` ... `hospital-d` | 8001 ... 8004 | FastAPI node over HTTPS: `GET /health`, `GET /status`, `POST /round/start`, `POST /update`, `GET /snapshot`, `GET /metrics`, `GET /model`, `GET`/`POST /membership`, `POST /membership/leave` (+ `POST /round/pause`, `/round/resume`, `/round/stop`, and the `POST /assess*` risk-assessment endpoints). All run the same image, and the mounted `config/hospital-*.yaml` decides which hospital it is and which engine it runs. Each node mounts only its own data slice. `hospital-d` (8004, the Swiss data) is the mid-demo joiner and only starts on request (profile `join`). `hospital-e` (8005) is a spare (profile `spare`). |
| `observer` | 8200 | Takes the nodes' telemetry (`POST /ingest`, over HTTPS with its token; `observer/`) and writes it to Postgres with the same schema. Nodes push to it from a background queue, so training never waits for it. Nodes on other machines need only its URL and token, never Postgres credentials. |
| `postgres` (container `medchain-postgres`) | 5432, loopback only | Holds `nodes`, `runs`, `rounds`, `updates_meta`, `metrics` and `audit_logs`. Only the observer writes it and only the dashboard reads it. |
| `dashboard` | 8080 | Observer UI. It reads Postgres and pushes snapshots and update events over `/ws`. |

On start each node registers with the directory, which places the three
hospitals in its configured order, A - B - C: positions 1 and 3 are the HEAD
group, 2 the TAIL group. `GET /snapshot` exists only for a full resync
(after a restart, a mirror mismatch or a new link): it returns a node's quantized
model snapshot, never data.

Every node serves HTTPS with a certificate from the stack's own CA, so point
`curl` at it. `/health`, `/status` and `/metrics` need no authentication:

```sh
curl --cacert .pki/ca.crt https://localhost:8001/health
curl --cacert .pki/ca.crt https://localhost:8001/status     # chain, position, group, neighbours, epoch
```

Every published port is on this machine's loopback only, so nobody else on the
same Wi-Fi can reach the demo. To start a training run directly against a node's
API, send that node's own control token, the dashboard's credential on that one
node, in the `X-MedChain-Admin` header. Each node's token is derived from the hub's
node control key, which the directory makes on first start; a node learns only its
own token's SHA-256, when it registers. Print one with `python -m node.control`:

```sh
TOKEN=$(docker compose exec -T directory python -m node.control hospital-a)
curl --cacert .pki/ca.crt -X POST https://localhost:8001/round/start \
  -H 'Content-Type: application/json' \
  -H "X-MedChain-Admin: $TOKEN" \
  -d '{"rounds": 400}'
```

The node that gets the request floods it to its neighbours, so every hospital
in the chain starts the same run. `rounds` is optional and defaults to the
configured round limit (`training.rounds`, 400). Q-GADMM stops earlier, on the
same round everywhere, once every edge's residual has stayed below epsilon for
3 rounds (about round 70 for this three-hospital chain at b=2; a longer chain
takes longer, which is expected). A Q-GADMM or GADMM-fp run that reaches its
round limit before that ends as `ended_without_consensus`, not `completed`: the
hospitals still hold different models, and the dashboard says "ended without
agreement". (The gossip baseline has no agreement test, so its runs end
`completed`.) A request without the token, or with another
hospital's, gets `401`. The same header works for `POST /round/pause`, `POST /round/resume` and `POST /round/stop`.
The shared secret alone no longer starts or stops runs; the one remaining route is an
adjacent hospital presenting its own pinned certificate, a known limit until k-of-n run
control (see [Security between nodes](#security-between-nodes)).

The dashboard's **Start** refuses while a chain member has not sent a heartbeat
recently (a laptop that ran Stop and was closed counts as a crash, not a
departure), names it and how long it has been silent, and offers **Start
anyway**; the dashboard's `/api/round/start` takes `{"force": true}` for that.
A forced start is recorded in the audit log of the node that took it
(`run_start_forced`: who forced it and which members were stale, as the caller
reports it: a start sent straight to a node can set these fields itself), and every
node's `run_started` says `initiated_by: dashboard (forced)`. A run started
anyway waits for that hospital at every round and usually ends without
agreement. A `POST /round/start` sent straight to a node, as above, does not
check this: any hospital operator holding its own node's control token can
start a run that way.

Once the run finishes, you can read any node's per-round history, and the model
the hospitals trained together:

```sh
curl --cacert .pki/ca.crt https://localhost:8002/metrics
TOKEN_B=$(docker compose exec -T directory python -m node.control hospital-b)
curl --cacert .pki/ca.crt -H "X-MedChain-Admin: $TOKEN_B" https://localhost:8002/model
```

`GET /model` answers with this hospital's model status, as numbers only: the `run_id`,
`run_state` and `round`, the largest edge residual, the round consensus was reached,
`consensus` (the run completed and this node detected consensus itself; a stop a
neighbour relayed does not count, and the gossip baseline, which has no consensus
test, counts once its run completed), `final` (the weights may be read), and
`held_out`: the current model's loss, accuracy and ROC-AUC on this hospital's own
held-out patients (never the patients themselves). It never carries the weights
while a run is on. `GET /model?weights=true` adds `weights` (with the linear model,
one per entry of `features`, the last the intercept; an ADMM node also names its
`model` and `model_spec` hash, and with `model: mlp` `features` is empty because
its 545 weights are not one per feature), and only once `final` is true: `consensus`
by the node's own state, plus the organiser's end-of-run release for that run
(`POST /model/release` with `{"run_id": ...}`, refused with 409 unless the node is
at consensus on that run). The dashboard sends the release only after every
hospital on the run reports `consensus` on the same final round. No message from
another hospital can open it. Before that `?weights=true` answers 409. Both need
that node's control token, since model weights can say something about the data
they were trained on. `/status` carries `"model_api": 2` on nodes with this rule.

### 2. Open the dashboard

Open <http://localhost:8080> in a browser. It opens on MedChain's public landing page:
what MedChain does in four steps, the measured numbers (each 2-bit Q-GADMM update is 5.3x
smaller than 32-bit at today's model size, `experiments/out/summary.json`; the near-16x for
much larger models is packet arithmetic), an honest-limits line (a research network on public
UCI data, not a clinical product, not a blockchain) and four ways in: **JOIN AS A HOSPITAL**
(`/join`), **HOW IT WORKS** (`/how-it-works`), **VIEW THE DEMO** (`/demo`,
below: it runs on a demo hub) and **SIGN IN**. Its copy claims only what the network does:
training never sends a patient row anywhere, the hub also gets training numbers, proofs and,
once a run has finished, the agreed model's weights, and in this research network the hub hands each hospital its
slice of the public UCI data once, at enrolment. The
landing page has no form: a hospital's join code goes only into the installer on its own
computer, never into the site.
**SIGN IN** goes to the sign-in page (`/signin`), and after logging in the dashboard
opens on its **NETWORK** tab at `/app/network`. The organiser console has five tabs: **Network**
(`/app/network`: the members, their status, the training order, open invites and Remove, with the join codes
under it), **Runs** (`/app/runs`, where a run is started,
followed, paused or stopped, and the run history), **Models**, **Security** (`/app/security`, the
activity log) and **Settings**. A header chip shows the run's state on every page, and on a phone the tabs sit in a
bar at the bottom of the screen. Each page has its own address, so a reload or a bookmark comes back to it; an
older address (`/app`, `/app/training`, `/app/communication`, `/app/nodes`, `/app/topology`, `/app/join-codes` and so on, or a bookmark from before
`/app`) is sent on to the page's new home, and an address that is no page shows a not-found page with the way
back. The public pages (landing, sign-in and the two guides below) are only the UI's static
files: they show no live data. Everything with data needs the admin's session: every
`/api` route and the live snapshot WebSocket refuse a browser without one, on any page
(`dashboard/server/auth.js`), and a signed-out visit to an `/app` page goes to the
sign-in page first and back to that page after.

![The public landing page at the hub's address: MedChain, collaborative training network, with JOIN AS A HOSPITAL, HOW IT WORKS, VIEW THE DEMO, SIGN IN and the honest-limits line](docs/screenshots/landing.png)

**The read-only demo** (`/demo`) is for anyone without an account, and it runs on a
**demo hub**: a separate, always-on, public hub with no real network behind it. It shows
the dashboard's own pages (topology, training monitor, communication, nodes, audit log)
fed by a simulated network: a recording of a real run on public data, played on a loop
(three hospitals train with Q-GADMM b=2, Hospital D joins at round 20, the four reach
consensus at round 127; 47 seconds, then the finished run holds for 12 before it starts
over). A banner says it is recorded and nothing is live. Every control is hidden (no
Start, Pause, Stop or Remove), and there is no join-code or sign-in page:
its landing page offers no sign-in, and `/signin` and `/app` say it is the public demo, with
no accounts, and point to watching the demo or setting up a hub. The demo's pages say the
engine's terms plainly (the agreement between neighbours, the line they must stay under).
A regular hub keeps the rule above: it never serves the demo's stream, so its `/demo` page
only says the demo runs on a demo hub.

![The demo hub: the DEMO: RECORDED, NOTHING IS LIVE banner, the loop's clock, ABOUT MEDCHAIN, and the topology of four hospitals mid-run with no training controls](docs/screenshots/demo.png)

#### The demo hub

One command, from the repository root, starts one:

```sh
make demo-hub        # = docker compose --project-directory . -f deploy/demo-hub.yml up -d --build --wait
```

then open <http://localhost:8080/demo>. It is one container of the dashboard image
running `dashboard/server/demo-hub.js`: no Postgres, directory, hospital nodes, accounts
or secrets. Its only WebSocket is the public `/demo/ws`, which carries nothing but the
recording (`dashboard/server/demo-recording.json`, made public when it was recorded: no
node addresses, no proofs' host facts, no audit details; `publicSnapshot` in
`dashboard/server/replay.js`). Every `/api` route answers 403 except `/api/auth/me`, which
says it is a demo hub; its page carries `data-hub="demo"` on `<html>`, so the UI knows
without asking (`dashboard/src/hub.js`). No patient data
is anywhere in it.

Ops notes, for whoever puts one on the internet (this repository deploys nothing itself; to run it on
Render's free plan (recommended: no card) or Koyeb's (can charge at signup), step by step, see
[docs/DEMO_HUB_HOSTING.md](docs/DEMO_HUB_HOSTING.md)):

- **Exposure.** It listens on loopback unless `DEMO_HUB_BIND` says otherwise. Put it behind
  a TLS reverse proxy that passes WebSocket upgrades on `/demo/ws`, or set
  `DEMO_HUB_BIND=0.0.0.0` only on a host whose firewall admits just that proxy.
  `DEMO_HUB_PORT` moves the published port. Behind a proxy you run, list the proxy's own
  address in `DEMO_TRUSTED_PROXIES` (comma-separated addresses or CIDR ranges), so the
  per-address limits count the address the proxy puts in `X-Forwarded-For`. List the
  proxy's exact address (the address the hub sees it connect from: with a published port,
  often the Docker bridge gateway such as `172.17.0.1`; or the proxy container's fixed
  address on a user-defined network), not a whole range: listing a range trusts every host
  in it to say who the viewer is. The header is read only from a listed proxy, so a client
  that reaches the hub directly cannot claim other addresses; an entry with a port is read
  as its address, and one that is not an address counts the viewer as the proxy itself. Without it, every
  viewer shares the proxy's address (the hub logs a warning when it starts refusing viewers
  from one private address). `DEMO_ALLOWED_ORIGIN` set to the public page's origin stops
  other sites from embedding the stream.
- **Hardening.** The container runs as the image's unprivileged `node` user, with a read-only
  filesystem, no Linux capabilities, `no-new-privileges`, 256 MB of memory, half a CPU and
  64 processes at most (`deploy/demo-hub.yml`), under its own image tag
  (`medchain-demo-hub`). It needs no volume and keeps no state: a restart just starts the
  loop again. `GET /healthz` is its health check. A limit set to anything but a positive
  whole number stops it from starting rather than being ignored.
- **Fair use.** No one client can hold the hub. Each address (an IPv6 address counts by its
  /64) gets at most `DEMO_MAX_PER_ADDRESS` (16) viewers at once and
  `DEMO_MAX_CONNECTS_PER_MINUTE` (30) new ones a minute; beyond that it is refused (429).
  So a room on one shared IPv4 address (a venue's Wi-Fi, an office) can still watch, and
  reconnecting in a loop gets no more than 30 snapshots a minute. There are at most
  `DEMO_MAX_CLIENTS` (200) viewers in all, and later ones are refused (503) until a place
  frees up; the demo page then says the demo hub is full and keeps retrying. Every
  viewer is pinged every 30 s and dropped if it does not answer. A viewer that stops
  reading is skipped while more than 512 KB waits for it, and dropped after 10 s of that,
  so a stalled client cannot grow the hub's memory.
- **Load and cost.** Each viewer gets one snapshot a second: about 88 KB of JSON on average
  (up to 121 KB at the end of the run, the same full snapshot a real hub sends). The hub
  gzips each snapshot once, for every viewer, and the page unzips it: about 17 KB on
  average and 23 KB at most. With the training run's update messages (four a second
  while the run plays), a viewer takes about 21 KB/s, about 75 MB per viewer-hour (measured).
  A full hub, 200 viewers around the clock, sends about 4 MB/s, about 10 TB a month at
  most. Filling it takes at least 13
  addresses, given the per-address cap. `SNAPSHOT_INTERVAL_MS` (1000) sends snapshots less
  often, and a lower `DEMO_MAX_CLIENTS` caps the worst case.
  **Memory** stays well under the 256 MB limit at the cap. Measured with Node 24 on macOS
  (not in the container: the image could not be built on the test machine), the idle hub
  uses about 70 MB. 200 viewers add about 5 to 15 MB (75 to 84 MB in all). 200 viewers that
  never read peak at 85 MB until the heartbeat drops them. Every viewer is sent the same
  buffers, so a viewer costs only its socket. Per-viewer compression (permessage-deflate)
  is off on purpose: it keeps a zlib stream for each viewer, and measured the same way,
  200 viewers took the hub to 238 MB. Gzipping a snapshot takes under 1 ms once a second,
  so CPU stays low too, and bandwidth sets the price. The smallest VPS plans (one vCPU,
  512 MB to 1 GB) are enough, and their included egress decides how many viewer-hours a
  month the hub serves (1 TB is about 13,000 viewer-hours).
- **Updates.** The recording ships in the image, so rebuilding the image (and re-running
  `make demo-hub`) is how a new recording goes live.

To record the network again from a running stack (it presses Start, starts `hospital-d`
once the run reaches round 5, and writes the frames into `dashboard/server/demo-recording.json`
when the run is over):

```sh
docker compose up -d --build --wait                          # A - B - C, MEDCHAIN_ADMIN_PASSWORD set
(cd dashboard && node scripts/record-demo.js)                # same MEDCHAIN_ADMIN_PASSWORD; options at the top of the script
docker compose --profile join rm -sf hospital-d              # put the stack back to three hospitals
```

Two more public pages explain MedChain to anyone, with no account: **How it works**
(`/how-it-works`: the four steps, the [architecture and round-flow figures](#how-it-fits-together),
who decides membership, and what the organiser can and can't do) and **Join as a hospital**
(`/join`: a hospital's four steps to join). Both list everything that leaves a hospital's
computer (updates, telemetry, the signed proof of origin, the model's round, residual and
held-out scores during a run, and the agreed model's weights once a run has finished at
consensus), with the [privacy limits](#honest-accounting) below and the fact that
in this release the hub hands each hospital its slice of the public UCI data. They are static
too, and have no form: the join code is typed only into the installer on the hospital's own
computer, never into a web page.

![The public How it works page: train together, share updates not rows, in four steps](docs/screenshots/how-it-works.png)

![The public Join as a hospital page: get invited, install Docker and Tailscale, run the installer, you're in; then what leaves your computer and what stays](docs/screenshots/join.png)

The dashboard has one admin account (user `admin`), created on first run from
`MEDCHAIN_ADMIN_PASSWORD` (at least 10 characters): set it before `make up`, or in
`hub.env` for `make hub`. Without it nobody can log in, and the sign-in page says to
set it and restart the dashboard.

The password is stored as a bcrypt hash. The session is an httpOnly, SameSite=Strict
cookie (12 hours; **LOG OUT** in the top bar ends it and goes back to the landing page), and Postgres keeps only its
SHA-256. Five wrong passwords from one address lock it out for 5 minutes. **INVITES**
(admin) creates and revokes the one-time codes hospitals enroll with (see
[Join with a code instead of a kit](#join-with-a-code-instead-of-a-kit)). **SECURITY**
shows each hospital's signed proof of origin.

- The **NETWORK** tab says who is in, who is online and who is ready. An attention banner leads with
  what needs attention, with **REMOVE...** for the first hospital that is not online and **GO TO RUNS**; a
  next-step card says the one thing to do next: invite the
  first hospital (a link to **INVITES**), invite one more, wait for a hospital that is not
  online (with **START ANYWAY...** beside the wait),
  start a run, or watch the run that is going. Under it are three tiles (online now, ready to train, open
  invites), the member table (each hospital's status in words: Online with when it was last heard,
  Reconnecting, Offline since HH:MM, Joined but not connected yet, Removed, or Left or removed; its usable patient
  count and its place in the training order; **REMOVE...** opens a dialog that names the neighbours that will
  bridge, says the hospital keeps its data, how it comes back (an enrolled hospital needs a new invite; a kit
  hospital stays out until you press **RE-ADMIT...** on its row), and that the removal is
  recorded under your name), the training-order diagram, and the open invites with **CANCEL**. The banner lists
  what needs attention (a hospital that is not online, a refused signed check-in, a failed run, a hospital that never took part in a run,
  updates that did not arrive).
- The five tabs are **NETWORK** (**MEMBERS**, **INVITES**), **RUNS**, **MODELS**, **SECURITY** and
  **SETTINGS**. A tab of more than one page lists its pages in a second row. The old addresses
  (`/app/audit`, `/app/assessment`, `/app/models/assessment`, ...) open the page's new home.
- **RUNS** is where runs start and end. With no run going, its **Next run** card shows what a run
  started now would use (the engine the online hospitals report, how many are online) and **START RUN**.
  The button is disabled while it could only fail, and says why beside it: with fewer than two online
  hospitals in the chain ("A run needs at least 2 hospitals online; 1 is online now.", with a way to
  invite one), while a hospital in the chain is not online (it reads "Reconnecting" for its first minute
  without a heartbeat, then "Offline since 09:12 (3 h ago)": a run would wait for it at every round),
  while the hospitals report different engines, or while the dashboard has no live connection. For a
  hospital that is not online the card offers two separate ways on: **REMOVE ON NETWORK...** and
  **START ANYWAY...**. Start anyway opens a confirmation that names who the run goes without and what it
  costs, needs an explicit "I understand" tick before its (never primary) button works, and says the
  start is recorded in the activity log with your name, the time and which hospital was not online; the
  server's guard and its forced-start audit entry are unchanged. **START A RUN** on the Network tab's next
  step opens the same dialog.
- While a run is going, **RUNS** shows its round of the round limit, how close the hospitals are to
  agreeing (the per-edge residual chart, explained in words), each hospital's status only (Training,
  Paused, Not answering, Offline since...; never a hospital's scores or curves), the bytes sent this
  round, and **PAUSE** / **RESUME** and **STOP** (with a confirmation; it ends the run on every hospital).
  When the run is waiting for a hospital that stopped answering, a card says for whom, since when and
  until when it waits, with **REMOVE ... AND CONTINUE...** and **STOP RUN** on the card itself.
- Once a run is over, **RUNS** says how it ended in plain words: agreed (at which round), finished all its
  rounds, ended without agreement (its round limit, or a hospital that did not come back within the wait
  limit), stopped (and whether it was waiting for someone), or failed, with what to try next; a forced
  start and a hospital removed during the run are named too. Under it, the **consensus model** card shows
  the run and round, the largest residual between neighbouring hospitals, the held-out ROC-AUC and
  accuracy (each hospital scores its copy on its own held-out patients; the card shows their
  patient-weighted mean) and, only once the run has finished at consensus, the agreed model's largest
  weights. The dashboard reads each node's `GET /model` status and never a hospital's weights until every
  hospital in the chain (a quiet one too: no heartbeat filter, so an unreachable member keeps the weights
  hidden until it answers or the organiser removes it, with the directory's
  `POST /admin/members/<id>/remove`, which marks its row out of the chain; no hospital can mark another
  one out) answers, is on the run, reports `consensus` by its own state and stopped on the same round;
  then it releases and reads one hospital's copy of the agreed model (`POST /model/release`, then
  `GET /model?weights=true`), keeps it for that run, and averages nothing.
- The **run history** on **RUNS** lists recent runs (`GET /api/runs`, from the `runs` table and the
  hospitals' run events in the audit log: names, rounds and outcomes only) with result tags such as
  "Agreed at round 212", "Ended without agreement", "Waited too long", "Stopped at round 120",
  "Started without St Mary's" and "Went on without Northfield Clinic (removed)".
- The per-hospital training monitor and the communication page are no longer in the organiser console
  (each hospital's curves belong to that hospital); the read-only demo still shows them.
- **SECURITY** is the activity log in sentences, what the hub can and can never see, and
  each hospital's signed check-ins (see [Security and the audit log](#security-and-the-audit-log)).
- **SETTINGS** shows this hub's settings as it was installed, in cards: where hospitals reach
  it (`HUB_ADDRESS`), how long an invite lasts, when a quiet hospital counts as offline
  (`HEARTBEAT_STALE_S`), the install scripts' release (`INSTALLER_VERSION`) and the version
  each hospital runs (from its signed check-ins), the signed-in account and how long a session
  lasts. None of them can be changed from the console yet.
- The hub has **no risk assessment page**: a patient's readings must not travel to another
  hospital's computer. Scoring a patient is done on the hospital's own node (step 3).

The Overview (the console's home before the Network tab replaced it) on a fresh hub, and during a run, and the
Start dialog. (These three were captured from the dashboard UI fed a sample snapshot, not from a live stack; the
Start dialog shot predates the Runs tab and its button now reads START RUN.)

![Overview on a fresh hub: next step "Invite your first hospital", START A RUN disabled with "A run needs at least 2 hospitals online; none are online now."](docs/screenshots/overview-empty.png)

![Overview during a run: TRAINING: ROUND 42 OF 200, four hospitals online, network loss, bytes this round, proofs verified, the chain and the network loss chart](docs/screenshots/overview.png)

![Start a training run dialog: the configured engine (Q-GADMM b=2), the four online hospitals, CANCEL and START TRAINING](docs/screenshots/start-dialog.png)

The per-hospital cards show each hospital's loss on its own held-out patients.
Some hospitals improve; a hospital whose patients differ most from the rest can
end slightly *worse* on its own held-out split than after its first local round,
because agreeing on one shared model costs it a little local fit. The network
training loss (all chain members' training rows, weighted by patients) is the
objective the chain minimises, and it falls to the centralized optimum.

The dashboard only observes. Its buttons send a single request to one live
node, which floods it to the others, just like the `curl` above. What the hub
(dashboard, observer and directory) can see: each hospital's training numbers
(loss, accuracy, row counts, round, edge residuals, bytes sent), heartbeats,
audit events, the signed proof of origin and, once every hospital on a run has
finished at consensus, a hospital's copy of the agreed model (the dashboard
fetches one; the hub holds every node's control token, so it could fetch each
hospital's copy, which differ only within epsilon). What it cannot see, on a TLS
network: any patient row, any update on the wire between hospitals, and any
hospital's model weights while that hospital is still training (a node serves
its weights only once its own run completed at consensus and the organiser
released it). Two limits: a hospital whose every neighbour forges residuals can
be made to stop early and count as at consensus (see "Forged residuals" below);
the dashboard then shows no model while other hospitals still train, but if every
hospital on the run was made to stop early, the one released is in-training.
Without TLS, the shared secret also opens `GET /model` and the peer
`GET /snapshot`, so anyone holding it can read a node's model mid-run.

**Mixed versions.** A node from before this rule (no `"model_api": 2` on
`/status`) sends its weights with every `GET /model`, so this dashboard never
calls `/model` on it: it reads only that node's `/status` (numbers, no
weights), lists it as an older version on the card, and shows no final model
for a run it takes part in. An older dashboard against nodes with this rule
leaks nothing, but its card stays empty. Upgrade every hospital to show the
agreed model. The dashboard
never coordinates training, so stopping it does not affect a running round.

### 3. Assess a patient (optional)

The hub's console does not score patients: a patient's readings must not
travel through the hub to another hospital's computer. Call your own node
directly. The `/assess` endpoints need the same control token as `/round/*`
(hospital-a's, here):

```sh
curl --cacert .pki/ca.crt -X POST https://localhost:8001/assess \
  -H 'Content-Type: application/json' \
  -H "X-MedChain-Admin: $TOKEN" \
  -d '{"age": 58, "gender": "male", "height": 172, "weight": 88, "ap_hi": 150, "ap_lo": 95,
       "cholesterol": 2, "gluc": 1, "smoke": true, "alco": false, "active": false}'
```

The response has `prediction`, `confidence` (the blended probability in %),
`rf_confidence`, `xgb_confidence`, `threshold`, `risk_tier`,
`critical_factors`, `moderate_factors`, `lifestyle_factors` and the model's
held-out metrics. `cholesterol` and `gluc` are 1 (normal), 2 (above normal) or
3 (well above normal).

| Endpoint | Body | Returns |
| --- | --- | --- |
| `POST /assess` | patient JSON as above | assessment JSON |
| `POST /assess/pdf` | patient JSON | PDF report |
| `POST /assess/ecg` | multipart field `ecg` (PNG/JPG of a 12-lead ECG printout) | class, confidence, per-class probabilities |
| `POST /assess/ecg/pdf` | multipart field `ecg` | PDF report |

```sh
curl --cacert .pki/ca.crt -X POST https://localhost:8001/assess/ecg \
  -H "X-MedChain-Admin: $TOKEN" -F ecg=@my-ecg.jpg
```

How the models work:

- **Tabular ensemble** (`node/assess/`): the same feature engineering as
  HEALIGRAM (age groups, BMI and BMI category, pulse pressure, hypertension
  stage, two interaction terms), a class-balanced RandomForest and an
  isotonic-calibrated XGBoost, blended `0.4 * RF + 0.6 * XGB`. A blended
  probability of 30% or more is positive. Positives at 85% or more are
  **HIGH**, other positives are **MODERATE**, and the rest are **LOW**. It is
  trained on the Kaggle Cardiovascular Disease dataset (70,000 patients,
  general and international). The node image trains it at build time. Held-out
  ROC-AUC is about 0.80, and accuracy is about 68% at the 30% threshold.
- **ECG classifier**: an ImageNet-pretrained ResNet18 with a 3-class head,
  fine-tuned on the Mendeley ECG Images dataset (928 printouts from a
  cardiology institute in Multan, Pakistan; CC BY 4.0). It runs under ONNX
  Runtime, so nodes do not need torch. The trained model is committed as
  `models/ecg-resnet18.onnx`. To retrain it, run
  `pip install -r requirements-ecg-train.txt`, then
  `python3 data/prepare_ecg.py`, then `python -m node.assess.train_ecg`.

Neither dataset is Indian-sourced. Provenance and licenses are in
`data/README.md`. The output is a screening aid, not a diagnosis.

### Kill-and-rejoin demo (optional)

This is the *unplanned* case: a hospital that dies without notice. (A planned
departure is different; see [Joining and leaving](#joining-and-leaving).) Start a
run, then kill hospital B (position 2, a TAIL node) while it trains:

```sh
TOKEN=$(docker compose exec -T directory python -m node.control hospital-a)
curl --cacert .pki/ca.crt -X POST https://localhost:8001/round/start \
  -H 'Content-Type: application/json' \
  -H "X-MedChain-Admin: $TOKEN" \
  -d '{"rounds": 400}'
sleep 4
docker kill hospital-b
```

Within about 15 seconds the **Network** tab says **Needs attention**: `Hospital B is
reconnecting (connection lost 15 s ago)`, and how many updates did not arrive in the
current round. B stays in the chain: a crash is not a departure, so nothing is
rewired. (These screenshots are from the three-hospital MVP's Topology page, which the
Network tab has since replaced.)

![Topology after docker kill hospital-b: B is down, A and C are alive (gossip-baseline MVP dashboard)](docs/screenshots/kill-topology.png)

Hospitals A and C (B's neighbours, both heads) **stop at the round they were in
and wait for B**; neither trains on without it. About 6 seconds after B's update
was due, each one's `GET /status` shows `waiting` (`for: ["hospital-b"]`, since
when, and when the run gives up), the audit log has a `run_waiting` row, and the
dashboard's next action reads "Run ... is waiting for Hospital B". See
[When a hospital drops out mid-run](#when-a-hospital-drops-out-mid-run) for
everything a run does then.

The audit log records the failed sends:

![Audit log after the kill: neighbour unreachable rows from hospital-a and hospital-c to hospital-b (gossip-baseline MVP dashboard)](docs/screenshots/kill-audit-log.png)

(These two screenshots are from the gossip-baseline MVP. Back then a restarted
node only joined the next run, and A and C trained on without B; since R15 they
wait.)

Bring B back:

```sh
docker start hospital-b
```

With the ADMM engines, B reloads its last checkpoint, resyncs its mirrors from
its neighbours with one `GET /snapshot` each (audited as `snapshot_resync`,
with the byte cost) and rejoins the run at the round after the one A and C held
at; they go on by themselves (`run_wait_ended`), and the residuals resume falling
to consensus. With `engine: gossip` (no checkpoint) B rejoins at the round A and
C held, with a fresh local model, and the run goes on.

### Stop

```sh
docker compose down        # add -v to also delete the Postgres data and checkpoints
```

## How it fits together

<p align="center">
  <img src="docs/figures/system-architecture.svg" alt="MedChain at a glance: an organiser hub (dashboard, observer and database, directory, certificate authority) that trains nothing; hospitals in a chain train on their own data and send only signed 12-byte Q-GADMM updates (b, R, q) to their neighbours over Tailscale; a new hospital joins with a join code" width="760">
</p>

<p align="center">
  <img src="docs/figures/qgadmm-round-flow.svg" alt="One Q-GADMM round on a chain A - B - C: (1) the head hospitals A and C train and send B a 2-bit packet; (2) B rebuilds their snapshots, trains and replies; (3) both ends of each link update the same correction lambda with no extra message; (4) rounds repeat until every link's gap stays below 0.001 for 3 rounds (round 69 in a real run, 48 bytes per round)" width="860">
</p>

- **One node image, config decides identity** (`config/hospital-*.yaml`: node_id,
  port, address, directory, keys, engine settings, data_slice; or the same from
  the environment, `node/settings.py`). The topology is a
  chain of any length that the directory (`directory/`) assigns and changes at
  round boundaries; a node can also be given a static chain in its YAML.
  Addresses can be overridden from the environment (see
  [Running on separate machines](#running-on-separate-machines)).
- **Peer-to-peer rounds**: a start request floods from the node that receives it;
  the gossip baseline's loop is `node/runner.py`, the ADMM engines' head/tail loop is
  `node/qgadmm/scheduler.py`. A neighbour that stops answering is waited for, never
  skipped ([When a hospital drops out mid-run](#when-a-hospital-drops-out-mid-run)).
- **Swappable engine** (`node/engine.py`, registry in `node/engines.py`):
  `train_round()`, `package_update()`, `apply_neighbor_update()`, `evaluate()`.
- **Checkpoints**: the ADMM engines pickle their state every `checkpoint_every`
  rounds to a per-node docker volume (`/checkpoints`); a restarted node rejoins its
  run from there.
- **Identity and transport**: HTTPS on every link, an Ed25519 signature on every
  `/update` and `/snapshot` (`node/security.py`), and directory-signed membership
  documents (see [Security between nodes](#security-between-nodes)).
- **Who may call what**: peers are known by their pinned client certificates;
  `/round/*`, `/assess*` and `GET /model` take that node's own control token
  (the dashboard's credential on it; never the hub's admin token); `/membership/leave` takes only the node itself or the
  directory (see [Security between nodes](#security-between-nodes)). `/health`,
  `/status`, `/metrics` and `POST /membership` (accepted only with the
  directory's signature) stay open.
- **Observer service and dashboard**: nodes push their telemetry to the observer
  (`observer/`, `POST /ingest`), which writes Postgres; the dashboard reads it.
  Neither coordinates training. The dashboard's buttons relay a
  single start/pause/resume request to one node in the chain, which floods it to the
  others (Stop goes to every alive node, so it gets past a dead one); it learns about each `/update` from the `updates_meta` rows the nodes
  report. Killing the dashboard does not affect a run (tested). It follows
  membership from what the nodes write: the Network tab's training order draws the current chain
  in order, the consensus panel shows only the current links and resets with each
  change, the network training loss averages over the members of each round's
  chain, and the communication page shows the current hospital and link count and
  each round's hospital count.
- **Risk assessment is separate from training** (`node/assess/`): its models
  are trained centrally, not by the training engines. It is called on the node
  itself; the hub's dashboard does not relay patient inputs. The node stores
  nothing it scores. `/status` reports whether each model is loaded.

## Joining and leaving

The chain is not fixed. Hospitals join and leave while the system keeps
running, and the model state is handled, not just the connections.

**Chain of N, not a ring.** Any number of hospitals, odd or even: positions
1, 3, 5, ... are the HEAD group and 2, 4, ... the TAIL group, so every link joins
a head to a tail and Q-GADMM's two-phase schedule (heads, then tails) holds at
every length. A ring is deliberately not used: it only splits into two
alternating groups when the hospital count is even.

**Only at a round boundary.** Every membership change is a numbered *epoch* with
the round it takes effect at; every member switches on that same round, never
mid-round. A new link starts at `lambda = 0`; a removed link's `lambda` (and
mirror) is discarded; links that survive keep theirs. Because a quantized update
is decoded relative to the shared `theta_hat`, a new neighbour cannot decode
anything until it has the other side's full snapshot, so both ends of a new link
first exchange one full-precision snapshot (`GET /snapshot`, the same resync
rule a rejoin uses, audited as `snapshot_resync` with its byte cost), and no
quantized packet crosses the link before that. Consensus detection restarts on
the new chain: a stop agreed on the old chain is dropped, and the dashboard's
**CONSENSUS REACHED** pill resets.

**Join (append-only).** A new hospital registers with the directory. While a run
is going, the directory appends it at the end of the chain, from a round
boundary a few rounds (`margin_rounds`) ahead of the round the members report, and
tells every member. That report is a member's own unauthenticated `/status`, so the
directory drops a malformed one, does not believe a round past the run's length, and
takes the median member's round, never the furthest; a hospital that leaves or is
removed has no say in when that happens. Appending is the only placement mid-run: inserting a hospital in
the middle would flip the head/tail role of every hospital after it. The new
node learns the run from its neighbour, starts from that neighbour's published
model, and trains with the others from that round. In the demo stack:

```sh
docker compose --profile join up -d hospital-d      # A - B - C  ->  A - B - C - D
```

**Planned leave (chain repair).** A leaving hospital asks the directory to take
it out at the next boundary and tells its two neighbours directly; they bridge
to each other with a new link (`lambda = 0`, snapshot exchange, as for a join),
and the chain heals instead of splitting into two dead ends. Hospitals after the
gap move up one position, so their head/tail roles flip, all on the same round.

```sh
docker compose exec hospital-b python -m node.leave  # A - B - C - D  ->  A - C - D
```

**A leave is kept.** The node writes it to its state dir (`<node id>.left.json`)
and the directory records it too, so a restart, a reboot or an installer re-run
does not put the hospital back: the node stays idle and says so in its logs and
on `GET /status` (`registration.state: left`), and the directory answers `409`
to a registration from a hospital that left, even one that lost its state dir.
Only its own operator brings it back, with `python -m node.leave --rejoin`
followed by a restart; that registration tells the directory it is an explicit
rejoin. This holds for a leave the organiser asks for from the dashboard
(`POST /admin/members/{id}/leave`) too: it goes through the hospital's own
leave, so that hospital also stays out until its operator rejoins, and the
organiser has no way to undo it. To take a hospital out in a way the organiser
can undo, use **Remove** instead (a kit hospital then stays out until the organiser
presses **Re-admit**; an enrolled one is forgotten and needs a new join code).
`python -m node.leave` returns once the chain no longer has the hospital, so the
commands printed for a hospital run it and then stop the node.

**A crash is not a departure.** A hospital that dies without notice stays in
the chain, and the run waits for it (below). Only a planned leave, or the
organiser's Remove, rewires the chain.

### When a hospital drops out mid-run

A run of N hospitals never silently becomes a run of N-1. If a hospital stops
answering in the middle of a run (its computer is off or restarting, its network
or VPN is down, its node crashed), this is exactly what happens:

1. **The run pauses at the round boundary.** Every round ends only when each
   neighbour still in the chain has sent its update for that round and has taken
   this hospital's. A neighbour that is late is waited for, never skipped. After
   `round_timeout_s` (6 s) without its update the run is *waiting*. Nothing trains
   on, and the hospitals further along the chain stop too, one round later at
   most, because they wait for their own neighbours in the same way.
2. **Everyone can see whom it waits for, and since when.** Each waiting hospital's
   `GET /status` has `waiting`: `for` (the hospital that dropped), `names`,
   `since` and `since_round`, `round`, `neighbours` (why each late neighbour is
   late), `waited_s`, `wait_limit_s` and `gives_up_at`. A neighbour that is alive
   but itself waiting says whom it waits for, so the hospitals further along the
   chain name the one that actually dropped, not the neighbour in between. The
   audit log has `run_waiting`. The dashboard's run carries the same as
   `run.waiting`, and its next action reads "Run ... is waiting for St Mary's:
   paused at round 186 since 10:41; nothing is lost. It continues by itself when
   it is back, and ends without agreement at 12:41 if not."
3. **Nothing is lost.** Nobody trains on a partial round, and an update that did
   not get through is kept and sent again every `wait_retry_s` (2 s). If the
   update arrived but its answer was lost on the way back, the resend gets the
   same answer as the first copy ("counted on time"), so both ends of the link
   still take the same step. A packet the neighbour refuses for good (a bad
   packet from a sender it has authenticated) is dropped at both ends for that
   round, and the answer says so (`X-MedChain-Refused: final`). Any other
   refusal leaves the neighbour still waiting for it, so it is sent again. A
   hospital's data never leaves it in any case.
4. **It continues by itself when the hospital is back.**
   - If only the connection dropped, the held round finishes exactly as it would
     have: no round is degraded, run twice or skipped, and the models end up
     identical to those of a run that was never interrupted (tested: bit for bit).
   - If the computer restarted, an ADMM node reloads its last checkpoint, fetches
     its neighbours' current models (`GET /snapshot`) and rejoins at the next
     round. The held round closes without it (one `round_degraded` row on each
     neighbour, saying it rejoined) and is never run twice.
   - A restarted `engine: gossip` node has no checkpoint. It rejoins at the round
     its neighbours hold, with a fresh local model, which the next rounds'
     averaging pulls back towards theirs (`rejoined_run`). No round is
     degraded or run twice.
   - Either way `run_wait_ended` records how long the run waited.
5. **It gives up after the wait limit.** The limit is `timing: wait_limit_s` in
   the node config (or `RUN_WAIT_LIMIT_S`), 7200 s (2 hours) by default. Every
   wait in the run counts toward it, so a hospital that keeps dropping out cannot
   hold a run forever. Time the organiser has the run paused does not count. At
   the limit the run ends as **ended without agreement**, with
   `run_end: {reason: "wait limit", waiting_for, waited_s, round}` in `/status`
   and a `run_ended_without_consensus` audit row with `ended: "wait limit"`.
   Each hospital ends at its own limit. Nothing a neighbour says ends another
   hospital's run: a neighbour whose copy of the run ended (at its own limit, by
   a Stop, or by a failure) is waited for like a silent member, and named with
   how it ended. Every hospital keeps its data and its own progress. No agreed model comes out of
   such a run, so the dashboard never publishes one.
6. **While it waits, the organiser can:**
   - **Stop the run** (the bar's Stop). It goes to every hospital directly.
   - **Remove the hospital** on the Network tab (`POST /admin/members/{id}/remove`). The
     directory audits `member_removed` with who did it and issues a signed chain
     without that hospital. Its neighbours stop waiting for it as soon as they
     hold that document, and record `run_wait_ended` with `outcome: "removed"`.
     The run then goes on with the smaller chain: up to the scheduled boundary
     each neighbour logs a `round_degraded` row naming the removal, and from the
     boundary the two neighbours bridge to each other. This is always an
     explicit, recorded act of the organiser, never automatic.

A hospital's own leave (`python -m node.leave`) works the same way as Remove.
A neighbour that has already finished the run, at the agreed stop or at the
round limit, is not waited for. The dashboard learns of a wait from the
`run_waiting` rows. A node writes a new one when the hospitals it waits for
change, and when its give-up time moves by more than 5 s (an organiser pause
moves it later), so the time the dashboard shows stays current.

Where a hospital is placed affects how fast the chain agrees: a longer chain
needs more rounds (in the committed experiments, consensus takes about 69
rounds for three hospitals and about 160 for five at b=2). That is expected, not
a bug. The ADMM penalty is `rho: 5`, which reaches consensus at b=2 on every
chain length tried (3, 4 and 5 hospitals); the old `rho: 24` stalls just above
epsilon on four or more.

### The directory

`directory/` is a small FastAPI service with three membership calls: `POST /register`,
`POST /leave` and `GET /membership` (plus `POST /enroll` for join codes, below). Be clear about what it is: it **does
coordinate membership**. It decides where a new hospital goes in the chain and
tells the existing hospitals who to connect to, so it is more than a phone
book. It is a **single point of failure for joins and leaves, not for
training**: nothing in a node's round loop calls it, so if it goes down, the
hospitals already in the chain keep training uninterrupted (tested), and only
joining and leaving wait for it to come back.

A hospital that **restarts** while the directory is down (a crash, a laptop
reboot) can still rejoin. Every node saves the directory-signed membership
documents it holds to its data directory (`data_path`, default the checkpoint
directory). The chain epoch in them goes up on every join, leave (bridge) and
re-registration. On restart, if the directory is unreachable, the node offers
its saved chain to its saved neighbours (`POST /membership/rejoin`, over pinned
TLS). A neighbour accepts only if:

- the epoch it presents is the neighbour's own latest epoch, so the chain has not
  changed, and its saved document for that epoch has the same hash as the
  neighbour's; and
- the node connects with the TLS key on record for it.

If either check fails, the node waits for the directory, as before, and never
trusts stale state (tested both ways). In the Step 0 reproduction (A-B-C, the
directory stopped and B killed and restarted at round 12), A used to run to
the 400-round limit with 381 rounds degraded. It now reaches consensus at
round 86 with 17 degraded.

- It never sees model weights and never runs or influences training. Members'
  public `GET /status` (run id, round, agreed stop) is all it reads, to pick the
  round boundary for a change. Those answers are untrusted: malformed or
  out-of-range ones are ignored and the departing hospital is not asked, so a
  hospital cannot block its own removal. The run is the one more than half the
  answers name; on a tie the change is refused (503: a joining node retries, the
  organiser tries again, and a removed hospital is not forgotten until it goes
  through) rather than trusting one member. Known limit: with an even number of answers, half of them colluding can
  still push a change past the run's end, and every later change in that run
  then waits behind it. In a chain of three or fewer hospitals that is a single
  member (a removal leaves two answers); removing one of five leaves four
  answers, two of which suffice. A bound the directory observes itself is
  follow-up work, together with k-of-n run control.
- Its storage is its own SQLite file (the `directory-data` volume): every
  membership document it issued, and a log of registrations, joins, leaves and
  failed authentications. It is separate from the Postgres the dashboard reads,
  so "the dashboard is not a coordinator" stays true: the dashboard draws the
  chain from what each node reports about itself (`nodes.epoch`, `chain`,
  `in_chain`) and never talks to the directory.
- Registration needs the hospital's own pre-shared credential
  (`Authorization: Bearer ...`); the directory stores only its SHA-256 hash, in
  `hospitals.yaml`, which also gives the placement order between runs. A wrong
  credential, or one hospital's credential used to register as another, is
  refused, so nothing else on the network can join the chain.
- Every membership document is signed with the directory's Ed25519 key. Nodes
  verify the signature whoever delivers it (the directory, the leaving hospital,
  or a neighbour that has a newer epoch), so changes can travel peer to peer and
  nobody can forge one.
- The membership history is a **tamper-evident log, not a blockchain**: each document carries the hash of the one before it, neighbours compare the hash of the document they run on in every signed update (`X-MedChain-Log-Head`), and two different documents for one epoch raise `membership_equivocation` and pause the run (tested). Today's limits: one online directory key still signs every change alone, so it can still fork the history or place its own node beside a hospital; this only makes a fork *noticed* where the two histories meet (neighbours, a rejoin, a forwarded document), and hospitals that never exchange packets are not compared. Co-signed (k-of-n) entries and a replicated ledger are a later stage.

### Security between nodes

A checksum only catches accidental corruption: someone who controls the wire can
change the bytes and recompute it. That was acceptable inside one Docker network;
it is not once hospitals run on separate machines. So:

- **TLS on every link, pinned to identity.** Nodes and the directory serve HTTPS
  with certificates from the network CA. Certificate verification stays on, but a
  peer is identified by its certificate's key, not by the address it was dialled
  at (`node/pinning.py`). Each hospital registers its key's SHA-256 pin with the
  directory. The registration uses its own kit credential and must connect with
  that very certificate. The directory publishes the pin in its signed membership
  documents. The directory's own pin comes from each hospital's kit
  (`directory.tls_pin`), never from the directory.
  - **The dialler** checks the server's key right after the handshake, before
    sending anything.
  - **The receiver** asks for a client certificate and checks it against the pin
    of the hospital the caller claims to be, on `/update`, `/snapshot`,
    `GET /membership`, `/membership/rejoin` and a neighbour's `/round/*`.
  - **On a mismatch** the connection is refused with a message that says what to
    do (e.g. "hospital-b's TLS key changed ... re-register it with the directory").
    It is audited as `tls_pin_mismatch` and never falls back to checking the
    hostname.
  - **When the directory is down**, the pins still work: they come from the signed
    documents each node already holds.
  - **Plain HTTP** is not served at all. The dashboard's relay still checks node
    certificates by address.
- **Signed updates.** Every `/update` carries an Ed25519 signature over the
  body's SHA-256 and every `X-MedChain-*` header that steers training (run,
  round, sender, receiver, sequence, snapshot fingerprints, residual view, stop
  proposal, epoch, membership log head, model spec hash). The receiver checks it with the sender's
  public key, which it learned from the directory's signed membership document.
  A tampered packet
  (even with a recomputed checksum), an injected header, a packet signed by
  another key, one replayed to another node, or one from a sender with no key on
  record is rejected and audited as `update_rejected` (tested). `GET /snapshot`
  responses are signed the same way, since a snapshot replaces a mirror
  wholesale. An ADMM node also refuses an update or a snapshot whose
  `X-MedChain-Model` hash is not its own model spec's (`409`, audited), so two
  hospitals running different models never mix weights.
- **A signed packet is still checked**, since a member can be buggy or hostile.
  An `/update` body longer than the engine's largest packet is refused unread
  (`413`). A packet for a round far beyond the node's current one is dropped
  unbuffered. A packet of another bit width, with a range above the per-round cap,
  or with non-finite values is refused before it is buffered (`400`). A packet
  or snapshot that would not leave finite, bounded values is dropped and
  resynced.
  None of these fails the run (`update_rejected` / `snapshot_rejected`). A stop
  round proposed by another hospital is adopted only once this node has
  detected chain-wide consensus itself: 3 consecutive rounds with every edge
  below epsilon, its own edges counted only on rounds whose update exchange
  completed. A proposed round that has already passed is dropped. A node that
  did not detect consensus itself ends `ended_without_consensus` and audits
  `run_ended_without_consensus` (`converged: false`), never `run_completed`
  (`tests/unit/test_hostile_peer.py`). Known limits:
  - **Steering within the caps.** The checks stop NaN, inf, malformed packets,
    one-shot jumps and runaway magnitudes. They do not stop a neighbour from
    biasing a hospital with valid in-cap packets, for example by ramping its
    claimed model by up to the cap each round, or holding it at a modest wrong
    value. That needs Byzantine-robust aggregation, which is follow-up work.
  - **Forged residuals.** A hostile hospital can still pre-fill residuals for
    edges it does not own (both endpoints are not this node's neighbours; the
    first relayed value wins). The stop gate limits this: a node stops early
    only after it detected consensus itself, on rounds where its own edges were
    freshly exchanged and below epsilon. That proves only the edges to honest
    neighbours. A hostile neighbour can zero its own edge with you by echoing
    your model back, and forge every residual it relays. So a hospital whose
    every neighbour is hostile can be made to stop at any round, logged as
    converged: for example a chain end next to the attacker stopped at round 16
    instead of 88 (`test_a_forging_only_neighbour_can_still_end_a_leafs_run_early_a_documented_limit`).
    A hospital with at least one honest neighbour stops only once that honest
    edge has converged too; an attacker can then trim the remaining lead rounds.
    Authenticated per-edge residuals are follow-up work, together with the
    ledger / k-of-n run control. Privacy consequence: a hospital made to stop
    early counts as at consensus by its own state, so `GET /model?weights=true`
    would serve its in-training model once the organiser released it. The
    dashboard releases only when every hospital on the run stopped at consensus
    on the same round, so one early-stopped hospital next to honest ones is never
    asked (`test_a_forged_consensus_does_not_open_the_weights_gate`); a chain in
    which every hospital was made to stop early still publishes an in-training
    model.
  - **Upgrade every hospital together.** A node from before these checks still
    adopts any proposed stop at once, and new nodes relay unverified proposals,
    so old nodes stay exposed until all are upgraded. An old proposer also gives
    a shorter lead, so a new node may miss its stop and run on alone.
  - **The gossip baseline** checks only the size and finiteness of a
    neighbour's weights, so one finite but absurd packet can still ruin its
    model. It is the comparison baseline, not the production engine.
- **Who may start, stop or take a hospital out.** No secret is shared by the
  whole network: a hospital that enrolls with a join code never receives one,
  and a kit carries none. Each endpoint checks:

  | Endpoint | Accepted from |
  | --- | --- |
  | `/update`, `/snapshot`, `GET /membership`, `/membership/rejoin` | a chain member, by its pinned client certificate |
  | `/round/start`, `/pause`, `/resume`, `/stop` | the dashboard, with that node's own control token (`X-MedChain-Admin`); or a neighbour passing the flood on, by its pinned certificate |
  | `GET /model` | the dashboard, with that node's own control token |
  | `/assess*` | that node's own control token (the dashboard no longer calls it) |
  | `/membership/leave` | the node itself (`python -m node.leave`: a loopback call presenting the node's own certificate), or the directory relaying the organiser's request (`POST /admin/members/{id}/leave`, with its pinned certificate) |

  The control token is the dashboard's credential on one node: HMAC-SHA256 of
  the node's id under the hub's node control key (`node/control.py`), which the
  directory makes on first start and the dashboard reads. Each node learns only
  its own token's SHA-256 when it registers (kept in its data folder, so a
  restart while the directory is down still knows it). A hospital can log what
  the dashboard sends its node, so that token opens its own node and nothing
  else: not another hospital, and not the directory's admin API, which takes
  only the hub's admin token, a separate secret that never leaves the hub
  (`tests/unit/test_enroll.py::test_what_a_hospital_sees_from_the_dashboard_opens_neither_the_directory_nor_another_node`). So the shared secret alone no longer lets anyone evict a peer through its
  `/membership/leave` or start or stop a run, and a caller with no certificate
  can no longer stop a run; both are tested
  (`tests/unit/test_membership.py::test_a_member_cannot_evict_another_or_stop_the_run`),
  and refusals are audited (`leave_refused`, `call_refused`). What a member can
  still do, a known limit until k-of-n run control: an adjacent hospital (a
  current or scheduled chain neighbour) presenting its own pinned certificate can
  call `/round/stop`, `/pause` and `/resume` on a neighbour, which floods them on
  to the whole chain. That call is pinned and audited under its name, never
  anonymous.
- **The demo stack** publishes every port on 127.0.0.1 only, so nobody else on
  the same Wi-Fi can drive it or see its dashboard. On the hub (`make hub`) the
  dashboard is on loopback too, and the directory and observer listen on the
  Tailscale address (`HUB_BIND_IP`).
- **Without TLS** (local development, a static chain), `shared_secret` in the
  node config is required and is the only check between peers; it also opens
  `/round/*`, `/assess*` and `/model`. With TLS it is optional and grants nothing.

The demo issues everything itself (`scripts/pki.py`: a self-signed CA,
certificates, signing keys, credentials). **For a real deployment**, issue the
node and directory TLS certificates from the hospitals' own PKI (or an
enterprise CA they trust) and keep any CA key offline; generate each signing key
on the hospital's own machine and register only its public half; deliver each
directory credential out of band and rotate it like a password; restrict the
node and directory ports to the hospitals' private network (a mesh such as
Tailscale is still worth it for NAT traversal). Keep the hub's admin token and
node control key (`/hub/admin_token` and `/hub/node_control_key` in the
`hub-secrets` volume) as private as the dashboard's password: the first mints
join codes and removes hospitals, the second starts and stops runs. To rotate
either, delete its file and restart the directory and the dashboard; after a new
control key, each node picks up its new hash when it next registers (restart the
nodes). Releases before the control key sent the admin token itself to every
node; a directory that finds an admin token but no control key replaces the
token once, as it makes the key.

**Upgrading a running network:** after upgrading the hub, restart every hospital
node. A node learns its control-token hash only when it registers at startup, so
until it is restarted it still trusts the old admin token (which every member
saw) and rejects the dashboard's new per-node control token (Start, Pause, Stop
and the model card return 401). A node restarted while the directory is
unreachable keeps the old hash, so restart it again once the directory is up.

## Engines

`engine:` in `config/hospital-*.yaml` (same value on every node) picks one:

| `engine:` | Label in UI and logs | What travels per message (d = 16 parameters) |
| --- | --- | --- |
| `qgadmm` | `Q-GADMM (b=2)` (`bits:` 2, 4 or 8) | `ceil(b*d/8) + 8` bytes: b-bit stochastic quantization of `theta - theta_hat`, plus `b` and `R` |
| `gadmm_fp` | `GADMM full precision (float32 deltas)` | `4*d + 8` bytes: the same algorithm with quantization skipped |
| `gossip` | `naive gossip baseline` | `8*d` bytes: the raw float64 weights, averaged with the neighbours' |

Switch engines by editing `engine:` in every config and recreating the nodes
(`docker compose up -d --force-recreate hospital-a hospital-b hospital-c hospital-d`).
The ADMM settings sit next to it: `rho` (5), `alpha` (1.0), `bits` (2),
`local_epochs` (50 full-batch Adam steps per primal step), `lr` (0.01),
`epsilon` (1e-3), `checkpoint_every` (5) and `seed` (42, plus a per-hospital
offset). The gossip baseline ignores them. The chain order comes from the
directory; a node without one can instead list `chain` (the node order 1..N) and
`neighbours` in its YAML, which is what the in-process tests do.

`model:` (env `MODEL`, same value on every node) picks what the ADMM engines
train (`node/qgadmm/model_spec.py`). `linear` is the default: the d = 16
logistic regression every figure here uses. `mlp` is a 15 -> 32 -> 1 ReLU
network (d = 545) that starts every hospital from the same seeded point. The
engines see either one only as a flat `theta` (torch's `parameters_to_vector`
order), so the quantizer, wire format and scheduler are unchanged.

`block_size:` (env `BLOCK_SIZE`, Q-GADMM only; default 0) gives each block of
that many consecutive coordinates its own quantizer range `R_k`, so one large
layer no longer coarsens the grid of every other. A packet then costs
`ceil(b*d/8) + 8 + 4 + 4*ceil(d/B)` bytes: the header's `b` field carries a
"per-block" flag, followed by `B` and one float32 range per block. With 0, or a
block size of at least d, the packet is the single-range format byte for byte.
Measured on the MLP over hospitals a-b-c (rho 50, 200 rounds), b=2 with one
range leaves the chain at a residual of 27; one range per 16 coordinates brings
that to 1.4 (289 bytes a packet instead of 145). That is still not consensus:
b=4 with one range reaches 0.05 at 281 bytes, so use `bits: 4` or more with the
MLP.

### How Q-GADMM runs on the chain (`node/qgadmm/`)

- `state.py`: chain positions for any N (odd = HEAD, even = TAIL; the boundary nodes 1 and N
  have one neighbour, so one mirror, one dual variable and one penalty term), per-node
  state (`theta`, the quantized self-snapshot `theta_hat`, mirrors of the neighbours'
  snapshots, one `lambda` per edge, all starting at zero) and atomic checkpoints.
- `quantizer.py`: `delta = theta - theta_hat`, `R = ||delta||_inf` (0 sends a
  "no change" packet), grid step `2R/(2^b - 1)`, per-coordinate stochastic rounding
  with a seeded `numpy.random.Generator`, `packbits` on the wire; reconstruction
  (Eq. 13) `theta_hat + Delta*q - R` is applied by the sender to its own snapshot and
  by the receiver to its mirror, so both stay bit-identical. With `block_size` the
  same holds per block, each with its own `R_k`.
- `engine.py`: the primal step (Eq. 14/16) runs E epochs of Adam on
  `local_loss(theta)` (logistic regression, `BCEWithLogitsLoss(reduction="sum")`) plus
  `lambda^T(gap) + rho/2 ||gap||^2` for each edge the node has; the dual step (Eq. 18)
  is `lambda += alpha*rho*(theta_hat_left - theta_hat_right)`, local, no messages.
- `scheduler.py`: each round the heads rebuild mirrors from pending packets, take their
  primal step, quantize and `POST /update` both neighbours; each tail waits for both
  heads (barrier; a head that stops answering holds the round, see
  [When a hospital drops out mid-run](#when-a-hospital-drops-out-mid-run); a round is
  degraded, with the stale mirror reused and `round_degraded` audited, only for a
  neighbour that rejoined at a later round, was removed, or already finished the run),
  then does the same; then every node takes its dual
  step and logs the per-edge primal residual `||theta_hat_n - theta_hat_{n+1}||_2` to
  `metrics.residuals`. An edge takes its dual step only when both directions of that
  round's exchange were on time, which each end knows from the `/update` responses, so
  both copies of `lambda` stay identical when a neighbour is slow or dies.
- Every packet carries fingerprints of the snapshot it was built on and produces; a
  receiver whose mirror does not match resyncs from the sender's `GET /snapshot`
  (model state only - `theta_hat`, its mirror of the requester and the edge's
  `lambda` - never data) and audits `snapshot_resync` with its byte cost.
- Membership changes (`node/membership.py`, applied in `scheduler.py` and the engine's
  `relink`) land on a round boundary: positions are recomputed from the new chain, a
  removed link's `lambda` and mirror are dropped, a new link starts at `lambda = 0`
  and stays silent until both ends have each other's full snapshot, and the
  consensus streak only counts rounds of the current epoch.

## Honest accounting

- `payload_bytes` in `updates_meta` is the exact HTTP body the node sent (headers
  not counted); `full_precision_bytes` is the same d parameters as float64.
- The communication panel compares against a 32-bit reference `4 x d x messages`.
  At this project's model size (d = 16) a b=2 packet is 12 bytes against 64, i.e.
  **5.3x** less, not 16x: the 8-byte `(b, R)` header dominates. The coordinates alone
  are 16x smaller (shown, labelled as such), and the per-packet ratio approaches 16x
  for larger models (`experiments/out/payload_ratio.png`).
- The gossip baseline sends float64, twice the 32-bit reference.

**What "patient data stays home" does not protect against.** No patient row leaves
its hospital, but the model updates that do travel are computed from those rows, and
updates can leak information about the data behind them (membership inference,
attribute inference). MedChain adds no differential privacy and no secure
aggregation: each neighbour sees your quantized update in the clear (under TLS, so
only that neighbour), and the dashboard shows each hospital's loss and accuracy.
The hub sees no hospital's weights during a run, but after every hospital on a
run finished at consensus it does get a full-precision copy of the agreed model
(see [what the hub can see](#2-open-the-dashboard) for the forged-residuals and
non-TLS limits). The
slices are also tiny: a 10-feature logistic model trained on, for example,
`hospital-d`'s 62 rows (half the Swiss file) says more about each of those patients
than one trained on thousands would. Treat the privacy claim as "rows are not shared", not as a formal
guarantee.

## Compare the engines

```sh
pip install -r requirements-dev.txt
python experiments/compare_engines.py
```

Runs gossip, full-precision GADMM and Q-GADMM (b = 8, 4, 2) headless on a chain
of hospital slices with the production engine code and writes to
`experiments/out/`: `compare_engines.png` (loss vs cumulative bits transmitted,
one curve per engine), `rho_sweep.png` (Q-GADMM b=2 at rho = 5, 15, 24, 50),
`payload_ratio.png` and `summary.json`. The committed figures use the chain
A - B - C (the three whole UCI institutions); `--chain` takes any chain of the
hospitals in `config/`, e.g. `--chain hospital-a,hospital-b,hospital-c,hospital-d,hospital-e`.
On A - B - C every ADMM variant reaches the centralized optimum; Q-GADMM b=2
does it in 69 rounds and 3.3 kB against gossip's 204.8 kB after 400 rounds (and
gossip's hospitals still disagree). At d = 16, b=4 needs even fewer total bytes
(2.8 kB) because it reaches consensus in 44 rounds. On all five hospitals, b=2
reaches consensus in 158 rounds and 15.2 kB (on the whole slices; on the
benchmark's 70% training splits below it does in 4 of 10).

## Does every hospital gain? (benchmark)

```sh
python experiments/benchmark.py                 # ~20 minutes; --quick for a smoke run
python experiments/benchmark.py --flower-python <python with flwr[simulation]>   # adds FedAvg in Flower
```

For every site it scores, on that site's own held-out rows:

- **base rate**: the site's training positive rate for every patient (the bar any
  model has to clear);
- **local-only**: sklearn's default logistic regression (L2, C=1, not tuned) on
  the site's own training rows;
- **shared**: one model for every site, the mean of the sites' models after a
  Q-GADMM b=2 chain over every site's training rows (the production engine, in
  process; no rows leave a site);
- **shared + calibration**: that model with a local Platt recalibration, fit on
  the site's own training rows (in-sample);
- two references that a hospital would not run: **pooled**, the centralized
  optimum the chain is after (an unpenalized logistic regression on all training
  rows pooled), and **FedAvg** in [Flower](https://flower.ai)'s simulator
  (`experiments/flower_fedavg.py`, its own environment; plain gradient descent,
  no penalty).

Metrics are balanced accuracy (with sensitivity and specificity), ROC-AUC, and
the Brier score and log-loss of the probabilities. Plain accuracy is in the JSON
but is not used for claims: at a 90-98% positive site, predicting "positive" for
everyone scores 0.90-0.98. Everything is repeated over 10 random 70/30 splits.
Gains over local-only are paired per split. The intervals are **split-to-split
variability**: the Nadeau-Bengio corrected resampled t, clipped to the metric's
range. They describe these sites' rows resplit, not new patients or new
hospitals. The **worst site's gain** (per split, the minimum over sites) comes
with which site was worst and a no-effect reference, made by flipping the sign of
each site's gain at random. A minimum of noisy differences is negative even when
nothing changes.

Two settings:
- **The five UCI hospitals** as they are (`data/slices/`).
- **The Kaggle cardio data** (`data/cardio/`, 6,000 rows per repetition), dealt to
  5 sites with Dirichlet label skew, alpha from 0.1 (strong) to 10 (almost none).
  - Draws are repeated until every site has 30 rows, so the skew is conditioned on
    that.
  - Features are z-scored with training-row statistics only.

Results are in `experiments/out/benchmark.json` and `benchmark.png`.

What the numbers support:

- **Consensus was not always reached, but the shared model is the pooled one.**
  - **UCI hospitals:** 4 of 10 chains reached consensus (edge residual < 1e-3)
    within 300 rounds.
    - The other 6 stalled at a residual of 3e-3 to 6e-3, with the sites' models
      within 0.002 of each other in every coordinate.
    - The shared model scores the same as the pooled reference at every site, to
      within 0.004.
  - **Cardio sweep:** no chain reached consensus at any alpha in 300 rounds.
    - The final residuals were 0.006 to 0.97, and up to 0.22 between sites' models
      at alpha 0.1 and 0.3.
    - More rounds, a higher rho, more local steps and full precision did not get
      them under 1e-3 in 400 rounds.
    - There, "shared" is the average of models that do not yet agree.
- **At the two small, 90-98% positive sites, nobody has a useful classifier.**
  - Local-only at hospital-d and hospital-e predicts positive for everyone in
    every split (balanced accuracy 0.50).
  - Local calibration pulls the shared model back to nearly that: 0.50 and 0.53.
    It restores the probabilities, not discrimination:
    - Brier 0.056 vs 0.145 uncalibrated at d (base rate 0.050);
    - 0.096 vs 0.140 at e (base rate 0.094).
  - Uncalibrated, the shared model's balanced accuracy there (0.61, 0.75) varies
    from 0.2 to 1.0 across splits: each test set has about 2 negative patients.
- **No site's gain from sharing is shown.**
  - Every paired gain of the shared model over local-only, in balanced accuracy or
    AUC, has an interval that includes zero.
  - The largest is at hospital-c (140 rows): +0.045 AUC [-0.002, +0.092] and
    +0.052 balanced accuracy [-0.002, +0.107], suggestive at most.
  - Hospital-e's +0.05 AUC [-0.20, +0.30] is no evidence either way.
  - The two large sites are level.
  - The shared model's probabilities are worse than local-only at b, d and e
    (Brier), and calibration narrows that gap.
- **Neither "every hospital gains" nor "a small hospital loses" is shown.**
  - On the UCI sites the calibrated worst-site balanced accuracy gain is -0.025
    [-0.057, +0.008], against -0.059 expected with no effect at all.
  - The worst site moves between splits: b in 7, d in 2, e in 1.
  - The AUC worst-site gain is -0.16, against a no-effect -0.14.
  - The one clear worst-site loss is the uncalibrated shared model's Brier score:
    -0.109 [-0.165, -0.052], against a no-effect -0.067. Calibrated, it is -0.027
    against -0.021.
  - Under Dirichlet skew, the calibrated worst-site gains sit inside the no-effect
    reference at every alpha.
  - At alpha 0.1, 26 of the 50 site test sets hold one class and are left out of
    AUC and balanced accuracy.
- **FedAvg lands where Q-GADMM and the pooled fit do** (same model class, same
  rows), so this is evidence about a shared linear model, not about the training
  algorithm.

## How MedChain differs from Flower and NVIDIA FLARE

[Flower](https://github.com/adap/flower) and
[NVIDIA FLARE](https://github.com/NVIDIA/NVFlare) are mature, general federated
learning platforms, and neither is only hub-and-spoke any more:

- **Flower** is built around one SuperLink server that its clients (SuperNodes)
  connect to, which selects clients and aggregates their updates. It ships
  **secure aggregation (SecAgg+)** and **differential privacy** (central and
  local), and many strategies and framework integrations.
- **NVIDIA FLARE** runs server-driven workflows (FedAvg and others) and also
  **swarm learning**, where the clients aggregate among themselves, cyclic
  workflows, and a **peer-to-peer distributed-optimization API** (consensus,
  decentralized gradient descent, gradient tracking) on a graph of neighbours. It
  has **quantization filters** for the messages, differential-privacy and
  homomorphic-encryption filters, and mutual TLS from provisioned startup kits. A
  server still runs each job's lifecycle.

So decentralized training, compressed messages and privacy add-ons exist
elsewhere, and in more depth. What MedChain does differently is narrower: it is
**strictly serverless**, with no process that drives rounds, broadcasts a job or
sees every update; it trains with **Q-GADMM, ADMM on a chain** of hospitals; and
it changes membership **live**: hospitals join mid-run, leave with the chain
repaired around them, or crash and rejoin from a checkpoint, each change landing
on a round boundary. We found no packaged equivalent of ADMM on a chain with live
membership changes in either platform.

| | Flower / NVIDIA FLARE | MedChain |
| --- | --- | --- |
| Topology | Flower: a central server every site connects to. NVIDIA FLARE: server workflows, plus swarm and peer-to-peer modes in which a server still manages the job | No server of any kind in training. Each hospital talks only to its chain neighbours, on a chain of any length |
| Membership | The server admits and selects clients | A directory decides membership only: where a hospital joins, who bridges when one leaves. It never sees updates and never runs or influences training; if it is down, training goes on. Joins, planned leaves and crash rejoins happen mid-run |
| How the model is combined | Server aggregation (e.g. FedAvg); NVIDIA FLARE also has client-side swarm aggregation and peer-to-peer consensus, gradient tracking and similar algorithms | Q-GADMM: each node solves its local ADMM step and exchanges quantized differences with its two neighbours |
| Who sees updates | With server aggregation, the server (Flower's SecAgg+ hides individual updates from it) | No node receives every site's update; each gets only its neighbours' quantized differences. The hub sees training numbers during a run and, after every hospital finished at consensus, the agreed model; never a hospital's weights mid-run on a TLS network (limits: forged residuals, older nodes, see [the dashboard](#2-open-the-dashboard)). MedChain has no secure aggregation or differential privacy (see [Honest accounting](#honest-accounting)) |
| What goes on the wire | Full precision by default; NVIDIA FLARE has quantization filters, Flower leaves compression to the user | b-bit stochastic quantization of the change since the last snapshot, with exact byte accounting |
| Starting a run, observing | The server (or the job's controller) drives the rounds | A start request floods from the node that gets it; the dashboard, with that node's control token, sends it and otherwise only observes |
| Site setup | NVIDIA FLARE: one startup kit per site, and a web dashboard to hand them out | A one-time join code and one install command per hospital, or a kit (`scripts/provision.py`, the idea borrowed from NVIDIA FLARE) |
| Transport security | TLS (NVIDIA FLARE: mutual TLS from the provisioned kits) | TLS on every link pinned to each hospital's key, plus an Ed25519 signature on every update |

**Measured bandwidth.** The model has d = 16 parameters. Each Q-GADMM b=2 packet
is 12 bytes, against 64 bytes at 32 bits (5.3x less) and 128 bytes at float64
(10.7x less). Over a whole run on A - B - C, Q-GADMM b=2 reaches the
centralized optimum with 3.3 kB on the wire. The gossip baseline sends 204.8 kB
in 400 rounds and its hospitals still disagree (`experiments/out/summary.json`).
The cross-address run in [Prove it](#prove-it) (at the earlier `rho: 24`) moved 7,824 bytes across
its four links, against 83,456 bytes for the same 652 messages at float64.

**Trade-offs.** Flower and NVIDIA FLARE are mature and scale to many sites,
with client sampling, many aggregation strategies, privacy add-ons and support
for any model and framework. MedChain is a prototype tested with up to five
hospitals, on one small logistic-regression model. A chain also has weak points. A longer chain needs
more rounds to agree. A planned departure is repaired (the neighbours bridge),
but a hospital that crashes without notice holds the whole run until it
rejoins, the organiser removes it, or the wait limit (2 hours) ends the run. Mid-run joins
only append at the end. The directory is a single point of failure for joins and
leaves, though not for training.

## Running on separate machines

The compose file above runs every hospital on one machine. The protocol does not
depend on that. A node needs an HTTPS address its neighbours and the directory
can reach it at, and the directory's address; its neighbours' addresses arrive
from the directory. Those addresses are configuration, not code, so the same
image runs one hospital per laptop with no code change.

**Configuration from the environment.** Every node setting can come from the
environment, which takes precedence over the YAML named by `NODE_CONFIG` (now
optional), which takes precedence over the defaults (`node/settings.py` lists
them all). The main ones are:
`NODE_ID`, `BIND_HOST`, `NODE_PORT`, `ADVERTISE_ADDR`, `DIRECTORY_URL`,
`OBSERVER_URL`, `DATA_PATH`, `ALGORITHM`, `MODEL`, `BITS`, `EPSILON`, `ROUND_TIMEOUT_S`
and `IMAGE_VERSION`. The keys and secrets come in as `TLS_CERT`, `TLS_KEY`,
`TLS_CA`, `SIGNING_KEY`, `DIRECTORY_CREDENTIAL_FILE`, `DIRECTORY_PUBLIC_KEY`,
`DIRECTORY_TLS_PIN` and `OBSERVER_TOKEN` (`SHARED_SECRET` only on a chain
without TLS; `ADMIN_TOKEN_SHA256`, the SHA-256 of that node's own control token, only on a
static chain, since a node with a directory learns it when it registers).
- `ADVERTISE_ADDR` (`host`, `host:port` or a URL) is required with a directory.
  A node never falls back to its id as a hostname.
- One `NODE_PORT` sets both the bind port and the advertised port.
- The `MEDCHAIN_*` names below still work as aliases.

**Telemetry goes to the observer.** Nodes push their writes to `OBSERVER_URL`
in batches, with its token: in a kit or an enrollment, the hospital's own, which
the observer accepts only for rows written as that hospital. Each node keeps a bounded queue that drops the
oldest writes when full and is never awaited by a round. Each node also keeps
its own copy of every audit event in `DATA_PATH/audit.db` (SQLite). The
single-machine stack and the kits from `scripts/provision.py` use this same
path.

**Preflight.** On each machine, `python scripts/preflight.py --node
https://localhost:<port> --ca pki/ca.crt` lists the node's neighbours and
reports, for each, whether this machine reaches it directly or through a
Tailscale DERP relay. A relay is allowed as a fallback: it is still end-to-end
WireGuard between the two machines, but slower. The report also says whether
each neighbour answers.

**Use a private mesh network.** We recommend [Tailscale](https://tailscale.com) on
every hospital machine (any WireGuard-style overlay works). It connects machines
behind home and hospital NAT without port forwarding and gives each machine a
stable name such as `hospital-b.tail1234.ts.net`. MedChain encrypts and
authenticates its own traffic (TLS plus signed updates), so the mesh is for
reachability, not for security. Do not expose node ports to the public internet.
The hub listens for the hospitals on `HUB_BIND_IP` (its `hub.env`), for example
the hub machine's Tailscale IP.

**Step by step for a friend's laptop:** [`docs/MULTI_LAPTOP.md`](docs/MULTI_LAPTOP.md)
is the guide for someone who has never used Docker: installing Docker Desktop and
Tailscale, the kit, the preflight, the hotspot fallback and a troubleshooting table.

### Install a hospital natively (no Docker)

A hospital does not need Docker or Python. Each release can carry a **self-contained
node bundle** per system, built by [`.github/workflows/bundles.yml`](.github/workflows/bundles.yml)
from [`packaging/bundle/build_bundle.py`](packaging/bundle/build_bundle.py): CPython from
[python-build-standalone](https://github.com/astral-sh/python-build-standalone) plus the
node's exact wheels (hash-pinned per platform in `packaging/bundle/locks/`), the node's code,
and the ECG and risk models. It runs only its own Python, isolated (`-I`) from any Python
on the computer.

| System | Release file | Download | Unpacked |
| --- | --- | ---: | ---: |
| macOS 14+, Apple Silicon | `medchain-node-<release>-macos-arm64.tar.gz` | 258 MB | 765 MB |
| macOS 13+, Intel | `medchain-node-<release>-macos-x64.tar.gz` | 349 MB | 1076 MB |
| Windows 10/11, x64 | `medchain-node-<release>-windows-x64.zip` | 351 MB | 873 MB |
| Linux (glibc 2.28+), x64 | `medchain-node-<release>-linux-x64.tar.gz` (`.deb` 274 MB) | 384 MB | 1186 MB |
| Linux (glibc 2.28+), arm64 | `medchain-node-<release>-linux-arm64.tar.gz` (`.deb` 222 MB) | 320 MB | 967 MB |

All figures are from the CI build of pull request 49 (every workflow run writes each
bundle's sizes to its summary). torch is the largest part of every bundle (260 MB unpacked
on Apple Silicon, 513 MB on Intel macOS, 626 MB on Linux x64), then scipy, onnxruntime and
scikit-learn. Compare the 2 GB node image. Intel Macs get torch 2.2.2, numpy 1.26.4 and
onnxruntime 1.23.2, the last versions with Intel macOS wheels, and xgboost 3.0.5, the last
whose OpenMP needs are met by the libomp scikit-learn ships; the unit tests pass on those
versions too.

**Release step:** the hub's Network > Invites page leads with the Docker command until the hub is
told its release carries these files. When a release does (the bundles workflow uploaded them),
flip `NATIVE_BUNDLES=1` in the hub's `.env` (with `INSTALLER_VERSION` set to that release); the
page then leads with the native commands and keeps Docker underneath. Pushing a tag
attaches no bundles by itself: before flipping it, and before the README's Quick start
leads with the native command, check that the release page on GitHub lists them.

**The installers** are `deploy/install/install-native.sh` (macOS and Linux) and
`deploy/install/install-native.ps1` (Windows). They take the same steps and give the same
answers as the Docker installers (`install.sh`, `install.ps1`), which stay as the
alternative. Each one:

1. checks Tailscale, the hub, disk space and the join code;
2. downloads the release's bundle for this computer and `SHA256SUMS`, and refuses a
   download that does not match;
3. unpacks it into `~/MedChain/program/<release>/` (on Windows `%USERPROFILE%\MedChain\p\<release>\`, a short path
   because Windows refuses long ones: it refuses with a message to set a shorter `MEDCHAIN_DIR` when
   even that is too long and Windows long paths are off). It runs the new program's `version` first and keeps the
   previous release until the new one is running; if the new one starts and then stops, it puts the hospital
   back on the previous one and says so. A hospital this computer ran with the Docker installer is stopped
   (`docker compose down` on its kit) before the native one starts, so the two never share a port and keys.
   The Docker installers do not do the reverse: to switch back to Docker, first stop the native node and
   remove its autostart (the **Uninstall** steps below, keeping `~/MedChain`), then run `install.sh` or
   `install.ps1` again;
4. enrolls with `medchain-node enroll`;
5. starts the node in the background, so it starts again when you log in:
   - macOS: a launchd agent, `~/Library/LaunchAgents/org.medchain.node.plist`;
   - Linux: a systemd user service, `medchain-node.service`, or, with no user systemd,
     a background process that says it will not restart;
   - Windows: a hidden process, plus a shortcut in your own Startup folder;
6. waits for the hub to place it, with the same exit codes (0 placed, 1 failed, 2 started
   but not connected).

Installing needs no administrator rights on any of them. On Windows, the first time the
node listens, Windows Defender Firewall may ask whether to allow it; on a standard account
allowing it needs an administrator's password, and without it the hub and the other
hospitals cannot reach the computer. On a Mac with its firewall on, the first start may ask
whether `python3` may accept incoming connections, and macOS 13 and later shows a
"Background Items Added" notice for the launchd agent. A re-run keeps the keys and does not
download a release that is already there. `MEDCHAIN_BUNDLE` points the installer at a
bundle archive downloaded by hand (with `SHA256SUMS` beside it), or at an unpacked
bundle folder, such as `/opt/medchain-node` from the `.deb`.

Every bundle has the same commands. The installer prints them with their full path:

```sh
medchain-node logs --kit ~/MedChain -f      # watch
medchain-node leave --kit ~/MedChain        # leave the chain at the next round boundary
medchain-node health --kit ~/MedChain       # its /health on this computer
medchain-node data validate FILE            # check a data export
medchain-node --help                        # all of them (node/native.py)
```

To stop the node, use the service command the installer prints:
`launchctl bootout gui/$(id -u)/org.medchain.node` on macOS,
`systemctl --user stop medchain-node.service` on Linux, and
`medchain-node stop --kit` elsewhere.

**The bundles are not code-signed yet** (there are no signing credentials). With the
install command, macOS and Windows show no warning: the installer downloads with `curl` or
PowerShell, which do not mark files as coming from the internet. If you download a bundle
in a browser and run it by hand:
- **macOS** says it "cannot be opened because the developer cannot be verified".
  Control-click (right-click) the program, choose **Open**, then **Open** again, or allow it
  under System Settings > Privacy & Security > **Open Anyway**.
- **Windows** SmartScreen says "Windows protected your PC". Click **More info**, then
  **Run anyway**.

On Windows, the first start may also ask whether Python may use the network: tick
**Private networks** and Allow (a standard account needs an administrator for this).

**Restarts.** launchd and systemd restart a node that crashes. Windows has no such
supervisor: a crashed node stays down until the next sign-in (or until you run the
installer again).

**Uninstall.** There is no uninstall command yet. Stop the node (the command above), then
remove, for your system:
- macOS: `launchctl bootout gui/$(id -u)/org.medchain.node`, then delete
  `~/Library/LaunchAgents/org.medchain.node.plist`;
- Linux: `systemctl --user disable --now medchain-node.service`, then delete
  `~/.config/systemd/user/medchain-node.service`; for the `.deb`, `sudo apt remove medchain-node`;
- Windows: delete `MedChain hospital.lnk` from your Startup folder
  (`shell:startup` in the Run box);
- then the program: `~/MedChain/program` (Windows: `%USERPROFILE%\MedChain\p`).
That keeps your hospital's keys and data in `~/MedChain`. Delete that folder as well to
forget the hospital for good (ask the organiser to remove it from the network first).

**No telemetry and no auto-update.** The node talks only to the hub and the hospitals of
its network, as in Docker. A new release is installed by running the installer again.

**Building and releasing.** `python packaging/bundle/build_bundle.py build --target
macos-arm64 --version v1.2.0` builds one bundle on a machine of that system. `lock`
regenerates the lock files with `uv` after `node/requirements.txt` changes.

The workflow builds all five bundles, each on its own system, then smoke-tests each one
on a fresh runner with no Python set up (`packaging/bundle/smoke_bundle.py`). The smoke
test:
- unpacks the bundle and runs it with only its own Python;
- fails if it loads a shared library from outside itself or the OS. What "the OS" means
  differs: on Linux anything under `/usr/lib` and `/lib`; on macOS the system folders;
  on Windows the Windows folder, except that the Visual C++ runtime (`msvcp140`,
  `vcruntime140`, `vcomp140`) must be the bundle's own copy (the build copies it from the
  runner next to `python.exe`), and the Windows smoke runs with only the Windows folders
  on `PATH`;
- starts a local hub from the bundle and makes a join code;
- runs `medchain-node enroll` and `start`;
- requires `/health` (with the bundle's version) and the hub's placement;
- installs and tests the `.deb` on Linux.

It runs on release tags, on a manual run, and on pull requests that touch the packaging.
**It publishes nothing by default**: the bundles and `SHA256SUMS` are the run's artifacts.
Uploading them to an existing GitHub release needs a manual run with
**upload_to_release** ticked.

**What is proven, per system** (update this when a run changes it):

| System | Built by CI | Smoke-tested by CI | Not proven |
| --- | --- | --- | --- |
| macOS arm64 | yes (runner `macos-15`) | yes | Gatekeeper, firewall and login-item prompts on a real Mac |
| macOS Intel | yes (xgboost 3.0.5 against scikit-learn's libomp, checked at build time) | yes | the same, on an Intel Mac |
| Windows x64 | yes | yes, with the foreign-DLL check and a minimal `PATH` | a clean PC without the VC++ redistributable and a standard-user account (firewall prompt) |
| Linux x64, arm64 | yes | yes, including the `.deb` | distributions other than the runner's Ubuntu |

Each system's smoke leg runs on its own target's bundle, so one broken target does not hide
the others. Publishing also checks that the version looks like `v1.2.3`, that the run is
the commit of that tag, and that both native installers default to that release.

The build job has a clearly marked signing stub. It runs only when signing secrets exist,
and it fails until real signing is written, so a run never ships bundles that look signed
but are not.

### Windows step by step: Docker and Tailscale only

These steps were tested with the published `v1.1.0` on a clean Windows 11 laptop, in
Windows PowerShell 5.1 (Start menu > type "PowerShell"); the commands below name `v1.2.0`,
which has not been re-run end to end on Windows. That laptop had no Python, git or `make`. You need Docker Desktop running ("Engine running") and Tailscale
signed in on both laptops (see [`docs/MULTI_LAPTOP.md`](docs/MULTI_LAPTOP.md) step 1).

**On the organiser's laptop** (the hub, plus one hospital of your own):

1. **Invite the friend to your tailnet first.** In the Tailscale admin console go to Users > Invite
   users. The friend must accept before installing: without Tailscale the installer stops at
   "Tailscale is not installed", and on another tailnet it says your hub "does not answer".
2. **Get the code.** Download <https://github.com/Denimworld12/Hospital-Chain/archive/refs/tags/v1.2.0.zip>.
   Right-click it, choose Extract All, then open PowerShell in the extracted folder:

   ```powershell
   cd "$HOME\Downloads\Hospital-Chain-1.2.0\Hospital-Chain-1.2.0"   # wherever Extract All put it
   ```

3. **Make the kits inside Docker** (no Python needed). `provision.py` is not in the image,
   so mount the folder into it. List only your own hospital: friends join later by code.

   ```powershell
   $ip = tailscale ip -4
   docker run --rm -v "${PWD}:/src" -w /src ghcr.io/denimworld12/medchain-node:v1.2.0 python scripts/provision.py --zip --peers "hospital-a=${ip}:8001" --directory "${ip}:8100"
   ```

   The first run downloads the MedChain image (about 2 GB, about 5 minutes). It writes
   `kits\directory\` (your hub kit, with a filled `hub.env`) and `kits\hospital-a\`.
   The `kits` folder holds private keys: don't share or commit it.
4. **Set the admin password:** `notepad kits\directory\hub.env`. Then:
   - Fill in `MEDCHAIN_ADMIN_PASSWORD=` (at least 10 characters).
   - If this laptop already runs PostgreSQL, also add a line `POSTGRES_PORT=55433`.
   - Save the file.
5. **Start the hub.** `make hub` needs `make`, which Windows doesn't have, so use the
   command it runs:

   ```powershell
   docker compose --project-directory . --env-file kits/directory/hub.env -f deploy/hub.yml up -d --wait
   ```

   It builds the dashboard the first time, and is healthy in about a minute and a half.
6. **Start your own hospital:**

   ```powershell
   docker compose --project-directory kits/hospital-a -f kits/hospital-a/deploy/node.yml up -d
   ```

7. **Make a join code.**
   - Open <http://localhost:8080>, press **SIGN IN** and log in as `admin` with that password.
   - Click **INVITES**, then **CREATE AN INVITE**.
   - Send the friend the code and the **Windows (PowerShell)** command shown under it,
     which already has your hub address. Select the text and copy it (there is no Copy
     button). The code works once and for 4 hours by default (the **Valid for** box
     changes that), long enough for the friend's first download. Five wrong tries
     revoke it.

**On the friend's laptop:**

1. Open PowerShell and paste the command from the organiser. It looks like this:

   ```powershell
   $env:MEDCHAIN_HUB = "100.x.y.z:8100"; irm https://raw.githubusercontent.com/Denimworld12/Hospital-Chain/v1.2.0/deploy/install/install.ps1 | iex
   ```

2. Type the hospital's name, then paste the join code (it is hidden as you type).
3. **Wait.** About 5 minutes the first time (the 2 GB download), then a few seconds. It
   checks Docker, Tailscale, the hub and disk space, enrolls, starts the hospital and ends with
   `Done. This laptop is running hospital <id>` once the hub has placed it. If it ends with
   `Started, but not connected yet`, the hospital runs and keeps trying: send the organiser
   the line after `The hospital says:`.
4. **If Windows asks** whether Docker Desktop Backend may use the network, tick
   **Private networks** and click Allow.

That is about 2 to 4 clicks, 2 pastes and one typed name.

**Back on the organiser's laptop:**

- **Check the friend arrived.** **Network > Members** lists the friend's hospital, and
  the **Signed check-ins** card on **Security** shows it as **SIGNATURE VERIFIED** (the computer's
  name and Windows version stay the hospital's own business and are not shown).
- **Train.** On **RUNS**, press **START RUN**, then confirm. With two hospitals it converged at round 43 to
  45, about 15 seconds later.
- **Stop.** **STOP** ends a run on every hospital, even when one went dark mid-run.
- **Remove.** **Remove** on the hospital's row in **Network > Members** takes a dead
  laptop out of the chain.

**Known issue with the `v1.1.0` installer on Windows** ([#11](https://github.com/Denimworld12/Hospital-Chain/issues/11), fixed in `v1.2.0`):

Pasting the `v1.1.0` install command a **second time** on an already-enrolled laptop fails with
"Docker could not start the hospital". The port advice it prints is wrong. On a laptop
that joined with the `v1.1.0` installer:

- **After a reboot:** do nothing. Docker Desktop restarts the hospital by itself
  (`restart: unless-stopped`).
- **To restart it by hand** (for example after its Tailscale address changed):

  ```powershell
  docker compose --project-directory "$HOME\MedChain" -f "$HOME\MedChain\deploy\node.yml" up -d --force-recreate
  ```

- **If the organiser removed the laptop:** delete the `MedChain` folder in your home
  folder, ask for a new join code and paste the command again. The same name works.

**Shutting down afterwards:**

```powershell
# friend
docker compose --project-directory "$HOME\MedChain" -f "$HOME\MedChain\deploy\node.yml" down
# organiser, in the extracted folder
docker compose --project-directory kits/hospital-a -f kits/hospital-a/deploy/node.yml down
docker compose --project-directory . --env-file kits/directory/hub.env -f deploy/hub.yml down
```

### The deployment: one file per laptop

- `deploy/node.yml` runs one hospital node: a single `node` service from the
  published image `ghcr.io/denimworld12/medchain-node:${IMAGE_VERSION}`, configured by
  the `.env` next to it. It mounts `./data` at `DATA_PATH` (the slice, checkpoints,
  saved membership, `audit.db`), `./pki` read-only and `./config` (the engine settings).
  It publishes `NODE_PORT` on every interface. It has no `container_name` and relies on
  no Compose DNS: every address comes from `.env` and the directory.
- `deploy/hub.yml` runs the organiser's laptop: the directory, the observer, Postgres
  (on `127.0.0.1` only) and the dashboard.
- `deploy/node.env.example` and `deploy/hub.env.example` list their settings, each
  with a Tailscale block and a hotspot block that differ only in addresses.
- `make node KIT=kits/hospital-b` and `make hub` run them from a repository checkout.
  `make node-native KIT=...` runs the same node without Docker, in its own venv
  (`.venv-node`, from `node/requirements.txt`), with the kit's `.env` and folders.
- `.github/workflows/image.yml` builds the image for `linux/amd64` and `linux/arm64`,
  each on a native runner, and publishes it to GHCR when a `v*` tag is pushed, with
  `IMAGE_VERSION` baked in (`/health` reports it as `image_version`).

### Provision one kit per hospital

`scripts/provision.py` follows NVIDIA FLARE's "startup kit" idea. It writes one
self-contained folder (and optionally a zip) per hospital, plus one for the hub:

```sh
python scripts/provision.py --zip \
  --peers hospital-a=hospital-a.tail1234.ts.net:8001,hospital-b=hospital-b.tail1234.ts.net:8002,hospital-c=hospital-c.tail1234.ts.net:8003,hospital-d=hospital-d.tail1234.ts.net:8004 \
  --directory directory.tail1234.ts.net:8100 \
  --observer directory.tail1234.ts.net:8200   # optional: this is the default (the directory's host)
```

`--peers` lists every hospital with the address the others reach it at: a LAN
IP, a Tailscale name or a domain. Every address is HTTPS (a bare `host:port`
gets `https://`; `http://` is rejected). The order is the directory's placement
order between runs. One hospital (your own) is enough when everyone else will
join with a code from the dashboard.

**Only Docker installed (no Python)?** Run `provision.py` inside the published node
image, from the repository folder (a clone or the release's source zip). The same
command works in PowerShell and in a Mac or Linux terminal:

```sh
docker run --rm -v "${PWD}:/src" -w /src ghcr.io/denimworld12/medchain-node:v1.2.0 python scripts/provision.py --zip --peers hospital-a=sam-laptop.tail1234.ts.net:8001 --directory sam-laptop.tail1234.ts.net:8100
```

On Linux, add `--user "$(id -u):$(id -g)"` after `--rm` so the kits belong to you, not root. The command writes `kits/hospital-a/` ... `kits/hospital-d/`
and `kits/directory/`, plus a `.zip` of each. The network's CA and keys live in
`kits/.pki/` (or `--pki DIR`) and are reused on every later run, so the network
is never re-keyed. Every hospital kit holds:

- `.env`: filled in. `NODE_ID`, `NODE_PORT`, its own address (`ADVERTISE_ADDR`), the
  directory's and the observer's. The hotspot block is there to switch to. There
  is no chain in it: the directory places the hospital, and no network-wide
  secret: the other hospitals know this one by its pinned TLS key.
- `deploy/node.yml`, a copy of the repository's.
- `config/node.yaml`: the hospital's display name and engine settings, from the
  repository's `config/hospital-X.yaml`. Nothing about where it runs.
- `pki/`: only this hospital's own TLS certificate and key (issued for its
  address), its update-signing key and its directory credential, plus the CA
  certificate, the directory's public key and the directory's certificate (whose
  key the node pins), the observer's certificate (also pinned), and this
  hospital's own observer ingest token (`pki/observer/token`), which writes
  telemetry only as this hospital. No other party's private key or token, and no
  database credentials. A kit made before per-hospital tokens holds the network's
  observer token instead. To upgrade, provision every kit again, the hub's
  included, with the same `--pki`: the first such run replaces the network token
  with a new one (it says so), and the hub's observer (`deploy/hub.yml`) takes no
  telemetry with the network token at all, so an old kit's token writes nothing.
  Replace the hub kit (with its `hospitals.yaml`) and the hospital kits together:
  a hospital still running an old kit shows no telemetry on the dashboard (it
  keeps training) until its new kit is in place.
- `data/hospital-X.csv`, that hospital's slice. Pass `--data hospital-X=path.csv`
  to use different data.
- `README.md`, with the exact commands, including how to leave the chain.

`--image repo[:tag]` names a different image (for example a private registry). By
default the kits use the published `ghcr.io/denimworld12/medchain-node:v1.2.0`.

The directory kit is the hub's. It holds the directory's config, its TLS certificate,
its document-signing key and `hospitals.yaml` (who may register: ids, credential
hashes and observer token hashes only), the observer's TLS certificate, key and network
token (which no hospital kit holds), and a filled `hub.env`
for `deploy/hub.yml`. Send each hospital kit privately to its operator. Start the hub,
then each hospital, each with one command:

```sh
make hub                                                          # on the hub, from the repository
docker compose --project-directory . -f deploy/node.yml up -d     # on each hospital machine, in its kit
```

No `make` (a stock Windows laptop has none)? `make hub` is exactly this, run from the
repository folder:

```sh
docker compose --project-directory . --env-file kits/directory/hub.env -f deploy/hub.yml up -d --wait
```

Start training from any one node (`POST /round/start`, as above). The start
floods along the chain.

**Adding a hospital for real.** Provision it into the same network, then admit
it and start it:

```sh
python scripts/provision.py --hospital hospital-e \
  --peers <the same list>,hospital-e=hospital-e.tail1234.ts.net:8005 --directory directory.tail1234.ts.net:8100
# copy kits/.pki/directory/hospitals.yaml to the hub's kits/directory/pki/directory/
#   (re-read on every registration, no restart); send kits/hospital-e/ to its operator, who runs:
docker compose --project-directory . -f deploy/node.yml up -d
```

The node registers; if a run is going, the directory appends it at the end of
the chain from a round boundary a few rounds ahead, and it joins the run.

**Removing a hospital for real.** On that hospital's machine, in its kit:

```sh
docker compose --project-directory . -f deploy/node.yml exec node python -m node.leave
docker compose --project-directory . -f deploy/node.yml down
```

The directory takes it out at the next boundary and its neighbours bridge. The
leave is kept: starting the node again does not register it, until its operator
runs `docker compose --project-directory . -f deploy/node.yml run --rm node python -m node.leave --rejoin`
and starts it. To stop it from ever registering again, even with a rejoin, delete
its line from `hospitals.yaml`.

**Changing an address without re-provisioning.** Edit `ADVERTISE_ADDR` (alias
`MEDCHAIN_ADVERTISE_URL`), a node's own address, or `DIRECTORY_URL` (alias
`MEDCHAIN_DIRECTORY_URL`), the directory's, in the kit's `.env` and run `up -d` again.
That is all the hotspot fallback does. On restart the node re-registers its new address and the
directory passes it to its neighbours. Node-to-node links pin the certificate's
key, not its address, so they keep working. Only the dashboard's relay checks the
address. For the relay, re-run `provision.py` for that hospital with the new
address: its certificate is re-issued for the same key, so its pin is unchanged. A node with a static chain (`chain:` and `neighbours:`
in its YAML, no `directory:`, as the tests use) still takes
`MEDCHAIN_PEER_<ID>_URL` for each neighbour: `<ID>` is the node id upper-cased,
with `-` and other characters turned into `_`.

**The observer only observes.** Kit nodes push their telemetry to the observer
(`--observer`, by default the directory's host on port 8200), which `deploy/hub.yml`
runs next to Postgres. It never coordinates training. A node with no observer still
trains and still serves `/status` and `/metrics`.

### Join with a code instead of a kit

A kit has to be made, zipped and sent, and it carries the hospital's private keys.
For a hospital on another laptop there is a second way in, next to the kits (which
keep working unchanged): a **join code**.

1. The organiser creates an invite on the dashboard's **Network > Invites** page. Its join code works **once** and
   **expires** (4 hours by default, `code_ttl_minutes` in the directory's config, up
   to 24 hours; the dashboard can set it per code). Five wrong tries revoke it, and
   the organiser can revoke it too. The directory keeps only its SHA-256. The
   expiry has to cover the first install's roughly 2 GB download, which runs before
   the hospital enrolls; the install script says how long a code lasts on this hub
   (the directory's `/health` reports `code_ttl_minutes`).
2. On the hospital's laptop, `python -m node.enroll` (run by the install script in
   `deploy/install/`, inside the published image) makes the hospital's keys **on that
   laptop**: a TLS key, an Ed25519 signing key and a directory credential. It sends the
   hub only a certificate signing request, the public signing key and the credential's
   hash, with the display name the person typed, to `POST /enroll` on the directory.
   It proves it holds the code with an HMAC keyed by the code's hash, so the code itself
   never crosses the network.
3. The directory checks the code (known, unused, unrevoked, unexpired, the right
   secret; five wrong tries revoke it), marks it used, and answers with: a certificate
   for the hospital's key from the network CA, the CA certificate, the directory's
   document key and certificate, the observer's certificate and port, an **observer
   token for this hospital alone**, a generated node id, the engine settings and,
   on a public-data demo hub only, a data slice (see below). Not the network's shared secret: there is none to hand out, and the
   dashboard's credential reaches the node only as a SHA-256, when it registers.
   Its answer carries an HMAC under the same key, and
   the node checks it, the nonce, and that the TLS key that answered is the
   directory's, before trusting any of it.
4. The node writes a kit folder with the same layout as a provisioned one, so
   `deploy/node.yml` runs it.

On the hospital's laptop this is one command: `deploy/install/install.ps1` (Windows)
or `deploy/install/install.sh` (macOS, Linux), fetched from the release tag. It checks
Docker, Tailscale, the hub and disk space (each with a plain-English fix), asks for
the name and the code, reads the Tailscale address, enrolls inside the published
image (no Python, no checkout) and starts the node. Running it again keeps the
enrollment. The dashboard's **INVITES** page shows the command with the hub's
address filled in (`HUB_ADDRESS`). Nothing secret is typed or printed but the code.

**Names.** The person enrolling types the hospital's display name as free text; it
is what the dashboard, the node's logs and the audit log show. No two hospitals may
share one (compared ignoring case and spacing; the code stays valid for another try).
The node id is separate and generated by the directory, a slug of the name plus random
hex (`st-marys-leeds-3f9a`). TLS pins, signatures and chain placement stay keyed on the
id and its keys, never on the name, and an enrolled hospital always appears under the
name it enrolled with. `hospital-a` ... `hospital-e` stay as they are for `make up`
and the kits.

The organiser can take a hospital out on its behalf (`POST /admin/members/<id>/remove`,
the **Remove** button in **Network > Members**): a laptop that is off cannot call `/leave` itself, and
until it is out, the hospitals beyond it never start a run (once such a run ends, the
control strip flags it as incomplete). An enrolled hospital is forgotten at the same time:
its credential and observer token stop working and its name is free again, even if it
was once in the chain. Unlike `/leave`, this works in a two-hospital chain: the hospital
left alone waits there, unable to start a run, until another one joins.

Every attempt is in the audit log (`enrolled`, `enroll_rejected`,
`join_code_created`, `join_code_revoked`). An enrolled hospital may only register
with the keys it enrolled with. Its observer token only writes rows as that hospital;
the observer checks it against `hospital_keys`, which only the directory writes. The
directory needs the CA key for this: `provision.py` puts it in the hub kit
(`pki/ca.key`), and `deploy/hub.yml` mounts `data/slices/` (handed out only with
`demo_data`) and `config/hospital-a.yaml` (the engine settings) into it.

### Bring your own data

The shipped hub is a **public-data demo**: `demo_data: true` in
`config/directory.yaml` makes it hand each enrolling hospital one of the UCI slices.
A real hub leaves `demo_data` out (or `false`): it holds and sends no patient rows,
the kit's `data/` folder starts empty, and the hospital puts its own export at
`data/<node id>.csv`. The **INVITES** page then offers no slice.

`demo_data` must be an unquoted `true` or `false`: the directory refuses to start
on anything else (a quoted `"false"` would otherwise read as on).

Upgrade notes:

- A hub upgraded from an earlier version whose config has `slices_dir` but no
  `demo_data` stops handing out slices (the directory logs a warning at startup).
  Add `demo_data: true` to keep the demo behaviour.
- With `demo_data` off, the enrollment answer still carries `data_slice`, with an
  empty name and CSV. An older enroll client then writes an empty
  `data/<node id>.csv` instead of crashing after its single-use code is spent; the
  node fails at startup until the hospital puts its export there.
- The model spec hash now covers the feature list and the data schema, so every
  node's `X-MedChain-Model` changes with this version. Upgrade all hospitals of a
  network together: an upgraded node refuses updates from an older one (409), and
  a checkpoint saved by an older version is not resumed (`checkpoint_not_resumed`),
  so a run in flight starts again. `/status` shows the spec's hash (`model_spec`) and
  what it covers (`model_spec_detail`: layers, features, schema), to see what two
  nodes disagree on.

The export must match the data schema (`python -m node.data schema` lists it: each
column's unit, its usual clinical range, hard limits that catch a wrong unit, and
the allowed codes). The schema's name and hash are part of the model spec, so the
`X-MedChain-Model` hash a node sends covers the data contract too. When the export
uses other column names or codes, the hospital's data steward writes a mapping
(`DATA_MAPPING`, or `data_mapping:` in the node's YAML):

```yaml
columns: {age: AgeYears, sex: Gender, target: Diagnosis}   # schema column: export column
values: {sex: {male: 1, female: 0}}                       # schema column: {export value: code}
```

Check the file before starting the node:

```sh
python -m node.data validate data/<node id>.csv [--mapping mapping.yaml] [--json]
```

It counts rows, rows the node will skip (a missing or non-numeric value, an unknown
code, a value beyond a hard limit, such as cholesterol in mmol/l) and values outside
the usual range, and shows the label balance, flagging a rare label. It names
columns, line numbers, reasons and counts, never a cell's value, so the report can
go into a support ticket. It exits 0 when the file is usable (at least 20 usable
rows and 2 of each label), 1 when not, 2 when it cannot be read. The node applies
the same check at startup: it trains on the usable rows, reports how many it skipped
(`skipped_rows` in `/status` and the registration audit), and does not start on a
file `validate` calls not usable.

It reads comma-, semicolon- or tab-separated files, in UTF-8 or Windows-1252, with
decimal commas in a semicolon file. Line 1 must be a header row (a headerless export
is refused without echoing its first row). Header names match ignoring case and
surrounding spaces, and a schema column that appears twice is refused. A UCI-style 0-4 severity label is
not mapped silently; the report suggests the mapping
(`values: {target: {"2": 1, "3": 1, "4": 1}}`).

### Proof of origin on the dashboard

Every node with a signing key and an observer sends the observer a status message every
10 seconds (`node/proof.py`, `POST /proof`), signed with the Ed25519 key that signs its
training updates. It holds the computer's hostname, OS and version, uptime and Tailscale
device name (read on the host by the install script; without it, what the container
sees, labelled as such), the round-trip time it measures right then to each chain
neighbour over the pinned TLS links training uses, and how many data rows it holds (the
count only). It also carries a per-start boot id and a rising sequence number.

The observer checks the signature against the key the directory has on record for that
hospital (`hospital_keys`, written by the directory when the hospital registers or
enrolls). It refuses a message that does not verify, comes from a hospital with no key
on record or is a replay, and writes each refusal to the
audit log (`proof_rejected`, at most once per hospital and reason every 5 minutes).
Freshness is judged by arrival order (the boot id and sequence), not by the sender's
clock, which on a laptop's Docker VM drifts after sleep. A caller without that hospital's observer token (or the
network's, on the single-machine stack, for a hospital that has no token of its own) is refused before any of this and only logged, so it cannot mark someone
else's hospital rejected. The dashboard's **Signed check-ins** card on the Security tab shows each hospital's check-in
with a **Signature verified** badge and the key's fingerprint, or **Rejected** with the
reason. This is in addition to the Start/Pause controls. Each signed message also carries the
hospital's host facts (computer name, operating system, uptime) and its round-trip times; the organiser console
no longer shows them, as they are the hospital's own business.

### Prove it

`scripts/verify_multihost.py` is the acceptance test, on real laptops or on one
machine. Point it at every node currently in the chain (any number), with the
network CA. It checks that the nodes agree on the chain, starts one run through
the first node, waits for every hospital to finish, and then reports what crossed
the network: per hospital, the rounds trained, neighbour updates heard on time,
and consensus; per directed link (with `--database-url`, run on the hub, where
Postgres listens on loopback only), packets delivered,
packets received and verified, and exact bytes. It exits non-zero if any check
fails.

```sh
TOKEN=$(docker compose --project-directory . --env-file kits/directory/hub.env -f deploy/hub.yml exec -T directory python -m node.control hospital-a)
python scripts/verify_multihost.py --admin-token "$TOKEN" --ca kits/.pki/ca.crt \
  --node https://hospital-a.tail1234.ts.net:8001 --node https://hospital-b.tail1234.ts.net:8002 \
  --node https://hospital-c.tail1234.ts.net:8003 --node https://hospital-d.tail1234.ts.net:8004 \
  --database-url postgresql://medchain:medchain@127.0.0.1:5432/medchain
```

The proof below predates dynamic membership, TLS and signed updates: three
static-chain kits over plain HTTP. We ran it on one machine as the stand-in for
three laptops. The setup:

- Three kits, generated with this machine's LAN address (`192.168.0.101`) as
  every peer address.
- Each kit started as its own `docker compose` project, so each node had its own
  Docker network. From inside hospital-a, the names `hospital-b` and
  `medchain-hospital-b-hospital-b-1` did not resolve, so every packet went to
  `192.168.0.101:800x` through the host's network stack.
- Postgres and the dashboard ran as two more independent containers, reached
  through the same LAN address.

The full report is in [`docs/multihost/proof-report.json`](docs/multihost/proof-report.json):

```
run run-20261002-135941-99a0  engine Q-GADMM (b=2)
hospital     reached at                   rounds     heard degraded  loss first->final    acc  residual consensus
hospital-a   http://192.168.0.101:8001       163  163/163         0     0.5303->0.4325  0.789  8.54e-04       159
hospital-b   http://192.168.0.101:8002       163  326/326         0     0.4750->0.3259  0.865  8.54e-04       159
hospital-c   http://192.168.0.101:8003       163  163/163         0     0.5529->0.5584  0.660  6.89e-04       159

link                         to address                   delivered verified    bytes  float64
hospital-a -> hospital-b     http://192.168.0.101:8002     163/163       163     1956    20864
hospital-b -> hospital-a     http://192.168.0.101:8001     163/163       163     1956    20864
hospital-b -> hospital-c     http://192.168.0.101:8003     163/163       163     1956    20864
hospital-c -> hospital-b     http://192.168.0.101:8002     163/163       163     1956    20864
PASS: every hospital trained and exchanged parameters with its neighbours over the network
```

- **Every link carried traffic.** Every hospital heard every neighbour in every
  round, and each of the four directed links carried 163 checksum-verified
  updates.
- **The chain converged.** The edge residuals fell below epsilon (1e-3), and all
  three nodes stopped together at round 163, after reaching consensus at round
  159.
- **Dashboard start works too.** A second run started from the dashboard's START
  button (a fourth process relaying to `http://192.168.0.101:8001`) passed the
  same checks.

This is still one physical machine. Packets crossed real sockets on a real LAN
address, between nodes that share no Docker network, but not a wire between two
laptops. On real hardware, the same `verify_multihost.py` run is the test to
pass. CI runs a smaller version on every push: `tests/unit/test_multihost.py`
launches three separate `python -m node` processes (static chain) bound to the
runner's own network address. Their YAML peer URLs are unresolvable placeholders,
and the real addresses arrive only through `MEDCHAIN_PEER_<ID>_URL`. The verifier
must then pass.

## Layout

```
docker-compose.yml   config/        node/          directory/     observer/      dashboard/
design/              assets/svg/    data/          tests/         experiments/
docs/screenshots/    models/        scripts/       Makefile
```

- `make up` runs the single-machine stack (`docker compose up -d --build --wait`).
  `make lint` runs ruff (`ruff.toml`) and eslint (`dashboard/eslint.config.js`)
  on the files changed since the branch point with main only. CI does the same
  for each change. There is no repo-wide reformatting. `make hub`, `make node` and
  `make node-native` run the multi-laptop deployment in `deploy/`
  ([`docs/MULTI_LAPTOP.md`](docs/MULTI_LAPTOP.md)). `make demo-hub` runs the public,
  read-only demo hub (`deploy/demo-hub.yml`, see [The demo hub](#the-demo-hub)).
- `packaging/bundle/` builds and smoke-tests the self-contained native node bundles
  ([Install a hospital natively](#install-a-hospital-natively-no-docker)); `node/native.py`
  is their `medchain-node` command, and `deploy/install/install-native.*` install them.
- `observer/` is the telemetry ingest service (`python -m observer`, same image).
- `directory/` is the membership directory (`python -m directory`, same image as
  the nodes). `scripts/pki.py` issues the CA, certificates, signing keys and
  directory credentials (the compose `pki` service runs it).
- `scripts/provision.py` writes the per-hospital and hub kits for `deploy/`,
  `scripts/preflight.py` reports each neighbour's path (direct or DERP-relayed), and
  `scripts/verify_multihost.py` checks a run across real addresses (see
  [Running on separate machines](#running-on-separate-machines)).
  `docs/multihost/proof-report.json` is the report from the single-machine
  stand-in run.
- `design/STYLE.md` and `design/tokens.css` are the Pa'lais style reference,
  adapted.
- `assets/generate_svgs.py` regenerates `assets/svg/`. `assets/preview.html`
  shows every asset on the cream canvas.
- `data/prepare_uci.py` re-downloads UCI Heart Disease and rebuilds the five
  non-IID slices (Cleveland, Hungarian, VA Long Beach, and the Swiss file split
  in two halves for hospitals D and E). See `data/README.md`.
- `data/cardio/` holds the Kaggle CSV the tabular risk model trains on, and
  `data/prepare_ecg.py` fetches the ECG images. `models/` holds the exported
  ECG model. `python -m node.assess.train_tabular` writes the tabular model
  to `models/heart-risk.joblib` for local runs; that file is gitignored.

## Tests

```sh
pip install -r requirements-dev.txt
pytest tests/unit                                   # no docker needed
(cd dashboard && npm ci && npm test)                # dashboard snapshot maths
docker compose up -d --build --wait
MEDCHAIN_STACK=1 pytest tests/integration -v        # real runs, real docker kill, a join and a leave
```

`tests/unit` covers quantizer unbiasedness, sender/receiver round-trip
determinism (exact float equality over 50 rounds), the boundary nodes' single
penalty/dual term, convergence sanity (N = 5 synthetic linear regression: Q-GADMM
b=2 within 1% of full-precision GADMM and 2% of centralized scikit-learn), and
chains of real node apps over HTTP in one process: three nodes, including a tail
kill and checkpoint rejoin, and a run waiting for a hospital that drops
(`test_run_wait.py`: the pause and what `/status` shows, resuming by itself with
nothing lost after a network cut and after a restart, giving up at the wait limit,
the organiser's Remove letting it go on, a hospital that keeps dropping and coming
back, and an organiser pause not counting toward the limit); four and five nodes (head/tail alternation, every link
every round, consensus); and, through the directory over TLS with signed updates,
a fourth hospital joining a running chain of three, a middle hospital of four
leaving with its neighbours bridging, a crash that changes no membership, the
directory going down mid-run, a restart while the directory is down (rejoin
accepted for an unchanged chain, refused for a changed chain or a changed TLS
key), TLS key pinning on both ends, rejected tampered, unsigned, foreign-key, replayed
and unknown-sender updates, forged membership documents and bad credentials, and
that a member hospital can not take another out of the chain, and that a caller with no
certificate (or only the shared secret) cannot stop a run, the audit's two probes
(`test_chain_n.py`, `test_membership.py`, `test_rejoin.py`, `test_pinning.py`). It also covers
the settings precedence (`test_settings.py`), the telemetry push to the observer
with its drop-oldest queue and local `audit.db` (`test_observer.py`) and the
preflight's direct/relayed classification (`test_preflight.py`). It also covers the risk-assessment
endpoints, the address overrides, the provisioning kits and three nodes as
separate OS processes on the host's network address, checked by
`scripts/verify_multihost.py`. The native bundles' `medchain-node`, their installers (against a
stand-in bundle) and the build's locks and workflow promises are covered by `test_native.py`
(including the whole enroll, start, `/health`, placement and stop path through a real
directory), `test_install_native_sh.py`, `test_install_native_ps1.py` and
`test_bundle_build.py`. `dashboard/server/snapshot.test.js` covers the
dashboard's topology, consensus, network loss and communication numbers across a
join and a leave, and `model.test.js` the consensus model card. `replay.test.js` and `demo-hub.test.js` cover the
demo hub: the recording's patches round-trip, its frames drop host facts, the shipped one is a real run
with a join and consensus, the loop restarts cleanly, and the hub streams it publicly while it refuses
every control. `tests/integration` runs against whichever engine the configs
select, including a live join then leave checked on the dashboard; CI
(`.github/workflows/ci.yml`) runs it for `qgadmm`, `gadmm_fp` and `gossip`, plus
the unit and dashboard tests, the dashboard build, the docker build and headless
`compare_engines.py` runs on three and five hospitals.

## License

MedChain's code is licensed under the [Apache License 2.0](LICENSE). The datasets
and trained models it uses keep their own terms (UCI Heart Disease, the Kaggle
Cardiovascular Disease dataset, the Mendeley ECG Images dataset under CC BY 4.0,
and HEALIGRAM's feature engineering); `data/README.md` lists each source and its
license.
