import { isRouteErrorResponse, Link, useRouteError } from "react-router";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Logo } from "@/components/layout/Logo";
import { Seo } from "@/lib/seo";

/** Rendered by the router for an unexpected error. It shows no technical detail. */
export default function ErrorPage() {
  const error = useRouteError();
  const missing = isRouteErrorResponse(error) && error.status === 404;
  return (
    <div>
      <Seo title={missing ? "Page not found" : "Something went wrong"} path="/error" noindex />
      <div className="container-page flex h-[var(--header-height)] items-center">
        <Logo />
      </div>
      <main id="main" className="container-page section-y">
        <EmptyState
          as="h1"
          title={missing ? "Page not found" : "Something went wrong"}
          action={
            <Button asChild>
              <Link to="/" reloadDocument>
                Go to the home page
              </Link>
            </Button>
          }
        >
          {missing ? "The address does not match a page on this site." : "The page could not be shown. Reload, or return to the home page."}
        </EmptyState>
      </main>
    </div>
  );
}
