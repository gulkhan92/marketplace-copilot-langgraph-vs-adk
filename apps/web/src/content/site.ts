/** Brand and site configuration. The brand is fictional: change it here and everywhere follows. */
export const site = {
  name: "Aldermere",
  legalName: "Aldermere (fictional brand)",
  project: "Marketplace Intelligence Copilot",
  tagline: "Decision intelligence for online marketplaces",
  description:
    "Bring revenue, delivery performance and customer feedback into one platform, and ask questions in plain language.",
  url: import.meta.env.VITE_SITE_URL ?? "https://aldermere.example",
  repository: "https://github.com/gulkhan92/marketplace-copilot-langgraph-vs-adk",
  contactEmail: "hello@aldermere.example",
  fictionalNote:
    "Aldermere is a fictional brand used by an open source demonstration project. No company, customer or certification is implied.",
  dataSource: {
    olist: "Olist Brazilian E-Commerce Public Dataset (CC BY-NC-SA 4.0)",
    olistUrl: "https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce",
    ibge: "Brazilian Institute of Geography and Statistics (IBGE), state boundaries",
    ibgeUrl: "https://www.ibge.gov.br/",
  },
} as const;

export type NavLinkItem = { label: string; href: string; description?: string; external?: boolean };
