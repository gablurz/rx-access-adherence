from __future__ import annotations

import json
from pathlib import Path

import pytest

from saa.reference import build, rxnav


def test_ndcstatus_current_and_history() -> None:
    assert rxnav.parse_ndcstatus({"ndcStatus": {"rxcui": "198145"}}) == "198145"
    obsolete = {"ndcStatus": {"rxcui": "", "ndcHistory": [
        {"activeRxcui": "", "originalRxcui": "111", "endDate": "201001"},
        {"activeRxcui": "222", "originalRxcui": "111", "endDate": "201505"},
    ]}}  # fmt: skip
    assert rxnav.parse_ndcstatus(obsolete) == "222"
    assert rxnav.parse_ndcstatus({"ndcStatus": {"status": "UNKNOWN"}}) is None
    assert rxnav.parse_ndcstatus(None) is None


def test_historystatus_combination_brand() -> None:
    js = {"rxcuiStatusHistory": {
        "metaData": {"status": "Active"},
        "attributes": {"name": "hctz / quinapril [Accuretic]", "tty": "SBD", "isBranded": "YES"},
        "definitionalFeatures": {"doseFormConcept": [{"doseFormName": "Oral Tablet"}],
                                 "doseFormGroupConcept": [{"doseFormGroupName": "Pill"}]},
        "derivedConcepts": {"ingredientConcept": [
            {"ingredientRxcui": "35208", "ingredientName": "quinapril"},
            {"ingredientRxcui": "5487", "ingredientName": "hydrochlorothiazide"}]},
    }}  # fmt: skip
    c = rxnav.parse_historystatus("809854", js)
    assert c.tty == "SBD" and c.is_branded is True and c.dose_form == "Oral Tablet"
    assert c.ingredients == [("35208", "quinapril"), ("5487", "hydrochlorothiazide")]
    assert build.ingredient_key(c.ingredients) == ("5487+35208", "hydrochlorothiazide / quinapril")


def test_historystatus_remapped_and_strength_fallback() -> None:
    remapped = {"rxcuiStatusHistory": {
        "metaData": {"status": "Remapped"}, "attributes": {"tty": "SCD"},
        "derivedConcepts": {"remappedConcept": [{"remappedRxCui": "999"}]}}}  # fmt: skip
    c = rxnav.parse_historystatus("1", remapped)
    assert c.ingredients == [] and c.remapped_to == ["999"] and c.is_branded is None
    strength = {"rxcuiStatusHistory": {"attributes": {"tty": "SCD"}, "definitionalFeatures": {
        "ingredientAndStrength": [{"activeIngredientRxcui": "8640",
                                   "activeIngredientName": "prednisone"}]}}}  # fmt: skip
    assert rxnav.parse_historystatus("2", strength).ingredients == [("8640", "prednisone")]


def test_related_atc_and_name_parsers() -> None:
    related = {"relatedGroup": {"conceptGroup": [
        {"tty": "IN", "conceptProperties": [{"rxcui": "83367", "name": "atorvastatin"}]},
        {"tty": "PIN", "conceptProperties": [{"rxcui": "83366", "name": "atorvastatin calcium"}]},
    ]}}  # fmt: skip
    assert rxnav.parse_related_ingredients(related) == [("83367", "atorvastatin")]
    atc = {"rxclassDrugInfoList": {"rxclassDrugInfo": [
        {"rxclassMinConceptItem": {"classId": "H02AB", "className": "Glucocorticoids"}},
        {"rxclassMinConceptItem": {"classId": "H02A", "className": "level 3"}},
    ]}}  # fmt: skip
    assert rxnav.parse_atc(atc) == [("H02AB", "Glucocorticoids")]
    assert rxnav.parse_name_match({"idGroup": {"rxnormId": ["83367"]}}) == "83367"
    assert rxnav.parse_name_match({"idGroup": {}}) is None
    approx = {"approximateGroup": {"candidate": [
        {"rxcui": "1", "rank": "1", "score": "9", "source": "GS"},
        {"rxcui": "2", "rank": "1", "score": "9", "source": "RXNORM"},
        {"rxcui": "3", "rank": "2", "score": "5", "source": "RXNORM"},
    ]}}  # fmt: skip
    assert rxnav.parse_approximate(approx) == ("2", 9.0)
    assert rxnav.parse_approximate({}) == (None, None)


