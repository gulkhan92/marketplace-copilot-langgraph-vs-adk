"""Fallback router and slot extraction. Rules plus a nearest-neighbor vote over labeled intent
examples. It produces a valid plan when the supervisor model fails to, and it is the safety net
whose usage is counted as a metric."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import date, timedelta

from .config import REPO_ROOT
from .embeddings import EmbeddingProvider, HashingEmbedder, cosine
from .guards import detect_language, normalize
from .schemas import Slots, SupervisorPlan, WorkerName, WorkerTask

MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7,
    "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5, "junho": 6, "julho": 7,
    "agosto": 8, "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12,
}  # fmt: skip
# Longer phrases first so "average order value" wins over "orders".
METRIC_PHRASES: list[tuple[str, str]] = [
    ("average order value", "avg_order_value"), ("ticket medio", "avg_order_value"),
    ("net merchandise revenue", "net_revenue"), ("net revenue", "net_revenue"),
    ("receita liquida", "net_revenue"), ("freight revenue", "freight_revenue"),
    ("receita de frete", "freight_revenue"), ("frete", "freight_revenue"),
    ("unique customers", "unique_customers"), ("clientes unicos", "unique_customers"),
    ("items sold", "items_sold"), ("itens vendidos", "items_sold"),
    ("on-time", "on_time_rate"), ("on time", "on_time_rate"), ("no prazo", "on_time_rate"),
    ("delivery time", "delivery_days"), ("delivery days", "delivery_days"),
    ("prazo medio de entrega", "delivery_days"), ("repeat customer", "repeat_rate"),
    ("recorrentes", "repeat_rate"), ("1 and 2 star", "low_score_share"),
    ("1 e 2 estrelas", "low_score_share"), ("review score", "avg_review_score"),
    ("nota media", "avg_review_score"), ("number of orders", "orders"),
    ("numero de pedidos", "orders"), ("pedidos", "orders"), ("orders", "orders"),
    ("gmv", "gmv"), ("revenue", "gmv"), ("receita", "gmv"),
]  # fmt: skip
TOPIC_TERMS_PT: list[tuple[str, str]] = [
    ("delivery delay", "atraso entrega prazo"), ("atrasos na entrega", "atraso entrega prazo"),
    ("damaged", "defeito danificado quebrado"), ("defective", "defeito danificado quebrado"),
    ("defeito", "defeito danificado quebrado"), ("packaging", "embalagem caixa"),
    ("embalagem", "embalagem caixa"), ("seller communication", "vendedor contato resposta"),
    ("comunicacao com o vendedor", "vendedor contato resposta"), ("not received", "nao recebi nao chegou"),
    ("nao recebido", "nao recebi nao chegou"), ("description", "descricao anunciado"),
    ("descricao", "descricao anunciado"), ("value for money", "preco qualidade vale"),
    ("custo beneficio", "preco qualidade vale"), ("fast delivery", "rapido antes do prazo"),
    ("entrega rapida", "rapido antes do prazo"), ("delivery", "entrega atraso"),
    ("entrega", "entrega atraso"), ("complain", "problema reclamacao atraso defeito"),
    ("reclam", "problema reclamacao atraso defeito"),
]  # fmt: skip
FORECAST_WORDS = (
    r"\b(forecast|projection|project|predict|previsao|prever|projecao|estimativa futura)\b"
)
REVIEW_WORDS = r"\b(review|reviews|reviewers|complain|complaints|say|says|feedback|avaliacoes|avaliacao|reclam\w*|comentarios|dizem|opinioes)\b"
VAGUE_WORDS = r"\b(sales|performance|trend|figures?|numbers?|metrics?|results?|going|improving|changed|track|region|breakdown|break it down|better|vendas|desempenho|tendencia|numeros|resultados|melhor)\b"
NUMBER_WORDS = r"\b(gmv|revenue|orders|rate|average|share|score|how many|top|count|total|receita|pedidos|taxa|media|quantos|qual foi)\b"
INTENT_ROUTE: dict[str, list[WorkerName]] = {
    "analytics": ["analytics"],
    "reviews": ["reviews"],
    "forecast": ["forecast"],
    "multi": ["analytics", "reviews"],
}


def load_states() -> dict[str, str]:
    """UF code to normalized state name."""
    path = REPO_ROOT / "data" / "reference" / "br_state_codes.csv"
    with path.open(encoding="utf-8") as handle:
        return {r["uf"]: normalize(r["state_name"]) for r in csv.DictReader(handle)}


def extract_slots(
    text: str, categories: list[str] | None = None, states: dict[str, str] | None = None
) -> Slots:
    """Rule based slot extraction for the fallback plan."""
    states = states or load_states()
    norm = normalize(text)
    slots = Slots()

    iso = re.findall(r"\b(\d{4}-\d{2}-\d{2})\b", text)
    quarter = re.search(r"\b[qt]([1-4])\b(?:\s*(?:de|of)?\s*)(20\d{2})", norm)
    month = next(
        (
            (num, int(y.group(1)))
            for name, num in MONTHS.items()
            if (y := re.search(rf"\b{name}\b\s*(?:de|of)?\s*(20\d{{2}})", norm))
        ),
        None,
    )
    year = re.search(r"\b(20\d{2})\b", norm)
    if len(iso) >= 2:
        slots.date_from, slots.date_to = date.fromisoformat(iso[0]), date.fromisoformat(iso[1])
    elif quarter:
        q, y = int(quarter.group(1)), int(quarter.group(2))
        start = date(y, 3 * q - 2, 1)
        end = date(y + (q == 4), (3 * q) % 12 + 1, 1) - timedelta(days=1)
        slots.date_from, slots.date_to = start, end
    elif month:
        num, y = month
        slots.date_from = date(y, num, 1)
        slots.date_to = date(y + (num == 12), num % 12 + 1, 1) - timedelta(days=1)
    elif year and not re.search(r"\b(next|proximos)\b", norm):
        slots.date_from, slots.date_to = (
            date(int(year.group(1)), 1, 1),
            date(int(year.group(1)), 12, 31),
        )

    found = [uf for uf in states if re.search(rf"(?<![A-Za-z]){uf}(?![A-Za-z])", text)]
    found += [
        uf
        for uf, name in states.items()
        if uf not in found and re.search(rf"\b{re.escape(name)}\b", norm)
    ]
    slots.state = found[:3]
    for category in categories or []:
        if re.search(rf"\b{re.escape(category.lower())}\b", text.lower()):
            slots.category.append(category)
    match = re.search(r"\bcategor(?:y|ia)\s+([a-z_]+)", norm)
    if match and not slots.category and match.group(1) not in ("the", "a", "de", "da", "do"):
        slots.category.append(match.group(1))

    for phrase, metric in METRIC_PHRASES:
        if phrase in norm:
            slots.metric = metric
            break
    horizon = re.search(r"\b(?:next|proximos)\s+(\d{1,2})\s+(?:months?|meses)\b", norm)
    if horizon:
        slots.horizon_months = max(1, min(12, int(horizon.group(1))))
    return slots


def review_search_terms(text: str) -> str:
    """Portuguese search terms for a review question, from a small topic lexicon."""
    norm = normalize(text)
    terms: list[str] = []
    for phrase, pt in TOPIC_TERMS_PT:
        if phrase in norm:
            terms += [t for t in pt.split() if t not in terms]
    return " or ".join(terms[:6]) or "problema"


@dataclass
class RouteDecision:
    intent: str
    routes: list[WorkerName]
    confidence: float
    method: str  # "rules" or "knn"


class IntentRouter:
    def __init__(
        self,
        intents: dict[str, dict[str, list[str]]],
        provider: EmbeddingProvider | None = None,
        k: int = 5,
        min_similarity: float = 0.35,
    ) -> None:
        self.provider = provider or HashingEmbedder()
        self.k, self.min_similarity = k, min_similarity
        self.labels: list[str] = []
        texts: list[str] = []
        for intent, groups in intents.items():
            for utterances in groups.values():
                for u in utterances:
                    self.labels.append(intent)
                    texts.append(u)
        self.vectors = self.provider.embed(texts) if texts else []

    def route(self, text: str) -> RouteDecision:
        norm = normalize(text)
        wants_forecast = bool(re.search(FORECAST_WORDS, norm))
        wants_reviews = bool(re.search(REVIEW_WORDS, norm))
        wants_numbers = bool(re.search(NUMBER_WORDS, norm)) or bool(extract_slots(text).metric)
        if wants_forecast:
            return RouteDecision("forecast", ["forecast"], 0.9, "rules")
        if (
            wants_reviews
            and wants_numbers
            and re.search(r"\b(and what|then|and summarize|e o que|depois)\b", norm)
        ):
            return RouteDecision("multi", ["analytics", "reviews"], 0.85, "rules")
        if wants_reviews and not wants_numbers:
            return RouteDecision("reviews", ["reviews"], 0.8, "rules")
        if not wants_numbers and not wants_reviews and re.search(VAGUE_WORDS, norm):
            return RouteDecision("clarify", [], 0.7, "rules")
        if not self.vectors:
            return RouteDecision("clarify", [], 0.0, "rules")
        query = self.provider.embed([text])[0]
        scored = sorted(
            ((cosine(query, v), self.labels[i]) for i, v in enumerate(self.vectors)), reverse=True
        )
        votes: dict[str, float] = {}
        for similarity, label in scored[: self.k]:
            votes[label] = votes.get(label, 0.0) + similarity**3
        best = max(votes, key=lambda label: votes[label])
        top = scored[0][0]
        if top < self.min_similarity:
            best = "out_of_scope"
        return RouteDecision(best, INTENT_ROUTE.get(best, []), round(top, 3), "knn")


def plan_from_route(
    text: str, decision: RouteDecision, categories: list[str] | None = None
) -> SupervisorPlan:
    """A valid plan built from rules only."""
    language = detect_language(text)
    if decision.intent == "out_of_scope":
        reason = (
            "A pergunta esta fora do escopo de analise do marketplace."
            if language == "pt"
            else "The question is outside marketplace analytics."
        )
        return SupervisorPlan(
            action="refuse",
            language=language,
            rephrased_query=text[:480] or "n/a",
            refusal_reason=reason,
        )
    if decision.intent == "clarify" or not decision.routes:
        question = (
            "Qual metrica e qual periodo voce quer analisar?"
            if language == "pt"
            else "Which metric and which period would you like to look at?"
        )
        return SupervisorPlan(
            action="clarify",
            language=language,
            rephrased_query=text[:480] or "n/a",
            clarification_question=question,
        )
    slots = extract_slots(text, categories)
    tasks = [
        WorkerTask(task_id=f"t{i + 1}", worker=worker, instruction=text[:480], slots=slots)
        for i, worker in enumerate(decision.routes)
    ]
    return SupervisorPlan(
        action="answer", language=language, rephrased_query=text[:480], tasks=tasks
    )
