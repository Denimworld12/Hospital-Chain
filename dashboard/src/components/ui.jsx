import waveRaw from "@assets/wave-divider.svg?raw";
import blobGoldRaw from "@assets/blob-gold.svg?raw";
import blobSageRaw from "@assets/blob-sage.svg?raw";
import blobOrangeRaw from "@assets/blob-orange.svg?raw";

// The first thing a keyboard reaches on every page: a link past the repeated header to the page's <main id="main">
// (which takes focus: tabIndex -1). Hidden until focused (styles.css, "Skip link"). It moves focus itself, so the
// address does not gain a #main.
export function SkipLink() {
  const skip = (e) => {
    const main = document.getElementById("main");
    if (!main) return;
    e.preventDefault();
    main.focus();
    main.scrollIntoView();
  };
  return <a className="skip-link" href="#main" onClick={skip} data-testid="skip-link">Skip to content</a>;
}

export function PillButton({ variant = "primary", children, ...props }) {
  return (
    <button type="button" className={`pill pill--${variant}`} {...props}>
      {children}
    </button>
  );
}

export function Eyebrow({ children, as: Tag = "p", className = "" }) {
  return <Tag className={`eyebrow ${className}`}>{children}</Tag>;
}

export function StatusDot({ status, label = true }) {
  const alive = status === "alive";
  return (
    <span className={`status status--${alive ? "alive" : "down"}`} data-status={alive ? "alive" : "down"}>
      <span className="status__dot" aria-hidden="true" />
      {label && <span className="status__label">{alive ? "Alive" : "Down"}</span>}
    </span>
  );
}

export function Illustration({ src, rotate = 0, className = "", style = {} }) {
  return (
    <img
      src={src}
      alt=""
      aria-hidden="true"
      className={`illo ${className}`}
      style={{ ...style, transform: `rotate(${rotate}deg) ${style.transform || ""}` }}
    />
  );
}

// Organic wavy divider, solid-filled with the colour of the section below it.
const wavePath = waveRaw.match(/ d="([^"]+)"/)[1];
export function WaveDivider({ fill = "var(--color-pure-white)", flip = false }) {
  return (
    <svg
      className={`wave-divider${flip ? " wave-divider--flip" : ""}`}
      viewBox="0 0 1440 200"
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      <path d={wavePath} style={{ fill }} />
    </svg>
  );
}

export function SectionHeading({ title, tagline, eyebrow, as: Tag = "h2" }) {
  return (
    <header className="section-heading">
      {eyebrow && <Eyebrow>{eyebrow}</Eyebrow>}
      <Tag className="heading">{title}</Tag>
      {tagline && <p className="script">{tagline}</p>}
    </header>
  );
}

export function formatBytes(n) {
  if (n == null) return "-";
  return n.toLocaleString("en-US");
}

export function shortId(id) {
  return (id || "").replace(/^hospital-/i, "").toUpperCase();
}

// Organic accent blob inlined so it can be stretched (e.g. into the hero's wavy vertical divider).
const BLOBS = Object.fromEntries(
  Object.entries({ gold: blobGoldRaw, sage: blobSageRaw, orange: blobOrangeRaw }).map(([k, raw]) => [
    k,
    { d: raw.match(/ d="([^"]+)"/)[1], fill: raw.match(/ fill="([^"]+)"/)[1] },
  ]),
);
export function Blob({ color = "gold", className = "", style }) {
  const b = BLOBS[color];
  return (
    <svg className={`blob ${className}`} style={style} viewBox="0 0 400 400" preserveAspectRatio="none" aria-hidden="true">
      <path d={b.d} fill={b.fill} />
    </svg>
  );
}

// Engines are chosen in config (`engine:` in config/*.yaml); the chip only shows which one is running.
export function engineInfo(label = "") {
  const q = label.match(/^Q-GADMM \(b=(\d+)\)/);
  if (q) return { key: `qgadmm-${q[1]}`, family: "qgadmm", bits: Number(q[1]) };
  if (/^GADMM full precision/.test(label)) return { key: "gadmm_fp", family: "gadmm_fp", bits: 32 };
  return { key: "gossip", family: "gossip", bits: 64 };
}

const ENGINE_CHIPS = [
  ["gossip", "Gossip"],
  ["gadmm_fp", "GADMM FP"],
  ["qgadmm-2", "Q-GADMM b=2"],
  ["qgadmm-4", "b=4"],
  ["qgadmm-8", "b=8"],
];

export function EngineChip({ label }) {
  const active = engineInfo(label).key;
  return (
    <span className="engine-chip" role="status" aria-label={`Engine: ${label}`} title="Set by `engine:` and `bits:` in config/*.yaml" data-testid="engine-chip" data-engine={active}>
      {ENGINE_CHIPS.map(([key, text]) => (
        <span key={key} className={`engine-chip__opt${key === active ? " engine-chip__opt--on" : ""}`}>
          {text}
        </span>
      ))}
    </span>
  );
}

export function Pill({ children, className = "", ...props }) {
  return (
    <span className={`status-pill ${className}`} {...props}>
      {children}
    </span>
  );
}
