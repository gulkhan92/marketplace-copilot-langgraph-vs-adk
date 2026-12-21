export const faq = [
  {
    q: "What data does the platform run on?",
    a: "The demonstration runs on the Olist Brazilian E-Commerce Public Dataset, about 100,000 orders from 2016 to 2018, licensed CC BY-NC-SA 4.0. It is for non-commercial use, and the numbers describe that dataset, not a current marketplace.",
  },
  {
    q: "Does the copilot send my data to an external model provider?",
    a: "No. The copilot is built for a model server running on the same machine, through an OpenAI-compatible endpoint. Nothing in the repository calls a hosted model API.",
  },
  {
    q: "How is the copilot kept from inventing numbers?",
    a: "Metric questions compile from a catalogue into parameterized SQL, and a verifier requires every number in an answer to match a value a tool returned. An answer that fails the check is replaced by a safe message.",
  },
  {
    q: "Can a seller see another seller's data?",
    a: "No. Seller accounts run under PostgreSQL Row Level Security with a non-owner role, so the database returns no rows outside the seller's scope, whether the request comes from a dashboard or from the copilot.",
  },
  {
    q: "Why are there two implementations of the copilot?",
    a: "The project compares LangGraph and Google ADK on the same task. Both share the same tools, guards and prompts and sit behind one API. The Framework Lab page shows what has been measured and what has not.",
  },
  {
    q: "Is Aldermere a real company?",
    a: "No. Aldermere is a fictional brand used by an open source demonstration project, so the pages describe real features of the repository and make no claims about customers, certifications or revenue.",
  },
];
