"""Streamlit pages. Run: `uv run streamlit run app/streamlit_app.py`."""

from __future__ import annotations

import re

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from saa.app import data
from saa.monitoring import triggers

SERIES = ("#257de0", "#f47230", "#00b894", "#f2a600")
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
MD_LINK = re.compile(r"\[([^\]]+)\]\((?!https?://)[^)]+\)")
PCT = "%{x:.0%}"


@st.cache_data
def load(name: str) -> pd.DataFrame:
    return data.table(name)


def _layout(fig: go.Figure, height: int = 420, **kw: object) -> go.Figure:
    fig.update_layout(
        template="simple_white",
        height=height,
        margin={"l": 10, "r": 10, "t": 40, "b": 10},
        font={"color": INK},
        hoverlabel={"bgcolor": "white"},
        **kw,
    )
    fig.update_xaxes(gridcolor=GRID, showgrid=True)
    fig.update_yaxes(gridcolor=GRID)
    return fig


def _caption(text: str) -> None:
    st.caption(text)


# ----------------------------------------------------------------------------- overview
def overview() -> None:
    for kind, content in data.overview_blocks():
        if kind == "image":
            st.image(content, use_container_width=True)
        else:
            # Links to other docs only work in the repo; show their text here.
            st.markdown(MD_LINK.sub(r"\1", content))


# ----------------------------------------------------------------------------- friction
def friction() -> None:
    st.title("Access friction")
    st.write("The Access Friction Score (AFS) combines prior authorization, step therapy and "
             "quantity limits on every version of a drug, its lowest tier, the patient's cost "
             "share and pharmacy-network breadth. 0 is the average formulary-drug pair in 2024; "
             "units are standard deviations.")  # fmt: skip
    cy = load("fact_class_year")
    years = sorted(cy["yr"].unique())
    c1, c2 = st.columns([1, 3])
    year = c1.select_slider("Contract year", years, value=max(years))
    top = c1.slider("Classes shown", 10, 40, 20)
    d = data.class_friction(cy, year).head(top).iloc[::-1]
    ref = cy[cy["yr"] == 2024].set_index("drug_class")["afs"]
    fig = go.Figure()
    fig.add_bar(y=d["drug_class"], x=d["afs"], orientation="h", marker_color=SERIES[0],
                name=str(year), customdata=d[["barrier", "n_ingredients"]],
                hovertemplate="%{y}<br>AFS %{x:.2f}<br>barrier %{customdata[0]:.0%}"
                              "<br>%{customdata[1]} drugs<extra></extra>")  # fmt: skip
    if year != 2024:
        fig.add_scatter(y=d["drug_class"], x=d["drug_class"].map(ref), mode="markers",
                        marker={"color": SERIES[1], "size": 9}, name="2024",
                        hovertemplate="%{y}<br>2024 AFS %{x:.2f}<extra></extra>")  # fmt: skip
    c2.plotly_chart(
        _layout(
            fig,
            28 * len(d) + 80,
            title=f"Highest-friction classes, {year}",
            legend={"orientation": "h", "y": 1.06},
        ),
        use_container_width=True,
    )
    _caption("Claims-weighted across each class's drugs (2024 Part D claims). Classes with "
             "at least 2 drugs and 100,000 claims.")  # fmt: skip

    st.subheader("Drugs")
    ing = load("dim_ingredient")
    iy = load("fact_ingredient_year")
    f1, f2, f3 = st.columns(3)
    spec = f1.toggle("Specialty drugs only")
    cls = f2.multiselect("Class", sorted(ing["drug_class"].unique()))
    name = f3.text_input("Search drug name")
    t = iy[iy["contract_year"] == year].merge(
        ing.drop(columns=["n_formularies", "n_unweighted"]), on="ingredient_key"
    )
    if spec:
        t = t[t["is_specialty"].astype(str).str.lower() == "true"]
    if cls:
        t = t[t["drug_class"].isin(cls)]
    if name:
        t = t[t["ingredient_name"].str.contains(name, case=False, na=False)]
    t = t.sort_values("afs", ascending=False)[["ingredient_name", "drug_class", "afs", "afs_eq",
                                                "barrier", "specialty_share", "n_formularies",
                                                "claims_2024"]]  # fmt: skip
    st.dataframe(t, hide_index=True, use_container_width=True, column_config={
        "afs": st.column_config.NumberColumn("AFS", format="%.2f"),
        "afs_eq": st.column_config.NumberColumn("AFS (equal weights)", format="%.2f"),
        "barrier": st.column_config.ProgressColumn("Enrollees facing PA/ST", format="percent",
                                                   min_value=0, max_value=1),
        "specialty_share": st.column_config.NumberColumn("Specialty tier", format="percent"),
        "claims_2024": st.column_config.NumberColumn("2024 claims", format="localized"),
    })  # fmt: skip

    st.subheader("Restrictions over time")
    tr = load("fact_formulary_trend")
    names = {"pa_all": "PA (every version)", "ql_all": "Quantity limit",
             "tier_4_plus": "Lowest tier 4+", "st_all": "Step therapy"}  # fmt: skip
    long = tr.melt(id_vars="release_quarter", value_vars=list(names), var_name="m",
                   value_name="share").assign(m=lambda x: x["m"].map(names))  # fmt: skip
    fig = px.line(
        long,
        x="release_quarter",
        y="share",
        color="m",
        color_discrete_sequence=SERIES,
        labels={"m": "", "release_quarter": "", "share": "Share of enrollee-drug pairs"},
    )
    fig.update_traces(hovertemplate="%{x}: %{y:.1%}")
    fig.update_yaxes(tickformat=".0%")
    st.plotly_chart(
        _layout(fig, 380, hovermode="x unified", legend={"orientation": "h", "y": 1.08}),
        use_container_width=True,
    )
    _caption("Enrollment-weighted, Part D. Q4 releases describe the next contract year.")


