import { useEffect, useRef, useState } from "react";
import { UNAUTHORIZED, notAuthorized } from "./auth.js";
import { demoConnection } from "./demoState.js";

// "update" events (one per POST /update a node logged) go to subscribers instead of React state,
// so a busy run animates envelopes without re-rendering the whole dashboard.
const updateListeners = new Set();
export function subscribeUpdates(fn) {
  updateListeners.add(fn);
  return () => updateListeners.delete(fn);
}

// Live snapshot from the observer server's WebSocket, with automatic reconnect. With { demo }, the demo hub's
// public stream instead (server/demo-hub.js: a recorded network on a loop). When that is refused, the hub is asked
// what it is (src/demoState.js): a real hub has no demo (the page stops asking), a demo hub is full (it retries).
export function useSnapshot({ demo = false } = {}) {
  const [snapshot, setSnapshot] = useState(null);
  const [connection, setConnection] = useState("connecting");
  const retry = useRef(0);

  useEffect(() => {
    let ws;
    let timer;
    let closed = false;
    let opened = false;
    const connect = () => {
      const proto = window.location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${window.location.host}${demo ? "/demo/ws" : "/ws"}`);
      ws.onopen = () => {
        retry.current = 0;
        opened = true;
        setConnection("live");
      };
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === "snapshot") setSnapshot(msg.data);
          else if (msg.type === "update") for (const fn of updateListeners) fn(msg.data);
        } catch {
          /* ignore malformed frames */
        }
      };
      ws.onclose = () => {
        if (closed) return;
        const delay = Math.min(5000, 500 * 2 ** retry.current++);
        if (demo) {
          fetch("/api/auth/me").then((r) => r.json()).catch(() => null).then((me) => {
            if (closed) return;
            const state = demoConnection(me, { opened });
            setConnection(state);
            if (state !== "unavailable") timer = setTimeout(connect, delay);
          });
          return;
        }
        setConnection("reconnecting");
        // a refused upgrade looks like any close: ask whether the session ended
        fetch("/api/auth/me").then((r) => r.json()).then((me) => {
          if (!me.authenticated) window.dispatchEvent(new Event(UNAUTHORIZED));
        }).catch(() => {});
        timer = setTimeout(connect, delay);
      };
      ws.onerror = () => ws.close();
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(timer);
      ws?.close();
    };
  }, [demo]);

  return { snapshot, connection };
}

export async function control(action, body = {}) {
  const res = await fetch(`/api/round/${action}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  notAuthorized(res);
  const data = await res.json().catch(() => ({}));
  return { ok: res.ok, ...data };
}
