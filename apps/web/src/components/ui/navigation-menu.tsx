import * as NavPrimitive from "@radix-ui/react-navigation-menu";
import { ChevronDown } from "lucide-react";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

export const NavigationMenu = ({ className, children, ...props }: ComponentProps<typeof NavPrimitive.Root>) => (
  <NavPrimitive.Root className={cn("relative flex", className)} {...props}>
    {children}
    <div className="absolute left-0 top-full flex w-full justify-center">
      <NavPrimitive.Viewport className="relative mt-2 w-[var(--radix-navigation-menu-viewport-width)] max-w-[calc(100vw-2rem)] origin-top overflow-hidden rounded-xl border border-border bg-card shadow-elev-3 h-[var(--radix-navigation-menu-viewport-height)] transition-[width,height] duration-[var(--duration-base)]" />
    </div>
  </NavPrimitive.Root>
);
export const NavigationMenuList = ({ className, ...props }: ComponentProps<typeof NavPrimitive.List>) => (
  <NavPrimitive.List className={cn("flex items-center gap-1", className)} {...props} />
);
export const NavigationMenuItem = NavPrimitive.Item;
export const NavigationMenuContent = ({ className, ...props }: ComponentProps<typeof NavPrimitive.Content>) => (
  <NavPrimitive.Content className={cn("p-4", className)} {...props} />
);
export const NavigationMenuLink = NavPrimitive.Link;

export const NavigationMenuTrigger = ({ className, children, ...props }: ComponentProps<typeof NavPrimitive.Trigger>) => (
  <NavPrimitive.Trigger
    className={cn(
      "group inline-flex h-11 items-center gap-1 rounded-md px-3 text-[0.9375rem] font-semibold text-foreground hover:bg-muted data-[state=open]:bg-muted",
      className,
    )}
    {...props}
  >
    {children}
    <ChevronDown aria-hidden="true" className="size-4 transition-transform group-data-[state=open]:rotate-180" />
  </NavPrimitive.Trigger>
);
