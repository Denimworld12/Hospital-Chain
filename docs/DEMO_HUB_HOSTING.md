# Hosting the demo hub for free: Render or Koyeb

The demo hub is the public, read-only MedChain demo: one container that serves the website and plays a
recorded training run on a loop (README, [The demo hub](../README.md#the-demo-hub); `deploy/demo-hub.yml`;
`make demo-hub` runs it on your own computer). This page puts it on the internet on the **free** plan of one of
two hosting companies, **Render** or **Koyeb**. Pick one; you do not need both.

Nothing here costs money if you follow it as written. This repository deploys nothing by itself: you do these
steps yourself, in your own browser.

Everything said below about Render and Koyeb comes from their own documentation, read on **2026-12-17**, and is
linked so you can check it. Where their documentation does not say something, this page says so instead of
guessing. Hosting companies change their free plans: if a step or a number below no longer matches what you
see, trust what the host shows you and their current docs.

## Which one?

| | Render (free) | Koyeb (free) |
|---|---|---|
| Credit card | Not needed, as far as Render's docs say ([first deploy](https://render.com/docs/your-first-deploy): "This tutorial uses free Render resources. No payment is required.") | **Needed.** "We require a credit card to prevent fraud and abuse." Koyeb checks it with a **$29 hold** that it cancels at once; your bank may show it for 7 to 21 days ([pricing FAQ](https://www.koyeb.com/docs/faqs/pricing)) |
| Machine | 0.1 CPU, 512 MB memory ([Blueprint spec](https://render.com/docs/blueprint-spec)) | 0.1 vCPU, 512 MB memory, 2 GB disk; one free service per organization ([instances](https://www.koyeb.com/docs/reference/instances)) |
| Sleeps when nobody visits | After **15 minutes** with no visitor traffic ([free plan](https://render.com/docs/free)) | After **1 hour** with no traffic; cannot be turned off ([scale to zero](https://www.koyeb.com/docs/run-and-scale/scale-to-zero)) |
| Waking up | "about one minute"; visitors see Render's loading page meanwhile ([free plan](https://render.com/docs/free)) | 1 to 5 seconds for a service in deep sleep ([scale to zero](https://www.koyeb.com/docs/run-and-scale/scale-to-zero)) |
| Data sent to viewers, free each month | **5 GB** ([outbound bandwidth](https://render.com/docs/outbound-bandwidth)): about 68 viewer-hours | **100 GB** ([pricing FAQ](https://www.koyeb.com/docs/faqs/pricing)): about 1,300 viewer-hours |
| When the free allowance runs out | Without a card on file, Render switches the service off until the next month; nothing is charged | Koyeb says outbound bandwidth "is not charged yet" and that it will give notice before it is ([pricing FAQ](https://www.koyeb.com/docs/faqs/pricing)) |
| Regions | Any; this setup uses Frankfurt | Frankfurt or Washington, D.C. only; this setup uses Frankfurt |

A viewer uses about 75 MB an hour (measured: README, "Load and cost"). So on Render, 5 GB lasts about 68
viewer-hours a month, for example 10 people each watching for about 13 minutes every day; a few hours of a busy demo
can use it all, and the demo is then off until the 1st of the next month. Koyeb's 100 GB goes about 20 times
further, but asks for a card.

**Do not add a payment method to Render.** Without one, running out of free bandwidth or hours only switches the
demo off. With one, Render bills the extra bandwidth at $0.15 per GB
([outbound bandwidth](https://render.com/docs/outbound-bandwidth)).

## Will it fit? (checked)

- **Memory and CPU.** The demo hub was run on a laptop with Docker limited to the free machines' size (0.1 CPU
  and 512 MB, read-only filesystem, the image's unprivileged user) and with 200 viewers connected for a minute,
  the most it allows (`DEMO_MAX_CLIENTS`). It used **19 MiB** idle and at most **22 MiB** with 200 viewers, and
  at most about 8% of one CPU against the 10% allowed. All 200 viewers stayed connected and every one received
  every message. Earlier measurements: about 16 MiB idle and 81 MiB at 200 viewers. Either way it is far below
  512 MB.
- **Sleeping and waking.** With a viewer on the demo page, the hub was stopped (as when a free host puts it to
  sleep) and started again 20 seconds later. The page showed **RECONNECTING** and "Lost the demo stream.
  Reconnecting..." while it was down, then went back to the live demo on its own once the hub was back, with no
  reload. Someone who opens the page while the host is still waking just waits for the page to load (Render shows
  its loading page for about a minute; Koyeb's docs give 1 to 5 seconds).
- **Viewer limits.** At most 200 viewers at once (later ones see "The demo hub is full right now" and keep
  retrying), 16 per internet address and 30 new connections per address a minute, as in `deploy/demo-hub.yml`.
  Both hosts put a proxy in front that adds the viewer's address to the `X-Forwarded-For` header, and the hub
  is told to trust the private address ranges that proxy connects from (`DEMO_TRUSTED_PROXIES`), so the
  per-address limits count each viewer's own address, not the proxy's. Neither host publishes its proxy's
  addresses, so this is checked after deploying (Render step 10, Koyeb step 13).
- **WebSocket.** The live demo uses one WebSocket, `/demo/ws`. Both hosts accept WebSockets with no extra
  setting ([Render](https://render.com/docs/websocket); [Koyeb](https://www.koyeb.com/docs/reference/edge-network),
  which ends any WebSocket after 12 hours; the page then reconnects by itself).

## Where the image comes from

Both hosts **build the image from this GitHub repository**, using the same `dashboard/Dockerfile` and the same
command (`node server/demo-hub.js`) as `make demo-hub`. There is no ready-made demo hub image to pull: the
repository's image workflow (`.github/workflows/image.yml`) publishes only the hospital node's image
(`ghcr.io/denimworld12/medchain-node`), not the dashboard image the demo hub runs from. Building takes the hosts
a few minutes, once per change.

## The settings, in one place

| Setting | Value |
|---|---|
| Dockerfile | `dashboard/Dockerfile`, built from the repository's top folder |
| Command | `node server/demo-hub.js` |
| Port | `8080` (environment variable `PORT=8080`) |
| Health check | HTTP `GET /healthz` on port 8080 |
| Plan | free (Render `free`; Koyeb `free`) |
| Region | Frankfurt (Render `frankfurt`; Koyeb `fra`) |
| `DEMO_HOLD_S` | `12` |
| `DEMO_MAX_CLIENTS` | `200` |
| `DEMO_MAX_PER_ADDRESS` | `16` |
| `DEMO_MAX_CONNECTS_PER_MINUTE` | `30` |
| `SNAPSHOT_INTERVAL_MS` | `1000` |
| `DEMO_TRUSTED_PROXIES` | `10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,100.64.0.0/10,fc00::/7` |
| `DEMO_ALLOWED_ORIGIN` | the public address, added after the first deploy (for example `https://medchain-demo-hub.onrender.com`) |

For Render these are all in `render.yaml` at the top of the repository. Koyeb does not read a settings file from
the repository, so its steps below type them in (or use the one-click link or the command line).
`tests/unit/test_demo_hub_hosting.py` checks that `render.yaml`, the Koyeb settings on this page and
`deploy/demo-hub.yml` agree.

## Render, step by step

1. Go to <https://render.com> and click **Get Started**. Sign up with your GitHub account (the one that can see
   this repository). If Render asks for a card, stop: this setup does not need one.
2. In the Render dashboard click **New**, then **Blueprint**
   ([Render's guide](https://render.com/docs/infrastructure-as-code)).
3. Click **Connect** next to this repository (`Hospital-Chain`). If it is not listed, give Render access to it
   on GitHub when asked.
4. Give the Blueprint a name (for example `medchain-demo`) and choose the branch **main**. Leave **Blueprint
   Path** as `render.yaml`.
5. Render lists what it will create: one web service, **medchain-demo-hub**. Check that it shows the **Free**
   plan. If it shows any paid plan or price, stop and do not deploy.
6. Click **Deploy Blueprint**. Render builds the image (a few minutes) and starts it.
7. **See the public address.** Open the **medchain-demo-hub** service. Its address is near the top of the page
   and ends in `.onrender.com` ([Render](https://render.com/docs/your-first-deploy)), for example
   `https://medchain-demo-hub.onrender.com`. Open it and add `/demo` to see the demo.
8. **Confirm it is free.** On the service, open **Compute** in the left menu: it should say **Free**
   ([compute plans](https://render.com/docs/compute-plans)). Your workspace's **Billing** page shows the month's
   bandwidth and free hours used.
9. **Stop other sites embedding the stream (optional, recommended).** On the service, open **Environment**, add
   `DEMO_ALLOWED_ORIGIN` with the address from step 7 (for example `https://medchain-demo-hub.onrender.com`, no
   `/demo` and no `/` at the end) and save. Render redeploys it.
10. **Check the viewer limit counts viewers, not Render.** On the service, open **Logs**. Near the start you
    should see `viewers count by the address in X-Forwarded-For from 10.0.0.0/8,...`. If you later see a warning
    that it is refusing viewers from one private address, tell whoever maintains the demo hub.

**Turn it off for a while:** open the service, then **Settings**, and click **Suspend** near the bottom. **Resume**
in the same place turns it on again. (Render's docs describe suspending only from its command line and API, not
the dashboard clicks; the buttons were there at the time of writing.)

**Remove it for good:** Render recreates a deleted Blueprint service the next time the Blueprint syncs, so delete
the Blueprint as well ([Render](https://render.com/docs/infrastructure-as-code)). Open **Blueprints**, open the
one from step 4 and delete or disconnect it; then open the **medchain-demo-hub** service, **Settings**, and click
**Delete Web Service** at the bottom. (Render's docs do not list these clicks either.) If you set up the
keep-alive below, also delete the `DEMO_HUB_URL` variable.

What the Render free plan gives up ([free plan](https://render.com/docs/free) unless noted):

- **Cold start.** It sleeps after 15 minutes without visitors; the next visitor waits about a minute.
- **5 GB of data a month** (see above), then off until the next month without a card.
- **750 free hours a month** for your whole Render workspace, which is enough for one service running all month
  (31 days are 744 hours). Running out switches all free services off until the next month.
- "Render might restart a Free web service at any time." Viewers see Reconnecting, then the demo again.
- One instance only, no shell, no disk. The demo hub needs none of these.

## Koyeb, step by step

Before you start: Koyeb asks for a credit card when you sign up, and checks it with a $29 hold that it cancels
straight away (your bank may show it for 7 to 21 days). Koyeb says: "You will never be charged when using the
free web Service." ([pricing FAQ](https://www.koyeb.com/docs/faqs/pricing)). Koyeb has no spending limit yet, so
use only the **Free** instance and nothing else.

1. Go to <https://app.koyeb.com> and sign up (GitHub sign-in is easiest). Add the card when asked; stay on the
   **Starter** plan (no monthly fee) and do not pick Pro or Scale.
2. Click **Create Web Service** and choose **GitHub**
   ([Koyeb's guide](https://www.koyeb.com/docs/build-and-deploy/deploy-with-git)).
3. Install Koyeb's GitHub app on this repository when asked and pick `Hospital-Chain`, or paste
   `https://github.com/Denimworld12/Hospital-Chain` under **Public GitHub repository** and click **Continue**
   (a pasted public repository does not redeploy when it changes; the GitHub app does).
4. Branch: **main**.
5. Builder: choose **Dockerfile**. Set **Dockerfile location** to `dashboard/Dockerfile`. Leave **Work directory**
   empty (the build needs the whole repository). Turn on the **Command** override and enter `node`; under
   **Command args** enter `server/demo-hub.js`. Leave Entrypoint, Target and Privileged as they are.
6. Instance: choose **Free**. Region: **Frankfurt** (the free instance also allows Washington, D.C.; nothing
   else).
7. **Environment variables**: add each one from the table above, except `DEMO_ALLOWED_ORIGIN`: `PORT` = `8080`,
   `DEMO_HOLD_S` = `12`, `DEMO_MAX_CLIENTS` = `200`, `DEMO_MAX_PER_ADDRESS` = `16`,
   `DEMO_MAX_CONNECTS_PER_MINUTE` = `30`, `SNAPSHOT_INTERVAL_MS` = `1000`, `DEMO_TRUSTED_PROXIES` =
   `10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,100.64.0.0/10,fc00::/7`.
8. **Exposed ports**: change the port to `8080`, protocol **HTTP**, path `/`. (Without this Koyeb uses 8000 and
   the demo will not answer: [Koyeb](https://www.koyeb.com/docs/build-and-deploy/exposing-your-service).)
9. **Health checks**: click **Customize health check**, switch it from TCP to **HTTP**, port `8080`, path
   `/healthz` ([Koyeb](https://www.koyeb.com/docs/run-and-scale/health-checks)).
10. Leave scaling alone (the free instance cannot change it). Name the app `medchain-demo-hub` and click
    **Deploy**. Koyeb builds the image (a few minutes) and starts it.
11. **See the public address.** It ends in `.koyeb.app`, in the form
    `medchain-demo-hub-<your organization>-<letters>.koyeb.app`
    ([edge network](https://www.koyeb.com/docs/reference/edge-network)), and is shown on the service's page.
    Open it with `https://` in front and add `/demo` to see the demo. Use the `https://` address: Koyeb does not
    switch plain `http://` to it for you.
12. **Confirm it is free.** The service's instance should read **Free**. The usage widget at the top of the
    control panel and **Usage and billing** in your account show what is being used
    ([pricing FAQ](https://www.koyeb.com/docs/faqs/pricing)); the free service should show nothing to pay.
13. **Optional, recommended:** in the service's **Settings**, add the environment variable
    `DEMO_ALLOWED_ORIGIN` with the address from step 11 (for example `https://medchain-demo-hub-yourorg-ab12.koyeb.app`,
    no `/demo` and no `/` at the end) and redeploy. In the service's logs you should see
    `viewers count by the address in X-Forwarded-For from 10.0.0.0/8,...`.

One-click alternative to steps 2 to 10: open this link while signed in to Koyeb. It fills in the form from the
same settings ([Deploy to Koyeb button](https://www.koyeb.com/docs/build-and-deploy/deploy-to-koyeb-button)).
Check every field against steps 4 to 9 before clicking **Deploy**: the link cannot set the health check, so do
step 9 by hand, and check that the region shows Frankfurt.

<https://app.koyeb.com/deploy?type=git&name=medchain-demo-hub&repository=github.com/Denimworld12/Hospital-Chain&branch=main&builder=dockerfile&dockerfile=dashboard/Dockerfile&command=node&args=server/demo-hub.js&instance_type=free&regions=fra&ports=8080;http;/&env[PORT]=8080&env[DEMO_HOLD_S]=12&env[DEMO_MAX_CLIENTS]=200&env[DEMO_MAX_PER_ADDRESS]=16&env[DEMO_MAX_CONNECTS_PER_MINUTE]=30&env[SNAPSHOT_INTERVAL_MS]=1000&env[DEMO_TRUSTED_PROXIES]=10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,100.64.0.0/10,fc00::/7>

For someone comfortable with a terminal, the same with Koyeb's command-line tool after `koyeb login`
([CLI reference](https://www.koyeb.com/docs/build-and-deploy/cli/reference)):

```sh
koyeb app init medchain-demo-hub \
  --git github.com/Denimworld12/Hospital-Chain --git-branch main \
  --git-builder docker --git-docker-dockerfile dashboard/Dockerfile \
  --git-docker-command node --git-docker-args server/demo-hub.js \
  --instance-type free --regions fra \
  --ports 8080:http --routes /:8080 --checks 8080:http:/healthz \
  --env PORT=8080 --env DEMO_HOLD_S=12 --env DEMO_MAX_CLIENTS=200 --env DEMO_MAX_PER_ADDRESS=16 \
  --env DEMO_MAX_CONNECTS_PER_MINUTE=30 --env SNAPSHOT_INTERVAL_MS=1000 \
  --env DEMO_TRUSTED_PROXIES=10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,100.64.0.0/10,fc00::/7
```

**Turn it off for a while:** pause the service; Koyeb does not charge for paused services
([pricing FAQ](https://www.koyeb.com/docs/faqs/pricing)). Koyeb documents pausing with its command line
(`koyeb services pause` or `koyeb apps pause medchain-demo-hub`); in the dashboard, look for **Pause** on the
service. Resume it the same way.

**Remove it for good:** delete the app: `koyeb apps delete medchain-demo-hub`, or in the dashboard the app's or
service's **Settings**, then **Delete**. (Koyeb's docs describe deleting only with the command line, not the
dashboard clicks.) If you set up the keep-alive below, also delete the `DEMO_HUB_URL` variable. Removing your card
from Koyeb is done in your account's billing settings; Koyeb's docs do not describe it.

What the Koyeb free instance gives up ([instances](https://www.koyeb.com/docs/reference/instances),
[scale to zero](https://www.koyeb.com/docs/run-and-scale/scale-to-zero)):

- **A card on file** and the $29 check (above).
- **Sleeps after 1 hour** without traffic, and this cannot be turned off. An open demo page counts as traffic:
  Koyeb waits for "No held connection (e.g. websocket or HTTP/2 stream) from the Internet" before it sleeps.
  A WebSocket that wakes the service "may only live for a few minutes"; the page then reconnects by itself.
- **One free service** per organization, in Frankfurt or Washington, D.C. only, no scaling, no disk. Koyeb says
  it "should not be used for production applications".

## Keeping it awake

**The health check does not keep it awake.** `/healthz` in both setups is the host's own check that the hub is
alive: the host restarts it when the check fails. It is not visitor traffic:

- **Render** sends health checks "every few seconds" ([health checks](https://render.com/docs/health-checks)),
  and still "spins down a Free web service that goes 15 minutes without receiving any inbound traffic. This
  includes both HTTP requests and WebSocket messages from existing connections." ([free plan](https://render.com/docs/free)).
  Render's docs do not say in so many words that health checks are left out of "inbound traffic"; but free
  services do sleep while being health-checked every few seconds, so the health check cannot be what keeps one
  awake.
- **Koyeb** sleeps a service after an hour with no "traffic from the Internet" and no held connection from it
  ([scale to zero](https://www.koyeb.com/docs/run-and-scale/scale-to-zero)). Its docs do not say whether its own
  health checks (every 60 seconds by default) count; they come from Koyeb, not from the internet.

**The keep-alive.** `.github/workflows/demo-hub-keepalive.yml` is a small scheduled GitHub Actions job. Every 10
minutes (Render sleeps after 15) it makes one ordinary HTTPS request to the hub's public `/healthz` address, the
same as a visitor would, with a 90-second time limit and no retries. It reads the address from a repository
variable, **`DEMO_HUB_URL`**, which is not a secret. While the variable is not set it does nothing and succeeds, so
it is harmless before the hub is deployed. It runs only while the repository is public (GitHub's runners are free
for public repositories: [GitHub billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions));
in a private repository it skips itself, since every run would use paid minutes.

To switch it on, after the hub is deployed:

1. On GitHub, open the repository, then **Settings**, **Secrets and variables**, **Actions**, and the
   **Variables** tab.
2. Click **New repository variable**. Name: `DEMO_HUB_URL`. Value: the public address, for example
   `https://medchain-demo-hub.onrender.com` (no `/healthz` and no `/` at the end). Click **Add variable**.
3. To check it, open **Actions**, **Demo hub keep-alive**, **Run workflow**. The run should be green and print
   `HTTP 200`.

To switch it off, delete the variable.

What it cannot do:

- **GitHub may run it late or skip it.** "The schedule event can be delayed during periods of high loads", and
  "some queued jobs may be dropped" ([GitHub](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows)).
  It runs at 7, 17, 27, ... minutes past the hour to stay away from the busiest time, the start of the hour.
  It runs only from the main branch.
- **GitHub turns it off after 60 days of no activity in the repository**: "In a public repository, scheduled
  workflows are automatically disabled when no repository activity has occurred in 60 days." Turn it back on in
  **Actions**, **Demo hub keep-alive**, **Enable workflow**
  ([GitHub](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/disable-and-enable-workflows)).
- **It does not add bandwidth.** It keeps the demo awake; it does not make Render's 5 GB go further. Each request
  is tiny.
- **On Render, it uses the month's free hours.** Awake all month is 744 of the workspace's 750 free hours, which
  leaves nothing for any other free service in the same Render workspace.
- **The hosts' rules.** Neither Render's nor Koyeb's terms mention keep-alive requests by name. The closest is
  Render's [acceptable use policy](https://render.com/acceptable-use) (updated 2025-08-22), which forbids using
  the service to "Impose an unreasonable or disproportionately large load on our infrastructure, ... especially
  for the purpose of evading payment or financial obligations" and to "Attempt to bypass, circumvent, or defeat
  any access or usage restrictions". Keeping a free service awake on purpose could be read as working around the
  free plan's sleep, so **this is the owner's call**. Koyeb's [terms](https://www.koyeb.com/docs/legal/msa) let
  it "limit certain features" and suspend services. If unsure, leave `DEMO_HUB_URL` unset: the demo still works,
  and the first visitor after a quiet spell waits for it to wake.

**Another way: an outside uptime monitor.** Instead of the GitHub job, a free monitoring service can request the
address every 5 minutes. UptimeRobot's free plan has 50 monitors at a 5-minute interval, "No credit card
required!", and allows commercial use ([pricing](https://uptimerobot.com/pricing/),
[terms](https://uptimerobot.com/terms/)). The same fair-use question above applies.

1. Sign up at <https://uptimerobot.com>.
2. Click **+ Add New Monitor** (the button may read **New**).
3. Monitor type: **HTTP(s)**. URL: the public address followed by `/healthz`, for example
   `https://medchain-demo-hub.onrender.com/healthz`.
4. Monitoring interval: **5 minutes**. Pick who gets an email if it goes down.
5. Click **Create monitor**.

To stop it, delete the monitor (or pause it) in UptimeRobot. Use either the GitHub job or the monitor, not both.

**If it sleeps anyway**, nothing breaks: someone already watching sees **RECONNECTING** and the demo comes back
by itself once the host has woken up; someone arriving waits for the page to load (about a minute on Render, a
few seconds on Koyeb).

## Follow-ups

- **Blank page on unknown addresses** (for example `/demo/does-not-exist`): a known bug in the website's router,
  already queued as its own fix. It should land before the demo is shared widely.
- **A first visitor during wake-up can be told the hub is full.** If the page's very first connection is refused
  while the host is waking up and the hub then answers, the page says "The demo hub is full right now" instead
  of reconnecting; it keeps retrying and gets in, so this is only the wrong words for a few seconds.
- **Check the proxy addresses after the first deploy** (Render step 10, Koyeb step 13). If a host's proxy turns
  out to connect from a public address, narrow or change `DEMO_TRUSTED_PROXIES` to match.
- **Publish a demo hub image** (for example `ghcr.io/denimworld12/medchain-dashboard`) if pulling a ready image
  is ever preferred over building on the host.
- **README memory figures.** The README's "Load and cost" says about 70 MB idle, measured outside a container;
  in the container it is about 16 to 19 MiB idle and 22 to 81 MiB at 200 viewers. Its figures err high, so
  nothing breaks.
