import PublicPage from "./PublicPage.jsx";
import { Card, EmptyState } from "../ui/index.js";
import { Link } from "../router.js";
import { homeFor } from "../routes.js";

// A page that is not there: says so, shows the address, and offers the way home (to: the path, label: its words).
// Used inside the organiser console (home: Network) and on the public site and demo (NotFoundPage, below).
export function NotFound({ path, to, label }) {
  return (
    <section className="section not-found" data-testid="not-found">
      <div className="page">
        <Card>
          <EmptyState titleAs="h1" title="This page doesn't exist"
            action={<Link className="ui-btn ui-btn--primary" to={to} data-testid="not-found-home">{label}</Link>}>
            <p>
              Nothing is at <code className="not-found__path">{path}</code>. The link may be old or mistyped.
              Nothing was changed.
            </p>
          </EmptyState>
        </Card>
      </div>
    </section>
  );
}

// The not-found page of the public site and the demo: the site's frame, and the way back to the demo under
// /demo or to the landing page elsewhere. Static like every public page: no session, no API call.
export default function NotFoundPage({ path = "/" }) {
  const home = homeFor(path);
  return (
    <PublicPage path={path} testId="not-found-page">
      <NotFound path={path} to={home.to} label={home.label} />
    </PublicPage>
  );
}
