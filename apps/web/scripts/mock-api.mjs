// A tiny stand-in for the API, for Lighthouse and local previews without a database.
// Serves /api/v1/public/stats with illustrative numbers and answers 401 to session refreshes.
import { createServer } from "node:http";

const port = Number(process.env.MOCK_API_PORT ?? 8099);
const stats = {
  orders: 99441, customers: 96096, sellers: 3095, reviews: 99224, written_reviews: 40977, product_categories: 73, states: 27,
  period: { date_from: "2016-09-04", date_to: "2018-10-17" },
  source: "Olist Brazilian E-Commerce Public Dataset (CC BY-NC-SA 4.0)", note: "Illustrative scenario built on a public dataset.",
};
createServer((req, res) => {
  const json = (status, body) => { res.writeHead(status, { "Content-Type": "application/json" }); res.end(JSON.stringify(body)); };
  if (req.url === "/api/v1/public/stats") return json(200, stats);
  if (req.url === "/api/v1/auth/refresh") return json(401, { title: "Unauthorized", detail: "no session" });
  json(404, { title: "Not Found", detail: req.url });
}).listen(port, () => console.log(`mock api on ${port}`));
