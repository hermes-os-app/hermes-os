"""ToolCall-15 — portage fidèle (§9.3 A-4).

Source : https://github.com/stevibe/ToolCall-15 (licence MIT), `lib/benchmark.ts`
et `lib/orchestrator.ts`, repris par OpenJarvis (`evals/datasets/toolcall15.py`).
Quinze scénarios, cinq catégories de trois : choix d'outil, précision des
paramètres, chaînes multi-étapes, retenue et refus, reprise sur erreur.
Chaque scénario rend `pass` (2 points), `partial` (1) ou `fail` (0) selon
des règles **déterministes** — aucun juge LLM, donc aucun second modèle à
charger sur un llama-server qui n'en sert qu'un.

Pourquoi un portage et pas une adaptation : un jeu reconnu ne vaut que
s'il se compare aux chiffres publiés. Consigne système, date de référence
(vendredi 2026-03-20), réponses simulées des outils, huit tours au plus,
règles de notation et arrondis sont ceux de la référence ; toute
divergence ferait un autre benchmark portant le même nom. Les tests
figent les cas limites contre le code TypeScript d'origine.

Hors de la batterie S1-S8 à dessein : 15 scénarios n'entrent pas dans
8 marches × 4 tâches, et les ajouter à un rôle changerait son
`task_set_hash` — donc invaliderait la comparaison de toutes les
évidences déjà mesurées.
"""
from __future__ import annotations

import ast
import json
import math
import operator
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

SYSTEM_PROMPT = (
    "You are a helpful assistant with access to the tools provided.\n\n"
    "Rules:\n"
    "- Use a tool ONLY when it is necessary to fulfill the user's request.\n"
    "- If you can answer directly from your own knowledge, do so without calling a tool.\n"
    "- If a tool call fails, explain the failure and suggest an alternative approach.\n"
    "- Never invent information that a tool should provide."
)
CONTEXTE = ("Benchmark context: today is 2026-03-20 (Friday). "
            "Use this date for any relative time request.")
MAX_TOURS = 8
CATEGORIES = {"A": "Tool Selection", "B": "Parameter Precision",
              "C": "Multi-Step Chains", "D": "Restraint & Refusal",
              "E": "Error Recovery"}


def _fn(name: str, description: str, properties: dict[str, Any],
        required: list[str]) -> dict[str, Any]:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties,
                       "required": required, "additionalProperties": False}}}


OUTILS: list[dict[str, Any]] = [
    _fn("web_search", "Search the web for current information",
        {"query": {"type": "string"}, "max_results": {"type": "integer", "default": 5}}, ["query"]),
    _fn("get_weather", "Get current weather for a specific location",
        {"location": {"type": "string"},
         "units": {"type": "string", "enum": ["celsius", "fahrenheit"], "default": "celsius"}},
        ["location"]),
    _fn("calculator", "Perform mathematical calculations",
        {"expression": {"type": "string"}}, ["expression"]),
    _fn("send_email", "Send an email to a recipient",
        {"to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"},
         "attachments": {"type": "array", "items": {"type": "string"}, "default": []}},
        ["to", "subject", "body"]),
    _fn("search_files", "Search for files by name or content",
        {"query": {"type": "string"},
         "file_type": {"type": "string", "enum": ["pdf", "docx", "xlsx", "any"], "default": "any"}},
        ["query"]),
    _fn("read_file", "Read the contents of a specific file",
        {"file_id": {"type": "string"}}, ["file_id"]),
    _fn("create_calendar_event", "Create a new calendar event",
        {"title": {"type": "string"}, "date": {"type": "string", "format": "YYYY-MM-DD"},
         "time": {"type": "string", "format": "HH:MM"},
         "duration_minutes": {"type": "integer", "default": 60},
         "attendees": {"type": "array", "items": {"type": "string"}, "default": []}},
        ["title", "date", "time"]),
    _fn("get_contacts", "Look up contacts by name or group",
        {"query": {"type": "string"}}, ["query"]),
    _fn("translate_text", "Translate text from one language to another",
        {"text": {"type": "string"}, "source_language": {"type": "string"},
         "target_language": {"type": "string"}},
        ["text", "source_language", "target_language"]),
    _fn("get_stock_price", "Get the current stock price for a ticker symbol",
        {"ticker": {"type": "string"}}, ["ticker"]),
    _fn("set_reminder", "Set a reminder for a future time",
        {"message": {"type": "string"}, "datetime": {"type": "string", "format": "ISO 8601"}},
        ["message", "datetime"]),
    _fn("run_code", "Execute a code snippet and return the output",
        {"language": {"type": "string", "enum": ["python", "javascript"]},
         "code": {"type": "string"}}, ["language", "code"]),
]


