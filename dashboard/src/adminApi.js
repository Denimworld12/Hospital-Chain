import { notAuthorized } from "./auth.js";

// The organiser's admin calls the Network tab makes (server/index.js adminRoute; the directory does the work and
// records who asked). Each answers { ok, status, ...body } and never throws for an HTTP error; a network failure
// answers { ok: false, detail } in words.

async function call(method, path, body) {
  try {
    const res = await fetch(`/api/admin${path}`, {
      method,
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    notAuthorized(res);
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, ...data };
  } catch {
    return { ok: false, status: 0, detail: "Couldn't reach the dashboard server. Nothing was changed." };
  }
}

// The join codes (open invites) and the hospitals that enrolled with one.
export const listInvites = () => call("GET", "/join-codes");

// Cancel an invite that has not been used: it stops working at once.
export const cancelInvite = (codeId) => call("POST", `/join-codes/${encodeURIComponent(codeId)}/revoke`, {});

// Take a hospital out of the network on its behalf (its computer is off or gone): its neighbours bridge, and the
// directory records the removal under the signed-in organiser's name (directory/app.py member_removed).
export const removeMember = (nodeId) => call("POST", `/members/${encodeURIComponent(nodeId)}/remove`, {});

// Let a removed kit hospital back in: the directory stops refusing it, and its node (which keeps retrying) rejoins
// the training order at its next registration (directory/app.py readmit_member).
export const readmitMember = (nodeId) => call("POST", `/members/${encodeURIComponent(nodeId)}/readmit`, {});
