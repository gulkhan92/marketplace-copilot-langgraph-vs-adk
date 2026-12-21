import { CtaBand } from "@/components/site/Sections";
import { Hero } from "@/components/home/Hero";
import { StatsBand } from "@/components/home/StatsBand";
import { FaqSection, FeaturedArticles, LabTeaser, PlatformSection, Scenarios, SecuritySection, SolutionsGrid } from "@/components/home/Sections";
import { site } from "@/content/site";
import { organizationJsonLd, Seo } from "@/lib/seo";

export default function Home() {
  return (
    <>
      <Seo path="/" description={site.description} jsonLd={organizationJsonLd} />
      <Hero />
      <StatsBand />
      <SolutionsGrid />
      <PlatformSection />
      <LabTeaser />
      <Scenarios />
      <SecuritySection />
      <FeaturedArticles />
      <FaqSection />
      <CtaBand />
    </>
  );
}
