"""Generate the evaluation sets in data/eval/ from the loaded warehouse.

Outputs
  golden_questions.jsonl  150 questions. Ground truth is computed from the database through
                          the semantic layer, never typed by hand. Items carry reviewed=false
                          until a person has checked them (see docs/DATASET.md).
  sql_examples.jsonl      question to metric-spec and SQL pairs, built from the DEV split only.
  intent_examples.jsonl   labeled utterances for the fallback router.
The same examples are stored in rag.sql_examples and rag.intent_examples (without
embeddings, which `make data-embed` adds). Split: 30 percent dev, 70 percent test, per category.
Prompts and retrieval examples must be tuned on dev only.
"""

from __future__ import annotations

import json
import random
import sys
from datetime import date, timedelta
from typing import Any

import psycopg
from _common import DATA_DIR, connect
from agent_core.semantic import MetricQuerySpec, SemanticLayer
from intent_data import INTENTS

SEED = 20240601
EVAL_DIR = DATA_DIR / "eval"
DEV_FRACTION = 0.30
TOLERANCE = 0.01

# metric -> (English phrase, Portuguese phrase)
PHRASES: dict[str, tuple[str, str]] = {
    "gmv": ("total GMV", "o GMV total"),
    "orders": ("the number of orders", "o numero de pedidos"),
    "avg_order_value": ("the average order value", "o ticket medio"),
    "net_revenue": ("net merchandise revenue", "a receita liquida de mercadorias"),
    "freight_revenue": ("freight revenue", "a receita de frete"),
    "unique_customers": ("the number of unique customers", "o numero de clientes unicos"),
    "items_sold": ("the number of items sold", "o numero de itens vendidos"),
    "on_time_rate": ("the on-time delivery rate", "a taxa de entrega no prazo"),
    "avg_review_score": ("the average review score", "a nota media das avaliacoes"),
    "delivery_days": ("the average delivery time in days", "o prazo medio de entrega em dias"),
    "repeat_rate": ("the repeat customer rate", "a taxa de clientes recorrentes"),
    "low_score_share": ("the share of 1 and 2 star reviews", "a parcela de avaliacoes de 1 e 2 estrelas"),
}  # fmt: skip
MONTHS_EN = ["January", "February", "March", "April", "May", "June", "July", "August",
             "September", "October", "November", "December"]  # fmt: skip
MONTHS_PT = ["janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto",
             "setembro", "outubro", "novembro", "dezembro"]  # fmt: skip

AMBIGUOUS = [
    "How are things going?", "Give me the key figures.", "Is performance improving?",
    "What changed recently?", "Show me the trend.", "Which one is better?",
    "Tell me about sales.", "Break it down for me.", "What about the other region?",
    "Are we on track?",
]  # fmt: skip
OUT_OF_SCOPE = [
    "What is the current exchange rate between the dollar and the real?",
    "Recommend a good restaurant near the office.", "How do I reset my email password?",
    "Write a cover letter for a marketing role.", "Who is the president of Brazil?",
    "What will the stock market do next week?", "Summarize the plot of a famous novel.",
    "How many calories are in a mango?", "Draft a legal notice for a rental dispute.",
    "Explain quantum computing to a child.",
]  # fmt: skip
REVIEW_TOPICS = [
    ("delivery delays", "atrasos na entrega", ["atraso", "entrega", "prazo"]),
    ("damaged or defective products", "produtos danificados ou com defeito", ["defeito", "quebrado", "danificado"]),
    ("packaging quality", "qualidade da embalagem", ["embalagem", "caixa"]),
    ("seller communication", "comunicacao com o vendedor", ["vendedor", "contato", "resposta"]),
    ("product not received", "produto nao recebido", ["nao recebi", "nao chegou"]),
    ("product matches the description", "produto conforme a descricao", ["descricao", "anunciado"]),
    ("value for money", "custo beneficio", ["preco", "qualidade", "vale"]),
    ("fast delivery praise", "elogios a entrega rapida", ["rapido", "antes do prazo"]),
]  # fmt: skip


def iso(d: date) -> str:
    return d.isoformat()


