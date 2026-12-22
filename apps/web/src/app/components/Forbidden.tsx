import { ShieldAlert } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { useAuth } from "@/lib/auth";

export function Forbidden({ what }: { what: string }) {
  return (
    <EmptyState as="h1" icon={<ShieldAlert aria-hidden="true" />} title="You do not have access to this page" className="my-8">
      {what} is not available to your role. Ask an administrator if you need it.
      <span className="mt-4 block">
        <Button asChild variant="outline">
          <Link to="/app">Back to the overview</Link>
        </Button>
      </span>
    </EmptyState>
  );
}

/** Renders the children only when the user holds the permission, otherwise the 403 state. */
export function RequirePermission({ permission, what, children }: { permission: string; what: string; children: ReactNode }) {
  const { can } = useAuth();
  return can(permission) ? <>{children}</> : <Forbidden what={what} />;
}
