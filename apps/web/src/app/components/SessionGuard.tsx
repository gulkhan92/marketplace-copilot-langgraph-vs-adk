import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { useAuth } from "@/lib/auth";

/** Idle time before the warning, and how long the warning waits. Overridable for tests. */
export const IDLE_WARNING_MS = 25 * 60_000;
export const IDLE_GRACE_SECONDS = 60;
const ACTIVITY = ["pointerdown", "keydown", "scroll", "visibilitychange"] as const;

/**
 * Handles the two ways a session can end. After a period without activity, a dialog offers to stay
 * signed in and counts down before signing out. When the API refuses to renew the session (the refresh
 * cookie expired or was revoked elsewhere), a dialog sends the user back to sign in.
 */
export function SessionGuard({ idleMs = IDLE_WARNING_MS, graceSeconds = IDLE_GRACE_SECONDS }: { idleMs?: number; graceSeconds?: number }) {
  const { user, sessionEnded, refreshNow, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [warning, setWarning] = useState(false);
  const [left, setLeft] = useState(graceSeconds);
  const idle = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const warned = useRef(false);

  useEffect(() => {
    warned.current = warning;
  }, [warning]);

  useEffect(() => {
    if (!user) return;
    const arm = () => {
      clearTimeout(idle.current);
      idle.current = setTimeout(() => {
        setLeft(graceSeconds);
        setWarning(true);
      }, idleMs);
    };
    // Once the warning is up, only the dialog's buttons count as activity.
    const onActivity = () => !warned.current && arm();
    arm();
    for (const name of ACTIVITY) window.addEventListener(name, onActivity, { passive: true });
    return () => {
      clearTimeout(idle.current);
      for (const name of ACTIVITY) window.removeEventListener(name, onActivity);
    };
  }, [user, idleMs, graceSeconds]);

  const leave = async () => {
    setWarning(false);
    await logout();
    navigate("/login", { replace: true });
  };

  useEffect(() => {
    if (!warning) return;
    if (left <= 0) {
      void leave();
      return;
    }
    const tick = setTimeout(() => setLeft((s) => s - 1), 1000);
    return () => clearTimeout(tick);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [warning, left]);

  const stay = async () => {
    if (await refreshNow()) setWarning(false);
  };

  return (
    <>
      <Dialog open={warning && !!user} onOpenChange={() => undefined}>
        <DialogContent onEscapeKeyDown={(e) => e.preventDefault()} onPointerDownOutside={(e) => e.preventDefault()} onInteractOutside={(e) => e.preventDefault()}>
          <DialogTitle className="text-h4">Still there?</DialogTitle>
          <DialogDescription>
            You have been inactive for a while. For your security you will be signed out in <strong className="num">{left}</strong> seconds.
          </DialogDescription>
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="outline" onClick={leave}>
              Sign out
            </Button>
            <Button onClick={stay} autoFocus>
              Stay signed in
            </Button>
          </div>
        </DialogContent>
      </Dialog>
      <Dialog open={sessionEnded} onOpenChange={() => undefined}>
        <DialogContent onEscapeKeyDown={(e) => e.preventDefault()} onPointerDownOutside={(e) => e.preventDefault()} onInteractOutside={(e) => e.preventDefault()}>
          <DialogTitle className="text-h4">Your session has ended</DialogTitle>
          <DialogDescription>You were signed out because the session expired or was closed elsewhere. Sign in again to continue where you left off.</DialogDescription>
          <div className="flex justify-end">
            <Button autoFocus onClick={() => navigate(`/login?next=${encodeURIComponent(location.pathname + location.search)}`, { replace: true })}>
              Sign in again
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
