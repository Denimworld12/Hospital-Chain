// The public landing page's words and where its actions go (pages/Landing.jsx renders them). Plain data
// only, so node --test checks the copy: the four ways in, the honest limits, and that the numbers match
// the measured results in experiments/out/summary.json.
//
// The landing page shows no live data and takes nothing from the visitor: no form, no join code (a
// hospital types its code only into the installer on its own computer), no server call, no live stream.

import { HOW_IT_WORKS, JOIN, SIGN_IN } from "./routes.js";

// MedChain's hosted public demo hub (server/demo-hub.js on Render, docs/DEMO_HUB_HOSTING.md): a recorded run on a
// loop. Every hub's landing page sends "View the demo" there, since a hub that runs a real network has no demo of
// its own (its /demo page says so and links here too).
export const PUBLIC_DEMO_URL = "https://medchain-demo-hub.onrender.com/demo";

// The public pages the landing page sends people to (routes.js): How it works and the hospital guide are
// public pages of their own, like this one; the demo is the hosted demo hub (PUBLIC_DEMO_URL). An action with no
// address (to: null) would show as plain text, never a link that goes nowhere.

// The four ways in, in the order the hero shows them (sign in also sits top right).
export const ACTIONS = [
  { id: "join", label: "Join as a hospital", to: JOIN, variant: "primary" },
  { id: "how", label: "How it works", to: HOW_IT_WORKS, variant: "secondary" },
  { id: "demo", label: "View the demo", to: PUBLIC_DEMO_URL, variant: "secondary" },
  { id: "signin", label: "Sign in", to: SIGN_IN, variant: "link" },
];

export const NAV = [
  { label: "How it works", to: HOW_IT_WORKS },
  { label: "Join as a hospital", to: JOIN },
];

export const STEPS = [
  { title: "Train at home", body: "Each hospital trains the model on its own patients, on its own computer." },
  { title: "Share updates, not records", body: "Training never sends a patient row anywhere: signed, compressed model updates go only to the hospital's neighbours in the chain. The organiser's hub also gets training numbers (loss, accuracy, row counts) and, once a run has finished, the agreed model's weights, never rows and never a hospital's model mid-run." },
  { title: "Agree on one model", body: "Step by step the chain reaches one shared model that every hospital holds." },
  { title: "Join or leave any time", body: "A hospital can join with a one-time code from its organiser and can leave whenever it wants, even mid-run." },
];

// Measured: Q-GADMM with 2-bit updates against 32-bit floats (summary.json, payload_ratio_vs_32bit,
// measured_d16_b2): at today's 16-weight model each update is 5.3x smaller. The larger-model figures in
// by_bits are packet-size arithmetic, not a trained model, and the copy says so.
export const PAYLOAD_RATIO = 5.3;
export const LARGE_MODEL_RATIO = 16;

export const PROOF = [
  { figure: `${PAYLOAD_RATIO}×`, label: "smaller updates", body: `than 32-bit at today's model size (2-bit Q-GADMM, measured); packet arithmetic puts it near ${LARGE_MODEL_RATIO}× for much larger models.` },
  { figure: "TLS", label: "plus signed updates", body: "Hospitals talk over TLS with pinned certificates, and each update is signed by the hospital that sent it." },
  { figure: "0", label: "patient rows in an update", body: "Updates carry model parameters, never patient rows, and no central server trains the model. In this research network the hub hands each hospital its slice of the public UCI data once, when it enrols." },
];

export const WAYS_IN = [
  {
    id: "demo",
    eyebrow: "Curious",
    title: "Watch a run",
    body: "A recorded run played on a loop in the real dashboard, read-only: hospitals joining, training and agreeing on one model. Nothing in it is live.",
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

// On the public demo hub (src/hub.js) there are no accounts, so the organiser's way in is a hub of their own.
export const DEMO_HUB_ORGANISER = {
  eyebrow: "The organiser",
  title: "Run your own network",
  body: "This is the public demo: it has no accounts and controls nothing. To run a network of your own, set up a hub on your own computer.",
  label: "Set up a hub",
};

export const HONEST_LIMITS =
  "A research network on public UCI heart-disease data. Not a clinical product. \"Chain\" means the training topology, not a blockchain.";

export const action = (id) => ACTIONS.find((a) => a.id === id);
