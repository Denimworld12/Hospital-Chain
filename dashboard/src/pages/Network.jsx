import { useCallback, useEffect, useState } from "react";
import { SectionHeading } from "../components/ui.jsx";
import { Banner, Button, Card, Dialog, EmptyState, Skeleton, Status, Tile } from "../ui/index.js";
import { Link } from "../router.js";
import { cancelInvite, listInvites, readmitMember, removeMember } from "../adminApi.js";
import { nextAction } from "../overview.js";
import { snapshotTime } from "../memberStatus.js";
import { attentionBanner, expiresText, memberRows, networkTiles, openInvites, readmitConsequences, removalDoneNotice,
  removeConsequences, staleNote, trainingOrder } from "../network.js";

// The Network tab's home (/app/network): who is in, who is online, who is ready, and the open invites. It replaces
// the Overview, Topology and Nodes pages: the attention banner and the next step (with the run's waiting card and
// Start, until the Runs tab takes them), three tiles, the member table with Remove, the training order and the
// invites not used yet. Every sentence comes from network.js and overview.js (pure, tested).

const JOIN_CODES = "/app/network/join-codes";

// The one thing to do next, from overview.js nextAction: a run waiting for a hospital that dropped, a run in
// progress, who to wait for, or Start.
function NextStep({ snapshot, connection, onStart }) {
  const next = nextAction(snapshot, connection);
  return (
    <Card className={`next-action next-action--${next.kind}`} eyebrow="Next" title={next.title} titleAs="h3"
      data-testid="next-action" data-kind={next.kind}>
      <p className="next-action__body">{next.body}</p>
      {(next.start || next.to || next.forceable) && (
        <div className="next-action__actions">
          {next.start && (
            <Button onClick={onStart} disabled={next.disabled}
              aria-describedby={next.disabled ? "next-action-reason" : undefined}>
              Start a run
            </Button>
          )}
          {next.to && <Link className="ui-btn ui-btn--primary" to={next.to}>{next.cta}</Link>}
          {/* a hospital that is not online can be started past: the dialog asks again and the start is recorded */}
          {next.forceable && (
            <Button variant="secondary" onClick={onStart} data-testid="next-action-force">Start anyway...</Button>
          )}
          {next.disabled && next.reason && <span className="next-action__reason" id="next-action-reason">{next.reason}</span>}
        </div>
      )}
    </Card>
  );
}

function AttentionBanner({ banner, onRemove }) {
  if (!banner) return null;
  const actions = (banner.remove || banner.runs) && (
    <>
      {banner.remove && (
        <Button variant="danger" size="sm" onClick={() => onRemove(banner.remove)} data-testid="attention-remove">
          Remove {banner.remove.name}...
        </Button>
      )}
      {banner.runs && <Link className="ui-btn ui-btn--quiet ui-btn--sm" to="/app/runs">Go to Runs</Link>}
    </>
  );
  return (
    <Banner tone="attention" title={banner.title} actions={actions} data-testid="attention">
      {banner.to && <p><Link to={banner.to}>See why</Link></p>}
      {banner.more.length > 0 && (
        <ul className="network-attention__more">
          {banner.more.map((i) => <li key={i.key}>{i.to ? <Link to={i.to}>{i.text}</Link> : i.text}</li>)}
        </ul>
      )}
    </Banner>
  );
}

const OFFLINE_REASON = "Needs the live connection to your hub. This works again once it reconnects.";

