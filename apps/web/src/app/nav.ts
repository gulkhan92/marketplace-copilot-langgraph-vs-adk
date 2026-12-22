import { BarChart3, LayoutDashboard, MessageSquareText, Store, Truck, Users, type LucideIcon } from "lucide-react";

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
 * The pages of the application. The copilot, the framework lab and the administration screens
 * arrive in the next phase and are added here when their pages exist.
 */
export const appNav: AppNavItem[] = [
  { to: "/app", label: "Overview", icon: LayoutDashboard, permission: "analytics:read", description: "Headline metrics and where the revenue comes from", end: true },
  { to: "/app/revenue", label: "Revenue", icon: BarChart3, permission: "analytics:read", description: "Revenue over time, forecast, categories and payments" },
  { to: "/app/customers", label: "Customers", icon: Users, permission: "analytics:read", description: "New and repeat customers, cohorts and geography" },
  { to: "/app/delivery", label: "Delivery", icon: Truck, permission: "analytics:read", description: "On-time rate, delivery time and the effect on reviews" },
  { to: "/app/sellers", label: "Sellers", icon: Store, permission: "analytics:read", description: "Leaderboard, concentration and seller details" },
  { to: "/app/reviews", label: "Reviews", icon: MessageSquareText, permission: "reviews:search", description: "Search, sentiment and topics in customer reviews" },
];

export const pageTitle = (pathname: string): string =>
  appNav.find((i) => (i.end ? pathname === i.to : pathname.startsWith(i.to)))?.label ?? "Workspace";


