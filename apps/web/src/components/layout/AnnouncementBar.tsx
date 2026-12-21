import { ArrowRight } from "lucide-react";
import { Link } from "react-router";

export function AnnouncementBar() {
  return (
    <div role="region" aria-label="Announcement" className="bg-navy-900 text-white">
      <div className="container-page flex min-h-10 flex-wrap items-center justify-center gap-x-2 py-1.5 text-center text-sm">
        <span>New: LangGraph and Google ADK compared on one shared agent core.</span>
        <Link to="/framework-lab" className="inline-flex items-center gap-1 font-semibold underline underline-offset-4 hover:text-accent-300">
          Explore the Framework Lab <ArrowRight aria-hidden="true" className="size-3.5" />
        </Link>
      </div>
    </div>
  );
}