# ----------------------------------------------------------------------------- early warning
def early_warning() -> None:
    st.title("Early warning: restrictions rising from 2024 to 2026")
    st.write("Plans publish next year's formularies before anyone has prescribing data for that "
             "year. Applying the 2026 rules to 2024 prescribing shows where patients will newly "
             "meet prior authorization or step therapy.")  # fmt: skip
    si, ing, states = load("fact_state_ingredient"), load("dim_ingredient"), load("dim_state")
    c1, c2 = st.columns([1, 3])
    cls = c1.multiselect("Class", sorted(ing["drug_class"].unique()))
    spec = c1.toggle("Specialty drugs only")
    st_df = data.state_early_warning(si, cls, spec, ing).merge(states[["state_fips", "state"]],
                                                                on="state_fips")  # fmt: skip
    total, base = st_df["newly_facing"].sum(), st_df["patients"].sum()
    c1.metric("Patient-drug pairs newly facing a restriction", f"{total:,.0f}",
              f"{total / base:.1%} of 2024 pairs", delta_color="off")  # fmt: skip
    c1.metric("No longer facing one", f"{st_df['no_longer_facing'].sum():,.0f}")
    fig = px.choropleth(st_df, locations="state", locationmode="USA-states", scope="usa",
                        color="newly_pct", color_continuous_scale=["#cce3fd", "#0f4a96"],
                        hover_name="state", hover_data={"state": False, "newly_pct": ":.1%",
                                                        "newly_facing": ":,.0f",
                                                        "patients": ":,.0f"},
                        labels={"newly_pct": "Newly facing", "newly_facing": "Pairs",
                                "patients": "2024 pairs"})  # fmt: skip
    fig.update_coloraxes(colorbar_tickformat=".1%")
    c2.plotly_chart(_layout(fig, 430, title="Share of 2024 patient-drug pairs newly facing "
                            "PA or step therapy in 2026"), use_container_width=True)  # fmt: skip
    _caption("Differences between states are small: national plans use one formulary "
             "everywhere, so the drug matters far more than the place.")  # fmt: skip

    st.subheader("Drugs with the largest increases")
    d = data.ingredient_early_warning(si, ing)
    if cls:
        d = d[d["drug_class"].isin(cls)]
    if spec:
        d = d[d["is_specialty"].astype(str).str.lower() == "true"]
    top = d.head(15).iloc[::-1]
    pct = "{:.0%}".format
    lab = (top["ingredient_name"].str.slice(0, 40) + "  (" + top["barrier_2024"].map(pct)
           + " → " + top["barrier_2026"].map(pct) + ")")  # fmt: skip
    fig = go.Figure(
        go.Bar(
            y=lab,
            x=top["newly_facing"],
            orientation="h",
            marker_color=SERIES[0],
            hovertemplate="%{y}<br>%{x:,.0f} newly facing<extra></extra>",
        )
    )
    st.plotly_chart(_layout(fig, 30 * len(top) + 80, xaxis_title="Patient-drug pairs newly "
                            "facing PA/ST"), use_container_width=True)  # fmt: skip
    _caption("In brackets: share of enrollees whose formulary restricts every version of the "
             "drug, 2024 → 2026. Patients are 2024 Part D beneficiary-drug pairs.")  # fmt: skip


