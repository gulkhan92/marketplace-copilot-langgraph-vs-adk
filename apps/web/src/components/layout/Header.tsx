import { ExternalLink, Menu } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, NavLink } from "react-router";
import { Button } from "@/components/ui/button";
import {
  NavigationMenu,
  NavigationMenuContent,
  NavigationMenuItem,
  NavigationMenuLink,
  NavigationMenuList,
  NavigationMenuTrigger,
} from "@/components/ui/navigation-menu";
import { Sheet, SheetClose, SheetContent, SheetDescription, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { site, type NavLinkItem } from "@/content/site";
import { cn } from "@/lib/utils";
import { Logo } from "./Logo";
import { mainNav } from "./nav";

function MenuLink({ item }: { item: NavLinkItem }) {
  const inner = (
    <span className="block rounded-md p-3 hover:bg-muted">
      <span className="flex items-center gap-1.5 font-semibold text-foreground">
        {item.label}
        {item.external ? <ExternalLink aria-hidden="true" className="size-3.5" /> : null}
      </span>
      {item.description ? <span className="mt-0.5 block text-sm text-muted-foreground">{item.description}</span> : null}
    </span>
  );
  return (
    <li>
      <NavigationMenuLink asChild>
        {item.external ? (
          <a href={item.href} target="_blank" rel="noreferrer noopener">
            {inner}
          </a>
        ) : (
          <Link to={item.href}>{inner}</Link>
        )}
      </NavigationMenuLink>
    </li>
  );
}

function MobileNav() {
  return (
    <nav aria-label="Mobile" className="mt-8 grid gap-6">
      {mainNav.map((group) => (
        <div key={group.label}>
          <p className="eyebrow mb-2">{group.label}</p>
          <ul className="grid">
            {group.links.map((item) => (
              <li key={item.href}>
                <SheetClose asChild>
                  {item.external ? (
                    <a href={item.href} target="_blank" rel="noreferrer noopener" className="flex min-h-11 items-center rounded-md px-2 font-semibold hover:bg-muted">
                      {item.label}
                    </a>
                  ) : (
                    <NavLink to={item.href} className="flex min-h-11 items-center rounded-md px-2 font-semibold hover:bg-muted">
                      {item.label}
                    </NavLink>
                  )}
                </SheetClose>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </nav>
  );
}

export function Header() {
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 4);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  return (
    <header className={cn("sticky top-0 z-40 bg-background transition-shadow duration-[var(--duration-base)]", scrolled && "shadow-elev-2")}>
      <div className="hidden border-b border-border bg-muted text-caption text-muted-foreground md:block">
        <div className="container-page flex h-9 items-center justify-between">
          <span>{site.tagline}</span>
          <div className="flex items-center gap-5">
            <Link to="/contact" className="hover:text-foreground hover:underline">
              Contact
            </Link>
            <span aria-label="Language">English</span>
          </div>
        </div>
      </div>
      <div className="container-page flex h-[var(--header-height)] items-center justify-between gap-4">
        <div className="flex items-center gap-8">
          <Logo />
          <NavigationMenu className="hidden lg:flex" aria-label="Main">
            <NavigationMenuList>
              {mainNav.map((group) => (
                <NavigationMenuItem key={group.label}>
                  <NavigationMenuTrigger>{group.label}</NavigationMenuTrigger>
                  <NavigationMenuContent>
                    <ul className={cn("grid gap-1", group.links.length > 4 ? "w-[40rem] grid-cols-2" : "w-[26rem]")}>
                      {group.links.map((item) => (
                        <MenuLink key={item.href} item={item} />
                      ))}
                    </ul>
                  </NavigationMenuContent>
                </NavigationMenuItem>
              ))}
            </NavigationMenuList>
          </NavigationMenu>
        </div>
        <div className="flex items-center gap-2">
          <Button asChild variant="ghost" className="hidden sm:inline-flex">
            <Link to="/contact">Request a demo</Link>
          </Button>
          <Button asChild>
            <Link to="/login">Log in</Link>
          </Button>
          <Sheet>
            <SheetTrigger asChild>
              <Button variant="outline" size="icon" className="lg:hidden" aria-label="Open menu">
                <Menu aria-hidden="true" />
              </Button>
            </SheetTrigger>
            <SheetContent>
              <SheetTitle className="text-h4">Menu</SheetTitle>
              <SheetDescription className="sr-only">Site navigation</SheetDescription>
              <MobileNav />
              <div className="mt-8 grid gap-2">
                <SheetClose asChild>
                  <Button asChild variant="outline">
                    <Link to="/contact">Request a demo</Link>
                  </Button>
                </SheetClose>
              </div>
            </SheetContent>
          </Sheet>
        </div>
      </div>
    </header>
  );
}
