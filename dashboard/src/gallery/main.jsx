// The internal gallery of the app primitives (gallery.html, dev only). The top page shows the specimens twice,
// in a desktop-width and a phone-width frame, so the phone layout (bottom-sheet dialogs, stacked buttons) is the
// real one the media queries give, not an imitation. Each frame loads this page again with ?frame=.
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource/bebas-neue/400.css";
import "@fontsource/dm-sans/400.css";
import "@fontsource/dm-sans/500.css";
import "@fontsource/dm-sans/600.css";
import "@fontsource/jost/400.css";
import "@fontsource/jost/500.css";
import "@fontsource/ibm-plex-mono/400.css";
import "@design/tokens.css";
import "./gallery.css";
import { GalleryFrames, Specimens } from "./Gallery.jsx";

const params = new URLSearchParams(window.location.search);
const frame = params.get("frame");

createRoot(document.getElementById("root")).render(
  <StrictMode>
    {frame ? <Specimens width={frame} openDialog={params.get("dialog")} /> : <GalleryFrames />}
  </StrictMode>,
);
