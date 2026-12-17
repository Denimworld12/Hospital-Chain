import { SectionHeading } from "../components/ui.jsx";
import { Card, EmptyState } from "../ui/index.js";
import { Link } from "../router.js";

// The Models tab's home (/app/models). Choosing what the network trains, and seeing which hospitals accepted it,
// is later work; until then this says where things stand and where to go instead. No made-up models.
export default function Models() {
  return (
    <section className="section" data-testid="models-page">
      <div className="page">
        <SectionHeading eyebrow="Models" title="What the network trains" />
        <Card>
          <EmptyState title="Choosing a model arrives in a later update"
            action={<Link className="ui-btn ui-btn--quiet" to="/app/runs">Go to Runs</Link>}>
            <p>
              Today every hospital trains the model it was set up with when it joined. Choosing the model for a run,
              and seeing which hospitals have accepted it, will live here.
            </p>
          </EmptyState>
        </Card>
      </div>
    </section>
  );
}
