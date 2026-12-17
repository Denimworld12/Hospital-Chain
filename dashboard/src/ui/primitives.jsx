import { useId } from "react";

// The app's design primitives (the signed-in consoles' subset of design/STYLE.md, see "App subset" there).
// Generic on purpose: they know tones and states, never hospitals, runs or where the data comes from, so any
// page of either console can use them. Styles: ./ui.css, read through ./index.js.

// The tones a status, tag or banner can carry. The words always say what the tone means; colour only repeats it.
export const STATUS_TONES = ["ok", "attention", "active", "waiting", "idle"];
export const TAG_TONES = ["ok", "attention", "info", "waiting", "neutral"];
export const BANNER_TONES = ["info", "ok", "attention", "alarm"];
export const BUTTON_VARIANTS = ["primary", "secondary", "danger", "quiet", "text"];

const cx = (...names) => names.filter(Boolean).join(" ");
const pick = (value, allowed, fallback) => (allowed.includes(value) ? value : fallback);

// A button. variant: primary (the one main action), secondary, danger (removes or overrides something), quiet,
// text (a link-like action). With href it is a link styled as a button.
//
// disabled keeps the button focusable (aria-disabled, the click swallowed), so a keyboard or screen-reader user
// still reaches it and hears its description: pair it with aria-describedby naming the visible reason.
// busy shows a spinner, announces aria-busy and swallows clicks too.
export function Button({
  variant = "primary", size, block = false, disabled = false, busy = false, href, type = "button",
  className, children, onClick, ...props
}) {
  const inert = disabled || busy;
  const classes = cx(
    "ui-btn", `ui-btn--${pick(variant, BUTTON_VARIANTS, "primary")}`, size === "sm" && "ui-btn--sm",
    block && "ui-btn--block", className,
  );
  const guarded = (event) => {
    if (inert) {
      event.preventDefault();
      return;
    }
    onClick?.(event);
  };
  const content = (
    <>
      {busy && <span className="ui-btn__spin" aria-hidden="true" />}
      {children}
    </>
  );
  if (href) {
    return (
      <a className={classes} href={inert ? undefined : href} aria-disabled={inert || undefined}
        aria-busy={busy || undefined} role={inert ? "link" : undefined} onClick={guarded} {...props}>
        {content}
      </a>
    );
  }
  return (
    <button type={type} className={classes} aria-disabled={inert || undefined} aria-busy={busy || undefined}
      onClick={guarded} {...props}>
      {content}
    </button>
  );
}

// A white card on the canvas. With a title it is a labelled region (its heading names it, with or without an id);
// actions sit top-right.
// variant: plain, tinted (indigo wash, for side notes) or dashed (an invitation to do something).
export function Card({
  as: Tag = "section", title, titleAs: Title = "h2", eyebrow, lead, actions, variant = "plain", className,
  children, id, ...props
}) {
  const auto = useId();
  const titleId = title ? `${id || auto}-title` : undefined;
  return (
    <Tag id={id} className={cx("ui-card", variant !== "plain" && `ui-card--${variant}`, className)}
      aria-labelledby={titleId} {...props}>
      {(title || eyebrow || actions) && (
        <div className="ui-card__head">
          <div className="ui-card__titles">
            {eyebrow && <p className="ui-eyebrow">{eyebrow}</p>}
            {title && <Title id={titleId} className="ui-card__title">{title}</Title>}
            {lead && <p className="ui-card__lead">{lead}</p>}
          </div>
          {actions && <div className="ui-card__actions">{actions}</div>}
        </div>
      )}
      {children}
    </Tag>
  );
}

const BANNER_MARK = { info: "i", ok: "\u2713", attention: "!", alarm: "!" };
const BANNER_WORD = { info: "Note", ok: "Done", attention: "Needs attention", alarm: "Urgent" };