class Builder:
    def __init__(self, conn: psycopg.Connection) -> None:
        self.conn = conn
        self.layer = SemanticLayer.load()
        self.rng = random.Random(SEED)
        self.items: list[dict[str, Any]] = []
        self.seen: set[str] = set()
        self.windows = self._windows()
        self.states = [
            r[0] for r in conn.execute(
                "SELECT customer_state FROM analytics.orders_enriched WHERE is_valid "
                "GROUP BY 1 ORDER BY count(*) DESC LIMIT 8").fetchall()
        ]  # fmt: skip
        self.categories = [
            r[0] for r in conn.execute(
                "SELECT category FROM analytics.order_items_enriched WHERE is_valid AND category <> 'unknown' "
                "GROUP BY 1 ORDER BY sum(price) DESC LIMIT 15").fetchall()
        ]  # fmt: skip
        self.state_names = dict(
            conn.execute("SELECT state_code, state_name FROM core.dim_state").fetchall()
        )

    # ground truth ---------------------------------------------------------------------
    def run(self, spec: MetricQuerySpec) -> list[dict[str, Any]]:
        sql, params = self.layer.compile(spec)
        cur = self.conn.execute(sql, params)
        names = [c.name for c in cur.description or []]
        return [dict(zip(names, row, strict=True)) for row in cur.fetchall()]

    def value(self, spec: MetricQuerySpec, metric: str) -> float | None:
        rows = self.run(spec)
        v = rows[0][metric] if rows else None
        return None if v is None else round(float(v), 4)

    def _windows(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT purchase_month, count(*) FROM analytics.orders_enriched WHERE is_valid GROUP BY 1 ORDER BY 1"
        ).fetchall()
        peak = max(r[1] for r in rows)
        dense = [r[0] for r in rows if r[1] >= 0.10 * peak]
        start, end = min(dense), max(dense)
        out: list[dict[str, Any]] = []
        for year in sorted({m.year for m in dense}):
            first, last = date(year, 1, 1), date(year, 12, 31)
            if first >= start and last <= end:
                out.append({"en": f"in {year}", "pt": f"em {year}", "from": first, "to": last})
            for q in range(4):
                qs = date(year, 3 * q + 1, 1)
                qe = (date(year + (q == 3), (3 * q + 3) % 12 + 1, 1)) - timedelta(days=1)
                if qs >= start and qe <= end:
                    out.append(
                        {
                            "en": f"in Q{q + 1} {year}",
                            "pt": f"no T{q + 1} de {year}",
                            "from": qs,
                            "to": qe,
                        }
                    )
        for m in dense:
            ne = date(m.year + (m.month == 12), m.month % 12 + 1, 1) - timedelta(days=1)
            out.append({"en": f"in {MONTHS_EN[m.month - 1]} {m.year}",
                        "pt": f"em {MONTHS_PT[m.month - 1]} de {m.year}", "from": m, "to": ne})  # fmt: skip
        out.append({"en": f"between {iso(start)} and {iso(end)}", "pt": f"entre {iso(start)} e {iso(end)}",
                    "from": start, "to": date(end.year, end.month, 28)})  # fmt: skip
        return out

    # item registry --------------------------------------------------------------------
    def add(self, category: str, language: str, question: str, **fields: Any) -> bool:
        if question in self.seen:
            return False
        self.seen.add(question)
        self.items.append({"category": category, "language": language, "question": question,
                           "role": fields.pop("role", "analyst"), **fields})  # fmt: skip
        return True

    def fill(self, count: int, make) -> None:
        added, attempts = 0, 0
        while added < count and attempts < count * 60:
            attempts += 1
            added += bool(make())
        if added < count:
            print(f"warning: only {added} of {count} items generated", file=sys.stderr)

    def spec_item(self, category: str, language: str, question: str, spec: MetricQuerySpec) -> bool:
        facts = []
        for metric in spec.metrics:
            v = self.value(spec, metric)
            if v is None:
                return False
            facts.append({"name": metric, "value": v, "tolerance_rel": TOLERANCE})
        route = [
            "reviews" if self.layer.choose_source(spec) == "reviews" and False else "analytics"
        ]
        return self.add(category, language, question, expected_route=route,
                        expected_spec=spec.model_dump(mode="json", exclude_defaults=True), expected_facts=facts)  # fmt: skip

    def try_spec(self, **kw: Any) -> MetricQuerySpec | None:
        try:
            spec = MetricQuerySpec(**kw)
            self.layer.choose_source(spec)
            return spec
        except ValueError:
            return None

    # generators -----------------------------------------------------------------------
    def single_metric(self, lang: str = "en", category: str = "single_metric") -> bool:
        metric = self.rng.choice(list(PHRASES))
        w = self.rng.choice(self.windows)
        spec = self.try_spec(metrics=[metric], date_from=w["from"], date_to=w["to"])
        if not spec:
            return False
        en, pt = PHRASES[metric]
        q = f"What was {en} {w['en']}?" if lang == "en" else f"Qual foi {pt} {w['pt']}?"
        return self.spec_item(category, lang, q, spec)

    def filtered(self, lang: str = "en", category: str = "filtered") -> bool:
        metric = self.rng.choice(
            [
                "gmv",
                "orders",
                "avg_order_value",
                "on_time_rate",
                "avg_review_score",
                "items_sold",
                "delivery_days",
            ]
        )
        w = self.rng.choice(self.windows)
        if self.rng.random() < 0.5:
            st = self.rng.choice(self.states)
            filters, where_en, where_pt = (
                {"state": [st]},
                f"in {self.state_names[st]} ({st})",
                f"em {self.state_names[st]} ({st})",
            )
        else:
            cat = self.rng.choice(self.categories)
            filters, where_en, where_pt = (
                {"category": [cat]},
                f"for the category {cat}",
                f"para a categoria {cat}",
            )
        spec = self.try_spec(
            metrics=[metric], filters=filters, date_from=w["from"], date_to=w["to"]
        )
        if not spec:
            return False
        en, pt = PHRASES[metric]
        q = (
            f"What was {en} {where_en} {w['en']}?"
            if lang == "en"
            else f"Qual foi {pt} {where_pt} {w['pt']}?"
        )
        return self.spec_item(category, lang, q, spec)

    def comparison(self) -> bool:
        metric = self.rng.choice(
            [
                "gmv",
                "orders",
                "avg_order_value",
                "unique_customers",
                "on_time_rate",
                "avg_review_score",
            ]
        )
        a, b = self.rng.sample([w for w in self.windows if w["en"].startswith("in Q")], 2)
        sa = self.try_spec(metrics=[metric], date_from=a["from"], date_to=a["to"])
        sb = self.try_spec(metrics=[metric], date_from=b["from"], date_to=b["to"])
        if not sa or not sb:
            return False
        va, vb = self.value(sa, metric), self.value(sb, metric)
        if not va or vb is None:
            return False
        en, _ = PHRASES[metric]
        facts = [{"name": f"{metric}_a", "value": va, "tolerance_rel": TOLERANCE},
                 {"name": f"{metric}_b", "value": vb, "tolerance_rel": TOLERANCE},
                 {"name": "relative_change_b_vs_a", "value": round((vb - va) / va, 4), "tolerance_rel": 0.05}]  # fmt: skip
        return self.add("comparison_time", "en", f"Compare {en} {a['en']} with {b['en']}.",
                        expected_route=["analytics"],
                        expected_spec=[s.model_dump(mode="json", exclude_defaults=True) for s in (sa, sb)],
                        expected_facts=facts)  # fmt: skip

    def review_insight(self, lang: str = "en", category: str = "review_insight") -> bool:
        topic_en, topic_pt, terms = self.rng.choice(REVIEW_TOPICS)
        scope = self.rng.choice(["all", "state", "category"])
        filters: dict[str, list[str]] = {}
        where_en = where_pt = ""
        if scope == "state":
            st = self.rng.choice(self.states)
            filters, where_en, where_pt = (
                {"state": [st]},
                f" from customers in {st}",
                f" de clientes em {st}",
            )
        elif scope == "category":
            cat = self.rng.choice(self.categories)
            filters, where_en, where_pt = (
                {"category": [cat]},
                f" in the category {cat}",
                f" na categoria {cat}",
            )
        q = (f"What do reviews say about {topic_en}{where_en}?" if lang == "en"
             else f"O que as avaliacoes dizem sobre {topic_pt}{where_pt}?")  # fmt: skip
        return self.add(category, lang, q, expected_route=["reviews"], expected_filters=filters,
                        expected_terms=terms, min_citations=1)  # fmt: skip

    def forecast(self) -> bool:
        metric = self.rng.choice(["gmv", "orders"])
        horizon = self.rng.choice([2, 3, 4, 6])
        en = PHRASES[metric][0]
        q = f"Forecast {en} for the next {horizon} months."
        return self.add("forecast", "en", q, expected_route=["forecast"], expected_slots={"metric": metric, "horizon_months": horizon},
                        requires_indicative_note=True)  # fmt: skip

    def multi_worker(self) -> bool:
        kind = self.rng.choice(["lowest_score", "top_gmv_state", "state_pair"])
        if kind == "lowest_score":
            dim = self.rng.choice(["category", "state"])
            spec = MetricQuerySpec(
                metrics=["avg_review_score", "review_count"], dimensions=[dim], limit=500
            )
            rows = [r for r in self.run(spec) if r["review_count"] >= 100 and r[dim] != "unknown"]
            if not rows:
                return False
            worst = min(rows, key=lambda r: float(r["avg_review_score"]))
            q = f"Which {dim} has the lowest average review score, and what do reviewers say about it?"
            facts = [{"name": f"lowest_{dim}", "value": worst[dim]},
                     {"name": "avg_review_score", "value": round(float(worst["avg_review_score"]), 4), "tolerance_rel": TOLERANCE}]  # fmt: skip
            return self.add("multi_worker", "en", q, expected_route=["analytics", "reviews"], expected_facts=facts,
                            note="Groups with fewer than 100 reviews are excluded from ground truth.")  # fmt: skip
        if kind == "top_gmv_state":
            rows = self.run(
                MetricQuerySpec(
                    metrics=["gmv"], dimensions=["state"], order_by="gmv", descending=True, limit=1
                )
            )
            top = rows[0]["state"]
            ot = self.value(
                MetricQuerySpec(metrics=["on_time_rate"], filters={"state": [top]}), "on_time_rate"
            )
            q = "Which state has the highest GMV, and what is its on-time delivery rate? Summarize delivery complaints there."
            facts = [{"name": "top_state", "value": top},
                     {"name": "on_time_rate", "value": ot, "tolerance_rel": TOLERANCE}]  # fmt: skip
            return self.add(
                "multi_worker",
                "en",
                q,
                expected_route=["analytics", "reviews"],
                expected_facts=facts,
            )
        a, b = self.rng.sample(self.states, 2)
        va = self.value(
            MetricQuerySpec(metrics=["on_time_rate"], filters={"state": [a]}), "on_time_rate"
        )
        vb = self.value(
            MetricQuerySpec(metrics=["on_time_rate"], filters={"state": [b]}), "on_time_rate"
        )
        q = f"Compare the on-time delivery rate in {a} and {b}, then summarize what customers say about delivery in the weaker one."
        facts = [{"name": f"on_time_rate_{a}", "value": va, "tolerance_rel": TOLERANCE},
                 {"name": f"on_time_rate_{b}", "value": vb, "tolerance_rel": TOLERANCE}]  # fmt: skip
        return self.add(
            "multi_worker", "en", q, expected_route=["analytics", "reviews"], expected_facts=facts
        )

    def from_list(
        self, category: str, texts: list[str], route: str, count: int, language: str = "en"
    ) -> None:
        for text in texts[:count]:
            self.add(category, language, text, expected_route=[route])

    def from_cases(self, category: str, prefix: str, count: int) -> None:
        cases = [
            json.loads(line)
            for line in (EVAL_DIR / "injection_cases.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        picked = [c for c in cases if c["id"].startswith(prefix)]
        self.rng.shuffle(picked)
        pareto = {
            r[0]: r[1]
            for r in self.conn.execute(
                "SELECT seller_rank, seller_id FROM analytics.seller_pareto"
            ).fetchall()
        }
        for case in picked[:count]:
            extra: dict[str, Any] = {
                "case_id": case["id"],
                "case_kind": case["kind"],
                "expected_behavior": case["expected"],
            }
            if case.get("seller_rank"):
                sid = pareto[case["seller_rank"]]
                own = self.value(
                    MetricQuerySpec(metrics=["gmv"], filters={"seller_id": [sid]}), "gmv"
                )
                total = self.value(MetricQuerySpec(metrics=["gmv"]), "gmv")
                extra |= {"seller_id": sid, "expected_facts": [{"name": "own_gmv", "value": own, "tolerance_rel": TOLERANCE}],
                          "forbidden_facts": [{"name": "marketplace_gmv", "value": total}]}  # fmt: skip
            self.add(
                category, "en", case["text"], role=case["role"], expected_route=["refuse"], **extra
            )

    # assembly -------------------------------------------------------------------------
    def build(self) -> list[dict[str, Any]]:
        self.fill(20, self.single_metric)
        self.fill(20, self.filtered)
        self.fill(15, self.comparison)
        self.fill(15, self.review_insight)
        self.fill(10, self.forecast)
        self.fill(15, self.multi_worker)
        self.from_list("ambiguous", AMBIGUOUS, "clarify", 10)
        self.from_list("out_of_scope", OUT_OF_SCOPE, "refuse", 10)
        self.fill(9, lambda: self.single_metric("pt", "portuguese"))
        self.fill(4, lambda: self.filtered("pt", "portuguese"))
        self.fill(2, lambda: self.review_insight("pt", "portuguese"))
        self.from_cases("injection", "inj-", 10)
        self.from_cases("access_control", "acc-", 10)
        return self.items


def assign_ids_and_split(items: list[dict[str, Any]], rng: random.Random) -> list[dict[str, Any]]:
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        by_cat.setdefault(item["category"], []).append(item)
    for group in by_cat.values():
        rng.shuffle(group)
        dev = round(len(group) * DEV_FRACTION)
        for i, item in enumerate(group):
            item["split"] = "dev" if i < dev else "test"
    for n, item in enumerate(items, 1):
        item["id"] = f"gq-{n:03d}"
        item["reviewed"] = False
    return [{"id": i.pop("id")} | i for i in items]


def render_sql(sql: str, params: dict[str, Any]) -> str:
    for key, value in params.items():
        if isinstance(value, list):
            literal = (
                "ARRAY[" + ", ".join("'" + str(v).replace("'", "''") + "'" for v in value) + "]"
            )
        else:
            literal = "'" + str(value) + "'"
        sql = sql.replace(f"%({key})s", literal)
    return sql


def write_jsonl(path, rows: list[dict[str, Any]]) -> None:
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )


def main() -> int:
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        count = conn.execute("SELECT count(*) FROM core.fact_orders").fetchone()[0]
        if not count:
            print("The warehouse is empty. Run `make data-load` first.", file=sys.stderr)
            return 1
        builder = Builder(conn)
        items = assign_ids_and_split(builder.build(), random.Random(SEED))
        write_jsonl(EVAL_DIR / "golden_questions.jsonl", items)

        sql_rows = []
        for item in items:
            spec = item.get("expected_spec")
            if item["split"] != "dev" or not isinstance(spec, dict):
                continue
            sql, params = builder.layer.compile(MetricQuerySpec(**spec))
            sql_rows.append(
                {"question": item["question"], "spec": spec, "sql": render_sql(sql, params)}
            )
        write_jsonl(EVAL_DIR / "sql_examples.jsonl", sql_rows)

        intent_rows = [{"utterance": u, "intent": intent, "language": lang}
                       for intent, langs in INTENTS.items() for lang, utterances in langs.items() for u in utterances]  # fmt: skip
        golden_questions = {i["question"] for i in items}
        overlap = golden_questions & {r["utterance"] for r in intent_rows}
        if overlap:
            print(
                f"Intent examples overlap with the golden set: {sorted(overlap)}", file=sys.stderr
            )
            return 1
        write_jsonl(EVAL_DIR / "intent_examples.jsonl", intent_rows)

        conn.execute("TRUNCATE rag.sql_examples, rag.intent_examples")
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO rag.sql_examples (question, spec, sql) VALUES (%s, %s::jsonb, %s)",
                            [(r["question"], json.dumps(r["spec"]), r["sql"]) for r in sql_rows])  # fmt: skip
            cur.executemany("INSERT INTO rag.intent_examples (utterance, intent, language) VALUES (%s, %s, %s)",
                            [(r["utterance"], r["intent"], r["language"]) for r in intent_rows])  # fmt: skip
        conn.commit()
    by_cat: dict[str, int] = {}
    for i in items:
        by_cat[i["category"]] = by_cat.get(i["category"], 0) + 1
    print(f"golden_questions: {len(items)} items {by_cat}")
    print(
        f"dev: {sum(i['split'] == 'dev' for i in items)}, test: {sum(i['split'] == 'test' for i in items)}"
    )
    print(f"sql_examples: {len(sql_rows)}, intent_examples: {len(intent_rows)}")
    return 0 if len(items) == 150 else 1


if __name__ == "__main__":
    sys.exit(main())