function MembersTable({ rows, removing, onRemove, onReadmit, live }) {
  return (
    <div className="members-wrap">
      {!live && <p className="members__note" data-testid="members-offline">Remove and Re-admit are off. {OFFLINE_REASON}</p>}
      <table className="members" data-testid="members">
        <thead>
          <tr>
            <th scope="col">Hospital</th>
            <th scope="col">Status</th>
            <th scope="col">Patient data</th>
            <th scope="col">Training order</th>
            <th scope="col"><span className="ui-sr-only">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.node_id} data-node={r.node_id} data-member={r.status.state}>
              <th scope="row" data-label="Hospital">
                <span className="members__name">{r.name}</span>
                {r.round != null && <span className="members__note">Training, round {r.round}</span>}
              </th>
              <td data-label="Status">
                <Status tone={r.status.tone} label={r.status.label} detail={r.status.detail || r.heard} />
              </td>
              <td data-label="Patient data">
                {!r.inChain ? <span className="members__note">Not counted</span>
                  : r.patients != null && r.patients > 0 ? `${r.patients.toLocaleString("en-US")} patients usable`
                    : <span className="members__note">Not reported yet</span>}
              </td>
              <td data-label="Training order">
                {r.position ? `${r.position} of ${r.of}` : <span className="members__note">Not in the order</span>}
              </td>
              <td className="members__actions">
                {r.removable && (
                  <Button variant="quiet" size="sm" busy={removing.has(r.node_id)} disabled={!live}
                    onClick={() => onRemove({ node_id: r.node_id, name: r.name })} data-testid={`remove-${r.node_id}`}>
                    {removing.has(r.node_id) ? "Removing..." : "Remove..."}
                  </Button>
                )}
                {r.readmittable && (
                  <Button variant="quiet" size="sm" disabled={!live}
                    onClick={() => onReadmit({ node_id: r.node_id, name: r.name })} data-testid={`readmit-${r.node_id}`}>
                    Re-admit...
                  </Button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// The training order: each hospital passes updates only to the ones next to it. A hospital that is not online,
// and the links to it, are dashed orange: updates can't pass there.
function TrainingOrder({ order }) {
  return (
    <Card title="Training order" titleAs="h3"
      lead="Each hospital exchanges updates only with the hospitals next to it, in this order." data-testid="training-order">
      <ol className="order" aria-label="Hospitals in training order">
        {order.members.map((m, i) => (
          <li key={m.node_id} className={`order__item order__item--${m.state}`} data-node={m.node_id} data-state={m.state}>
            {i > 0 && (
              <span className={`order__link${order.links[i - 1].down ? " order__link--down" : ""}`} aria-hidden="true" />
            )}
            <span className="order__box">
              <span className="order__pos" aria-hidden="true">{m.position}</span>
              <span className="order__text">
                <span className="order__name">{m.name}</span>
                <Status tone={m.tone} label={m.label} />
              </span>
            </span>
          </li>
        ))}
      </ol>
    </Card>
  );
}

function OpenInvites({ invites, now, cancelling, onCancel, error, live }) {
  const action = <Link className="ui-btn ui-btn--secondary ui-btn--sm" to={JOIN_CODES}>Create an invite</Link>;
  return (
    <Card title="Open invites" titleAs="h3" actions={action} data-testid="open-invites"
      lead="Invites not used yet. Each join code works once, for one hospital, until it expires.">
      {error && <p className="network__error" role="alert">{error}</p>}
      {invites === null ? (
        <Skeleton lines={2} label="Loading the invites" />
      ) : invites === undefined ? (
        <p className="members__note">The invite list didn&apos;t load. It tries again by itself.</p>
      ) : invites.length === 0 ? (
        <p className="members__note">No open invites. Create one when a hospital is ready to join.</p>
      ) : (
        <>
        {!live && <p className="members__note" data-testid="invites-offline">Cancel is off. {OFFLINE_REASON}</p>}
        <ul className="invites">
          {invites.map((c) => (
            <li key={c.code_id} className="invites__item" data-code={c.code_id}>
              <span className="invites__what">
                <span className="invites__code">{c.code_id}-....</span>
                <span className="members__note">
                  {expiresText(c.expires_at, now)}{c.created_by ? ` · made by ${c.created_by}` : ""}
                </span>
              </span>
              <Button variant="quiet" size="sm" busy={cancelling.has(c.code_id)} disabled={!live} onClick={() => onCancel(c.code_id)}>
                Cancel
              </Button>
            </li>
          ))}
        </ul>
        </>
      )}
      <p className="members__note invites__note">
        The full code is shown once, when it is made. To send one again, cancel it and make a new one.
      </p>
    </Card>
  );
}

// Remove a member: what happens, said before the click, then the existing remove path (the directory records it
// under the organiser's name).
function RemoveDialog({ target, snapshot, username, busy, error, onConfirm, onClose }) {
  const what = target ? removeConsequences(snapshot, target.node_id, username) : null;
  const name = target?.name || what?.name || "";
  return (
    <Dialog open={!!target} onClose={busy ? undefined : onClose} dismissible={!busy} alert
      title={`Remove ${name} from the network?`} data-testid="remove-dialog"
      actions={(
        <>
          {/* focus starts on Cancel: Enter on a dialog that just opened never removes anyone */}
          <Button variant="quiet" onClick={onClose} disabled={busy} data-autofocus>Cancel</Button>
          <Button variant="danger" busy={busy} onClick={onConfirm} data-testid="remove-confirm">
            {busy ? "Removing..." : `Remove ${name}`}
          </Button>
        </>
      )}>
      {what && (
        <ul className="remove-dialog__lines">
          {what.lines.map((line) => <li key={line}>{line}</li>)}
        </ul>
      )}
      {error && <p className="network__error" role="alert">{error}</p>}
    </Dialog>
  );
}

// Re-admit a removed kit hospital: what happens, said before the click; the directory stops turning it away.
function ReadmitDialog({ target, snapshot, username, busy, error, onConfirm, onClose }) {
  const what = target ? readmitConsequences(snapshot, target.node_id, username) : null;
  const name = target?.name || what?.name || "";
  return (
    <Dialog open={!!target} onClose={busy ? undefined : onClose} dismissible={!busy}
      title={`Re-admit ${name} to the network?`} data-testid="readmit-dialog"
      actions={(
        <>
          <Button variant="quiet" onClick={onClose} disabled={busy} data-autofocus>Cancel</Button>
          <Button busy={busy} onClick={onConfirm} data-testid="readmit-confirm">
            {busy ? "Re-admitting..." : `Re-admit ${name}`}
          </Button>
        </>
      )}>
      {what && (
        <ul className="remove-dialog__lines">
          {what.lines.map((line) => <li key={line}>{line}</li>)}
        </ul>
      )}
      {error && <p className="network__error" role="alert">{error}</p>}
    </Dialog>
  );
}

export default function Network({ snapshot, connection, username, onStart }) {
  const [listing, setListing] = useState(null);
  const [listFailed, setListFailed] = useState(false);
  const [cancelling, setCancelling] = useState(() => new Set());
  const [inviteError, setInviteError] = useState("");
  const [target, setTarget] = useState(null);
  const [busy, setBusy] = useState(false);
  const [removeError, setRemoveError] = useState("");
  // members whose removal was accepted, by id, with { name, after } (removeConsequences), until they are out of the
  // training order
  const [removing, setRemoving] = useState(() => new Map());
  const [notice, setNotice] = useState("");
  const [readmitTarget, setReadmitTarget] = useState(null);
  const [readmitBusy, setReadmitBusy] = useState(false);
  const [readmitError, setReadmitError] = useState("");

  const load = useCallback(async () => {
    const out = await listInvites();
    if (out.ok) {
      setListing(out);
      setListFailed(false);
    } else {
      setListFailed(true);
    }
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, [load]);

  const rows = memberRows(snapshot);
  // a removal is done once the hospital is out of the training order: say so, and stop showing it in progress
  useEffect(() => {
    if (!removing.size) return;
    const done = [...removing].filter(([id]) => !rows.some((r) => r.node_id === id && r.inChain));
    if (!done.length) return;
    setRemoving(new Map([...removing].filter(([id]) => !done.some(([d]) => d === id))));
    setNotice(removalDoneNotice(done.map(([, d]) => d)));
  }, [rows, removing]);

  if (!snapshot) {
    return (
      <section className="section network" data-testid="network-page">
        <div className="page">
          <SectionHeading title="Network" tagline="who is in, who is online, who is ready" />
          <Card><Skeleton lines={4} label="Connecting to your hub..." /></Card>
        </div>
      </section>
    );
  }

  const invites = listFailed && !listing ? undefined : listing ? openInvites(listing) : null;
  const now = snapshotTime(snapshot);
  const stale = staleNote(snapshot, connection);
  const banner = attentionBanner(snapshot);
  const order = trainingOrder(snapshot);
  const live = connection === "live";

  const openRemove = (member) => {
    setRemoveError("");
    setTarget(member);
  };
  const confirmRemove = async () => {
    setBusy(true);
    setRemoveError("");
    const { after } = removeConsequences(snapshot, target.node_id, username);
    const out = await removeMember(target.node_id);
    setBusy(false);
    if (!out.ok) {
      setRemoveError(out.detail || "The hub couldn't remove it. Nothing was changed.");
      return;
    }
    setRemoving((cur) => new Map(cur).set(target.node_id, { name: target.name, after }));
    setNotice(`${target.name} is being taken out of the network. Its neighbours connect to each other; this page `
      + "updates once they have.");
    setTarget(null);
  };
  const openReadmit = (member) => {
    setReadmitError("");
    setReadmitTarget(member);
  };
  const confirmReadmit = async () => {
    setReadmitBusy(true);
    setReadmitError("");
    const out = await readmitMember(readmitTarget.node_id);
    setReadmitBusy(false);
    if (!out.ok) {
      setReadmitError(out.detail || "The hub couldn't re-admit it. Nothing was changed.");
      return;
    }
    setNotice(`${readmitTarget.name} is re-admitted. It rejoins the training order the next time its computer `
      + "connects to the hub.");
    setReadmitTarget(null);
  };
  const cancel = async (codeId) => {
    setInviteError("");
    setCancelling((cur) => new Set(cur).add(codeId));
    const out = await cancelInvite(codeId);
    setCancelling((cur) => {
      const next = new Set(cur);
      next.delete(codeId);
      return next;
    });
    if (!out.ok) setInviteError(out.detail || "Couldn't cancel that invite. It still works.");
    load();
  };

  return (
    <section className={`section network${live ? "" : " network--stale"}`} data-testid="network-page">
      <div className="page">
        <SectionHeading title="Network" tagline="who is in, who is online, who is ready" />
        <div className="network__stack">
          {stale && <Banner tone="info" title={stale} data-testid="stale-note" />}
          {notice && <Banner tone="ok" title={notice} data-testid="remove-notice" />}
          <AttentionBanner banner={live ? banner : null} onRemove={openRemove} />
          <NextStep snapshot={snapshot} connection={connection} onStart={onStart} />
          <div className="network__tiles" data-testid="tiles">
            {networkTiles(snapshot, invites).map((t) => (
              <Tile key={t.key} label={t.label} value={t.value} detail={t.detail} loading={t.loading} data-key={t.key} />
            ))}
          </div>
          {rows.length === 0 ? (
            <Card>
              <EmptyState titleAs="h3" title="No hospitals yet"
                action={<Link className="ui-btn ui-btn--primary" to={JOIN_CODES}>Invite a hospital</Link>}>
                <p>
                  Make a join code and send it to the person setting up the hospital. They run the installer on the
                  hospital&apos;s computer with that code, and the hospital appears here a few minutes later.
                </p>
              </EmptyState>
            </Card>
          ) : (
            <Card title="Members" titleAs="h3" lead="Every hospital in this network, in training order."
              className="network__members">
              <MembersTable rows={rows} removing={removing} onRemove={openRemove} onReadmit={openReadmit} live={live} />
            </Card>
          )}
          {order.members.length > 0 && <TrainingOrder order={order} />}
          <OpenInvites invites={invites} now={now} cancelling={cancelling} onCancel={cancel} error={inviteError} live={live} />
        </div>
      </div>
      <RemoveDialog target={target} snapshot={snapshot} username={username} busy={busy} error={removeError}
        onConfirm={confirmRemove} onClose={() => setTarget(null)} />
      <ReadmitDialog target={readmitTarget} snapshot={snapshot} username={username} busy={readmitBusy}
        error={readmitError} onConfirm={confirmReadmit} onClose={() => setReadmitTarget(null)} />
    </section>
  );
}
