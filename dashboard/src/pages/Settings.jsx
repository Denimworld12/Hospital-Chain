import { SectionHeading } from "../components/ui.jsx";
import { Button, Card } from "../ui/index.js";

// The Settings tab (/app/settings): who is signed in, and the way out. Network-wide settings (the network's name,
// invite expiry, versions) are later work.
export default function Settings({ username, onLogout }) {
  return (
    <section className="section" data-testid="settings-page">
      <div className="page settings">
        <SectionHeading title="Settings" />
        <Card title="Your account" lead="Only one organiser account can sign in to this hub today.">
          <p>Signed in as <b data-testid="settings-username">{username}</b>.</p>
          <Button variant="quiet" onClick={onLogout}>Sign out</Button>
        </Card>
        <p className="settings__later">
          The network&apos;s name, how long invites last and the hub&apos;s version will be set here in a later update.
        </p>
      </div>
    </section>
  );
}
