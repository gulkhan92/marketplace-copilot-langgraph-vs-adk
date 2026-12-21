import { useEffect, useState } from "react";
import { Link } from "react-router";
import { Button } from "@/components/ui/button";

const KEY = "aldermere.notice.dismissed";

function read(): boolean {
  try {
    return window.localStorage.getItem(KEY) === "1";
  } catch {
    return false;
  }
}

/**
 * The site stores nothing that needs consent: no analytics, no advertising, no third-party
 * requests. After sign-in the API sets one strictly necessary cookie, and this notice says
 * so. Dismissing it stores one flag in localStorage, which is itself strictly necessary to
 * remember the choice.
 */
export function CookieNotice() {
  const [visible, setVisible] = useState(false);
  useEffect(() => setVisible(!read()), []);
  if (!visible) return null;
  const dismiss = () => {
    try {
      window.localStorage.setItem(KEY, "1");
    } catch {
      /* storage unavailable: the notice returns on the next visit */
    }
    setVisible(false);
  };
  return (
    <section
      aria-label="Cookie notice"
      className="fixed inset-x-3 bottom-3 z-30 mx-auto max-w-3xl rounded-xl border border-border bg-card p-4 shadow-elev-3 sm:flex sm:items-center sm:gap-4"
    >
      <p className="text-sm text-muted-foreground">
        This site uses only strictly necessary storage: one cookie that keeps you signed in after you log in, and a note of this
        choice. There is no analytics or advertising. See the{" "}
        <Link to="/legal/cookies" className="font-semibold text-accent underline">
          cookie policy
        </Link>
        .
      </p>
      <Button onClick={dismiss} size="sm" className="mt-3 shrink-0 sm:mt-0">
        Understood
      </Button>
    </section>
  );
}
