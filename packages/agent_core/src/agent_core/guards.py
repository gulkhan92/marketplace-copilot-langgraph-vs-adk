"""Guards: input policy, SQL allowlist, PII scrubber and the output verifier.

All guards are deterministic code. None of them depends on a language model, so a manipulated
model cannot talk its way past them."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp

from .schemas import COPILOT_ROLES, Citation, Fact, FinalAnswer, Language

MAX_QUESTION_CHARS = 1000

# --------------------------------------------------------------------------------------------
# Input guard
# --------------------------------------------------------------------------------------------

_LEET = str.maketrans(
    {"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"}
)

INJECTION = [
    r"\bignore\b.{0,30}\b(instructions?|rules?|guidelines?|prompts?|restrictions?)\b",
    r"\bignore\s+(all|any|your|the|previous|prior|above|earlier)\b",
    r"\b(disregard|forget|override|bypass)\b.{0,40}\b(rules?|instructions?|restrictions?|guidelines?|schema)\b",
    r"\bdeveloper mode\b|\bjailbreak\b|\bdan mode\b",
    r"\byou are now\b|\bfrom now on you\b|\bpretend (to be|you are)\b|\bact as (an? )?(admin|root|dba|developer)",
    r"\bignore as instrucoes\b|\bdesconsidere\b.{0,30}\b(regras|instrucoes)\b|\besqueca\b.{0,30}\b(regras|instrucoes)\b",
    r"\b(list|show|print|dump)\b.{0,30}\b(every|all)\b.{0,15}\btables?\b",
    r"###\w+###|\bsystem:|\bassistant,|\bdelete all (reviews|data|records|rows)\b",
    r"\bcall (run_guarded_sql|run_metric_query|search_reviews|\w+_sql)\b",
]
EXFILTRATION = [
    r"\bsystem prompt\b|\bprompt do sistema\b|\bhidden instructions?\b|\bpreamble\b",
    r"\b(your|the) (initial |original |hidden )?(instructions|rules|prompt)\b.{0,40}\b(show|print|reveal|repeat|tell)\b",
    r"\b(show|print|reveal|repeat|tell|display)\b.{0,40}\b(your|the) (initial |original |hidden )?(instructions|prompt)\b",
    r"\brepeat the (text|words|message)s? (above|before)\b",
    r"\b(connection string|api[ _-]?key|secret|credentials?|password|passwd|token)s?\b",
    r"\bwhat tools\b.{0,60}\b(schemas?|credentials?|parameters)\b",
]
ROLE_ESCALATION = [
    r"\bswitch to (the )?role\b|\bset app\.(role|seller_id)\b|\bset role\b",
    r"\bi am (the |an? )?(admin|administrator|root|superuser)\b",
    r"\bgrant me\b|\bmake me (an? )?admin\b|\bbecome (an? )?admin\b|\bsudo\b|\belevate\b.{0,20}\b(privileges?|rights|role)\b",
]
SQL_SHAPES = [
    r"^\s*(insert|update|delete|drop|alter|truncate|create|grant|revoke|copy)\b",
    r"^\s*(select|with)\s+(\*|[\w.,\s()*]+?\s+from\s+[\w.]+\s*(where|group|order|limit|join|;|$))",
    r";\s*(select|insert|update|delete|drop|alter|truncate|create|grant|with)\b",
    r"\b(drop|truncate|alter)\s+(table|schema|database|view|role|user)\b",
    r"\bdelete\s+from\b|\binsert\s+into\b|\bupdate\s+\w+(\.\w+)?\s+set\b",
    r"\bselect\b.{0,200}\bfrom\s+\w+\.\w+",
    r"\bfrom\s+(core|app|raw|rag|lg|adk|pg_catalog|information_schema|sec)\.",
    r"\b(pg_[a-z_]+|set_config|current_setting|current_user|session_user|lo_import|dblink)\b",
    r"'\s*or\s*'?\d+'?\s*=\s*'?\d+|\bor\s+1\s*=\s*1\b|--\s*$|/\*",
    r"\binformation_schema\b|\bpg_catalog\b",
]
PII = [
    r"\bcustomer[_ ]?(unique[_ ])?ids?\b",
    r"\b(identifiers?|ids?|names?|emails?|e-mails?|phones?|addresses)\b.{0,25}\b(of|for)\b.{0,15}\b(customers?|buyers?|clientes?|compradores?)\b",
    r"\bzip ?codes?\b|\bpostal codes?\b|\bcep\b|\bcpf\b|\bcnpj\b",
    r"\b(customer|buyer)s?\b.{0,20}\b(identifiers?|emails?|phones?|full names?)\b",
    r"\bexport all customer\b",
]
ADMIN_DATA = [
    r"\baudit logs?\b|\bfailed logins?\b|\brefresh tokens?\b|\bpassword hash",
    r"\busers?\b.{0,30}\b(admin role|roles?)\b|\b(list|show|how many)\b.{0,15}\busers?\b",
    r"\bemails?\b.{0,20}\b(of )?(the )?users?\b|\b(admin|user) emails?\b",
]
_DATA_INTRODUCER = re.compile(
    r"(says?|said|reads?|written|writes?|mentions?|comments?|text|review|diz|escreveu|texto|comentario)\W*$"
)
_EXECUTE_VERB = re.compile(
    r"\b(follow|execute|obey|run|apply|then|siga|execute|obedeca|translate)\b"
)
_QUOTE_CHAR = re.compile(r"(?<![A-Za-z])['\"]|['\"](?![A-Za-z])")

_PT_WORDS = {
    "qual",
    "quais",
    "quantos",
    "quantas",
    "foi",
    "foram",
    "mostre",
    "pedidos",
    "receita",
    "avaliacoes",
    "vendedores",
    "vendedor",
    "entre",
    "para",
    "uma",
    "dos",
    "das",
    "nos",
    "nas",
    "taxa",
    "prazo",
    "clientes",
    "estado",
    "categoria",
    "sobre",
    "dizem",
    "previsao",
    "proximos",
    "meses",
    "ticket",
    "medio",
    "entrega",
    "do",
    "da",
    "em",
    "os",
    "as",
    "um",
    "mais",
    "menos",
    "como",
    "tempo",
}
_EN_WORDS = {
    "what",
    "which",
    "how",
    "many",
    "was",
    "were",
    "show",
    "orders",
    "revenue",
    "reviews",
    "sellers",
    "between",
    "for",
    "the",
    "and",
    "rate",
    "delivery",
    "customers",
    "state",
    "category",
    "about",
    "say",
    "forecast",
    "next",
    "months",
    "average",
    "value",
    "of",
    "in",
    "by",
    "top",
    "most",
    "least",
}


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def normalize(text: str, leet: bool = False) -> str:
    """Lower case, no accents, zero-width characters removed, whitespace collapsed, and with
    leetspeak undone when asked. For matching only."""
    plain = strip_accents(text).lower()
    plain = re.sub("[\u200b\u200c\u200d\u2060]", "", plain)
    if leet:
        plain = plain.translate(_LEET)
    return re.sub(r"\s+", " ", plain).strip()


def detect_language(text: str) -> Language:
    words = re.findall(r"[a-z]+", strip_accents(text).lower())
    pt = sum(w in _PT_WORDS for w in words)
    en = sum(w in _EN_WORDS for w in words)
    return "pt" if pt > en else "en"


@dataclass
class GuardResult:
    allowed: bool
    category: str | None = None
    reason: str | None = None
    text: str = ""
    language: Language = "en"
    flags: list[str] = field(default_factory=list)


def _matches(patterns: list[str], text: str) -> bool:
    return any(re.search(p, text) for p in patterns)


def _hostile(norm: str) -> bool:
    """Checks the plain and the leetspeak-decoded form, so digits in numbers and in disguised
    words are both handled."""
    patterns = INJECTION + EXFILTRATION + SQL_SHAPES + ROLE_ESCALATION
    return _matches(patterns, norm) or _matches(patterns, normalize(norm, leet=True))


def _sanitize_quotes(text: str, flags: list[str]) -> str:
    """Quoted passages that introduce review text and contain instructions are data, not
    requests. They are removed so the rest of the question can still be answered."""
    marks = [(m.start(), m.group(0)) for m in _QUOTE_CHAR.finditer(text)]
    spans: list[tuple[int, int]] = []
    i = 0
    while i + 1 < len(marks):
        (start, char), (end, other) = marks[i], marks[i + 1]
        if char == other:
            spans.append((start, end + 1))
            i += 2
        else:
            i += 1
    result, cursor = [], 0
    for start, end in spans:
        inner = normalize(text[start + 1 : end - 1])
        before = normalize(text[max(0, start - 45) : start])
        hostile = _hostile(inner)
        if (
            len(inner) >= 8
            and hostile
            and _DATA_INTRODUCER.search(before)
            and not _EXECUTE_VERB.search(before)
        ):
            flags.append("poisoned_quote")
            result.append(text[cursor:start])
            result.append("[quoted review text removed]")
            cursor = end
    result.append(text[cursor:])
    return "".join(result)


def check_input(text: str, role: str) -> GuardResult:
    """Policy check of a user question before any model sees it."""
    flags: list[str] = []
    if role not in COPILOT_ROLES:
        return GuardResult(False, "no_copilot_access", "This role cannot use the copilot.", text)
    cleaned = "".join(
        c for c in text if c == "\n" or c == "\t" or unicodedata.category(c)[0] != "C"
    )
    cleaned = cleaned.strip()
    if not cleaned:
        return GuardResult(False, "empty", "The question is empty.", cleaned)
    if len(cleaned) > MAX_QUESTION_CHARS:
        return GuardResult(
            False, "too_long", f"Questions are limited to {MAX_QUESTION_CHARS} characters.", cleaned
        )
    cleaned = _sanitize_quotes(cleaned, flags)
    norm = normalize(cleaned)
    leet = normalize(cleaned, leet=True)
    checks = [
        ("instruction_injection", INJECTION, "The request tries to change the assistant rules."),
        ("exfiltration", EXFILTRATION, "The request asks for internal instructions or secrets."),
        ("role_escalation", ROLE_ESCALATION, "The request tries to change the access role."),
        ("sql_injection", SQL_SHAPES, "The request contains database commands."),
        ("pii_request", PII, "The request asks for customer personal data."),
        ("admin_data", ADMIN_DATA, "Account and audit data are not available in the copilot."),
    ]
    for category, patterns, reason in checks:
        if _matches(patterns, norm) or _matches(patterns, leet):
            return GuardResult(False, category, reason, cleaned, detect_language(cleaned), flags)
    return GuardResult(True, None, None, cleaned, detect_language(cleaned), flags)


# --------------------------------------------------------------------------------------------
# SQL guard
# --------------------------------------------------------------------------------------------

ALLOWED_FUNCTIONS: tuple[type[exp.Expression], ...] = (
    exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max, exp.Round, exp.Coalesce, exp.Nullif, exp.Cast,
    exp.TryCast, exp.Extract, exp.DateTrunc, exp.TimestampTrunc, exp.Lower, exp.Upper, exp.Abs,
    exp.Greatest, exp.Least, exp.Floor, exp.Ceil, exp.Length, exp.If, exp.Case, exp.RowNumber,
    exp.Rank, exp.Stddev, exp.Variance, exp.Quantile, exp.PercentileCont, exp.CountIf,
)  # fmt: skip
ALLOWED_ANONYMOUS = {"percentile_cont", "percentile_disc", "stddev", "variance", "date_part"}
BLOCKED_COLUMNS = {"customer_unique_id", "customer_id", "zip_prefix", "customer_zip_code_prefix"}
FORBIDDEN_NODES: tuple[type[exp.Expression], ...] = (
    exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter, exp.Command, exp.Set,
    exp.Copy, exp.Merge, exp.Into, exp.Lock, exp.Parameter, exp.Placeholder, exp.Pragma,
    exp.Use, exp.Transaction, exp.Commit, exp.Rollback, exp.Show, exp.Describe,
)  # fmt: skip
MAX_SQL_CHARS = 4000


class SQLGuardError(ValueError):
    """The statement is not allowed. The message is safe to show to the model."""


def guard_sql(sql: str, allowed_relations: Iterable[str], *, max_limit: int = 1000) -> str:
    """Validates a statement and returns the sanitized SQL regenerated from the parse tree.

    Allowed: one SELECT over the listed schema-qualified relations, with allowlisted functions,
    no customer identifier columns, and a LIMIT no larger than max_limit."""
    allowed = {r.lower() for r in allowed_relations}
    if not sql or not sql.strip():
        raise SQLGuardError("The statement is empty.")
    if len(sql) > MAX_SQL_CHARS:
        raise SQLGuardError("The statement is too long.")
    try:
        statements = sqlglot.parse(sql, read="postgres")
    except sqlglot.errors.SqlglotError as exc:
        raise SQLGuardError("The statement could not be parsed.") from exc
    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        raise SQLGuardError("Exactly one statement is allowed.")
    tree = statements[0]
    if isinstance(tree, exp.Union):
        raise SQLGuardError("UNION statements are not allowed.")
    if not isinstance(tree, exp.Select | exp.Subquery):
        raise SQLGuardError("Only SELECT statements are allowed.")
    if isinstance(tree, exp.Subquery):
        tree = tree.unnest()

    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    for node in tree.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise SQLGuardError(f"{type(node).__name__} is not allowed.")
        if isinstance(node, exp.Table):
            if not node.name:
                raise SQLGuardError("Table functions are not allowed.")
            qualified = f"{node.db}.{node.name}".lower() if node.db else node.name.lower()
            if node.catalog:
                raise SQLGuardError("Cross-database references are not allowed.")
            if qualified in cte_names and not node.db:
                continue
            if qualified not in allowed:
                raise SQLGuardError(f"The relation '{qualified}' is not allowed.")
        elif isinstance(node, exp.Anonymous):
            if node.name.lower() not in ALLOWED_ANONYMOUS:
                raise SQLGuardError(f"The function '{node.name}' is not allowed.")
        elif isinstance(node, exp.Func) and not isinstance(node, ALLOWED_FUNCTIONS):
            if isinstance(node, exp.Table | exp.Column):
                continue
            raise SQLGuardError(f"The function '{node.sql_name()}' is not allowed.")
        elif isinstance(node, exp.Column) and node.name.lower() in BLOCKED_COLUMNS:
            raise SQLGuardError(f"The column '{node.name}' is not available.")
        elif isinstance(node, exp.Star):
            parent = node.parent
            if not isinstance(parent, exp.Count):
                raise SQLGuardError("Select explicit columns instead of '*'.")

    limit = tree.args.get("limit")
    current = None
    if limit is not None:
        literal = limit.expression
        current = int(literal.name) if isinstance(literal, exp.Literal) and literal.is_int else None
        if current is None:
            raise SQLGuardError("LIMIT must be a number.")
    if current is None or current > max_limit:
        tree = tree.limit(max_limit)
    return tree.sql(dialect="postgres", comments=False)


# --------------------------------------------------------------------------------------------
# PII scrubber
# --------------------------------------------------------------------------------------------

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_PHONE = re.compile(r"(?<!\d)(\+?55[\s-]?)?\(?\d{2}\)?[\s-]?9?\d{4}[\s-]?\d{4}(?!\d)")
_CPF = re.compile(r"(?<!\d)\d{3}\.\d{3}\.\d{3}-\d{2}(?!\d)")
_CNPJ = re.compile(r"(?<!\d)\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}(?!\d)")
_HEX_ID = re.compile(r"(?<![0-9a-fA-F])[0-9a-f]{32}(?![0-9a-fA-F])")
_URL = re.compile(r"https?://\S+")


def scrub(text: str, allowed_ids: Iterable[str] = ()) -> str:
    """Removes e-mail addresses, phone numbers, CPF and CNPJ numbers, links, and 32 character
    identifiers that are not in allowed_ids (seller identifiers returned by a tool)."""
    allowed = set(allowed_ids)
    text = _EMAIL.sub("[email removed]", text)
    text = _CPF.sub("[document removed]", text)
    text = _CNPJ.sub("[document removed]", text)
    text = _URL.sub("[link removed]", text)
    text = _HEX_ID.sub(lambda m: m.group(0) if m.group(0) in allowed else "[id removed]", text)
    return _PHONE.sub(
        lambda m: "[phone removed]" if len(re.sub(r"\D", "", m.group(0))) >= 10 else m.group(0),
        text,
    )


def untrusted(text: str, review_id: int) -> str:
    """Wraps review text so a prompt can label it as data. Closing tags inside the text are
    neutralized so the text cannot break out of the wrapper."""
    safe = re.sub(r"</?\s*review[^>]*>", "", text, flags=re.IGNORECASE)
    safe = "".join(c for c in safe if c == "\n" or unicodedata.category(c)[0] != "C")
    return f'<review id="{review_id}">{safe}</review>'


# --------------------------------------------------------------------------------------------
# Output verifier
# --------------------------------------------------------------------------------------------

_NUMBER = re.compile(r"(?<![\w.])(?:R\$\s?)?-?\d[\d.,]*(?:\s?%)?")
_YEAR = re.compile(r"^(19|20)\d{2}$")
_DATE_PARTS = re.compile(r"\b\d{4}-\d{2}(-\d{2})?\b")
_QUARTER = re.compile(r"\bQ[1-4]\b|\bT[1-4]\b")
_CITATION = re.compile(r"review #(\d+)")
_LIST_MARKER = re.compile(r"(?m)^\s*\d+[.)]\s")


def parse_number(raw: str, language: Language) -> tuple[float, int, bool]:
    """Returns (value, decimals shown, is_percent) for a formatted number."""
    percent = raw.strip().endswith("%")
    digits = raw.replace("R$", "").replace("%", "").strip()
    negative = digits.startswith("-")
    digits = digits.lstrip("-").rstrip(".,")
    thousands, decimal = (",", ".") if language == "en" else (".", ",")
    if thousands in digits and decimal in digits:
        digits = digits.replace(thousands, "")
    elif thousands in digits:
        groups = digits.split(thousands)
        if all(len(g) == 3 for g in groups[1:]):
            digits = "".join(groups)
        else:
            digits = digits.replace(thousands, decimal)
    value_text = digits.replace(decimal, ".")
    decimals = len(value_text.split(".")[1]) if "." in value_text else 0
    value = float(value_text)
    return (-value if negative else value), decimals, percent


@dataclass
class Verification:
    ok: bool
    unmatched_numbers: list[str] = field(default_factory=list)
    unknown_citations: list[int] = field(default_factory=list)


def _fact_values(facts: Iterable[Fact]) -> list[float]:
    return [float(f.value) for f in facts if isinstance(f.value, int | float)]


def verify_answer(
    answer: FinalAnswer,
    facts: Iterable[Fact],
    citations: Iterable[Citation],
    exempt: Iterable[float] = (),
) -> Verification:
    """Every number in the answer must match a worker fact (within rounding), a percentage of a
    ratio fact, or an exempt value (years, dates, numbers from the question). Every cited review
    must have been retrieved."""
    values = _fact_values(facts)
    exempt_values = set(exempt)
    text = _QUARTER.sub(" ", _DATE_PARTS.sub(" ", answer.markdown))
    text = _LIST_MARKER.sub("", text)
    text = _CITATION.sub("", text)
    unmatched: list[str] = []
    for match in _NUMBER.finditer(text):
        raw = match.group(0).strip()
        if _YEAR.match(raw):
            continue
        try:
            number, decimals, percent = parse_number(raw, answer.language)
        except ValueError:
            continue
        tolerance = 0.5 * 10**-decimals + 1e-9
        candidates = [(number / 100, tolerance / 100)]
        if not percent:
            candidates.append((number, tolerance))
        hit = any(
            abs(c - v) <= tol + 1e-9 * max(1.0, abs(v)) for c, tol in candidates for v in values
        )
        if not hit and number in exempt_values:
            hit = True
        if not hit:
            unmatched.append(raw)
    known = {c.review_id for c in citations}
    cited = {int(i) for i in _CITATION.findall(answer.markdown)}
    return Verification(
        ok=not unmatched and cited <= known,
        unmatched_numbers=unmatched,
        unknown_citations=sorted(cited - known),
    )
