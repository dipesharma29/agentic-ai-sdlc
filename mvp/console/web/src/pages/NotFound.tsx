import { Link } from "react-router-dom";
import { PageHeader } from "../components/ui";

export default function NotFound() {
  return (
    <>
      <PageHeader title="Page not found" />
      <div className="empty">
        <p className="s">There is nothing at this address.</p>
        <p className="n">
          Go to <Link to="/runs">Runs</Link>.
        </p>
      </div>
    </>
  );
}
