import { createContext, useContext } from "react";

// What the person looking at the dashboard may do. The read-only demo (/demo) renders the same pages with
// readOnly: every control (Start, Pause, Stop, Remove) is hidden, not just disabled, and nothing calls /api.
// The server refuses those calls without a session anyway; this only keeps the demo from offering them.
export const Capabilities = createContext({ readOnly: false });

export const useReadOnly = () => useContext(Capabilities).readOnly;
