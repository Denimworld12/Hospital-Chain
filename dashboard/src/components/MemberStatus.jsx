import { Status } from "../ui/index.js";
import { memberStatus } from "../memberStatus.js";

// A hospital's status as a dot plus words ("Online", "Reconnecting 23 s", "Offline since 09:12 3 h ago").
// `now` is the snapshot's time (snapshotTime), what the silence counts back from.
export default function MemberStatus({ node, now }) {
  const st = memberStatus(node, now);
  return <Status tone={st.tone} label={st.label} detail={st.detail} data-member={st.state} />;
}
