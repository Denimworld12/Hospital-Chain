import { createElement, useEffect, useState } from "react";

// Path routing with the History API: navigate() pushes (or replaces) a path and every useLocation()
// re-renders; the browser's back and forward buttons fire popstate, which does the same.
const CHANGE = "medchain:navigate";

const current = () => ({ pathname: window.location.pathname, search: window.location.search, hash: window.location.hash });

export function navigate(to, { replace = false } = {}) {
  if (to === `${window.location.pathname}${window.location.search}${window.location.hash}`) return;
  window.history[replace ? "replaceState" : "pushState"](null, "", to);
  if (!replace) window.scrollTo(0, 0);
  window.dispatchEvent(new Event(CHANGE));
}

// A child's effects run before its parent's, so a <Redirect> below can navigate before this listener is added:
// read the location again once subscribed, or that change is missed and the page stays blank.
export function useLocation() {
  const [location, setLocation] = useState(current);
  useEffect(() => {
    const on = () => setLocation((was) => {
      const now = current();
      return now.pathname === was.pathname && now.search === was.search && now.hash === was.hash ? was : now;
    });
    window.addEventListener("popstate", on);
    window.addEventListener(CHANGE, on);
    on();
    return () => {
      window.removeEventListener("popstate", on);
      window.removeEventListener(CHANGE, on);
    };
  }, []);
  return location;
}

// An <a> that navigates in the page; a modified click (new tab, new window) is left to the browser.
export function Link({ to, onClick, ...props }) {
  const click = (e) => {
    onClick?.(e);
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    navigate(to);
  };
  return createElement("a", { ...props, href: to, onClick: click });
}

// Replaces the location once rendered (a redirect: no history entry for the page left behind).
export function Redirect({ to }) {
  useEffect(() => navigate(to, { replace: true }), [to]);
  return null;
}