# ----------------------------------------------------------------------------- FRM
def frm() -> None:
    st.title("Field reimbursement manager (FRM) deployment")
    st.write("Two plans under the same capacity (240 visits per FRM per quarter): the usual "
             "*top-volume* targeting, and a *friction-aware* plan that favors prescribers whose "
             "specialty patients face PA or step therapy. Both are solved exactly as a "
             "mixed-integer program.")  # fmt: skip
    sc = load("fact_frm_scenarios")
    c1, c2 = st.columns([1, 3])
    head = c1.select_slider("FRM headcount", sorted(sc["headcount"].unique()), value=100)
    uplift = c1.slider("Assumed uplift per patient reached", 0.05, 0.20, 0.10, 0.01,
                       format="%.2f", help="Share of patients facing a barrier whom an FRM "
                       "helps start or stay on therapy. An assumption to replace with a "
                       "program's own number.")  # fmt: skip
    r = data.frm_extra_helped(sc, head, uplift)
    c1.metric("Patients facing a barrier reached", f"{r['barrier_opt']:,.0f}",
              f"{r['gain_pct']:+.0%} vs top-volume")  # fmt: skip
    c1.metric("Extra patients helped", f"{r['extra_helped']:,.0f}",
              f"at {uplift:.0%} uplift", delta_color="off")  # fmt: skip
    fig = go.Figure()
    for i, (plan, g) in enumerate(sc.sort_values("headcount").groupby("plan", sort=False)):
        fig.add_scatter(
            x=g["headcount"],
            y=g["barrier_patients_covered"],
            mode="lines+markers",
            name=plan,
            line={"color": SERIES[i], "width": 2},
            marker={"size": 9},
            hovertemplate="%{x} FRMs: %{y:,.0f}<extra>" + plan + "</extra>",
        )
    fig.add_vline(x=head, line_color=INK2, line_dash="dot")
    c2.plotly_chart(
        _layout(
            fig,
            400,
            xaxis_title="FRM headcount",
            yaxis_title="Specialty patients facing PA/ST at covered prescribers",
            legend={"orientation": "h", "y": 1.08},
        ),
        use_container_width=True,
    )
    _caption(f"At {head} FRMs the friction-aware plan covers "
             f"{abs(r['specialty_patients_diff']):.0%} "
             f"{'fewer' if r['specialty_patients_diff'] < 0 else 'more'} specialty patients in "
             "total: it skips high-volume prescribers whose drugs carry no barrier.")  # fmt: skip

    al = load("fact_frm_allocation")
    st.subheader("FRMs by state at 100")
    piv = al.pivot_table(
        index="state", columns="plan", values="frms", aggfunc="sum", fill_value=0
    ).sort_values("friction-aware", ascending=False)
    fig = go.Figure()
    for i, plan in enumerate(["friction-aware", "top-volume baseline"]):
        fig.add_bar(x=piv.index, y=piv[plan], name=plan, marker_color=SERIES[i])
    st.plotly_chart(
        _layout(
            fig,
            360,
            barmode="group",
            bargap=0.25,
            bargroupgap=0.05,
            legend={"orientation": "h", "y": 1.1},
        ),
        use_container_width=True,
    )
    st.subheader("Flagged prescribers by specialty")
    fl = load("fact_prescriber_flags").drop(columns=["n_unweighted"])
    st.dataframe(fl, hide_index=True, use_container_width=True)
    _caption("Top 10% of prescribers with 50+ specialty claims, ranked by patients whose 2026 "
             "formulary restricts the drug. Counts only; no prescriber is named.")  # fmt: skip


