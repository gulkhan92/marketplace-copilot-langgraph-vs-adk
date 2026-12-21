import { CtaBand, Illustration, PageHero, SectionHeading } from "@/components/site/Sections";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Seo } from "@/lib/seo";

const matrix = [
  ["Analytics dashboards", "Yes", "Yes", "Own data", "Yes"],
  ["Review search", "Yes", "Yes", "Own data", "No"],
  ["Copilot", "Yes", "Yes", "Own data", "No"],
  ["Framework Lab tools", "Yes", "Yes", "No", "No"],
  ["Data export", "Yes", "Yes", "Own data", "No"],
  ["User management", "Yes", "No", "No", "No"],
  ["Audit log", "Yes", "No", "No", "No"],
];

const blocks = [
  {
    title: "Authentication",
    items: [
      "Passwords are hashed with argon2id, checked in constant time, and unknown accounts answer exactly like wrong passwords.",
      "Access tokens last 15 minutes and are kept in memory by the client. The refresh token is an httpOnly, SameSite=Strict cookie, rotated on every use. Presenting a rotated token revokes the whole token family.",
      "Login is rate limited per address and backs off exponentially per account after repeated failures.",
      "Cookie-authenticated endpoints require a custom header and reject unexpected origins.",
    ],
  },
  {
    title: "Authorization",
    items: [
      "Four roles: administrator, analyst, seller and viewer. Each endpoint declares the permission it needs.",
      "Role, seller scope and account status are read from the database on every request, so a change takes effect immediately and a token cannot claim a role it does not hold.",
    ],
  },
  {
    title: "Row Level Security",
    items: [
      "Seller accounts connect as a database role without ownership and without the bypass attribute, so policies on orders, items, payments, reviews, customers, products, sellers and review chunks always apply.",
      "The scope is set inside each transaction. A missing or unknown scope returns no rows.",
      "The copilot's tools run under least-privilege read-only roles, and model-written SQL passes a parser allowlist first.",
      "Tests check isolation through the API, through direct SQL and through the agent roles, and scan every endpoint for other sellers' identifiers.",
    ],
  },
  {
    title: "Audit logging",
    items: [
      "An append-only table records sign-ins, failures, sign-outs, token reuse, user changes, role changes and each copilot run. A trigger rejects updates and deletes.",
      "Client addresses and emails are stored only as keyed hashes. Copilot audit entries do not contain the question text.",
    ],
  },
  {
    title: "Secure development practices",
    items: [
      "Input is validated with typed models, and database access uses bound parameters. Identifiers in SQL never come from request data.",
      "Responses carry a strict content security policy, a frame ancestors ban and other hardening headers. CORS accepts an explicit list of origins.",
      "Errors use a standard problem format and never echo input or internals.",
      "Secrets come only from environment variables. The seed script refuses to run in production.",
    ],
  },
];

export default function Security() {
  return (
    <>
      <Seo title="Security" path="/security" description="Authentication, authorization, Row Level Security and audit logging in the platform, and what it does not claim." />
      <PageHero crumbs={[{ label: "Home", href: "/" }, { label: "Security" }]} eyebrow="Security and governance" title="Security, as implemented"
        aside={<Illustration src="/images/secure-infrastructure.svg" alt="Illustration of layered infrastructure with a shield" priority />}>
        This page lists controls that exist in the code and are covered by tests. It makes no claim of certification.
      </PageHero>
      <section className="section-y">
        <div className="container-page grid gap-14">
          {blocks.map((b) => (
            <div key={b.title} className="grid gap-6 lg:grid-cols-12">
              <h2 className="text-h3 lg:col-span-4">{b.title}</h2>
              <ul className="grid list-disc gap-3 pl-5 text-muted-foreground lg:col-span-8">
                {b.items.map((i) => (
                  <li key={i}>{i}</li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </section>
      <section className="section-y bg-muted">
        <div className="container-page">
          <SectionHeading title="Who can do what">The permission matrix enforced by the API. "Own data" means the seller's scope.</SectionHeading>
          <div className="mt-8">
            <Table>
              <TableHead>
                <TableRow className="border-t-0">
                  <TableHeader>Capability</TableHeader>
                  <TableHeader>Admin</TableHeader>
                  <TableHeader>Analyst</TableHeader>
                  <TableHeader>Seller</TableHeader>
                  <TableHeader>Viewer</TableHeader>
                </TableRow>
              </TableHead>
              <TableBody>
                {matrix.map(([cap, ...cells]) => (
                  <TableRow key={cap}>
                    <TableCell className="font-semibold">{cap}</TableCell>
                    {cells.map((c, i) => (
                      <TableCell key={i}>{c}</TableCell>
                    ))}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </div>
      </section>
      <section className="section-y">
        <div className="container-page max-w-3xl">
          <SectionHeading title="What this does not claim" />
          <ul className="mt-6 grid list-disc gap-3 pl-5 text-muted-foreground">
            <li>No certification or audit, such as SOC 2 or ISO 27001, is claimed or implied.</li>
            <li>Two-factor authentication is not implemented.</li>
            <li>The login rate limit is held in process memory, so a deployment with several processes needs a shared store.</li>
            <li>Encryption at rest is the host's responsibility, and encryption in transit requires TLS in front of the API.</li>
            <li>Access tokens cannot be revoked individually. They expire after 15 minutes.</li>
          </ul>
        </div>
      </section>
      <CtaBand />
    </>
  );
}
