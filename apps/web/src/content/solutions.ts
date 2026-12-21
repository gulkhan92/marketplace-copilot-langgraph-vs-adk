import {
  BarChart3,
  Bot,
  LineChart,
  MessagesSquare,
  Store,
  Truck,
  type LucideIcon,
} from "lucide-react";

export type Solution = {
  slug: string;
  title: string;
  /** One sentence naming a concrete capability that exists in the product. */
  blurb: string;
  icon: LucideIcon;
  image: string;
  imageAlt: string;
  problem: string;
  capabilities: string[];
  chart: "revenue" | "delivery" | "topics" | "pareto" | "copilot" | "forecast";
  related: string[];
};

export const solutions: Solution[] = [
  {
    slug: "revenue-growth-analytics",
    title: "Revenue and Growth Analytics",
    blurb: "Track GMV, orders and average order value by month, state and category, with comparison to the previous period and year.",
    icon: BarChart3,
    image: "/images/revenue.svg",
    imageAlt: "Illustration of a revenue line with a moving average over twelve months",
    problem:
      "Revenue figures live in several exports, and each report defines GMV, net revenue and order value a little differently. Teams spend meetings reconciling numbers instead of acting on them.",
    capabilities: [
      "One metric catalogue (GMV, net revenue, freight, orders, items, customers) defined once and compiled to parameterized SQL.",
      "Time series by day, week or month with a moving average and year-over-year comparison.",
      "Breakdowns by product category, state, payment type and installments.",
      "Cohorts and new versus repeat customers.",
      "Filters on date range, state, category and seller, with the same definitions in dashboards and in the copilot.",
    ],
    chart: "revenue",
    related: ["compiling-metric-queries", "row-level-security-for-ai-agents"],
  },
  {
    slug: "logistics-delivery-performance",
    title: "Logistics and Delivery Performance",
    blurb: "Measure the on-time delivery rate and delivery days by state, and see where late orders concentrate.",
    icon: Truck,
    image: "/images/logistics.svg",
    imageAlt: "Illustration of a delivery time distribution with an on-time threshold",
    problem:
      "Late deliveries drive low review scores, but an average delivery time hides where the problem is. The question is which regions, sellers and periods miss the estimated date.",
    capabilities: [
      "On-time rate computed as delivery on or before the estimated date, by calendar date.",
      "Distribution of delivery days, not only the mean.",
      "Delivery performance by customer state, in the same filters as revenue.",
      "Order funnel from purchase to delivery and a weekday by hour heatmap of purchases.",
      "Late-delivery topics surfaced from review text.",
    ],
    chart: "delivery",
    related: ["hybrid-retrieval-portuguese-reviews", "compiling-metric-queries"],
  },
  {
    slug: "customer-voice-intelligence",
    title: "Customer Voice Intelligence",
    blurb: "Search written Portuguese reviews by meaning and by keyword, and follow topics and sentiment over time.",
    icon: MessagesSquare,
    image: "/images/customer-voice.svg",
    imageAlt: "Illustration of review topics as bars with a sentiment trend",
    problem:
      "Star ratings say that customers are unhappy, not why. The reasons are in free-text reviews, in Portuguese, in volumes no team reads by hand.",
    capabilities: [
      "Hybrid search that fuses full-text rank and vector similarity with reciprocal rank fusion.",
      "Twenty review topics with keywords and English labels, and sentiment per review.",
      "Sentiment trend over time and topic sizes, filtered by state, category or seller.",
      "Excerpts shown with personal data scrubbed, and cited back to the review they came from.",
    ],
    chart: "topics",
    related: ["hybrid-retrieval-portuguese-reviews"],
  },
  {
    slug: "seller-performance",
    title: "Seller Performance",
    blurb: "Rank sellers, read the Pareto curve of revenue, and let each seller see only their own data.",
    icon: Store,
    image: "/images/sellers.svg",
    imageAlt: "Illustration of a Pareto curve of seller revenue",
    problem:
      "A marketplace needs to show sellers how they perform without showing them anyone else's numbers, and that has to hold for every dashboard and every question asked of the copilot.",
    capabilities: [
      "Top sellers and a Pareto view of revenue concentration.",
      "Seller accounts scoped to their own orders, items and reviews by PostgreSQL Row Level Security.",
      "The scope applies to the copilot as well, because the database enforces it, not the prompt.",
      "Audited CSV exports with the same scope.",
    ],
    chart: "pareto",
    related: ["row-level-security-for-ai-agents"],
  },
  {
    slug: "ai-copilot",
    title: "AI Copilot",
    blurb: "Ask a question in plain language and get an answer in which every number was checked against the data.",
    icon: Bot,
    image: "/images/copilot.svg",
    imageAlt: "Illustration of a supervisor routing a question to analytics, reviews and forecast workers",
    problem:
      "A chat assistant that writes its own SQL and its own numbers cannot be trusted with revenue. The model has to propose, and code has to check.",
    capabilities: [
      "A supervisor plans the question and routes it to analytics, review and forecast workers with at most four tools each.",
      "Metric questions compile from a catalogue. Free-form SQL is a guarded fallback that passes a parser allowlist.",
      "A verifier requires every number to match a tool result and every citation to be a retrieved review.",
      "Runs on a local model server. Streams the plan, tool calls and answer over server-sent events, and stores the trace.",
      "Implemented twice, on LangGraph and on Google ADK, behind one API.",
    ],
    chart: "copilot",
    related: ["langgraph-and-adk-on-a-local-model", "compiling-metric-queries"],
  },
  {
    slug: "forecasting",
    title: "Forecasting",
    blurb: "Project monthly revenue with prediction intervals, clearly marked as indicative.",
    icon: LineChart,
    image: "/images/forecast.svg",
    imageAlt: "Illustration of a revenue forecast with a widening prediction interval",
    problem:
      "Planning needs a view of where revenue is heading, and a single line without a range overstates what a model knows, especially on a short history.",
    capabilities: [
      "Monthly revenue forecast with prediction intervals, from a statistical model.",
      "Answers in the copilot carry an indicative-only note.",
      "Horizon of one to twelve months, on the dense part of the history.",
    ],
    chart: "forecast",
    related: ["compiling-metric-queries"],
  },
];

export const solutionBySlug = (slug: string) => solutions.find((s) => s.slug === slug);
