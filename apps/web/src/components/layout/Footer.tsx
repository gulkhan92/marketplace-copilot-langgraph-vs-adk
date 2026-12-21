import { Link } from "react-router";
import { articles } from "@/content/articles";
import { site } from "@/content/site";
import { solutions } from "@/content/solutions";
import { Logo } from "./Logo";

const linkClass = "inline-flex min-h-8 items-center text-gray-300 hover:text-white hover:underline";

export function Footer() {
  const year = new Date().getFullYear();
  return (
    <footer className="bg-navy-950 text-gray-300">
      <div className="container-page grid gap-10 py-14 md:grid-cols-12">
        <div className="md:col-span-4">
          <Logo inverse />
          <p className="mt-4 max-w-sm text-sm">{site.description}</p>
          <p className="mt-4 max-w-sm text-caption text-gray-300">{site.fictionalNote}</p>
        </div>
        <nav aria-label="Footer" className="grid grid-cols-2 gap-8 md:col-span-8 md:grid-cols-4">
          <div>
            <h2 className="text-sm font-semibold text-white">Solutions</h2>
            <ul className="mt-3 grid gap-1 text-sm">
              {solutions.map((s) => (
                <li key={s.slug}>
                  <Link className={linkClass} to={`/solutions/${s.slug}`}>
                    {s.title}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
          <div>
            <h2 className="text-sm font-semibold text-white">Platform</h2>
            <ul className="mt-3 grid gap-1 text-sm">
              <li><Link className={linkClass} to="/platform">Architecture</Link></li>
              <li><Link className={linkClass} to="/framework-lab">Framework Lab</Link></li>
              <li><Link className={linkClass} to="/security">Security</Link></li>
              <li><Link className={linkClass} to="/login">Log in</Link></li>
            </ul>
          </div>
          <div>
            <h2 className="text-sm font-semibold text-white">Resources</h2>
            <ul className="mt-3 grid gap-1 text-sm">
              <li><Link className={linkClass} to="/resources">All resources</Link></li>
              {articles.map((a) => (
                <li key={a.slug}>
                  <Link className={linkClass} to={`/resources/${a.slug}`}>
                    {a.title}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
          <div>
            <h2 className="text-sm font-semibold text-white">Company</h2>
            <ul className="mt-3 grid gap-1 text-sm">
              <li><Link className={linkClass} to="/about">About</Link></li>
              <li><Link className={linkClass} to="/contact">Contact</Link></li>
              <li><a className={linkClass} href={site.repository} target="_blank" rel="noreferrer noopener">Repository (GitHub)</a></li>
              <li><Link className={linkClass} to="/legal/privacy">Privacy</Link></li>
              <li><Link className={linkClass} to="/legal/terms">Terms</Link></li>
              <li><Link className={linkClass} to="/legal/cookies">Cookies</Link></li>
            </ul>
          </div>
        </nav>
      </div>
      <div className="border-t border-white/10">
        <div className="container-page flex flex-col gap-2 py-6 text-caption text-gray-300 md:flex-row md:justify-between">
          <p>
            Data: <a className="underline hover:text-white" href={site.dataSource.olistUrl} target="_blank" rel="noreferrer noopener">{site.dataSource.olist}</a>.{" "}
            Geography: <a className="underline hover:text-white" href={site.dataSource.ibgeUrl} target="_blank" rel="noreferrer noopener">{site.dataSource.ibge}</a>.
          </p>
          <p>
            &copy; {year} {site.project} contributors. Open source.
          </p>
        </div>
      </div>
    </footer>
  );
}
