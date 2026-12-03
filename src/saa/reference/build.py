"""Build the drug reference tables in silver/ref from bronze codes + RxNav.

Inputs are drug codes and names only (MEPS RXNDC/RXDRGNAM, formulary RXCUI, prescriber and
spending generic names); nothing about persons leaves the bronze files.

Outputs (silver/ref/*.parquet):
  ndc_rxcui        NDC-11 -> RxCUI
  rxcui_concept    RxCUI -> name, TTY, brand flag, dose form, route group, ingredient key
  name_ingredient  (source, generic name) -> ingredient key, with match method and QA score
  ingredient_atc   single ingredient -> ATC level-4 classes
  ingredient       ingredient key -> name, components (IN RxCUIs)

An "ingredient key" is the sorted list of IN RxCUIs joined by "+", so a combination product
(e.g. lisinopril + hydrochlorothiazide) is its own unit, as in PLAN.md section 4.
"""

from __future__ import annotations

import csv
import logging
from pathlib import Path
from typing import Any

import pandas as pd

from saa import config
from saa.ingest.convert import duck
from saa.reference import rxnav
from saa.reference.rxnav import Concept, RxNav

log = logging.getLogger(__name__)

OVERRIDES = Path(__file__).with_name("name_overrides.csv")
OVERLAP_REVIEW = 0.5  # name matches below this word overlap are listed for review


def ref_dir() -> Path:
    return config.SILVER_DIR / "ref"


def _bronze(glob: str) -> str:
    return (config.BRONZE_DIR / glob).as_posix()


def collect_codes() -> tuple[list[str], list[str], dict[str, list[str]]]:
    """Distinct NDCs (MEPS), RxCUIs (formulary files) and generic names by source."""
    con = duck()
    pmed = f"read_parquet('{_bronze('meps/pmed/*.parquet')}', union_by_name=true)"
    ndcs = [r[0] for r in con.execute(
        f"SELECT DISTINCT RXNDC FROM {pmed} WHERE regexp_matches(RXNDC, '^[0-9]{{11}}$')"
    ).fetchall()]  # fmt: skip
    rx_sources = ["basic_drugs_formulary", "excluded_drugs", "indication_based_coverage"]
    rxcuis: set[str] = set()
    for s in rx_sources:
        rxcuis |= {r[0] for r in con.execute(
            f"SELECT DISTINCT trim(RXCUI) FROM read_parquet('{_bronze(f'cms/spuf/{s}/*.parquet')}',"
            " union_by_name=true) WHERE RXCUI IS NOT NULL AND trim(RXCUI) <> ''"
        ).fetchall()}  # fmt: skip
    names: dict[str, list[str]] = {}
    names["meps"] = [r[0] for r in con.execute(
        f"SELECT DISTINCT RXDRGNAM FROM {pmed} WHERE RXDRGNAM NOT LIKE '-%'"
    ).fetchall()]  # fmt: skip
    cms_name_files = {
        "partd_prescriber": "cms/prescriber_provider_drug/*.parquet",
        "partd_geo": "cms/prescriber_geo_drug/*.parquet",
        "partd_spending": "cms/spending_by_drug/*.parquet",
    }
    for src, g in cms_name_files.items():
        names[src] = [r[0] for r in con.execute(
            f"SELECT DISTINCT Gnrc_Name FROM read_parquet('{_bronze(g)}', union_by_name=true)"
            " WHERE Gnrc_Name IS NOT NULL"
        ).fetchall()]  # fmt: skip
    con.close()
    return sorted(ndcs), sorted(rxcuis), names


def resolve_concepts(nav: RxNav, rxcuis: set[str]) -> dict[str, Concept]:
    """historystatus for each RxCUI; follow remaps once; fill ingredients via related IN."""
    out: dict[str, Concept] = {}
    todo = set(rxcuis)
    for _hop in range(2):
        todo -= out.keys()
        if not todo:
            break
        ids = sorted(todo)
        log.info("rxnav historystatus: %d concepts", len(ids))
        for rid, js in zip(ids, nav.get_many((f"/rxcui/{r}/historystatus.json", None)
                                             for r in ids), strict=True):  # fmt: skip
            out[rid] = rxnav.parse_historystatus(rid, js)
        todo = {t for c in out.values() if not c.ingredients for t in c.remapped_to}
    for c in out.values():  # remapped concepts inherit the target's ingredients
        if not c.ingredients:
            for t in c.remapped_to:
                if t in out and out[t].ingredients:
                    c.ingredients = out[t].ingredients
                    c.dose_form = c.dose_form or out[t].dose_form
                    break
    for c in out.values():
        if c.tty == "IN" and not c.ingredients:
            c.ingredients = [(c.rxcui, c.name or "")]
    need = sorted(r for r, c in out.items() if not c.ingredients)
    log.info("rxnav related IN: %d concepts", len(need))
    for rid, js in zip(need, nav.get_many((f"/rxcui/{r}/related.json", {"tty": "IN"})
                                          for r in need), strict=True):  # fmt: skip
        out[rid].ingredients = rxnav.parse_related_ingredients(js)
    return out


