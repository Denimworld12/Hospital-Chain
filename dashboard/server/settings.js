// The Settings tab's facts about this hub (GET /api/settings): the settings that exist today, as the hub was set up
// with them (deploy/hub.yml, the hub's .env). None can be changed from the console yet; the page says so.
// The timings are the exported constants the hub itself runs on (snapshot.js, auth.js); the rest reads the environment
// it is given, so node --test covers it.

import { SESSION_HOURS } from "./auth.js";
import { STALE_AFTER_S } from "./snapshot.js";

export const DEFAULTS = {
  installer_version: "v1.2.0",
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
