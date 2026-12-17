// The public landing page's words and where its actions go (pages/Landing.jsx renders them). Plain data
// only, so node --test checks the copy: the four ways in, the honest limits, and that the numbers match
// the measured results in experiments/out/summary.json.
//
// The landing page shows no live data and takes nothing from the visitor: no form, no join code (a
// hospital types its code only into the installer on its own computer), no /api call, no WebSocket.

import { SIGN_IN } from "./routes.js";

// The public pages the landing page sends people to. How it works, the demo and the hospital guide are
// public pages of their own, like this one.
export const HOW_IT_WORKS = "/how-it-works";
export const DEMO = "/demo";
export const JOIN = "/join";

// The four ways in, in the order the hero shows them (sign in also sits top right).
export const ACTIONS = [
  { id: "demo", label: "View the demo", to: DEMO, variant: "primary" },
  { id: "join", label: "Join as a hospital", to: JOIN, variant: "secondary" },
  { id: "how", label: "How it works", to: HOW_IT_WORKS, variant: "link" },
  { id: "signin", label: "Sign in", to: SIGN_IN, variant: "link" },
];

export const NAV = [
  { label: "How it works", to: HOW_IT_WORKS },
  { label: "Demo", to: DEMO },
  { label: "For hospitals", to: JOIN },
];

export const STEPS = [
  { title: "Train at home", body: "Each hospital trains the model on its own patients, on its own computer." },
  { title: "Share updates, not records", body: "Only signed, compressed model updates travel, and only to the hospital's neighbours in the chain." },
  { title: "Agree on one model", body: "Step by step the chain reaches one shared model that every hospital holds." },
  { title: "Join or leave any time", body: "A hospital joins with a one-time code from its organiser and can leave whenever it wants, even mid-run." },
];

// Measured: Q-GADMM with 2-bit updates against 32-bit floats (summary.json, payload_ratio_vs_32bit).
// At today's 16-weight model each update is 5.3x smaller; the ratio climbs towards 16x as the model grows.
export const PAYLOAD_RATIO = 5.3;
export const LARGE_MODEL_RATIO = 16;

export const PROOF = [
  { figure: `${PAYLOAD_RATIO}×`, label: "smaller updates", body: `than 32-bit at today's model size, close to ${LARGE_MODEL_RATIO}× on larger models (2-bit Q-GADMM, measured).` },
  { figure: "TLS", label: "plus signed updates", body: "Hospitals talk over TLS with pinned certificates, and each update is signed by the hospital that sent it." },
  { figure: "0", label: "patient records sent", body: "Records stay on the hospital's computer. No central server sees them or runs the training." },
];

export const WAYS_IN = [
  {
    id: "demo",
    eyebrow: "Curious",
    title: "Watch a run",
    body: "The real dashboard replaying a recorded run: hospitals joining, training and agreeing on one model. Nothing in it is live.",
  },
  {
    id: "join",
    eyebrow: "A hospital",
    title: "Join the network",
    body: "What you need, what runs on your computer and what leaves it. Your organiser sends the one-time code; you type it into the installer on your own computer, never into this site.",
  },
  {
    id: "signin",
    eyebrow: "The organiser",
    title: "Run the network",
    body: "Sign in to watch the live network, start a training run and invite hospitals.",
  },
];

export const HONEST_LIMITS =
  "A research network on public UCI heart-disease data. Not a clinical product. \"Chain\" means the training topology, not a blockchain.";

export const action = (id) => ACTIONS.find((a) => a.id === id);