def ingredient_key(ingr: list[tuple[str, str]]) -> tuple[str | None, str | None]:
    if not ingr:
        return None, None
    by_id = sorted(ingr, key=lambda x: int(x[0]))
    by_name = sorted(ingr, key=lambda x: x[1].lower())
    return "+".join(i for i, _ in by_id), " / ".join(n.lower() for _, n in by_name)


def match_names(nav: RxNav, names: list[str]) -> dict[str, tuple[str | None, str, float | None]]:
    """name -> (rxcui, method, score). Normalized exact match first, then approximate."""
    cleaned = {n: rxnav.clean_name(n) for n in names}
    uniq = sorted(set(cleaned.values()))
    exact = dict(zip(uniq, (rxnav.parse_name_match(js) for js in nav.get_many(
        ("/rxcui.json", {"name": c, "search": "2"}) for c in uniq)), strict=True))  # fmt: skip
    miss = [c for c in uniq if not exact[c]]
    approx = dict(zip(miss, (rxnav.parse_approximate(js) for js in nav.get_many(
        ("/approximateTerm.json", {"term": c, "maxEntries": "4", "option": "1"})
        for c in miss)), strict=True))  # fmt: skip
    out: dict[str, tuple[str | None, str, float | None]] = {}
    for n, c in cleaned.items():
        if exact[c]:
            out[n] = (exact[c], "normalized", None)
        else:
            rid, score = approx[c]
            out[n] = (rid, "approximate" if rid else "none", score)
    return out


def accept_approximate(source: str, raw_name: str, ingredient_name: str | None) -> bool:
    """Keep an approximate (fuzzy) name match only when it is plausibly the same drug.

    MEPS generic names that fail an exact match are mostly Multum *class* names (e.g.
    "ANTIDIABETIC COMBINATIONS"), so fuzzy matches are never used for MEPS. For CMS names,
    which are abbreviated ("Elviteg/Cob/Emtri/Tenof Alafen"), accept when at least half of
    the ingredient's words appear in the name, or a name word shares its first 4 letters
    with an ingredient word.
    """
    if source == "meps" or not ingredient_name:
        return False
    if rxnav.name_overlap(raw_name, ingredient_name) >= OVERLAP_REVIEW:
        return True
    q = {w[:4] for w in rxnav.clean_name(raw_name).replace("-", " ").split() if len(w) >= 4}
    ing = {w[:4] for w in ingredient_name.lower().replace("/", " ").split() if len(w) >= 4}
    return bool(q & ing)


def load_overrides(path: Path = OVERRIDES) -> dict[tuple[str, str], tuple[str, str]]:
    """(source or '*', raw name upper) -> (ingredient key, note)."""
    if not path.exists():
        return {}
    with path.open(encoding="utf-8", newline="") as f:
        return {
            (r["source"].strip(), r["raw_name"].strip().upper()):
                ("+".join(sorted(r["ingredient_rxcuis"].split("+"), key=int)), r.get("note", ""))
            for r in csv.DictReader(f)
            if not r["source"].startswith("#")
        }  # fmt: skip


