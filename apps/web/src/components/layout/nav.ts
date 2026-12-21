import { articles } from "@/content/articles";
import { site, type NavLinkItem } from "@/content/site";
import { solutions } from "@/content/solutions";

export const solutionLinks: NavLinkItem[] = solutions.map((s) => ({
  label: s.title,
  href: `/solutions/${s.slug}`,
  description: s.blurb,
}));

export const platformLinks: NavLinkItem[] = [
  { label: "Platform architecture", href: "/platform", description: "Supervisor, workers, tools and the data flow." },
  { label: "Framework Lab", href: "/framework-lab", description: "LangGraph and Google ADK compared on one shared core." },
  { label: "Security and governance", href: "/security", description: "Authentication, Row Level Security and audit logging." },
];

export const resourceLinks: NavLinkItem[] = [
  { label: "All resources", href: "/resources", description: "Technical articles from the project's findings." },
  ...articles.slice(0, 3).map((a) => ({ label: a.title, href: `/resources/${a.slug}` })),
];

export const companyLinks: NavLinkItem[] = [
  { label: "About", href: "/about", description: "What this project is and why it exists." },
  { label: "Contact", href: "/contact", description: "Request a demo or ask a question." },
  { label: "Repository", href: site.repository, description: "Source code, documentation and decisions.", external: true },
];

export const mainNav = [
  { label: "Solutions", links: solutionLinks },
  { label: "Platform", links: platformLinks },
  { label: "Resources", links: resourceLinks },
  { label: "Company", links: companyLinks },
] as const;
