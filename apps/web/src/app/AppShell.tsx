import { LogOut, Menu, Monitor, Moon, PanelLeftClose, PanelLeftOpen, Search, Sun } from "lucide-react";
import { lazy, Suspense, useEffect, useState, type FormEvent } from "react";
import { Navigate, NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { LogoMark } from "@/components/layout/Logo";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Sheet, SheetContent, SheetDescription, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { TooltipProvider } from "@/components/ui/tooltip";
import { site } from "@/content/site";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/utils";
import { SessionGuard } from "./components/SessionGuard";
import { DashboardProvider } from "./dashboard";
import { appNav } from "./nav";
import { ThemeProvider, useTheme, type Preference } from "./theme";

const Toaster = lazy(() => import("@/components/ui/toaster").then((m) => ({ default: m.Toaster })));
const COLLAPSE_KEY = "app-nav-collapsed";
/** Only the dashboards share the filters; the other pages start clean. */
const CARRIES_FILTERS = new Set(["/app", "/app/revenue", "/app/customers", "/app/delivery", "/app/sellers"]);

function storedCollapsed() {
  try {
    return window.localStorage.getItem(COLLAPSE_KEY) === "1";
  } catch {
    return false;
  }
}

function NavList({ collapsed, onNavigate }: { collapsed: boolean; onNavigate?: () => void }) {
  const { can } = useAuth();
  const { search } = useLocation();
  return (
    <nav aria-label="Workspace">
      <ul className="grid gap-1">
        {appNav
          .filter((i) => can(i.permission))
          .map((item) => (
            <li key={item.to}>
              <NavLink
                to={{ pathname: item.to, search: CARRIES_FILTERS.has(item.to) ? search : "" }}
                end={item.end}
                onClick={onNavigate}
                title={collapsed ? item.label : item.description}
                className={({ isActive }) =>
                  cn(
                    "flex min-h-11 items-center gap-3 rounded-md px-3 text-sm font-medium transition-colors hover:bg-muted",
                    isActive ? "bg-accent-soft text-accent-soft-foreground" : "text-muted-foreground hover:text-foreground",
                    collapsed && "justify-center px-0",
                  )
                }
              >
                <item.icon aria-hidden="true" className="size-5 shrink-0" />
                <span className={collapsed ? "sr-only" : undefined}>{item.label}</span>
              </NavLink>
            </li>
          ))}
      </ul>
    </nav>
  );
}

function ThemeMenu() {
  const { preference, setPreference, mode } = useTheme();
  const Icon = mode === "dark" ? Moon : Sun;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label="Theme">
          <Icon aria-hidden="true" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent>
        <DropdownMenuLabel>Theme</DropdownMenuLabel>
        <DropdownMenuRadioGroup value={preference} onValueChange={(v) => setPreference(v as Preference)}>
          <DropdownMenuRadioItem value="light"><Sun /> Light</DropdownMenuRadioItem>
          <DropdownMenuRadioItem value="dark"><Moon /> Dark</DropdownMenuRadioItem>
          <DropdownMenuRadioItem value="system"><Monitor /> System</DropdownMenuRadioItem>
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function UserMenu() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  if (!user) return null;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" className="gap-2 px-2" aria-label={`Account menu for ${user.display_name}`}>
          <span aria-hidden="true" className="grid size-8 place-items-center rounded-full bg-accent text-sm font-bold text-accent-foreground">
            {user.display_name.slice(0, 1).toUpperCase()}
          </span>
          <span className="hidden max-w-32 truncate text-sm sm:inline">{user.display_name}</span>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent>
        <DropdownMenuLabel>
          <span className="block font-semibold text-foreground">{user.display_name}</span>
          <span className="block">{user.email}</span>
          <span className="block capitalize">
            {user.role}
            {user.seller_id ? " (own seller data)" : ""}
          </span>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem
          onSelect={async () => {
            // Leave first: once the user is gone, the guard would redirect to the login page instead.
            navigate("/");
            await logout();
          }}
        >
          <LogOut /> Log out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function GlobalSearch() {
  const { can } = useAuth();
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  if (!can("reviews:search")) return null;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (q.trim().length >= 2) navigate(`/app/reviews?q=${encodeURIComponent(q.trim())}`);
  };
  return (
    <form role="search" aria-label="Search reviews from anywhere" onSubmit={submit} className="relative hidden w-full max-w-sm md:block">
      <Search aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
      <input value={q} onChange={(e) => setQ(e.target.value)} type="search" aria-label="Search reviews" placeholder="Search reviews, e.g. entrega atrasou" className="h-10 w-full rounded-md border border-border bg-card pl-9 pr-3 text-sm" />
    </form>
  );
}

function Frame() {
  const [collapsed, setCollapsed] = useState(storedCollapsed);
  const [open, setOpen] = useState(false);
  const toggle = () =>
    setCollapsed((c) => {
      try {
        window.localStorage.setItem(COLLAPSE_KEY, c ? "0" : "1");
      } catch {
        /* a per-person convenience only */
      }
      return !c;
    });
  return (
    <TooltipProvider delayDuration={150}>
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[60] focus:rounded-md focus:bg-primary focus:px-4 focus:py-2 focus:text-primary-foreground">
        Skip to main content
      </a>
      <div className="min-h-dvh bg-background text-foreground lg:flex">
        <aside aria-label="Sidebar" className={cn("sticky top-0 hidden h-dvh shrink-0 flex-col border-r border-border bg-card p-3 transition-[width] lg:flex", collapsed ? "w-[4.5rem]" : "w-64")}>
          <div className={cn("mb-4 flex h-12 items-center gap-2", collapsed ? "justify-center" : "px-2")}>
            <LogoMark />
            {collapsed ? null : <span className="text-lg font-bold tracking-tight">{site.name}</span>}
          </div>
          <NavList collapsed={collapsed} />
          <Button variant="ghost" size="sm" className="mt-auto justify-start" onClick={toggle} aria-pressed={collapsed} aria-label={collapsed ? "Expand navigation" : "Collapse navigation"}>
            {collapsed ? <PanelLeftOpen /> : <PanelLeftClose />}
            {collapsed ? null : "Collapse"}
          </Button>
        </aside>
        <div className="min-w-0 flex-1">
          <header className="sticky top-0 z-30 flex h-16 items-center gap-2 border-b border-border bg-background/95 px-3 backdrop-blur sm:px-6" role="banner">
            <Sheet open={open} onOpenChange={setOpen}>
              <SheetTrigger asChild>
                <Button variant="outline" size="icon" className="lg:hidden" aria-label="Open navigation">
                  <Menu aria-hidden="true" />
                </Button>
              </SheetTrigger>
              <SheetContent className="left-0 right-auto">
                <SheetTitle className="text-h4">{site.name}</SheetTitle>
                <SheetDescription className="sr-only">Workspace navigation</SheetDescription>
                <div className="mt-6">
                  <NavList collapsed={false} onNavigate={() => setOpen(false)} />
                </div>
              </SheetContent>
            </Sheet>
            <div className="flex flex-1 justify-center md:justify-start">
              <GlobalSearch />
            </div>
            <ThemeMenu />
            <UserMenu />
          </header>
          <main id="main" tabIndex={-1} className="mx-auto grid max-w-[96rem] grid-cols-[minmax(0,1fr)] gap-6 p-3 outline-none sm:p-6">
            <Outlet />
          </main>
        </div>
      </div>
      <SessionGuard />
      <Suspense fallback={null}>
        <Toaster />
      </Suspense>
    </TooltipProvider>
  );
}

/** The signed-in application: guards the route, restores the session after a reload, and provides the theme and the global filters. */
export default function AppShell() {
  const { user, settled, restore } = useAuth();
  const location = useLocation();
  useEffect(() => restore(), [restore]);
  if (!settled && !user) {
    return (
      <div className="container-page section-y" aria-busy="true">
        <Skeleton className="h-10 w-72" />
      </div>
    );
  }
  if (!user) return <Navigate to={`/login?next=${encodeURIComponent(location.pathname + location.search)}`} replace />;
  return (
    <ThemeProvider>
      <DashboardProvider>
        <Frame />
      </DashboardProvider>
    </ThemeProvider>
  );
}
