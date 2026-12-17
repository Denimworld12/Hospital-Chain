import { useEffect, useRef, useState } from "react";
import {
  Banner, Button, Card, Checkbox, ChoiceGroup, Dialog, EmptyState, SelectField, Skeleton, Status, Tag, TextField, Tile,
} from "../ui/index.js";

// Every primitive in each of its states, for reviewers. Example words only: the primitives know nothing of them.

const WIDTHS = { desktop: { label: "Desktop", px: 1120 }, phone: { label: "Phone", px: 390 } };

// The top page: a frame per width, each sized to its content.
export function GalleryFrames() {
  const [show, setShow] = useState("both");
  const widths = show === "both" ? Object.keys(WIDTHS) : [show];
  return (
    <div className="gal-shell">
      <header className="gal-shell__head">
        <div>
          <p className="ui-eyebrow">Internal, dev only</p>
          <h1 className="gal-shell__title">App primitives</h1>
          <p className="gal-shell__lead">
            Every shared component of the signed-in consoles, in each of its states, at desktop and phone width.
            Not part of the app: no page links here and the production build leaves it out.
          </p>
        </div>
        <div className="gal-seg" role="group" aria-label="Widths shown">
          {[["both", "Both"], ["desktop", "Desktop"], ["phone", "Phone"]].map(([key, label]) => (
            <button key={key} type="button" aria-pressed={show === key} onClick={() => setShow(key)}>{label}</button>
          ))}
        </div>
      </header>
      <div className="gal-frames">
        {widths.map((w) => <Frame key={w} width={w} />)}
      </div>
    </div>
  );
}

function Frame({ width }) {
  const ref = useRef(null);
  const [height, setHeight] = useState(800);
  useEffect(() => {
    const iframe = ref.current;
    let observer;
    const fit = () => {
      const body = iframe.contentDocument?.body;
      if (!body) return;
      setHeight(body.scrollHeight);
      observer?.disconnect();
      observer = new ResizeObserver(() => setHeight(body.scrollHeight));
      observer.observe(body);
    };
    iframe.addEventListener("load", fit);
    return () => {
      iframe.removeEventListener("load", fit);
      observer?.disconnect();
    };
  }, []);
  const { label, px } = WIDTHS[width];
  return (
    <figure className="gal-frame">
      <figcaption className="ui-eyebrow">{label} · {px} px</figcaption>
      <iframe ref={ref} title={`Primitives at ${label.toLowerCase()} width`} src={`?frame=${width}`}
        style={{ width: px, height: Math.max(height, 760) }} />
    </figure>
  );
}

function Section({ id, title, note, children }) {
  return (
    <section className="gal-section" aria-labelledby={`${id}-h`}>
      <h2 id={`${id}-h`} className="gal-section__title">{title}</h2>
      {note && <p className="gal-section__note">{note}</p>}
      {children}
    </section>
  );
}

const Row = ({ children, label }) => (
  <div className="gal-row">
    {label && <p className="gal-row__label">{label}</p>}
    <div className="gal-row__items">{children}</div>
  </div>
);

const ICON = (
  <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
    <rect x="4" y="7" width="16" height="13" rx="1" /><path d="M9 20v-5h6v5M12 9v4M10 11h4M8 7V4h8v3" />
  </svg>
);

