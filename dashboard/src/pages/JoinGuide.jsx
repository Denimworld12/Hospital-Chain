import { useEffect, useState } from "react";
import PublicPage from "../components/PublicPage.jsx";
import { DisclosureCards, PrivacyLimits } from "../components/Disclosure.jsx";
import { SectionHeading } from "../components/ui.jsx";
import { isDemoHub } from "../hub.js";
import { Link } from "../router.js";
import { HOW_IT_WORKS, JOIN, SIGN_IN } from "../routes.js";

// The public "Join as a hospital" guide (/join): how a hospital's computer joins a MedChain network, the same
// steps as the README's quick start. Public, like every public page: no session, no form, and no call but one: it
// asks its own hub whether that hub's release carries the native downloads (GET /api/install-info, answered
// without a session, the same NATIVE_BUNDLES setting the Invites page follows). Docker steps lead until the hub
// says so; if it cannot be asked, they lead. The join code goes only into the installer on the hospital's own
// computer, which makes the hospital's keys there; this page never asks for it.
export default function JoinGuide() {
  const [native, setNative] = useState(false);
  useEffect(() => {
    let current = true;
    fetch("/api/install-info")
      .then((res) => (res.ok ? res.json() : {}))
      .then((info) => current && setNative(info.native === true))
      .catch(() => {});
    return () => {
      current = false;
    };
  }, []);
  return <JoinGuideView native={native} />;
}