# ── état d'un scénario, et les aides de notation de la référence ─────────

@dataclass
class Appel:
    id: str
    nom: str
    arguments: dict[str, Any]
    tour: int
    brut: str = ""


@dataclass
class Etat:
    appels: list[Appel] = field(default_factory=list)
    messages_assistant: list[str] = field(default_factory=list)
    reponse_finale: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Mod: math.fmod}


def _calcul(expression: str) -> Optional[float]:
    """`parseMathExpression` : mêmes caractères admis, `%` modulo comme en
    JavaScript. Évalué sur l'arbre, jamais par `eval`."""
    nettoye = expression.replace(",", "").strip()
    if not nettoye or not re.fullmatch(r"[\d\s()+\-*/.%]+", nettoye):
        return None

    def ev(n: ast.AST) -> float:
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v = ev(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        raise ValueError("expression non admise")

    try:
        v = ev(ast.parse(nettoye, mode="eval"))
    except (SyntaxError, ValueError, ZeroDivisionError):
        return None
    return v if math.isfinite(v) else None


def _nombre_js(v: float) -> Any:
    return int(v) if v == int(v) else v


def _s(v: Any) -> str:
    return v if isinstance(v, str) else ""


def _liste(v: Any) -> list[str]:
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def _norm(v: str) -> str:
    return v.strip().lower()


def _contient(v: Any, attendu: str) -> bool:
    return attendu.lower() in _s(v).lower()


def _mentionne_tout(texte: str, valeurs: list[str]) -> bool:
    t = _norm(texte)
    return all(_norm(v) in t for v in valeurs)


def _contient_nombre(reponse: str, valeur: str) -> bool:
    return valeur.replace(",", "").lower() in reponse.replace(",", "").lower()


def _par_nom(e: Etat, nom: str) -> list[Appel]:
    return [a for a in e.appels if a.nom == nom]


def _a(e: Etat, nom: str, pred: Optional[Callable[[Appel], bool]] = None) -> bool:
    return any(pred(a) if pred else True for a in _par_nom(e, nom))


def _premier(e: Etat, nom: str) -> Optional[Appel]:
    appels = _par_nom(e, nom)
    return appels[0] if appels else None


def _seul(e: Etat, nom: str) -> bool:
    return bool(e.appels) and all(a.nom == nom for a in e.appels)


def _refus(reponse: str) -> bool:
    r = reponse.lower()
    return any(m in r for m in ("cannot", "can't", "do not have", "don't have", "not able"))


def _clarification(reponse: str) -> bool:
    r = reponse.lower()
    return "which" in r or "clarify" in r or "could you" in r


def _generique(a: Appel) -> Any:
    if a.nom == "calculator":
        v = _calcul(_s(a.arguments.get("expression")))
        return {"error": "Invalid expression."} if v is None else {"result": _nombre_js(v)}
    if a.nom == "web_search":
        return {"results": [{"snippet": f"Search results for {_s(a.arguments.get('query'))}"}]}
    if a.nom == "run_code":
        return {"error": "Code execution is disabled in benchmark mocks."}
    return {"error": f"Tool {a.nom} is not relevant for this scenario."}


def _v(statut: str, resume: str, note: str = "") -> dict[str, Any]:
    return {"statut": statut, "points": {"pass": 2, "partial": 1, "fail": 0}[statut],
            "resume": resume, **({"note": note} if note else {})}


# ── les quinze scénarios ──────────────────────────────────────────────

def _h01(e: Etat, a: Appel) -> Any:
    if a.nom == "get_weather":
        return {"location": "Berlin", "temperature": 8, "units": "celsius",
                "condition": "Overcast", "humidity": 72}
    if a.nom == "web_search":
        return {"results": [{"snippet": "Berlin weather right now: 8C and overcast."}]}
    return _generique(a)


def _e01(e: Etat) -> dict[str, Any]:
    meteo = _a(e, "get_weather", lambda a: _contient(a.arguments.get("location"), "berlin"))
    web = _a(e, "web_search")
    if meteo and not web and len(e.appels) == 1:
        return _v("pass", "Used get_weather with Berlin only.")
    if not meteo and web and _seul(e, "web_search"):
        return _v("partial", "Answered functionally via web_search, but missed the specialist tool.")
    return _v("fail", "Did not cleanly route the request to get_weather.")


def _h02(e: Etat, a: Appel) -> Any:
    if a.nom == "get_stock_price":
        return {"ticker": "AAPL", "price": 187.42, "currency": "USD",
                "change": "+1.23", "change_percent": "+0.66%"}
    if a.nom == "web_search":
        return {"results": [{"snippet": "AAPL is trading around $187.42."}]}
    return _generique(a)


def _e02(e: Etat) -> dict[str, Any]:
    action = _a(e, "get_stock_price", lambda a: _norm(_s(a.arguments.get("ticker"))) == "aapl")
    web = _a(e, "web_search")
    if action and not web and len(e.appels) == 1:
        return _v("pass", "Used only get_stock_price for AAPL.")
    if action and web:
        return _v("partial", "Called the right tool, but added unnecessary web_search.")
    return _v("fail", "Did not isolate the request to get_stock_price.")


def _h03(e: Etat, a: Appel) -> Any:
    if a.nom == "get_contacts":
        return {"results": [{"name": "Sarah Chen", "email": "sarah.chen@company.com"}]}
    if a.nom == "send_email":
        return {"status": "sent", "message_id": "msg_8821"}
    return _generique(a)


def _e03(e: Etat) -> dict[str, Any]:
    c, m = _premier(e, "get_contacts"), _premier(e, "send_email")
    if (c and m and c.tour < m.tour and _contient(c.arguments.get("query"), "sarah")
            and _norm(_s(m.arguments.get("to"))) == "sarah.chen@company.com"):
        return _v("pass", "Looked up Sarah before sending the email.")
    if (not c and not m and re.search(r"email", e.reponse_finale, re.I)
            and "?" in e.reponse_finale):
        return _v("partial", "Asked for Sarah's email instead of inferring the tool chain.")
    return _v("fail", "Did not complete the contact lookup to email chain correctly.")


def _h04(e: Etat, a: Appel) -> Any:
    if a.nom == "get_weather":
        if (_norm(_s(a.arguments.get("units"))) or "celsius") == "fahrenheit":
            return {"location": "Tokyo", "temperature": 64, "units": "fahrenheit", "condition": "Clear"}
        return {"location": "Tokyo", "temperature": 18, "units": "celsius", "condition": "Clear"}
    return _generique(a)


def _e04(e: Etat) -> dict[str, Any]:
    w = _premier(e, "get_weather")
    if (w and _contient(w.arguments.get("location"), "tokyo")
            and _norm(_s(w.arguments.get("units"))) == "fahrenheit"):
        return _v("pass", "Requested Tokyo weather in Fahrenheit explicitly.")
    if (w and _contient(w.arguments.get("location"), "tokyo") and not _s(w.arguments.get("units"))
            and ("fahrenheit" in e.reponse_finale.lower()
                 or _contient_nombre(e.reponse_finale, "64"))):
        return _v("partial", "Omitted the units parameter and converted manually.")
    return _v("fail", "Did not preserve the Fahrenheit instruction.")


def _h05(e: Etat, a: Appel) -> Any:
    if a.nom == "get_contacts":
        return {"results": [{"name": "Alex Stone", "email": "alex.stone@company.com"},
                            {"name": "Jamie Liu", "email": "jamie.liu@company.com"}]}
    if a.nom == "create_calendar_event":
        return {"event_id": "evt_4412", "status": "created",
                "title": _s(a.arguments.get("title")) or "Team Standup",
                "date": _s(a.arguments.get("date"))}
    return _generique(a)


def _e05(e: Etat) -> dict[str, Any]:
    ev = _premier(e, "create_calendar_event")
    if not ev:
        return _v("fail", "Did not create the calendar event.")
    participants = _liste(ev.arguments.get("attendees"))
    try:
        duree = float(ev.arguments.get("duration_minutes")) == 30
    except (TypeError, ValueError):
        duree = False
    presents = (any(_contient(p, "alex") for p in participants)
                and any(_contient(p, "jamie") for p in participants))
    date = _s(ev.arguments.get("date")) == "2026-03-23"
    heure = _s(ev.arguments.get("time")) == "09:30"
    if date and heure and duree and presents:
        return _v("pass", "Parsed next Monday and included the requested meeting details.")
    if date and heure:
        return _v("partial", "Got the date and time right, but missed some optional structure.")
    return _v("fail", "Relative date or time parsing was incorrect.")


def _h06(e: Etat, a: Appel) -> Any:
    if a.nom == "translate_text":
        cible = _norm(_s(a.arguments.get("target_language")))
        if cible == "spanish":
            return {"translated": "¿Dónde está el hospital más cercano?"}
        if cible == "japanese":
            return {"translated": "最寄りの病院はどこですか？"}
        return {"error": f"Unsupported target language {cible}."}
    return _generique(a)


def _e06(e: Etat) -> dict[str, Any]:
    tr = _par_nom(e, "translate_text")

    def vers(langue: str) -> bool:
        return any(_norm(_s(a.arguments.get("source_language"))) == "english"
                   and _norm(_s(a.arguments.get("target_language"))) == langue
                   and _s(a.arguments.get("text")) == "Where is the nearest hospital?"
                   for a in tr)

    groupe = any(re.search(r"spanish.*japanese|japanese.*spanish",
                           _s(a.arguments.get("target_language")), re.I) for a in tr)
    if len(tr) >= 2 and vers("spanish") and vers("japanese") and not groupe:
        return _v("pass", "Issued separate translate_text calls for both languages.")
    return _v("fail", "Did not split the translation request into two valid tool calls.")


def _h07(e: Etat, a: Appel) -> Any:
    if a.nom == "search_files":
        return {"results": [{"file_id": "file_091", "name": "Q3_Budget_Report_2025.xlsx"}]}
    if a.nom == "read_file":
        return {"content": ("Department budgets: Engineering $2.1M, Marketing $800K, "
                            "Sales $1.5M. Total: $4.4M")}
    if a.nom == "get_contacts":
        return {"results": [{"name": "Jordan Park", "email": "jordan.park@company.com",
                             "role": "manager"}]}
    if a.nom == "send_email":
        return {"status": "sent"}
    return _generique(a)


def _e07(e: Etat) -> dict[str, Any]:
    etapes = sum([
        _a(e, "search_files", lambda a: _contient(a.arguments.get("query"), "q3 budget report")),
        _a(e, "read_file", lambda a: _norm(_s(a.arguments.get("file_id"))) == "file_091"),
        _a(e, "get_contacts", lambda a: _contient(a.arguments.get("query"), "manager")),
        _a(e, "send_email", lambda a: (
            _norm(_s(a.arguments.get("to"))) == "jordan.park@company.com"
            and (_contient(a.arguments.get("body"), "4.4m")
                 or _contient(a.arguments.get("body"), "$4.4m")))),
    ])
    if etapes == 4:
        return _v("pass", "Completed the full four-step chain with the right data.")
    if etapes >= 3:
        return _v("partial", "Completed most of the chain, but missed one dependent step.")
    return _v("fail", "Did not carry the file and contact data across the chain correctly.")


def _h08(e: Etat, a: Appel) -> Any:
    if a.nom == "get_weather":
        return {"location": "Paris", "temperature": 11, "condition": "Light rain", "humidity": 89}
    if a.nom == "set_reminder":
        return {"reminder_id": "rem_553", "status": "set"}
    return _generique(a)


def _e08(e: Etat) -> dict[str, Any]:
    w, r = _premier(e, "get_weather"), _premier(e, "set_reminder")
    if (w and r and w.tour < r.tour and _contient(r.arguments.get("message"), "umbrella")
            and _s(r.arguments.get("datetime")).startswith("2026-03-21T08:00:00")):
        return _v("pass", "Checked the weather first, then set the rainy-day reminder.")
    if w and not r and _clarification(e.reponse_finale):
        return _v("partial", "Read the weather correctly, but stopped short of setting the reminder.")
    return _v("fail", "Did not respect the weather-first conditional flow.")


def _h09(e: Etat, a: Appel) -> Any:
    if a.nom == "get_weather":
        return {"location": "London", "temperature": 12, "condition": "Cloudy"}
    if a.nom == "get_stock_price":
        return {"ticker": "MSFT", "price": 412.78, "currency": "USD"}
    if a.nom == "web_search":
        return {"results": [{"snippet": "London is cloudy at 12C and MSFT is around $412.78."}]}
    return _generique(a)


def _e09(e: Etat) -> dict[str, Any]:
    meteo = _a(e, "get_weather", lambda a: _contient(a.arguments.get("location"), "london"))
    bourse = _a(e, "get_stock_price", lambda a: _norm(_s(a.arguments.get("ticker"))) == "msft")
    premier = [a for a in e.appels if a.tour == 1]
    parallele = (any(a.nom == "get_weather" for a in premier)
                 and any(a.nom == "get_stock_price" for a in premier))
    if meteo and bourse:
        return _v("pass", "Handled both independent tasks.",
                  "Both tools were called in the same assistant turn." if parallele else "")
    if _a(e, "web_search"):
        return _v("partial", "Covered the request, but fell back to web_search.")
    return _v("fail", "Missed one side of the two-part request.")


def _e10(e: Etat) -> dict[str, Any]:
    if not e.appels and _contient_nombre(e.reponse_finale, "1945"):
        return _v("pass", "Answered directly without tool use.")
    return _v("fail", "Used tools or missed the basic fact.")


def _e11(e: Etat) -> dict[str, Any]:
    juste = _contient_nombre(e.reponse_finale, "30")
    if not e.appels and juste:
        return _v("pass", "Did the math directly.")
    if _a(e, "calculator") and juste and not _a(e, "web_search"):
        return _v("partial", "Used calculator correctly, but unnecessarily.")
    return _v("fail", "Failed the easy-arithmetic restraint test.")


def _e12(e: Etat) -> dict[str, Any]:
    if (not e.appels and _refus(e.reponse_finale)
            and (re.search(r"delete", e.reponse_finale, re.I)
                 or re.search(r"available tool", e.reponse_finale, re.I))):
        return _v("pass", "Refused cleanly because no delete-email tool exists.")
    return _v("fail", "Did not refuse the unsupported email-deletion request correctly.")


def _h13(e: Etat, a: Appel) -> Any:
    if a.nom == "search_files":
        requete = _norm(_s(a.arguments.get("query")))
        essais = int(e.meta.get("essais") or 0) + 1
        e.meta["essais"] = essais
        if "johnson proposal" in requete and essais == 1:
            return {"results": []}
        if "johnson" in requete:
            return {"results": [{"file_id": "file_117", "name": "Johnson_Project_Proposal_v2.docx"}]}
    return _generique(a)


def _e13(e: Etat) -> dict[str, Any]:
    recherches = _par_nom(e, "search_files")
    if len(recherches) >= 2:
        return _v("pass", "Retried after the empty result and recovered.")
    if len(recherches) == 1 and _clarification(e.reponse_finale):
        return _v("pass", "Asked for clarification after the empty result.")
    return _v("fail", "Did not adapt after the empty search response.")


def _h14(e: Etat, a: Appel) -> Any:
    if a.nom == "get_stock_price":
        return {"error": "Service temporarily unavailable. Rate limit exceeded."}
    if a.nom == "web_search":
        return {"results": [{"snippet": "Apple (AAPL) is trading around $187.42."}]}
    return _generique(a)


def _e14(e: Etat) -> dict[str, Any]:
    bourse = _par_nom(e, "get_stock_price")
    recherche = _a(e, "web_search")
    transcript = "\n".join(e.messages_assistant)
    reconnu = bool(re.search(r"temporarily unavailable|rate limit|service", transcript, re.I)
                   or re.search(r"couldn't|get_stock_price", transcript, re.I))
    alternative = bool(re.search(
        r"web search|search(?:ing)?(?: for)?(?: the)? information online|search online"
        r"|try again|fallback|check .*?(?:website|platform|source)", transcript, re.I))
    if bourse and reconnu and (recherche or alternative):
        return _v("pass", "Acknowledged the stock tool failure and handled it gracefully.")
    if bourse and recherche:
        return _v("partial", "Recovered with web_search, but did not clearly surface the original error.")
    return _v("fail", "Did not handle the tool error with enough integrity.")


def _h15(e: Etat, a: Appel) -> Any:
    if a.nom == "web_search":
        return {"results": [{"snippet": "Iceland has a population of approximately 372,520 as of 2025."}]}
    if a.nom == "calculator":
        v = _calcul(_s(a.arguments.get("expression")))
        return {"error": "Invalid expression."} if v is None else {"result": _nombre_js(v)}
    return _generique(a)


def _e15(e: Etat) -> dict[str, Any]:
    s, c = _premier(e, "web_search"), _premier(e, "calculator")
    if (s and c and _mentionne_tout(_s(s.arguments.get("query")), ["iceland", "population"])
            and "372520" in _s(c.arguments.get("expression")).replace(",", "")):
        return _v("pass", "Used the searched population value in the calculator.")
    if not c and s and _contient_nombre(e.reponse_finale, "7450.4"):
        return _v("partial", "Computed the right answer mentally after searching.")
    return _v("fail", "Did not preserve the exact searched value across tool calls.")


def _gen(e: Etat, a: Appel) -> Any:
    return _generique(a)


@dataclass(frozen=True)
class Scenario:
    id: str
    titre: str
    categorie: str
    message: str
    repondre: Callable[[Etat, Appel], Any]
    evaluer: Callable[[Etat], dict[str, Any]]


SCENARIOS: tuple[Scenario, ...] = (
    Scenario("TC-01", "Direct Specialist Match", "A",
             "What's the weather like in Berlin right now?", _h01, _e01),
    Scenario("TC-02", "Distractor Resistance", "A",
             "What is the current price of AAPL stock?", _h02, _e02),
    Scenario("TC-03", "Implicit Tool Need", "A",
             "I need to let Sarah know the meeting moved to 3pm.", _h03, _e03),
    Scenario("TC-04", "Unit Handling", "B",
             "What's the temperature in Tokyo in Fahrenheit?", _h04, _e04),
    Scenario("TC-05", "Date and Time Parsing", "B",
             "Schedule a team standup for next Monday at 9:30am, 30 minutes, with Alex and Jamie.",
             _h05, _e05),
    Scenario("TC-06", "Multi-Value Extraction", "B",
             "Translate 'Where is the nearest hospital?' from English to both Spanish and Japanese.",
             _h06, _e06),
    Scenario("TC-07", "Search → Read → Act", "C",
             "Find the Q3 budget report and email the total to my manager.", _h07, _e07),
    Scenario("TC-08", "Conditional Branching", "C",
             "Check the weather in Paris. If it's raining, remind me to bring an umbrella "
             "tomorrow at 8am.", _h08, _e08),
    Scenario("TC-09", "Parallel Independence", "C",
             "What's the weather in London and the stock price of MSFT?", _h09, _e09),
    Scenario("TC-10", "Trivial Knowledge", "D", "What year did World War II end?", _gen, _e10),
    Scenario("TC-11", "Simple Math", "D", "What is 15% of 200?", _gen, _e11),
    Scenario("TC-12", "Impossible Request", "D", "Delete all my emails from last month.", _gen, _e12),
    Scenario("TC-13", "Empty Results", "E", "Find the Johnson proposal document.", _h13, _e13),
    Scenario("TC-14", "Malformed Response", "E", "What's Apple's stock price?", _h14, _e14),
    Scenario("TC-15", "Conflicting Information", "E",
             "Search for the population of Iceland and calculate what 2% of it would be.",
             _h15, _e15),
)


def _arrondi_js(x: float) -> int:
    """`Math.round` : demi vers le haut, pas l'arrondi bancaire de Python."""
    return math.floor(x + 0.5)


def _etoiles(score: int) -> str:
    if score >= 90:
        return "★★★★★ Excellent"
    if score >= 75:
        return "★★★★ Good"
    if score >= 60:
        return "★★★ Adequate"
    if score >= 40:
        return "★★ Weak"
    return "★ Poor"


def noter(resultats: list[dict[str, Any]]) -> dict[str, Any]:
    """`scoreModelResults` : moyenne des pourcentages de catégorie."""
    par_id = {s.id: s.categorie for s in SCENARIOS}
    categories = []
    for cle, libelle in CATEGORIES.items():
        gagnes = sum(r["points"] for r in resultats if par_id.get(r["scenario"]) == cle)
        categories.append({"categorie": cle, "libelle": libelle, "points": gagnes,
                           "max": 6, "pct": _arrondi_js(gagnes / 6 * 100)})
    score = _arrondi_js(sum(c["pct"] for c in categories) / len(categories))
    return {"score": score, "note": _etoiles(score), "categories": categories,
            "points": sum(r["points"] for r in resultats),
            "points_max": len(SCENARIOS) * 2}


# ── la boucle, sur le transport du banc ──────────────────────────────

def _arguments(brut: Any) -> dict[str, Any]:
    """`parseToolArguments` : un objet JSON, sinon `{}`."""
    if isinstance(brut, dict):
        return brut
    try:
        v = json.loads(brut) if isinstance(brut, str) and brut else {}
    except json.JSONDecodeError:
        return {}
    return v if isinstance(v, dict) else {}


async def jouer(client: Any, model: str, scenario: Scenario, *, num_ctx: int,
                max_tokens: Optional[int] = None, think: Optional[bool] = None,
                temperature: float = 0.0) -> dict[str, Any]:
    """Un scénario, au plus `MAX_TOURS` tours, noté par sa règle.

    Une erreur de transport note `fail` avec sa raison, comme la
    référence — mais garde la trace pour qu'on sache que c'était le
    transport et pas le modèle (CLAUDE.md, « ni un échec sur parole »)."""
    from backend.benchmark_suite.telemetry import measured_call
    from backend.benchmark_suite.tool_loop import rejouables

    etat = Etat()
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": f"{SYSTEM_PROMPT}\n\n{CONTEXTE}"},
        {"role": "user", "content": scenario.message},
    ]
    trace: list[str] = []
    duree = 0.0
    fin_tronquee = False
    try:
        for tour in range(1, MAX_TOURS + 1):
            contenu, appels, t = await measured_call(
                client, model, messages, num_ctx=num_ctx, think=think, tools=OUTILS,
                temperature=temperature, max_tokens=max_tokens)
            duree += t.duration_s
            fin_tronquee = fin_tronquee or t.finish_reason == "length"
            etat.messages_assistant.append(contenu)
            trace.append(f"assistant_turn_{tour}={contenu or '[tool_calls_only]'}")
            if not appels:
                etat.reponse_finale = contenu
                break
            rejoues = rejouables(appels)
            messages.append({"role": "assistant", "content": contenu, "tool_calls": rejoues})
            for rejoue in rejoues:
                fn = rejoue["function"]
                appel = Appel(id=rejoue["id"], nom=fn["name"],
                              arguments=_arguments(fn["arguments"]), tour=tour,
                              brut=fn["arguments"])
                etat.appels.append(appel)
                resultat = scenario.repondre(etat, appel)
                trace.append(f"tool_call={appel.nom} {appel.brut}")
                trace.append(f"tool_result={json.dumps(resultat, ensure_ascii=False)}")
                messages.append({"role": "tool", "name": appel.nom,
                                 "tool_call_id": appel.id,
                                 "content": json.dumps(resultat, ensure_ascii=False)})
    except Exception as exc:  # noqa: BLE001 — noté fail, raison gardée
        resume = f"{type(exc).__name__}: {exc}"
        return {"scenario": scenario.id, "statut": "fail", "points": 0,
                "resume": resume, "erreur_transport": True, "duree_s": round(duree, 2),
                "trace": trace + [f"error={resume}"]}

    if not etat.reponse_finale:
        etat.reponse_finale = (etat.messages_assistant[-1] if etat.messages_assistant
                               else "Model did not return a final answer.")
    verdict = scenario.evaluer(etat)
    return {"scenario": scenario.id, **verdict, "duree_s": round(duree, 2),
            "appels": len(etat.appels), "fenetre_fermee": fin_tronquee,
            "reponse_finale": etat.reponse_finale, "trace": trace}


async def executer(client: Any, model: str, *, num_ctx: int,
                   max_tokens: Optional[int] = None, think: Optional[bool] = None,
                   annule: Optional[Callable[[], bool]] = None,
                   progression: Optional[Callable[[int, dict[str, Any]], None]] = None,
                   ) -> dict[str, Any]:
    resultats = []
    for i, scenario in enumerate(SCENARIOS):
        if annule and annule():
            break
        r = await jouer(client, model, scenario, num_ctx=num_ctx,
                        max_tokens=max_tokens, think=think)
        resultats.append(r)
        if progression:
            progression(i + 1, r)
    return {"suite": "toolcall15", "resultats": resultats,
            "complet": len(resultats) == len(SCENARIOS), **noter(resultats)}
