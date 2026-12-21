import type { HTMLAttributes } from "react";
import { cn } from "@/lib/utils";

/** A placeholder with a fixed size, so loading data does not shift the layout. */
export function Skeleton({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      aria-hidden="true"
      className={cn("rounded-md bg-[var(--gray-200)] dark:bg-[var(--border)] motion-safe:animate-[skeleton-pulse_1.6s_ease-in-out_infinite]", className)}
      {...props}
    />
  );
}
