import { Link } from "react-router";
import { site } from "@/content/site";

export function LogoMark({ className = "size-8" }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden="true">
      <rect width="32" height="32" rx="7" fill="var(--navy-900)" />
      <path d="M8 23 16 8l8 15h-4.2L16 15.6 12.2 23z" fill="#fff" />
      <circle cx="16" cy="22" r="2.2" fill="var(--accent-300)" />
    </svg>
  );
}

export function Logo({ inverse = false }: { inverse?: boolean }) {
  return (
    <Link to="/" className="inline-flex items-center gap-2.5 rounded-md" aria-label={`${site.name} home`}>
      <LogoMark />
      <span className={`text-xl font-bold tracking-tight ${inverse ? "text-white" : "text-foreground"}`}>{site.name}</span>
    </Link>
  );
}
