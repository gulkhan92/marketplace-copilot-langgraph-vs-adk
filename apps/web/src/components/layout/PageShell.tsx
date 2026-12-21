import { lazy, Suspense } from "react";
import { Outlet, ScrollRestoration } from "react-router";
import { TooltipProvider } from "@/components/ui/tooltip";
import { AnnouncementBar } from "./AnnouncementBar";
import { CookieNotice } from "./CookieNotice";
import { Footer } from "./Footer";
import { Header } from "./Header";

// Toasts are not needed to paint a page, so their library loads after the first render.
const Toaster = lazy(() => import("@/components/ui/toaster").then((m) => ({ default: m.Toaster })));

/** The frame of every public page: skip link, announcement, header, main, footer. */
export function PageShell() {
  return (
    <TooltipProvider delayDuration={200}>
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-md focus:bg-primary focus:px-4 focus:py-2 focus:text-primary-foreground"
      >
        Skip to main content
      </a>
      <AnnouncementBar />
      <Header />
      <main id="main" tabIndex={-1} className="outline-none">
        <Outlet />
      </main>
      <Footer />
      <CookieNotice />
      <Suspense fallback={null}>
        <Toaster />
      </Suspense>
      <ScrollRestoration />
    </TooltipProvider>
  );
}
