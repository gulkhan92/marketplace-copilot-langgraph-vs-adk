import type { ReactNode } from "react";
import { Link } from "react-router";
import { Breadcrumb, type Crumb } from "@/components/ui/breadcrumb";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export function SectionHeading({
  id,
  eyebrow,
  title,
  children,
  align = "left",
  as: Tag = "h2",
}: {
  id?: string;
  eyebrow?: string;
  title: string;
  children?: ReactNode;
  align?: "left" | "center";
  as?: "h1" | "h2";
}) {
  return (
    <div className={cn("max-w-3xl", align === "center" && "mx-auto text-center")}>
      {eyebrow ? <p className="eyebrow mb-3">{eyebrow}</p> : null}
      <Tag id={id} className="text-h2">{title}</Tag>
      {children ? <p className="mt-4 text-body-lg text-muted-foreground">{children}</p> : null}
    </div>
  );
}

export function PageHero({
  crumbs,
  eyebrow,
  title,
  children,
  aside,
}: {
  crumbs?: Crumb[];
  eyebrow?: string;
  title: string;
  children?: ReactNode;
  aside?: ReactNode;
}) {
  return (
    <section className="border-b border-border bg-muted">
      <div className="container-page grid gap-10 py-12 lg:grid-cols-12 lg:py-16">
        <div className={cn(aside ? "lg:col-span-7" : "lg:col-span-9")}>
          {crumbs ? <div className="mb-6"><Breadcrumb items={crumbs} /></div> : null}
          {eyebrow ? <p className="eyebrow mb-3">{eyebrow}</p> : null}
          <h1 className="text-h1">{title}</h1>
          {children ? <div className="mt-5 max-w-2xl text-body-lg text-muted-foreground">{children}</div> : null}
        </div>
        {aside ? <div className="lg:col-span-5">{aside}</div> : null}
      </div>
    </section>
  );
}

/** An illustration with its intrinsic size set, so the page does not shift while it loads. */
export function Illustration({
  src,
  alt,
  width = 1200,
  height = 750,
  className,
  priority = false,
}: {
  src: string;
  alt: string;
  width?: number;
  height?: number;
  className?: string;
  priority?: boolean;
}) {
  return (
    <img
      src={src}
      alt={alt}
      width={width}
      height={height}
      loading={priority ? "eager" : "lazy"}
      decoding="async"
      {...(priority ? { fetchPriority: "high" as const } : {})}
      className={cn("h-auto w-full rounded-xl border border-border shadow-elev-2", className)}
    />
  );
}

export function CtaBand({
  title = "See it on your questions",
  children = "Request a demo, or log in to the platform if you already have an account.",
}: {
  title?: string;
  children?: ReactNode;
}) {
  return (
    <section className="bg-navy-900 text-white">
      <div className="container-page flex flex-col items-start justify-between gap-6 py-14 md:flex-row md:items-center">
        <div className="max-w-2xl">
          <h2 className="text-h2">{title}</h2>
          <p className="mt-3 text-body-lg text-gray-300">{children}</p>
        </div>
        <div className="flex flex-wrap gap-3">
          <Button asChild variant="inverse" size="lg">
            <Link to="/contact">Request a demo</Link>
          </Button>
          <Button asChild variant="outline-inverse" size="lg">
            <Link to="/login">Log in</Link>
          </Button>
        </div>
      </div>
    </section>
  );
}

export function Prose({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn("mx-auto max-w-3xl", className)}>{children}</div>;
}