def build(*, offline: bool = False) -> dict[str, int]:
    """Fetch (or reuse cached) RxNav answers and write the silver/ref tables."""
    out_dir = ref_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    ndcs, form_rxcuis, names = collect_codes()
    log.info("codes: %d NDCs, %d formulary RxCUIs, names %s", len(ndcs), len(form_rxcuis),
             {k: len(v) for k, v in names.items()})  # fmt: skip
    nav = RxNav(offline=offline)
    try:
        log.info("rxnav ndcstatus: %d NDCs", len(ndcs))
        ndc_rx = dict(zip(ndcs, (rxnav.parse_ndcstatus(js) for js in nav.get_many(
            ("/ndcstatus.json", {"ndc": n}) for n in ndcs)), strict=True))  # fmt: skip

        all_names = sorted({n for v in names.values() for n in v})
        name_rx = match_names(nav, all_names)

        wanted = set(form_rxcuis) | {r for r in ndc_rx.values() if r}
        wanted |= {r for r, _, _ in name_rx.values() if r}
        concepts = resolve_concepts(nav, wanted)

        overrides = load_overrides()
        override_ids = {i for k, _ in overrides.values() for i in k.split("+")}
        singles = sorted({i for c in concepts.values() for i, _ in c.ingredients} | override_ids)
        log.info("rxclass ATC: %d ingredients", len(singles))
        atc = dict(zip(singles, (rxnav.parse_atc(js) for js in nav.get_many(
            ("/rxclass/class/byRxcui.json", {"rxcui": i, "relaSource": "ATC"})
            for i in singles)), strict=True))  # fmt: skip
        # Names for override-only ingredients.
        missing_names = sorted(override_ids - {i for c in concepts.values()
                                               for i, _ in c.ingredients})  # fmt: skip
        extra = resolve_concepts(nav, set(missing_names)) if missing_names else {}
    finally:
        log.info("rxnav: %d fetched, %d cache hits", nav.fetched, nav.hits)
        nav.close()

    ing_name: dict[str, str] = {}
    for c in list(concepts.values()) + list(extra.values()):
        for i, n in c.ingredients:
            ing_name.setdefault(i, n.lower())

    rows_concept: list[dict[str, Any]] = []
    for c in concepts.values():
        key, nm = ingredient_key(c.ingredients)
        rows_concept.append({
            "rxcui": c.rxcui, "concept_name": c.name, "tty": c.tty, "status": c.status,
            "is_branded": c.is_branded, "dose_form": c.dose_form,
            "route_group": rxnav.route_group(c.dose_form),
            "ingredient_key": key, "ingredient_name": nm, "n_ingredients": len(c.ingredients),
        })  # fmt: skip
    df_concept = pd.DataFrame(rows_concept)
    key_of = {r["rxcui"]: r["ingredient_key"] for r in rows_concept}
    name_of = {r["rxcui"]: r["ingredient_name"] for r in rows_concept}

    df_ndc = pd.DataFrame({"ndc11": list(ndc_rx), "rxcui": list(ndc_rx.values())})

    rows_name = []
    for src, lst in names.items():
        for n in lst:
            rid, method, score = name_rx[n]
            key, nm = key_of.get(rid or ""), name_of.get(rid or "")
            if method == "approximate" and not accept_approximate(src, n, nm):
                key, method = None, "rejected"
            ov = overrides.get((src, n.upper())) or overrides.get(("*", n.upper()))
            if ov:
                key, method = ov[0], "override"
                nm = " / ".join(sorted(ing_name.get(i, i) for i in key.split("+")))
            rows_name.append({
                "source": src, "raw_name": n, "clean_name": rxnav.clean_name(n),
                "matched_rxcui": rid, "method": method, "score": score,
                "ingredient_key": key, "ingredient_name": nm,
                "name_overlap": rxnav.name_overlap(n, nm) if isinstance(nm, str) else None,
            })  # fmt: skip
    df_name = pd.DataFrame(rows_name)

    df_atc = pd.DataFrame(
        [
            {"ingredient_rxcui": i, "ingredient_name": ing_name.get(i), "atc4": a, "atc4_name": an}
            for i, lst in atc.items()
            for a, an in lst
        ]  # fmt: skip
    )
    keys = set(df_concept.ingredient_key.dropna()) | set(df_name.ingredient_key.dropna())
    df_ing = pd.DataFrame([
        {"ingredient_key": k, "n_ingredients": len(k.split("+")),
         "ingredient_name": " / ".join(sorted(ing_name.get(i, i) for i in k.split("+")))}
        for k in sorted(keys)
    ])  # fmt: skip

    tables = {"ndc_rxcui": df_ndc, "rxcui_concept": df_concept, "name_ingredient": df_name,
              "ingredient_atc": df_atc, "ingredient": df_ing}  # fmt: skip
    for name, df in tables.items():
        df.to_parquet(out_dir / f"{name}.parquet", index=False)
    review = df_name[
        (df_name.method != "override")
        & (df_name.ingredient_key.isna() | (df_name.name_overlap.fillna(0) < OVERLAP_REVIEW))
    ]
    review.to_csv(out_dir / "name_review.csv", index=False)
    log.info("name matches to review: %d (see %s)", len(review), out_dir / "name_review.csv")
    return {k: len(v) for k, v in tables.items()}
