import HowItWorks from "./pages/HowItWorks.jsx";
import JoinGuide from "./pages/JoinGuide.jsx";
import Landing from "./pages/Landing.jsx";
import NotFoundPage from "./components/NotFound.jsx";

// The public pages, by the kind routes.js resolves a path to: each renders with no session, no /api call and no
// WebSocket. Every other kind ("signin", "app") goes through the sign-in gate in main.jsx. Each is given the path.
export const PUBLIC_VIEWS = {
  landing: Landing,
  "how-it-works": HowItWorks,
  join: JoinGuide,
  "not-found": NotFoundPage,
};
