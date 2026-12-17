// The Settings tab's facts about this hub (GET /api/settings): the settings that exist today, as the hub was set up
// with them (deploy/hub.yml, the hub's .env). None can be changed from the console yet; the page says so.
// Pure: it reads the environment it is given, so node --test covers it.

export const DEFAULTS = {
  offline_after_s: 7, // server/snapshot.js STALE_AFTER_S
  check_in_window_s: 35, // server/snapshot.js PROOF_STALE_S
  session_hours: 12, // server/auth.js SESSION_HOURS
  installer_version: "v1.2.0",
  admin_user: "admin",
  directory_port: 8100,
};

const positive = (raw, fallback) => {
  const n = Number(raw);
  return Number.isFinite(n) && n > 0 ? n : fallback;
};

// { hub_address, installer_version, offline_after_s, check_in_window_s, session_hours, admin_user }.
// hub_address is where hospitals reach this hub's membership service ("100.64.0.1:8100"), or null when the hub was
// set up without one (HUB_ADDRESS unset): then invites cannot say where to connect.
export function hubSettings(env = process.env) {
  const port = positive(env.HUB_DIRECTORY_PORT, DEFAULTS.directory_port);
  return {
    hub_address: env.HUB_ADDRESS ? `${env.HUB_ADDRESS}:${port}` : null,
    installer_version: env.INSTALLER_VERSION || DEFAULTS.installer_version,
    offline_after_s: positive(env.HEARTBEAT_STALE_S, DEFAULTS.offline_after_s),
    check_in_window_s: positive(env.PROOF_STALE_S, DEFAULTS.check_in_window_s),
    session_hours: positive(env.SESSION_HOURS, DEFAULTS.session_hours),
    admin_user: env.DASHBOARD_ADMIN_USER || DEFAULTS.admin_user,
  };
}
