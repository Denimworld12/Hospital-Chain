// The Settings tab's facts about this hub (GET /api/settings): the settings that exist today, as the hub was set up
// with them (deploy/hub.yml, the hub's .env). None can be changed from the console yet; the page says so.
// The timings are the exported constants the hub itself runs on (snapshot.js, auth.js); the rest reads the environment
// it is given, so node --test covers it.

import { SESSION_HOURS } from "./auth.js";
import { STALE_AFTER_S } from "./snapshot.js";

export const DEFAULTS = {
  // PR 55 bumps the install scripts to v1.2.0: if it lands after this, its version bump belongs here (and in
  // routes.test.js's join-codes check), not in index.js, which no longer holds a default.
  installer_version: "v1.1.0",
  directory_port: 8100,
};

const positive = (raw, fallback) => {
  const n = Number(raw);
  return Number.isFinite(n) && n > 0 ? n : fallback;
};

// { hub_address, installer_version, offline_after_s, session_hours }.
// hub_address is where hospitals reach this hub's membership service ("100.64.0.1:8100"), or null when the hub was
// set up without one (HUB_ADDRESS unset): then invites cannot say where to connect.
export function hubSettings(env = process.env) {
  const port = positive(env.HUB_DIRECTORY_PORT, DEFAULTS.directory_port);
  return {
    hub_address: env.HUB_ADDRESS ? `${env.HUB_ADDRESS}:${port}` : null,
    installer_version: env.INSTALLER_VERSION || DEFAULTS.installer_version,
    offline_after_s: STALE_AFTER_S,
    session_hours: SESSION_HOURS,
  };
}

// Every field GET /api/settings may send, and nothing else: no token, key, password hash or join code ever goes in.
export const SETTINGS_FIELDS = ["hub_address", "installer_version", "offline_after_s", "session_hours", "signed_in_as",
  "invite_minutes"];

// The body of GET /api/settings: this hub's settings, who is signed in, and how long a new invite lasts (the
// directory decides; null when it could not be asked). Only SETTINGS_FIELDS, whatever hubSettings grows.
export function settingsBody(user, inviteMinutes, env = process.env) {
  const all = { ...hubSettings(env), signed_in_as: user, invite_minutes: inviteMinutes };
  return Object.fromEntries(SETTINGS_FIELDS.map((k) => [k, all[k] ?? null]));
}
