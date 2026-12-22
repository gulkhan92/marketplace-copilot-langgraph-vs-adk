import type { ReactNode } from "react";
import { Breadcrumb } from "@/components/ui/breadcrumb";
import { Seo } from "@/lib/seo";

export function PageHeader({ title, description, path, actions }: { title: string; description: ReactNode; path: string; actions?: ReactNode }) {
  return (
    <header className="grid gap-2">
      <Seo title={title} path={path} noindex />
      <Breadcrumb items={[{ label: "Workspace", href: "/app" }, { label: title }]} />
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-h2">{title}</h1>
          <p className="mt-1 max-w-3xl text-muted-foreground">{description}</p>
        </div>
        {actions}
      </div>
    </header>
  );
}
