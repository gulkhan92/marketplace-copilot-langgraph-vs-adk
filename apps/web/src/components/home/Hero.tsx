import { ArrowRight } from "lucide-react";
import { Link } from "react-router";
import { Illustration } from "@/components/site/Sections";
import { Button } from "@/components/ui/button";
import { site } from "@/content/site";

export function Hero() {
  return (
    <section className="relative overflow-hidden bg-navy-900 text-white">
      <div className="container-page grid items-center gap-10 py-16 lg:grid-cols-12 lg:py-24">
        <div className="lg:col-span-6">
          <p className="eyebrow mb-4 !text-accent-300">Marketplace analytics and AI copilot</p>
          <h1 className="text-display">{site.tagline}</h1>
          <p className="mt-6 max-w-xl text-body-lg text-gray-300">{site.description}</p>
          <div className="mt-8 flex flex-wrap gap-3">
            <Button asChild variant="inverse" size="lg">
              <Link to="/login">Log in to the platform</Link>
            </Button>
            <Button asChild variant="outline-inverse" size="lg">
              <Link to="/framework-lab">
                Explore the Framework Lab <ArrowRight aria-hidden="true" />
              </Link>
            </Button>
          </div>
        </div>
        <div className="lg:col-span-6">
          <Illustration
            src="/images/hero-dashboard.svg"
            alt="Illustration of an analytics dashboard with KPI tiles, a revenue trend, a bar chart by state and a question box for the copilot"
            priority
            className="border-white/20 shadow-elev-3"
          />
          <p className="mt-2 text-caption text-gray-300">Illustration. Interface preview without data values.</p>
        </div>
      </div>
    </section>
  );
}