export function JoinGuideView({ native }) {
  return (
    <PublicPage path={JOIN} testId="join-guide">
      <section className="section">
        <div className="page guide">
          <SectionHeading as="h1" eyebrow="For hospitals" title="Join a network as a hospital"
            tagline="training stays on your computer" />
          <p className="guide__lead">
            {native
              ? "About 10 minutes, plus a download of 250 to 400 MB depending on your system the first time (keep about 3 GB free)."
              : "About 10 minutes, plus a download of about 2 GB the first time (keep about 5 GB free)."} Everything
            runs on your own computer: it makes its own keys, and the private halves never leave it.
          </p>
          <ol className="guide__steps">
            <li className="card guide__step" data-testid="join-step">
              <h3 className="guide__step-title">Get invited</h3>
              <p>
                Your organiser adds you to their Tailscale network and sends you a <b>join code</b> and the{" "}
                <b>install command</b> for your computer, with their hub&apos;s address already filled in.
              </p>
              <p>
                The code works once, and only for a while (4 hours unless your organiser chose otherwise); five
                wrong tries cancel it.
              </p>
              <p>
                In this research release the installer also fetches your hospital&apos;s data from the
                organiser&apos;s hub: a slice of the public UCI heart-disease dataset.
              </p>
              <p className="guide__callout" data-testid="code-stays-local">
                You type the join code only into the installer on your own computer. This website never asks for
                it, so never paste it into a web page.
              </p>
            </li>
            <li className="card guide__step" data-testid="join-step">
              <h3 className="guide__step-title">Install Tailscale</h3>
              <p>
                <a href="https://tailscale.com/download" rel="noreferrer">Download Tailscale</a>, log in, and accept
                your organiser&apos;s invite. You are ready when <code>tailscale ip -4</code> prints an address like{" "}
                <code>100.x.y.z</code>.
              </p>
              {native ? (
                <p>
                  That is all: the installer brings MedChain itself, with everything it needs, for your system. You
                  need no Docker and no Python. It runs on macOS 14 or newer (Apple Silicon) or 13 or newer (Intel),
                  Windows 10 or 11, and Linux (Ubuntu 20.04 or newer, x64 or arm64).
                </p>
              ) : (
                <p>
                  Also install <a href="https://www.docker.com/products/docker-desktop/" rel="noreferrer">Docker
                  Desktop</a> (Docker Engine on Linux) and leave it running: the installer starts MedChain in it.
                  It runs on macOS, Windows 10 or 11, and Linux.
                </p>
              )}
            </li>
            <li className="card guide__step" data-testid="join-step">
              <h3 className="guide__step-title">Run the installer</h3>
              <p>Open a terminal and paste the exact command your organiser sent for your system:</p>
              <ul>
                <li data-testid="join-os"><b>macOS:</b> open Terminal. The command starts with{" "}
                  <code>curl -fsSL …</code> and ends with <code>{native ? "install-native.sh" : "install.sh"} | MEDCHAIN_HUB=… bash</code></li>
                <li data-testid="join-os"><b>Linux:</b> open a terminal. The same command as macOS.</li>
                <li data-testid="join-os"><b>Windows:</b> Start menu, type <code>PowerShell</code>, press Enter. The
                  command starts with <code>$env:MEDCHAIN_HUB = …</code> and ends with{" "}
                  <code>{native ? "install-native.ps1" : "install.ps1"} | iex</code></li>
              </ul>
              <p>
                It checks Tailscale, the hub and your disk space. Then type your hospital&apos;s name and paste the
                join code. {native ? "It downloads MedChain for your computer, checks it against the release's checksums, and starts your hospital in the background." : "It downloads MedChain and starts your hospital in the background."}{" "}
                Wait until it says <b>Done</b> (a few minutes the first time). It starts again by itself when you log
                in.
              </p>
              {native ? (
                <>
                  <p data-testid="join-native">
                    These downloads are not code-signed yet. With the command you see no warning. If you open a
                    downloaded copy by hand, macOS asks you to Control-click it and choose <b>Open</b>, and Windows
                    SmartScreen asks you to click <b>More info</b>, then <b>Run anyway</b>. On Windows, the first
                    time MedChain runs, Windows Defender Firewall may ask to allow it: tick <b>Private networks</b>.
                    On a standard account that needs an administrator&apos;s password; without it the hub and the
                    other hospitals cannot reach your computer.
                  </p>
                  <p data-testid="join-docker">
                    If the command says it cannot download the MedChain program, or your organiser sends one that
                    ends in <code>install.sh</code> or <code>install.ps1</code>, use Docker instead (Docker Desktop,
                    or Docker Engine on Linux, running): it does the same.
                  </p>
                </>
              ) : (
                <p data-testid="join-native">
                  If your organiser&apos;s release has native downloads, they may send a command ending in{" "}
                  <code>install-native.sh</code> or <code>install-native.ps1</code> instead. It does the same with no
                  Docker and no Python (a download of 250 to 400 MB depending on your system), so you can skip
                  Docker Desktop. These downloads are not code-signed yet: with the command you see no warning, but
                  a copy opened by hand makes macOS ask you to Control-click it and choose <b>Open</b>, and Windows
                  SmartScreen to click <b>More info</b>, then <b>Run anyway</b>. On Windows, Defender Firewall may
                  ask to allow MedChain the first time it runs; on a standard account that needs an administrator&apos;s
                  password.
                </p>
              )}
              <p>
                If it ends with <b>Started, but not connected yet</b> instead, your hospital is running but the hub
                has not let it in: send the line after <b>The hospital says:</b> to your organiser.
              </p>
            </li>
            <li className="card guide__step" data-testid="join-step">
              <h3 className="guide__step-title">You&apos;re in</h3>
              <p>
                Your organiser sees your computer on their dashboard within a minute. If a run is going, your
                hospital joins the end of the chain a few rounds later and trains with the others from there.
                Keep the computer plugged in and awake, with Tailscale running.
              </p>
              <p>
                At <b>Done</b> the installer prints three commands: <b>Watch it</b>, <b>Leave</b> and <b>Stop</b>.
                Keep them. <b>Leave</b> takes your hospital out of the chain at the next round boundary, your
                neighbours join up behind you, and then it stops your hospital. Leaving is kept: a restart or
                running the installer again does not put you back until you ask to rejoin. With Docker, running the
                install command again stops and prints the command that asks to rejoin
                (<code>docker compose ... run --rm node python -m node.leave --rejoin</code>); with the native
                install, run the <b>Leave</b> command the installer printed with <code>--rejoin</code> added. Then
                run the install command again.
              </p>
            </li>
          </ol>
        </div>
      </section>
      <section className="section section--white">
        <div className="page guide">
          <SectionHeading eyebrow="Your data" title="What leaves your computer" />
          <DisclosureCards />
          <PrivacyLimits />
          <p className="guide__lead">
            Code expired? Ask your organiser for a new join code and run the same command again. If the installer
            says the organiser removed this computer, delete its MedChain folder first.
          </p>
          <div className="hero__actions guide__actions">
            <Link className="pill pill--primary" to={HOW_IT_WORKS}>How it works</Link>
            {!isDemoHub() && <Link className="pill pill--secondary" to={SIGN_IN}>Organisers: sign in</Link>}
          </div>
        </div>
      </section>
    </PublicPage>
  );
}
