import { Link } from "react-router";
import { PageHero, Prose } from "@/components/site/Sections";
import { site } from "@/content/site";
import { Seo } from "@/lib/seo";
import NotFound from "./NotFound";

type Doc = { title: string; description: string; updated: string; sections: { h: string; p: string[] }[] };

const updated = "17 December 2026";

const docs: Record<string, Doc> = {
  privacy: {
    title: "Privacy notice",
    description: "What this website and the demonstration platform store, and why.",
    updated,
    sections: [
      {
        h: "Who this is",
        p: [`${site.fictionalNote} The site is run by the contributors of the ${site.project} as a demonstration, and no company processes your data commercially.`],
      },
      {
        h: "What the website stores",
        p: [
          "Browsing the public pages stores nothing about you. The site has no analytics, no advertising and no tracking, and it makes no requests to third parties: fonts and images are served from the same origin.",
          "If you send the contact form, your name, email address, optional company and message are stored in the platform's database so that a maintainer can reply. The form also has a hidden field for catching automated submissions, which is discarded.",
          "The API records the technical request log (method, path, status and duration) without query strings, credentials or email addresses.",
        ],
      },
      {
        h: "Signing in",
        p: [
          "Accounts in the demonstration are created by an administrator. When you sign in, the API stores a hash of a refresh token, and writes audit entries in which your email and network address appear only as keyed hashes.",
        ],
      },
      {
        h: "Your choices",
        p: ["You can ask a maintainer to delete a contact message by writing through the contact page or opening an issue in the repository. There is no profile to download because the site builds none."],
      },
      {
        h: "The dataset",
        p: [`The statistics and examples come from the ${site.dataSource.olist}, which is anonymized by its publisher. The platform never returns customer identifiers.`],
      },
    ],
  },
  terms: {
    title: "Terms of use",
    description: "Terms for using this demonstration website and platform.",
    updated,
    sections: [
      { h: "A demonstration", p: [`${site.fictionalNote} The site and the platform are provided as a demonstration of open source software, as is and without warranty.`] },
      { h: "The data", p: [`The dataset is licensed CC BY-NC-SA 4.0. It may be used for non-commercial purposes with attribution and under the same licence. Figures shown describe that dataset only and are not advice.`] },
      { h: "Use of the platform", p: ["Do not attempt to access data outside your account's scope, to overload the service or to probe it for vulnerabilities without agreement. To report a vulnerability, open a private security advisory on the repository."] },
      { h: "The copilot", p: ["Answers are produced by a language model and checked by code against the data, but they can still be incomplete or wrong. Forecasts are indicative. Verify anything you rely on."] },
      { h: "Source code", p: [`The source code is in the public repository at ${site.repository} under its licence file.`] },
    ],
  },
  cookies: {
    title: "Cookie policy",
    description: "The cookies and browser storage this website uses.",
    updated,
    sections: [
      { h: "What is used", p: ["The site uses only strictly necessary storage, which does not need consent. There are no analytics, advertising or third-party cookies."] },
      {
        h: "Storage in detail",
        p: [
          "Refresh cookie: set by the API after you sign in. It is httpOnly, SameSite=Strict, limited to the authentication endpoints and Secure over HTTPS. It keeps you signed in and is cleared when you sign out.",
          "Notice flag: one value in localStorage that remembers you dismissed the cookie notice.",
          "The access token is kept in the memory of the page and is never written to storage.",
        ],
      },
      { h: "Managing it", p: ["You can clear this storage in your browser settings. Signing in again after that is all that is needed."] },
    ],
  },
};

export default function Legal({ kind }: { kind: keyof typeof docs | string }) {
  const doc = docs[kind];
  if (!doc) return <NotFound />;
  return (
    <>
      <Seo title={doc.title} description={doc.description} path={`/legal/${kind}`} />
      <PageHero crumbs={[{ label: "Home", href: "/" }, { label: doc.title }]} title={doc.title}>
        Last updated {doc.updated}.
      </PageHero>
      <section className="section-y">
        <Prose className="container-page">
          {doc.sections.map((s) => (
            <div key={s.h} className="mb-10">
              <h2 className="text-h3">{s.h}</h2>
              {s.p.map((t) => (
                <p key={t} className="mt-3 text-body-lg text-muted-foreground">
                  {t}
                </p>
              ))}
            </div>
          ))}
          <p className="text-sm text-muted-foreground">
            Questions: use the <Link className="font-semibold text-accent underline" to="/contact">contact page</Link>.
          </p>
        </Prose>
      </section>
    </>
  );
}
