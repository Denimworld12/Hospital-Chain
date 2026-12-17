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
import HowItWorks from "./pages/HowItWorks.jsx";
import JoinGuide from "./pages/JoinGuide.jsx";
import Landing from "./pages/Landing.jsx";
import Login from "./pages/Login.jsx";
import { useAuth } from "./auth.js";
import { Redirect, navigate, useLocation } from "./router.js";
import { resolve, safeNext, signInFor } from "./routes.js";

// The signed-in part: the sign-in page and everything under /app. Only these ask the server who is
// signed in; nothing of the dashboard (not even the snapshot stream) runs until the organiser has.
function Private({ page, path, search }) {
  const auth = useAuth();
  if (auth.status === "loading") return null;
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

// Public pages are plain pages: no session, no /api call, no WebSocket.
function Router() {
  const { pathname, search, hash } = useLocation();
  const route = resolve(pathname, hash);
  if (route.redirect) return <Redirect to={route.redirect} />;
  if (route.kind === "landing") return <Landing />;
  if (route.kind === "how-it-works") return <HowItWorks />;
  if (route.kind === "join") return <JoinGuide />;
  return <Private page={route.kind} path={route.path} search={search} />;
}

createRoot(document.getElementById("root")).render(
  <StrictMode>
    <Router />
  </StrictMode>,
);
