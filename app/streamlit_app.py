"""Rx access & adherence explorer. Run: uv run streamlit run app/streamlit_app.py"""

import streamlit as st

from saa.app import pages

st.set_page_config(page_title="Rx access & adherence", layout="wide")
nav = st.navigation(
    [
        st.Page(pages.overview, title="Overview", url_path="overview", default=True),
        st.Page(pages.friction, title="Access friction", url_path="friction"),
        st.Page(pages.early_warning, title="Early warning", url_path="early-warning"),
        st.Page(pages.frm, title="FRM deployment", url_path="frm"),
        st.Page(pages.models, title="Models & fairness", url_path="models"),
    ]
)
st.sidebar.caption(
    "Public, de-identified data only: AHRQ MEPS and CMS Part D. "
    "Aggregates; no patient or prescriber is identifiable."
)
nav.run()