# ----------------------------------------------------------------------------- models
def models() -> None:
    st.title("Model monitoring and fairness")
    sub, met = load("fact_model_subgroups"), load("fact_model_metrics")
    labels = {"L1": "L1: stops a new drug", "L2": "L2: low adherence", "L3": "L3: high cost burden"}
    lab = st.radio("Model", list(labels), format_func=labels.get, horizontal=True)
    m = met[(met["label"] == lab) & (met["model"] == "lightgbm")
            & (met["split"].str.startswith("test ("))].iloc[0]  # fmt: skip
    a = sub[(sub["label"] == lab) & (sub["dimension"] == "overall")].iloc[0]
    c = st.columns(4)
    c[0].metric("Test AUROC", f"{m['auroc']:.3f}")
    c[1].metric("Lift, top 10%", f"{m['lift_top10']:.2f}x")
    off = triggers.outside(a["obs_exp"], triggers.OBS_EXP)
    c[2].metric(
        "Observed / expected",
        f"{a['obs_exp']:.2f}",
        "recalibrate" if off else None,
        delta_color="inverse",
        delta_arrow="off",
        help=f"Recalibrate outside {triggers.OBS_EXP[0]}-{triggers.OBS_EXP[1]}",
    )
    c[3].metric("Events caught by a top-20% list", f"{a['tpr']:.0%}")

    st.subheader("Who an outreach list reaches")
    s = sub[(sub["label"] == lab) & (sub["dimension"] != "overall") & (sub["n"] >= 100)
            & (sub["group"] != "unknown")].copy()  # fmt: skip
    s["row"] = s["dimension"].str.replace("_", " ").str.capitalize() + ": " + s["group"]
    s = s.iloc[::-1]
    fig = go.Figure(go.Scatter(x=s["tpr"], y=s["row"], mode="markers",
                               marker={"color": SERIES[0], "size": 11},
                               customdata=s[["n", "base_rate", "auroc", "obs_exp"]],
                               hovertemplate="%{y}<br>caught %{x:.0%}<br>n %{customdata[0]:,}"
                                             "<br>event rate %{customdata[1]:.0%}<br>AUROC "
                                             "%{customdata[2]:.3f}<br>obs/exp %{customdata[3]:.2f}"
                                             "<extra></extra>"))  # fmt: skip
    fig.add_vline(
        x=a["tpr"],
        line_dash="dash",
        line_color=INK2,
        annotation_text=f"all: {a['tpr']:.0%}",
        annotation_font_color=INK2,
    )
    fig.update_xaxes(range=[0, 1], tickformat=".0%")
    st.plotly_chart(_layout(fig, 26 * len(s) + 100, xaxis_title="Share of the group's events "
                            "on a top-20% list (TPR)"), use_container_width=True)  # fmt: skip
    _caption("Unweighted, held-out test panel; groups with n >= 100. Race/ethnicity is not a "
             "model input and is used only for this audit.")  # fmt: skip
    st.dataframe(
        sub[sub["label"] == lab].drop(columns=["label", "threshold", "n_unweighted"]),
        hide_index=True,
        use_container_width=True,
    )