// A message across the page: what happened (title), what it means and what to do (children), and the actions.
// The tone shows as a mark and a colour, and is spoken first ("Needs attention: ..."), so colour is never the only
// signal. An alarm interrupts (role="alert"); the others wait their turn (role="status").
export function Banner({ tone = "info", title, actions, className, children, ...props }) {
  const t = pick(tone, BANNER_TONES, "info");
  return (
    <div className={cx("ui-banner", `ui-banner--${t}`, className)} role={t === "alarm" ? "alert" : "status"}
      data-tone={t} {...props}>
      <span className="ui-banner__mark" aria-hidden="true">{BANNER_MARK[t]}</span>
      <div className="ui-banner__body">
        <p className="ui-banner__title"><span className="ui-sr-only">{BANNER_WORD[t]}: </span>{title}</p>
        {children && <div className="ui-banner__text">{children}</div>}
        {actions && <div className="ui-banner__actions">{actions}</div>}
      </div>
    </div>
  );
}

// A status: always a dot plus words, never colour alone. label is the words ("Online", "Offline since 09:12");
// detail is an optional quieter second part ("3 h ago"). Without words it refuses to render.
// live: announce changes (role="status"); leave it off in tables and lists, where it would be noise.
export function Status({ tone = "idle", label, detail, live = false, className, ...props }) {
  const hasWords = typeof label === "string" || typeof label === "number" ? String(label).trim() !== "" : Boolean(label);
  if (!hasWords) {
    throw new Error("Status needs words (label): colour alone never says what a status means");
  }
  const t = pick(tone, STATUS_TONES, "idle");
  return (
    <span className={cx("ui-status", `ui-status--${t}`, className)} data-tone={t}
      role={live ? "status" : undefined} {...props}>
      <span className="ui-status__dot" aria-hidden="true" />
      <span className="ui-status__label">{label}</span>
      {detail && <span className="ui-status__detail">{detail}</span>}
    </span>
  );
}

// A small label on a thing ("Required", "New", "2-bit updates"). Its words carry the meaning; the tone repeats it.
export function Tag({ tone = "neutral", className, children, ...props }) {
  const t = pick(tone, TAG_TONES, "neutral");
  return (
    <span className={cx("ui-tag", `ui-tag--${t}`, className)} data-tone={t} {...props}>{children}</span>
  );
}

// One figure with its name: label above, the value large, an optional line of context below.
// While loading the value is a placeholder bar, and the tile says so to a screen reader.
export function Tile({ label, value, detail, loading = false, className, ...props }) {
  return (
    <div className={cx("ui-tile", className)} aria-busy={loading || undefined} {...props}>
      <p className="ui-eyebrow ui-tile__label">{label}</p>
      {loading ? (
        <p className="ui-tile__value">
          <span className="ui-skeleton__bar ui-tile__placeholder" aria-hidden="true" />
          <span className="ui-sr-only">Loading</span>
        </p>
      ) : (
        <p className="ui-tile__value">{value}</p>
      )}
      {detail && <p className="ui-tile__detail">{detail}</p>}
    </div>
  );
}

// An empty place that says why it is empty and what to do next: always pass the action (a Button).
export function EmptyState({ icon, title, titleAs: Title = "h2", action, className, children, ...props }) {
  return (
    <div className={cx("ui-empty", className)} {...props}>
      {icon && <div className="ui-empty__icon" aria-hidden="true">{icon}</div>}
      <Title className="ui-empty__title">{title}</Title>
      {children && <div className="ui-empty__text">{children}</div>}
      {action && <div className="ui-empty__action">{action}</div>}
    </div>
  );
}

// Placeholder bars while something loads. The bars are hidden from screen readers; the region says label instead.
// lines: how many bars (the last is shorter, like a paragraph's last line).
export function Skeleton({ lines = 3, label = "Loading", className, ...props }) {
  const count = Math.max(1, Math.floor(lines));
  return (
    <div className={cx("ui-skeleton", className)} role="status" aria-live="polite" {...props}>
      <span className="ui-sr-only">{label}</span>
      {Array.from({ length: count }, (_, i) => (
        <span key={i} className={cx("ui-skeleton__bar", count > 1 && i === count - 1 && "ui-skeleton__bar--short")}
          aria-hidden="true" />
      ))}
    </div>
  );
}
