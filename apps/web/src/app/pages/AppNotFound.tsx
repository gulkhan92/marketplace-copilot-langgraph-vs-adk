import { Compass } from "lucide-react";
import { Link } from "react-router";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Seo } from "@/lib/seo";

export default function AppNotFound() {
  return (
    <>
      <Seo title="Page not found" path="/app" noindex />
      <EmptyState as="h1" icon={<Compass aria-hidden="true" />} title="This page does not exist" className="my-8">
        The address may be mistyped, or the page may have moved.
        <span className="mt-4 block">
          <Button asChild variant="outline">
            <Link to="/app">Back to the overview</Link>
          </Button>
        </span>
      </EmptyState>
    </>
  );
}
