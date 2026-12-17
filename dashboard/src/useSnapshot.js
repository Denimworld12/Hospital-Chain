import { useEffect, useRef, useState } from "react";
import { UNAUTHORIZED, notAuthorized } from "./auth.js";
import { canDecode, decodeFrame, demoConnection, hubAnswer } from "./demoState.js";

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
    if (demo && !canDecode()) {
      setConnection("unsupported"); // it could open the stream but never show a frame of it
      return undefined;
    }
    let ws;
    let timer;
    let closed = false;
    let opened = false;
    let frames = Promise.resolve(); // demo frames, decoded in the order they came
    const handle = (msg) => {
      if (msg.type === "snapshot") setSnapshot(msg.data);
      else if (msg.type === "update") for (const fn of updateListeners) fn(msg.data);
    };
    const connect = () => {
      const proto = window.location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${window.location.host}${demo ? "/demo/ws" : "/ws"}`);
      ws.binaryType = "arraybuffer";
      ws.onopen = () => {
        retry.current = 0;
        opened = true;
        setConnection("live");
      };
      ws.onmessage = (ev) => {
        if (demo) {
          frames = frames.then(() => decodeFrame(ev.data)).then((msg) => closed || handle(msg)).catch(() => {});
          return;
        }
        try {
          handle(JSON.parse(ev.data));
        } catch {
          /* ignore malformed frames */
        }
      };
      ws.onclose = () => {
        if (closed) return;
        const delay = Math.min(5000, 500 * 2 ** retry.current++);
        if (demo) {
          fetch("/api/auth/me").then(hubAnswer).catch(() => null).then((me) => {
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
