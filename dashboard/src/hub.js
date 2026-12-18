// What kind of hub served this page. A demo hub (server/demo-hub.js) marks its page with data-hub="demo" on <html>,
// so a public page knows it is on the public demo without calling the hub: there it offers no sign-in (a demo hub has
// no accounts), and /signin and /app say so instead of showing a sign-in form. No document (a server render): not one.
export const isDemoHub = () => typeof document !== "undefined" && document.documentElement?.dataset?.hub === "demo";

// Where an organiser reads how to set up a hub of their own: the README's quick start.
export const SET_UP_A_HUB = "https://github.com/Denimworld12/Hospital-Chain#quick-start";