// One frame's specimens. openDialog (?dialog=form|confirm|required) opens that dialog on load, for screenshots.
export function Specimens({ width = "desktop", openDialog = null }) {
  const [dialog, setDialog] = useState(openDialog);
  const [choice, setChoice] = useState("file");
  const [pick, setPick] = useState(null);
  const [agreed, setAgreed] = useState(false);
  const [busy, setBusy] = useState(false);
  const close = () => setDialog(null);
  const fakeWork = () => {
    setBusy(true);
    setTimeout(() => setBusy(false), 1500);
  };

  return (
    <main className="gal-page" data-width={width}>
      <Section id="buttons" title="Buttons"
        note="Pill buttons. One primary per view. Disabled stays focusable and is described by the visible reason beside it.">
        <Row label="Variants">
          <Button>Primary</Button>
          <Button variant="secondary">Secondary</Button>
          <Button variant="danger">Remove…</Button>
          <Button variant="quiet">Quiet</Button>
          <Button variant="text">Text action</Button>
          <Button variant="text" href="#buttons">Text link</Button>
        </Row>
        <Row label="Small">
          <Button size="sm">Primary</Button>
          <Button size="sm" variant="secondary">Secondary</Button>
          <Button size="sm" variant="danger">Danger</Button>
          <Button size="sm" variant="quiet">Quiet</Button>
        </Row>
        <Row label="Disabled, with its reason">
          <Button disabled aria-describedby="why-start">Start</Button>
          <span id="why-start" className="gal-reason">Can't start: one member is offline.</span>
        </Row>
        <Row label="Disabled, each variant">
          <Button disabled>Primary</Button>
          <Button disabled variant="secondary">Secondary</Button>
          <Button disabled variant="danger">Danger</Button>
          <Button disabled variant="quiet">Quiet</Button>
          <Button disabled variant="text">Text</Button>
        </Row>
        <Row label="Busy">
          <Button busy>Saving…</Button>
          <Button variant="quiet" busy={busy} onClick={fakeWork}>{busy ? "Checking…" : "Check again"}</Button>
        </Row>
        <Row label="Block (full width)">
          <Button block>Continue</Button>
        </Row>
      </Section>

      <Section id="status" title="Status" note="Always a dot plus words, never colour alone.">
        <Row>
          <Status tone="ok" label="Online" />
          <Status tone="attention" label="Offline since 09:12" detail="3 h ago" />
          <Status tone="active" label="Training" />
          <Status tone="waiting" label="Waiting" detail="for its neighbours" />
          <Status tone="idle" label="Joined, not connected yet" />
        </Row>
        <Row label="Announced when it changes (live)">
          <Status tone="active" label="Round 186 of 400" live />
        </Row>
      </Section>

      <Section id="tags" title="Tags">
        <Row>
          <Tag tone="ok">Ready</Tag>
          <Tag tone="attention">Needs a fix</Tag>
          <Tag tone="info">2-bit updates</Tag>
          <Tag tone="waiting">Pending</Tag>
          <Tag>Draft</Tag>
        </Row>
      </Section>

      <Section id="banners" title="Banners"
        note="What happened, what it means, what to do. The tone is a mark, a colour and spoken words.">
        <div className="gal-stack">
          <Banner tone="info" title="A new version of the hub is available.">
            <p>Nothing changes until you update. Your runs and settings are kept.</p>
          </Banner>
          <Banner tone="ok" title="Settings saved." />
          <Banner tone="attention" title="One member has been offline since 09:12 (3 h)."
            actions={<><Button size="sm" variant="quiet">Remove…</Button><Button variant="text">Go to Runs</Button></>}>
            <p>A new run can't start until every member is online. Ask them to open the app, or remove them.</p>
          </Banner>
          <Banner tone="alarm" title="Lost the connection at 12:04."
            actions={<Button size="sm" variant="quiet">Try now</Button>}>
            <p>Showing what we last knew. Reconnecting automatically; nothing you did here is lost.</p>
          </Banner>
        </div>
      </Section>

      <Section id="cards" title="Cards">
        <div className="gal-grid">
          <Card id="card-plain" eyebrow="Eyebrow" title="Plain card" lead="A one-line lead says what the card is for."
            actions={<Button size="sm" variant="quiet">Action</Button>}>
            <p className="gal-p">Content goes here.</p>
          </Card>
          <Card id="card-tinted" variant="tinted" title="Tinted card" titleAs="h3">
            <p className="gal-p">For a side note or a pointer elsewhere.</p>
            <Button variant="text">Learn more</Button>
          </Card>
          <Card id="card-dashed" variant="dashed" title="Dashed card" titleAs="h3">
            <p className="gal-p">An invitation to do something optional.</p>
          </Card>
        </div>
      </Section>

      <Section id="tiles" title="Tiles">
        <div className="gal-tiles">
          <Tile label="Members" value="4" detail="3 online" />
          <Tile label="Rounds" value="186" detail="of 400" />
          <Tile label="Last check-in" value="09:12" detail="3 h ago" />
          <Tile label="Loading" loading />
        </div>
      </Section>

      <Section id="empty" title="Empty state" note="Says why it is empty and what to do next, with a button.">
        <Card id="card-empty">
          <EmptyState icon={ICON} title="Nothing here yet" action={<Button>Add the first one</Button>}>
            <p>When you add one, it shows up here the moment it connects.</p>
          </EmptyState>
        </Card>
      </Section>

      <Section id="skeleton" title="Skeleton" note="Placeholder while loading; screen readers hear “Loading”.">
        <div className="gal-grid">
          <Card id="card-sk1"><Skeleton lines={3} /></Card>
          <Card id="card-sk2"><Skeleton lines={1} label="Loading members" /></Card>
        </div>
      </Section>

      <Section id="fields" title="Form fields" note="Visible labels; hints and errors are tied to their control.">
        <div className="gal-grid">
          <div>
            <TextField label="Name" defaultValue="North cardiac network" />
            <TextField label="Display name" hint="They can correct it later." required />
            <TextField label="Setup code" mono defaultValue="MC1-7QX4" error="That code has expired. Ask for a new one." />
            <TextField label="Server address" disabled defaultValue="https://hub.example" />
          </div>
          <div>
            <SelectField label="Expires after" defaultValue="4">
              <option value="4">4 hours</option>
              <option value="24">24 hours</option>
            </SelectField>
            <Checkbox label="I understand this run will probably not finish with agreement." checked={agreed}
              onChange={(e) => setAgreed(e.target.checked)} />
            <Checkbox label="Send me a copy" hint="Only to the address on your account." defaultChecked />
            <Checkbox label="Confirm before continuing" error="Tick this to continue." />
            <Checkbox label="Not available here" disabled />
          </div>
        </div>
        <ChoiceGroup legend="Where is the data?" name="source" value={choice} onChange={setChoice}
          hint="You can change this later."
          options={[
            { value: "file", label: "A file on this computer", description: "CSV or Excel." },
            { value: "db", label: "A database", description: "Read-only access is enough." },
            { value: "later", label: "Decide later", description: "Not available yet.", disabled: true },
          ]} />
        <ChoiceGroup legend="Pick one" name="pick" value={pick} onChange={setPick} required
          error={pick ? undefined : "Choose one to continue."}
          options={[{ value: "a", label: "Option A" }, { value: "b", label: "Option B" }]} />
      </Section>

      <Section id="dialogs" title="Dialogs"
        note="Native modal: focus moves in and comes back, Escape and the backdrop close it unless it must be answered. A bottom sheet on a phone.">
        <Row>
          <Button variant="quiet" onClick={() => setDialog("form")}>Open a form dialog</Button>
          <Button variant="danger" onClick={() => setDialog("confirm")}>Open a confirmation</Button>
          <Button variant="quiet" onClick={() => setDialog("required")}>Open one that must be answered</Button>
        </Row>
      </Section>

      <Dialog open={dialog === "form"} onClose={close} title="Invite a member"
        description="You'll get one message to send them."
        actions={<><Button variant="quiet" onClick={close}>Cancel</Button><Button onClick={close}>Create invite</Button></>}>
        <TextField label="Name" defaultValue="Example member" data-autofocus />
        <SelectField label="Invite expires after" defaultValue="4">
          <option value="4">4 hours</option>
          <option value="24">24 hours</option>
        </SelectField>
      </Dialog>

      <Dialog open={dialog === "confirm"} onClose={close} alert title="Remove this member?"
        description="Their neighbours will train with each other instead. They keep their own data."
        actions={<><Button variant="quiet" onClick={close}>Cancel</Button><Button variant="danger" onClick={close}>Remove</Button></>}>
        <ul className="gal-list">
          <li>To come back, they'll need a new invite.</li>
          <li>This is recorded in the activity log under your name.</li>
        </ul>
      </Dialog>

      <Dialog open={dialog === "required"} onClose={close} dismissible={false} title="Choose how to continue"
        description="Escape and the backdrop do nothing here; pick one."
        actions={<><Button variant="quiet" onClick={close}>Not now</Button><Button onClick={close}>Continue</Button></>} />
    </main>
  );
}
