import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

export function EmptyState({
  icon,
  title,
  children,
  action,
  className,
  as: Heading = "h3",
}: {
  icon?: ReactNode;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
  className?: string;
  as?: "h1" | "h2" | "h3";
}) {
  return (
    <div
      className={cn(
        "flex flex-col items-center gap-3 rounded-lg border border-dashed border-border bg-muted px-6 py-12 text-center",
        className,
      )}
    >
      {icon ? <div className="text-accent [&_svg]:size-8">{icon}</div> : null}
      <Heading className={Heading === "h1" ? "text-h2" : "text-h4"}>{title}</Heading>
      {children ? <p className="max-w-prose text-muted-foreground">{children}</p> : null}
      {action}
    </div>
  );
}
