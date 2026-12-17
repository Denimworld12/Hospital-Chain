// The one command a hospital pastes, per system (pages/JoinCodes.jsx shows them under a new join code).
//
// Native (deploy/install/install-native.sh and .ps1) is the way in: it downloads the release's self-contained node
// for that computer, so a hospital needs only Tailscale. Docker (install.sh, install.ps1) stays the alternative.
// Each command names this hub's address and the release it runs (`version`), so the installer and the node it
// installs match the hub.

export const RAW = "https://raw.githubusercontent.com/Denimworld12/Hospital-Chain";

export const SYSTEMS = [
  { id: "macos", label: "macOS", where: "Terminal" },
  { id: "linux", label: "Linux", where: "a terminal" },
  { id: "windows", label: "Windows", where: "PowerShell" },
];

// Without the hub's address (no HUB_ADDRESS) a command is shown with a placeholder and is not runnable: `known`
// says so, and the page offers no copy button for it.
export const UNKNOWN_HUB = "<the hub address: set HUB_ADDRESS>";

export function installCommands({ hub, version }) {
  const host = hub || UNKNOWN_HUB;
  const base = `${RAW}/${version}/deploy/install`;
  const unix = (script) => `curl -fsSL ${base}/${script} | MEDCHAIN_HUB=${host} bash`;
  const windows = (script) => `$env:MEDCHAIN_HUB = "${host}"; irm ${base}/${script} | iex`;
  return {
    known: Boolean(hub),
    native: { macos: unix("install-native.sh"), linux: unix("install-native.sh"), windows: windows("install-native.ps1") },
    docker: { macos: unix("install.sh"), linux: unix("install.sh"), windows: windows("install.ps1") },
  };
}