@pytest.mark.parametrize(
    ("raw", "clean"),
    [("Amlodipine Besylate/Benazepril Hcl", "amlodipine besylate / benazepril hydrochloride"),
     ("Metformin Hcl ER", "metformin hydrochloride"),
     ("PREDNISONE", "prednisone")],
)  # fmt: skip
def test_clean_name(raw: str, clean: str) -> None:
    assert rxnav.clean_name(raw) == clean


def test_name_overlap() -> None:
    assert rxnav.name_overlap("Atorvastatin Calcium", "atorvastatin") == 1.0
    assert rxnav.name_overlap("Amlodipine/Benazepril", "amlodipine / benazepril") == 1.0
    assert rxnav.name_overlap("Rsv Vacc, Pref A", "nirsevimab") == 0.0


@pytest.mark.parametrize(
    ("form", "group"),
    [("Oral Tablet", "oral solid"), ("Extended Release Oral Capsule", "oral solid"),
     ("Oral Solution", "oral liquid"), ("Injectable Solution", "injectable"),
     ("Prefilled Syringe", "injectable"), ("Metered Dose Inhaler", "inhaled"),
     ("Ophthalmic Solution", "ophthalmic"), ("Topical Cream", "topical"),
     ("Transdermal System", "topical"), ("Nasal Spray", "other"), (None, None)],
)  # fmt: skip
def test_route_group(form: str | None, group: str | None) -> None:
    assert rxnav.route_group(form) == group


def test_rxnav_cache_then_offline(
    http_dir: tuple[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base, www = http_dir
    (www / "ndcstatus.json").write_text(json.dumps({"ndcStatus": {"rxcui": "42"}}))
    monkeypatch.setattr(rxnav, "BASE", base)
    cache = tmp_path / "cache.sqlite"
    nav = rxnav.RxNav(cache=cache, rate=1000)
    assert nav.get("/ndcstatus.json", {"ndc": "1"}) == {"ndcStatus": {"rxcui": "42"}}
    assert nav.get("/missing.json") is None  # 404 is cached as "no answer"
    nav.close()
    (www / "ndcstatus.json").unlink()
    offline = rxnav.RxNav(cache=cache, offline=True)
    assert rxnav.parse_ndcstatus(offline.get("/ndcstatus.json", {"ndc": "1"})) == "42"
    assert offline.get("/missing.json") is None
    with pytest.raises(LookupError):
        offline.get("/ndcstatus.json", {"ndc": "2"})
    offline.close()


def test_load_overrides(tmp_path: Path) -> None:
    f = tmp_path / "o.csv"
    f.write_text(
        "source,raw_name,ingredient_rxcuis,note\n"
        "partd_prescriber,Amlodipine/Benazepril,50166+18867,combo\n"
        "#comment,x,1,\n"
    )
    assert build.load_overrides(f) == {
        ("partd_prescriber", "AMLODIPINE/BENAZEPRIL"): ("18867+50166", "combo")
    }


@pytest.mark.parametrize(
    ("source", "raw", "ingredient", "ok"),
    [("partd_geo", "Elviteg/Cob/Emtri/Tenof Alafen",
      "cobicistat / elvitegravir / emtricitabine / tenofovir alafenamide", True),
     ("partd_geo", "Iloprost Tromethamine", "iloprost", True),
     ("partd_geo", "Copanlisib Di-Hcl", "eravacycline", False),
     ("partd_geo", "Syringe,needle,insuln,safe,1ml", "fenbendazole", False),
     ("meps", "ANGIOTENSIN II INHIBITORS", "angiotensin ii", False),
     ("partd_geo", "Anything", None, False)],
)  # fmt: skip
def test_accept_approximate(source: str, raw: str, ingredient: str | None, ok: bool) -> None:
    assert build.accept_approximate(source, raw, ingredient) is ok
