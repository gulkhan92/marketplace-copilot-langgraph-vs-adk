import { useEffect } from "react";
import { site } from "@/content/site";

type SeoProps = {
  title?: string;
  description?: string;
  path: string;
  image?: string;
  type?: "website" | "article";
  noindex?: boolean;
  jsonLd?: Record<string, unknown>;
};

function setMeta(attr: "name" | "property", key: string, content: string) {
  let el = document.head.querySelector<HTMLMetaElement>(`meta[${attr}="${key}"]`);
  if (!el) {
    el = document.createElement("meta");
    el.setAttribute(attr, key);
    document.head.appendChild(el);
  }
  el.setAttribute("content", content);
}

export const pageTitle = (title?: string) => (title ? `${title} | ${site.name}` : `${site.name} | ${site.tagline}`);
export const absoluteUrl = (path: string) => `${site.url}${path === "/" ? "" : path}`;

/** Titles, descriptions, canonical, Open Graph and JSON-LD for one page. */
export function Seo({ title, description = site.description, path, image, type = "website", noindex, jsonLd }: SeoProps) {
  useEffect(() => {
    const full = pageTitle(title);
    document.title = full;
    const canonical = absoluteUrl(path);
    setMeta("name", "description", description);
    setMeta("name", "robots", noindex ? "noindex, nofollow" : "index, follow");
    setMeta("property", "og:title", full);
    setMeta("property", "og:description", description);
    setMeta("property", "og:type", type);
    setMeta("property", "og:url", canonical);
    setMeta("property", "og:site_name", site.name);
    setMeta("property", "og:image", absoluteUrl(image ?? "/images/og-default.png"));
    setMeta("name", "twitter:card", "summary_large_image");
    let link = document.head.querySelector<HTMLLinkElement>('link[rel="canonical"]');
    if (!link) {
      link = document.createElement("link");
      link.rel = "canonical";
      document.head.appendChild(link);
    }
    link.href = canonical;
    const id = "seo-jsonld";
    document.getElementById(id)?.remove();
    if (jsonLd) {
      const script = document.createElement("script");
      script.id = id;
      script.type = "application/ld+json";
      script.text = JSON.stringify(jsonLd);
      document.head.appendChild(script);
    }
  }, [title, description, path, image, type, noindex, jsonLd]);
  return null;
}

export const organizationJsonLd = {
  "@context": "https://schema.org",
  "@type": "Organization",
  name: site.name,
  url: site.url,
  description: site.description,
  logo: absoluteUrl("/favicon.svg"),
  sameAs: [site.repository],
};
