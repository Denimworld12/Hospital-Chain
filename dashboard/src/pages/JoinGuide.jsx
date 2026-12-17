import PublicPage from "../components/PublicPage.jsx";
import { SectionHeading } from "../components/ui.jsx";
import { Link } from "../router.js";
import { HOW_IT_WORKS, JOIN, SIGN_IN } from "../routes.js";

// The public "Join as a hospital" guide (/join): how a hospital's computer joins a MedChain network, the same
// steps as the README's quick start. Static, like every public page: no session, no API call, and no form. The
// join code goes only into the installer on the hospital's own computer, which makes the hospital's keys there;
// this page never asks for it.
export default function JoinGuide() {
  return (
    <PublicPage path={JOIN} testId="join-guide">
      <section className="section">
        <div className="page guide">
          <SectionHeading eyebrow="For hospitals" title="Join a network as a hospital"
            tagline="your patients stay on your computer" />
          <p className="guide__lead">
            About 10 minutes, plus a 2 GB download the first time. Everything runs on your own computer: it makes
            its own keys, and they never leave it.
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
              <p className="guide__callout" data-testid="code-stays-local">
                You type the join code only into the installer on your own computer. This website never asks for
                it, so never paste it into a web page.
              </p>
            </li>
            <li className="card guide__step" data-testid="join-step">
              <h3 className="guide__step-title">Install Docker and Tailscale</h3>
              <ul>
                <li>
                  <b>Docker:</b>{" "}
                  <a href="https://www.docker.com/products/docker-desktop/" rel="noreferrer">Docker Desktop</a> on
                  Windows or Mac, <a href="https://docs.docker.com/engine/install/" rel="noreferrer">Docker
                  Engine</a> on Linux. Start it and leave it running.
                </li>
                <li>
                  <b>Tailscale:</b> <a href="https://tailscale.com/download" rel="noreferrer">download it</a>, log
                  in, and accept your organiser&apos;s invite. You are ready when <code>tailscale ip -4</code> prints
                  an address like <code>100.x.y.z</code>.
                </li>
              </ul>
            </li>
            <li className="card guide__step" data-testid="join-step">
              <h3 className="guide__step-title">Run the installer</h3>
              <p>Open a terminal and paste the exact command your organiser sent:</p>
              <ul>
                <li><b>Windows:</b> Start menu, type <code>PowerShell</code>, press Enter. The command starts with{" "}
                  <code>$env:MEDCHAIN_HUB = …</code></li>
                <li><b>Mac or Linux:</b> open Terminal. The command starts with <code>curl -fsSL …</code></li>
              </ul>
              <p>
                It checks Docker, Tailscale, the hub and your disk space. Then type your hospital&apos;s name and
                paste the join code, and wait until it says <b>Done</b> (about 5 minutes the first time).
              </p>
            </li>
            <li className="card guide__step" data-testid="join-step">
              <h3 className="guide__step-title">You&apos;re in</h3>
              <p>
                Your organiser sees your computer on their dashboard within a minute. If a run is going, your
                hospital joins the end of the chain a few rounds later and trains with the others from there. Keep the computer plugged in and awake, with Docker and Tailscale
                running.
              </p>
              <p>
                At <b>Done</b> the installer prints three commands: <b>Watch it</b>, <b>Leave</b> and <b>Stop</b>.
                Keep them. <b>Leave</b> takes your hospital out of the chain at the next round boundary, and your
                two neighbours join up behind you.
              </p>
            </li>
          </ol>
        </div>
      </section>
      <section className="section section--white">
        <div className="page guide">
          <SectionHeading eyebrow="Your data" title="What leaves your computer" />
          <div className="guide__cards">
            <article className="card guide__card">
              <h3 className="guide__step-title">Leaves</h3>
              <ul>
                <li>Signed model updates, to your two neighbours in the chain only.</li>
                <li>Heartbeats and training numbers (loss, bytes sent) for the organiser&apos;s dashboard.</li>
                <li>A signed proof of where your node runs: hostname, OS, uptime.</li>
              </ul>
            </article>
            <article className="card guide__card">
              <h3 className="guide__step-title">Stays</h3>
              <ul>
                <li>Your patient records: training reads them on your computer only.</li>
                <li>Your private keys, made on your computer when you join.</li>
                <li>The files in the installer&apos;s MedChain folder. Don&apos;t share that folder.</li>
              </ul>
            </article>
          </div>
          <p className="guide__lead">
            Code expired? Ask your organiser for a new join code and run the same command again. If the installer
            says the organiser removed this computer, delete its MedChain folder first.
          </p>
          <div className="hero__actions guide__actions">
            <Link className="pill pill--primary" to={HOW_IT_WORKS}>How it works</Link>
            <Link className="pill pill--secondary" to={SIGN_IN}>Organisers: sign in</Link>
          </div>
        </div>
      </section>
    </PublicPage>
  );
}
