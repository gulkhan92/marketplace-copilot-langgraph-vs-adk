import { useEffect, useState } from "react";
import { Navigate, useNavigate } from "react-router";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/lib/auth";
import { Seo } from "@/lib/seo";

/** The landing page after sign-in. The dashboards and the copilot interface come in later phases. */
export default function AppHome() {
  const { user, settled, restore, logout } = useAuth();
  const navigate = useNavigate();
  const [leaving, setLeaving] = useState(false);
  useEffect(() => restore(), [restore]);
  if (!settled && !user) {
    return (
      <div className="container-page section-y" aria-busy="true">
        <Skeleton className="h-10 w-72" />
      </div>
    );
  }
  if (!user) return leaving ? null : <Navigate to="/login" replace />;
  return (
    <>
      <Seo title="Workspace" path="/app" noindex />
      <div className="container-page section-y max-w-2xl">
        <h1 className="text-h1">Signed in</h1>
        <p className="mt-4 text-body-lg text-muted-foreground">
          Welcome, {user.display_name}. Your role is <strong>{user.role}</strong>
          {user.seller_id ? ", scoped to your own seller account" : ""}. The dashboards and the copilot interface arrive in the next phases of
          the project, and this session is already valid for the API.
        </p>
        <Button
          className="mt-8"
          variant="outline"
          onClick={async () => {
            setLeaving(true);
            await logout();
            navigate("/");
          }}
        >
          Log out
        </Button>
      </div>
    </>
  );
}
