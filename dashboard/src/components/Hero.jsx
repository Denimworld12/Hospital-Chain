import heart from "@assets/heart-anatomical.svg";
import pillLeaf from "@assets/pill-leaf.svg";
import { Blob, Eyebrow, Illustration } from "./ui.jsx";

const WORDS = ["Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten"];

// The landing page's hero (pages/Landing.jsx). Without live numbers (a public page has none) it speaks
// of "a chain of" hospitals and names no engine; children go under the copy (the page's actions).
export default function Hero({ engine = null, hospitals = null, children }) {
  const count = hospitals == null ? "A chain of" : `${WORDS[hospitals] || hospitals}`;
  return (
    <section className="hero">
      <div className="hero__copy">
        <Eyebrow>MedChain / decentralized learning for hospitals</Eyebrow>
        <h1 className="hero__headline">
          Collaborative
          <br />
          Training
          <br />
          Network
        </h1>
        <p className="script hero__tagline">learning together, data stays home</p>
        <p className="hero__body">
          {hospitals === 1
            ? "One hospital trains the heart-disease model so far, and more hospitals can join while it does."
            : `${count} hospitals train one heart-disease model together, and hospitals can join or leave while they do.`}{" "}
          Training never sends a patient row anywhere: neighbouring nodes exchange model updates, not records.
        </p>
        {engine && <p className="tag">Engine: {engine}</p>}
        {children}
      </div>
      <div className="hero__divider" aria-hidden="true">
        <Blob color="sage" className="hero__blob hero__blob--sage" />
        <Blob color="gold" className="hero__blob hero__blob--gold" />
      </div>
      <div className="hero__art">
        <Illustration src={heart} rotate={6} className="hero__heart" />
      </div>
      <Illustration src={pillLeaf} rotate={-8} className="hero__accent" />
    </section>
  );
}
