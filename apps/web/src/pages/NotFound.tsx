import { Link } from "react-router";
import { EmptyState } from "@/components/ui/empty-state";
import { Button } from "@/components/ui/button";
import { Seo } from "@/lib/seo";

export default function NotFound() {
  return (
    <>
      <Seo title="Page not found" path="/404" noindex />
      <div className="container-page section-y">
        <EmptyState
          as="h1"
          title="Page not found"
          action={
            <div className="flex flex-wrap justify-center gap-3">
              <Button asChild>
                <Link to="/">Go to the home page</Link>
              </Button>
              <Button asChild variant="outline">
                <Link to="/solutions">Browse solutions</Link>
              </Button>
            </div>
          }
        >
          The address does not match a page on this site. It may have moved, or the link may be mistyped.
        </EmptyState>
      </div>
    </>
  );
}
