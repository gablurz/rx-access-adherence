"""Phase 7: the Streamlit app renders every page without errors from committed data only."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from saa.app import data

APP = Path(__file__).resolve().parents[1] / "app" / "streamlit_app.py"
PAGES = ("overview", "friction", "early_warning", "frm", "models")


def _page_script(page: str) -> str:
    return (
        "import streamlit as st\n"
        "from saa.app import pages\n"
        "st.set_page_config(layout='wide')\n"
        f"pages.{page}()\n"
    )


@pytest.mark.parametrize("page", PAGES)
def test_page_renders(page: str) -> None:
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_string(_page_script(page), default_timeout=60).run()
    assert not at.exception, [e.value for e in at.exception]


def test_entry_point_runs() -> None:
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not at.exception


def test_overview_blocks_mirror_overview_md() -> None:
    blocks = data.overview_blocks()
    images = [b for k, b in blocks if k == "image"]
    assert len(images) >= 5 and all(Path(p).exists() for p in images)
    assert blocks[0][0] == "md" and "# " in blocks[0][1]


def test_state_early_warning_weights_by_enrollment() -> None:
    si = pd.DataFrame(
        {
            "state_fips": ["01", "01"],
            "ingredient_key": ["a", "b"],
            "patients_2024": [100.0, 300.0],
            "newly_facing": [10.0, 0.0],
            "no_longer_facing": [0.0, 30.0],
            "barrier_2024": [0.0, 1.0],
            "barrier_2026": [0.5, 1.0],
            "enr_listing_2024": [3.0, 1.0],
            "enr_listing_2026": [3.0, 1.0],
        }
    )
    r = data.state_early_warning(si).iloc[0]
    assert r["barrier_2024"] == pytest.approx(0.25)
    assert r["barrier_2026"] == pytest.approx((0.5 * 3 + 1.0) / 4)
    assert r["newly_pct"] == pytest.approx(10 / 400)


def test_frm_extra_helped() -> None:
    sc = pd.DataFrame(
        {
            "plan": ["friction-aware", "top-volume baseline"],
            "headcount": [50, 50],
            "barrier_patients_covered": [120.0, 100.0],
            "specialty_patients_covered": [150.0, 200.0],
        }
    )
    r = data.frm_extra_helped(sc, 50, 0.1)
    assert r["gain_pct"] == pytest.approx(0.2)
    assert r["extra_helped"] == pytest.approx(2.0)
    assert r["specialty_patients_diff"] == pytest.approx(-0.25)
