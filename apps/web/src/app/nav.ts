import { BarChart3, Bot, FlaskConical, LayoutDashboard, MessageSquareText, Settings, Shield, Store, Truck, Users, type LucideIcon } from "lucide-react";

export type AppNavItem = {
  to: string;
  label: string;
  icon: LucideIcon;
  /** Permission the API requires. Without it the page answers 403, so the link is hidden. */
  permission: string;
  description: string;
  end?: boolean;
};

/**
 * The pages of the application. A link is shown only when the role holds the permission the page needs.
 */
export const appNav: AppNavItem[] = [
  { to: "/app", label: "Overview", icon: LayoutDashboard, permission: "analytics:read", description: "Headline metrics and where the revenue comes from", end: true },
  { to: "/app/revenue", label: "Revenue", icon: BarChart3, permission: "analytics:read", description: "Revenue over time, forecast, categories and payments" },
  { to: "/app/customers", label: "Customers", icon: Users, permission: "analytics:read", description: "New and repeat customers, cohorts and geography" },
  { to: "/app/delivery", label: "Delivery", icon: Truck, permission: "analytics:read", description: "On-time rate, delivery time and the effect on reviews" },
  { to: "/app/sellers", label: "Sellers", icon: Store, permission: "analytics:read", description: "Leaderboard, concentration and seller details" },
  { to: "/app/reviews", label: "Reviews", icon: MessageSquareText, permission: "reviews:search", description: "Search, sentiment and topics in customer reviews" },
  { to: "/app/copilot", label: "Copilot", icon: Bot, permission: "copilot:use", description: "Ask questions in plain language, with a trace of every step" },
  { to: "/app/lab", label: "Framework Lab", icon: FlaskConical, permission: "lab:use", description: "LangGraph and Google ADK compared: scorecard, runs and failures" },
  { to: "/app/admin", label: "Admin", icon: Shield, permission: "users:manage", description: "Users, audit log and system health" },
  { to: "/app/settings", label: "Settings", icon: Settings, permission: "analytics:read", description: "Profile, password, saved views and theme" },
];

export const pageTitle = (pathname: string): string =>
  appNav.find((i) => (i.end ? pathname === i.to : pathname.startsWith(i.to)))?.label ?? "Workspace";


