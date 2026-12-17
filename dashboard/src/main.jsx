import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource/bebas-neue/400.css";
import "@fontsource/caveat/400.css";
import "@fontsource/dm-sans/400.css";
import "@fontsource/dm-sans/500.css";
import "@fontsource/jost/400.css";
import "@fontsource/jost/500.css";
import "@fontsource/ibm-plex-mono/400.css";
import "@design/tokens.css";
import "./styles.css";
import App from "./App.jsx";
import Login from "./pages/Login.jsx";
import DemoHubNotice from "./components/DemoHubNotice.jsx";
import { isDemoHub } from "./hub.js";
import { useAuth } from "./auth.js";
import { PUBLIC_VIEWS } from "./publicViews.js";
import { Redirect, navigate, useLocation } from "./router.js";
import { resolve, safeNext, signInFor } from "./routes.js";

// The signed-in part: the sign-in page and everything under /app. Only these ask the server who is
// signed in; nothing of the dashboard (not even the snapshot stream) runs until the organiser has.
function Private({ page, path, search }) {
  const auth = useAuth();
  if (auth.status === "loading") return null;
  // a demo hub has no accounts: say so (its page is normally marked, and Router shows this without asking)
  if (auth.status === "demo-hub") return <DemoHubNotice path={path} />;
  if (page === "signin") {
    const next = safeNext(new URLSearchParams(search).get("next"));
    // signed in (already, or just now): on to the page that sent the browser here
    if (auth.status === "in") return <Redirect to={next} />;
    return <Login mode={auth.status} error={auth.error} onLogin={auth.login} />;
  }
  if (auth.status !== "in") return <Redirect to={signInFor(path)} />;
  // leave /app first, so the signed-out gate does not bounce through the sign-in page
  const logout = () => {
    navigate("/");
    return auth.logout();
  };
  return <App route={path} username={auth.username} onLogout={logout} />;
}

// Public pages are plain pages: no session, no /api call, no WebSocket. The demo is the dashboard itself,
// read-only, on the public stream only a demo hub serves (server/demo-hub.js).
function Router() {
  const { pathname, search, hash } = useLocation();
  const route = resolve(pathname, hash);
  if (route.redirect) return <Redirect to={route.redirect} />;
  const View = PUBLIC_VIEWS[route.kind];
  if (View) return <View path={route.path} />;
  if (route.kind === "demo") return <App route={route.path} demo />;
  // the public demo hub has no accounts: /signin and /app say so, with no call to the hub
  if (isDemoHub()) return <DemoHubNotice path={route.path} />;
  return <Private page={route.kind} path={route.path} search={search} />;
}

createRoot(document.getElementById("root")).render(
  <StrictMode>
    <Router />
  </StrictMode>,
);
