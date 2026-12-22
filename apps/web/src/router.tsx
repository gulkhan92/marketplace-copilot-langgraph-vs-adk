import { lazy, Suspense, type ComponentType } from "react";
import { createBrowserRouter, createMemoryRouter, type RouteObject } from "react-router";
import { PageShell } from "@/components/layout/PageShell";
import { Skeleton } from "@/components/ui/skeleton";
import ErrorPage from "@/pages/ErrorPage";
import Home from "@/pages/Home";

const page = (loader: () => Promise<{ default: ComponentType }>) => {
  const Page = lazy(loader);
  return (
    <Suspense fallback={<div className="container-page section-y"><Skeleton className="h-[60vh] w-full" /></div>}>
      <Page />
    </Suspense>
  );
};

const legal = (kind: string) => {
  const Legal = lazy(() => import("@/pages/Legal"));
  return (
    <Suspense fallback={null}>
      <Legal kind={kind} />
    </Suspense>
  );
};

const appPage = (loader: () => Promise<{ default: ComponentType }>) => {
  const Page = lazy(loader);
  return (
    <Suspense fallback={<Skeleton className="h-[60vh] w-full" aria-hidden="true" />}>
      <Page />
    </Suspense>
  );
};

const AppShell = lazy(() => import("@/app/AppShell"));

/** The signed-in application has its own frame and sits outside the public page shell. */
const appRoutes: RouteObject[] = [
  {
    path: "app",
    element: (
      <Suspense fallback={<div className="container-page section-y"><Skeleton className="h-10 w-72" /></div>}>
        <AppShell />
      </Suspense>
    ),
    errorElement: <ErrorPage />,
    children: [
      { index: true, element: appPage(() => import("@/app/pages/Overview")) },
      { path: "revenue", element: appPage(() => import("@/app/pages/Revenue")) },
      { path: "customers", element: appPage(() => import("@/app/pages/Customers")) },
      { path: "delivery", element: appPage(() => import("@/app/pages/Delivery")) },
      { path: "sellers", element: appPage(() => import("@/app/pages/Sellers")) },
      { path: "reviews", element: appPage(() => import("@/app/pages/Reviews")) },
      { path: "copilot", element: appPage(() => import("@/app/pages/Copilot")) },
      { path: "lab", element: appPage(() => import("@/app/pages/Lab")) },
      { path: "admin", element: appPage(() => import("@/app/pages/Admin")) },
      { path: "settings", element: appPage(() => import("@/app/pages/Settings")) },
      { path: "*", element: appPage(() => import("@/app/pages/AppNotFound")) },
    ],
  },
];

/** Every page is a separate chunk, loaded when its route is first visited. */
export const routes: RouteObject[] = [
  ...appRoutes,
  {
    element: <PageShell />,
    errorElement: <ErrorPage />,
    children: [
      // The home page is part of the entry chunk: it is the first page most visitors see, and a lazy
      // route would add a round trip before the first paint.
      { index: true, element: <Home /> },
      { path: "solutions", element: page(() => import("@/pages/Solutions")) },
      { path: "solutions/:slug", element: page(() => import("@/pages/SolutionDetail")) },
      { path: "platform", element: page(() => import("@/pages/Platform")) },
      { path: "framework-lab", element: page(() => import("@/pages/FrameworkLab")) },
      { path: "security", element: page(() => import("@/pages/Security")) },
      { path: "resources", element: page(() => import("@/pages/Resources")) },
      { path: "resources/:slug", element: page(() => import("@/pages/Article")) },
      { path: "about", element: page(() => import("@/pages/About")) },
      { path: "contact", element: page(() => import("@/pages/Contact")) },
      { path: "legal/privacy", element: legal("privacy") },
      { path: "legal/terms", element: legal("terms") },
      { path: "legal/cookies", element: legal("cookies") },
      { path: "login", element: page(() => import("@/pages/Login")) },
      { path: "*", element: page(() => import("@/pages/NotFound")) },
    ],
  },
];

export const createRouter = () => createBrowserRouter(routes);
export const createTestRouter = (path: string) => createMemoryRouter(routes, { initialEntries: [path] });
