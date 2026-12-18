import { useEffect, useState } from "react";
import { SectionHeading } from "../components/ui.jsx";
import { Banner, Button, Card, Skeleton, Tag } from "../ui/index.js";
import { notAuthorized } from "../auth.js";
import { hospitalVersions, durationText } from "../settingsView.js";

// The Settings tab (/app/settings): the settings this hub has today, in cards. Network (where hospitals reach it,
// how long an invite lasts, when a quiet hospital counts as offline), Updates (the install scripts' release and the
// version each hospital runs), Your account and Other people. They were set when the hub was installed; none can be
// changed from here yet, and each card says so rather than offering a button that does nothing.
// Facts come from GET /api/settings (server/settings.js); the hospitals' versions from their signed check-ins.

export function useSettings() {
  const [state, setState] = useState({ status: "loading", settings: null });
  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const res = await fetch("/api/settings");
        if (notAuthorized(res)) return;
        if (!res.ok) throw new Error(String(res.status));
        const settings = await res.json();
        if (live) setState({ status: "ready", settings });
      } catch {
        if (live) setState({ status: "error", settings: null });
      }
    })();
    return () => {
      live = false;
    };
  }, []);
  return state;
}

function Row({ label, children, testid }) {
  return (
    <>
      <dt>{label}</dt>
      <dd data-testid={testid}>{children}</dd>
    </>
  );
}

const SET_AT_INSTALL = "Set when this hub was installed. Changing it from here arrives in a later update.";

function NetworkCard({ s, members }) {
  return (
    <Card title="Network" lead={SET_AT_INSTALL} data-testid="settings-network">
      <dl className="settings__facts">
        <Row label="Hub address" testid="settings-hub-address">
          {s.hub_address ? <code>{s.hub_address}</code>
            : <>Not set <span className="settings__note">Invites can&apos;t say where to connect until it is.</span></>}
        </Row>
        <Row label="Members">{members === 1 ? "1 hospital" : `${members} hospitals`} in the training order</Row>
        <Row label="Invites last" testid="settings-invites">
          {s.invite_minutes != null ? durationText(s.invite_minutes * 60)
            : <>Unknown <span className="settings__note">The hub&apos;s membership service didn&apos;t answer.</span></>}
        </Row>
        <Row label="Offline after" testid="settings-offline">
          {durationText(s.offline_after_s)} without a heartbeat
          <span className="settings__note">For the first minute the hospital shows as Reconnecting; a run can&apos;t
            start while a member is offline unless you start it anyway.</span>
        </Row>
      </dl>
    </Card>
  );
}

function UpdatesCard({ s, snapshot }) {
  const versions = hospitalVersions(snapshot);
  return (
    <Card title="Updates" data-testid="settings-updates">
      <dl className="settings__facts">
        <Row label="Install scripts" testid="settings-installer">Release {s.installer_version}</Row>
        <Row label="Hospitals" testid="settings-versions">
          {!snapshot ? "Loading…" : versions.length === 0 ? "No hospital has checked in yet."
            : versions.length === 1 ? <>{versions[0].names.length === 1 ? versions[0].names[0] : `All ${versions[0].names.length}`} on {versions[0].version} <Tag tone="ok">Same version</Tag></>
              : (
                <ul className="settings__versions">
                  {versions.map((v) => <li key={v.version}><b>{v.version}</b>: {v.names.join(", ")}</li>)}
                </ul>
              )}
        </Row>
      </dl>
      {versions.length > 1 && (
        <p className="settings__note">Hospitals run different versions. Ask the ones behind to update.</p>
      )}
    </Card>
  );
}

function AccountCard({ s, username, onLogout }) {
  return (
    <Card title="Your account" data-testid="settings-account">
      <dl className="settings__facts">
        <Row label="Signed in as" testid="settings-username">{username}</Row>
        <Row label="Stays signed in">{s ? `${durationText(s.session_hours * 3600)}, then asks again` : "…"}</Row>
        <Row label="Password">
          Set on the hub computer when it was installed.
          <span className="settings__note">Changing it there signs this account out everywhere.</span>
        </Row>
      </dl>
      <div className="settings__actions">
        <Button variant="quiet" size="sm" onClick={onLogout}>Sign out</Button>
      </div>
    </Card>
  );
}

function OtherPeopleCard() {
  return (
    <Card title="Other people" data-testid="settings-people">
      <p className="settings__text">Only you can sign in to this hub: it has one organiser account.</p>
      <p className="settings__note">Read-only accounts for reviewers are planned.</p>
    </Card>
  );
}

// The page, from its data. status is GET /api/settings's state: "loading", "ready" or "error".
export function SettingsView({ username, onLogout, snapshot, status, settings }) {
  const members = snapshot?.topology?.chain?.length ?? 0;
  return (
    <section className="section" data-testid="settings-page">
      <div className="page settings">
        <div className="console-page-head">
          <div>
            <SectionHeading as="h1" title="Settings" />
            <p className="console-page-head__lead">How this hub and its network are set up.</p>
          </div>
        </div>
        {status === "error" && (
          <Banner tone="attention" title="Couldn't load this hub's settings.">
            <p>The hub didn&apos;t answer. Nothing was changed; reload the page to try again.</p>
          </Banner>
        )}
        <div className="settings__grid">
          {status === "loading" && <Card title="Network"><Skeleton lines={4} label="Loading settings" /></Card>}
          {status === "ready" && <NetworkCard s={settings} members={members} />}
          {status === "ready" && <UpdatesCard s={settings} snapshot={snapshot} />}
          <AccountCard s={status === "ready" ? settings : null} username={username} onLogout={onLogout} />
          <OtherPeopleCard />
        </div>
      </div>
    </section>
  );
}

export default function Settings({ username, onLogout, snapshot }) {
  const { status, settings } = useSettings();
  return <SettingsView username={username} onLogout={onLogout} snapshot={snapshot} status={status} settings={settings} />;
}
