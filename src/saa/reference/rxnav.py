"""NLM RxNav / RxClass client with an on-disk cache, plus pure parsers for its JSON.

Only public drug codes and drug names are sent (NDCs, RxCUIs, generic names); no person data.
Every response is cached in SQLite under `raw/rxnav/`, so reruns are offline and give the same
answer even after RxNorm's monthly update. NLM asks clients to stay under 20 requests/second;
we default to 12.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from saa import config
from saa.ingest.http import client, with_retries

log = logging.getLogger(__name__)

BASE = "https://rxnav.nlm.nih.gov/REST"
Json = dict[str, Any]


class RxNav:
    """Thread-safe cached GET client for the RxNav REST API."""

    def __init__(
        self, cache: Path | None = None, rate: float = 12.0, offline: bool = False
    ) -> None:
        self.cache_path = cache or config.RAW_DIR / "rxnav" / "cache.sqlite"
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.cache_path, check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS resp (key TEXT PRIMARY KEY, status INTEGER, body TEXT,"
            " fetched_at TEXT)"
        )
        self._lock = threading.Lock()
        self._rate_lock = threading.Lock()
        self._interval = 1.0 / rate
        self._next = 0.0
        self._local = threading.local()
        self.offline = offline
        self.hits = 0
        self.fetched = 0

    @staticmethod
    def key(path: str, params: dict[str, str] | None = None) -> str:
        q = "&".join(f"{k}={v}" for k, v in sorted((params or {}).items()))
        return f"{path}?{q}" if q else path

    def _client(self) -> httpx.Client:
        c: httpx.Client | None = getattr(self._local, "client", None)
        if c is None:
            c = client(60)
            self._local.client = c
        return c

    def _throttle(self) -> None:
        with self._rate_lock:
            now = time.monotonic()
            wait = self._next - now
            self._next = max(now, self._next) + self._interval
        if wait > 0:
            time.sleep(wait)

    def get(self, path: str, params: dict[str, str] | None = None) -> Json | None:
        """GET `BASE + path` as JSON. Returns None for 4xx (e.g. unknown code)."""
        k = self.key(path, params)
        with self._lock:
            row = self._db.execute("SELECT status, body FROM resp WHERE key = ?", (k,)).fetchone()
        if row is not None:
            self.hits += 1
            return json.loads(row[1]) if row[0] == 200 and row[1] else None
        if self.offline:
            raise LookupError(f"not cached and offline: {k}")

        def _fetch() -> httpx.Response:
            self._throttle()
            r = self._client().get(BASE + path, params=params)
            if r.status_code >= 500 or r.status_code == 429:
                r.raise_for_status()
            return r

        r = with_retries(_fetch, attempts=6, what=f"rxnav {k}")
        body = r.text if r.status_code == 200 else ""
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO resp VALUES (?, ?, ?, datetime('now'))",
                (k, r.status_code, body),
            )
            self.fetched += 1
            if self.fetched % 500 == 0:
                self._db.commit()
                log.info("rxnav: %d fetched, %d cached hits", self.fetched, self.hits)
        return json.loads(body) if body else None

    def get_many(
        self, reqs: Iterable[tuple[str, dict[str, str] | None]], workers: int = 8
    ) -> list[Json | None]:
        reqs = list(reqs)
        with ThreadPoolExecutor(workers) as ex:
            out = list(ex.map(lambda r: self.get(*r), reqs))
        with self._lock:
            self._db.commit()
        return out

    def close(self) -> None:
        with self._lock:
            self._db.commit()
            self._db.close()


# --------------------------------------------------------------------------- parsers
def parse_ndcstatus(js: Json | None) -> str | None:
    """RxCUI for an NDC (current concept, following NDC history for obsolete NDCs)."""
    st = (js or {}).get("ndcStatus") or {}
    if st.get("rxcui"):
        return str(st["rxcui"])
    hist = st.get("ndcHistory") or []
    for h in sorted(hist, key=lambda h: h.get("endDate") or "", reverse=True):
        if h.get("activeRxcui"):
            return str(h["activeRxcui"])
    for h in hist:
        if h.get("originalRxcui"):
            return str(h["originalRxcui"])
    return None


@dataclass
class Concept:
    rxcui: str
    name: str | None = None
    tty: str | None = None
    status: str | None = None
    is_branded: bool | None = None
    dose_form: str | None = None
    dose_form_groups: list[str] = field(default_factory=list)
    ingredients: list[tuple[str, str]] = field(default_factory=list)  # (rxcui, name)
    remapped_to: list[str] = field(default_factory=list)


def parse_historystatus(rxcui: str, js: Json | None) -> Concept:
    h = (js or {}).get("rxcuiStatusHistory") or {}
    meta, attrs = h.get("metaData") or {}, h.get("attributes") or {}
    feats, derived = h.get("definitionalFeatures") or {}, h.get("derivedConcepts") or {}
    forms = feats.get("doseFormConcept") or []
    ingr = [
        (str(i["ingredientRxcui"]), i.get("ingredientName") or "")
        for i in derived.get("ingredientConcept") or []
        if i.get("ingredientRxcui")
    ]
    if not ingr:  # some concepts carry only ingredient-and-strength
        seen: dict[str, str] = {}
        for s in feats.get("ingredientAndStrength") or []:
            rid = s.get("activeIngredientRxcui") or s.get("baseRxcui")
            if rid:
                seen[str(rid)] = s.get("activeIngredientName") or s.get("baseName") or ""
        ingr = list(seen.items())
    remap = [
        str(r["remappedRxCui"])
        for r in derived.get("remappedConcept") or []
        if r.get("remappedRxCui")
    ]
    remap += [
        str(q["quantifiedRxcui"])
        for q in derived.get("quantifiedConcept") or []
        if q.get("quantifiedRxcui")
    ]
    branded = attrs.get("isBranded")
    return Concept(
        rxcui=rxcui,
        name=attrs.get("name") or None,
        tty=attrs.get("tty") or None,
        status=meta.get("status") or None,
        is_branded=None if branded in (None, "") else branded == "YES",
        dose_form=forms[0].get("doseFormName") if forms else None,
        dose_form_groups=[
            g.get("doseFormGroupName", "") for g in feats.get("doseFormGroupConcept") or []
        ],
        ingredients=sorted(set(ingr)),
        remapped_to=remap,
    )


def parse_related_ingredients(js: Json | None) -> list[tuple[str, str]]:
    """IN concepts from `/rxcui/{id}/related.json?tty=IN`."""
    out: set[tuple[str, str]] = set()
    for grp in ((js or {}).get("relatedGroup") or {}).get("conceptGroup") or []:
        if grp.get("tty") == "IN":
            for p in grp.get("conceptProperties") or []:
                out.add((str(p["rxcui"]), p.get("name") or ""))
    return sorted(out)


def parse_atc(js: Json | None) -> list[tuple[str, str]]:
    """Level-4 ATC classes (5-character codes) from RxClass `class/byRxcui`."""
    out: set[tuple[str, str]] = set()
    for d in ((js or {}).get("rxclassDrugInfoList") or {}).get("rxclassDrugInfo") or []:
        item = d.get("rxclassMinConceptItem") or {}
        cid = item.get("classId") or ""
        if len(cid) == 5:
            out.add((cid, item.get("className") or ""))
    return sorted(out)


def parse_name_match(js: Json | None) -> str | None:
    """First RxCUI from `/rxcui.json?name=...&search=2` (normalized string match)."""
    ids = ((js or {}).get("idGroup") or {}).get("rxnormId") or []
    return str(ids[0]) if ids else None


def parse_approximate(js: Json | None) -> tuple[str | None, float | None]:
    """Best `approximateTerm` candidate, preferring RxNorm-sourced rows among the top rank."""
    cands = ((js or {}).get("approximateGroup") or {}).get("candidate") or []
    if not cands:
        return None, None
    top = min(int(c.get("rank", 99)) for c in cands)
    best = [c for c in cands if int(c.get("rank", 99)) == top]
    pick = next((c for c in best if c.get("source") == "RXNORM"), best[0])
    return str(pick["rxcui"]), float(pick.get("score") or 0)


ROUTE_GROUPS: list[tuple[str, str]] = [
    # (substring of RxNorm dose form, route group). First match wins; order matters.
    ("inhal", "inhaled"),
    ("injec", "injectable"),
    ("prefilled syringe", "injectable"),
    ("auto-injector", "injectable"),
    ("pen injector", "injectable"),
    ("cartridge", "injectable"),
    ("ophthalmic", "ophthalmic"),
    ("otic", "other"),
    ("nasal", "other"),
    ("transdermal", "topical"),
    ("topical", "topical"),
    ("cream", "topical"),
    ("ointment", "topical"),
    ("gel", "topical"),
    ("lotion", "topical"),
    ("shampoo", "topical"),
    ("oral solution", "oral liquid"),
    ("oral suspension", "oral liquid"),
    ("syrup", "oral liquid"),
    ("elixir", "oral liquid"),
    ("oral liquid", "oral liquid"),
    ("tablet", "oral solid"),
    ("capsule", "oral solid"),
    ("pill", "oral solid"),
    ("lozenge", "oral solid"),
    ("oral", "oral solid"),
]


def route_group(dose_form: str | None) -> str | None:
    """Map an RxNorm dose form to the plan's route groups (PLAN.md section 4)."""
    if not dose_form:
        return None
    d = dose_form.lower()
    return next((g for sub, g in ROUTE_GROUPS if sub in d), "other")


# Abbreviations in CMS generic names; release-type suffixes don't change the ingredient.
_ABBREV = {"hcl": "hydrochloride", "hbr": "hydrobromide", "er": "", "dr": "", "xr": "",
           "xl": "", "sr": "", "pf": ""}  # fmt: skip


def clean_name(name: str) -> str:
    """Light normalization of CMS/MEPS generic names before an RxNav name search."""
    toks = name.lower().replace("/", " / ").replace(",", " ").split()
    return " ".join(t for t in (_ABBREV.get(t, t) for t in toks) if t)


def name_overlap(query: str, ingredient_name: str) -> float:
    """Share of the matched ingredient's words that appear in the query (QA for name matches)."""
    q = set(clean_name(query).replace("-", " ").split())
    words = [w for w in ingredient_name.lower().replace("/", " ").replace("-", " ").split()]
    return sum(w in q for w in words) / len(words) if words else 0.0
