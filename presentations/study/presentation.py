"""
Run:
  uvicorn app:app --reload --port 8000
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd
import plotly.graph_objs as go
from fastapi import FastAPI
from plotly.subplots import make_subplots

from vizsync import VizSync, vizslide, viztitle, vizsection


# ---------- Load dataset once ----------
PROJECT_ROOT = Path(__file__).resolve().parents[2]
PRESENTATION_ROOT = Path(__file__).resolve().parent
DATA_PATH = PRESENTATION_ROOT / "data" / "digital_health.csv"
LEGACY_DATA_PATH = PROJECT_ROOT / "data" / "digital_health.csv"
SLIDES_DIR = Path(__file__).resolve().parent / "slides"

if not DATA_PATH.exists() and LEGACY_DATA_PATH.exists():
    DATA_PATH = LEGACY_DATA_PATH

if not DATA_PATH.exists():
    raise FileNotFoundError(
        "Expected digital_health.csv at presentations/study/data/digital_health.csv "
        "(or legacy path data/digital_health.csv). "
        "Run the Kaggle download step documented in the README."
    )

health_df = pd.read_csv(DATA_PATH)

NUMERIC_COLS = [
    "device_hours_per_day",
    "stress_level",
    "anxiety_score",
    "happiness_score",
    "notifications_per_day",
    "phone_unlocks",
    "sleep_hours",
    "focus_score",
    "physical_activity_days",
    "social_media_mins",
    "productivity_score",
    "digital_dependence_score",
]
for col in NUMERIC_COLS:
    health_df[col] = pd.to_numeric(health_df[col], errors="coerce")

AGE_BINS = [0, 24, 34, 44, 54, 200]
AGE_LABELS = ["Under 25", "25-34", "35-44", "45-54", "55+"]
health_df["age_band_cat"] = pd.cut(
    health_df["age"],
    bins=AGE_BINS,
    labels=AGE_LABELS,
    include_lowest=True,
    ordered=True,
)
health_df["age_band"] = (
    health_df["age_band_cat"].astype(str).replace("nan", np.nan)
)
health_df["hours_bucket"] = (
    health_df["device_hours_per_day"].clip(0, 14).round().astype("Int64")
)
health_df["wellbeing_gap"] = health_df["happiness_score"] - health_df["stress_level"]
health_df["activity_days"] = (
    health_df["physical_activity_days"].clip(0, 7).round().astype("Int64")
)

income_order = (
    health_df["income_level"].dropna().value_counts().head(6).index.tolist()
)
if not income_order:
    income_order = ["Low", "Medium", "High"]

COLOR_POOL = [
    "#2563eb",
    "#f97316",
    "#16a34a",
    "#f43f5e",
    "#8b5cf6",
    "#0d9488",
    "#eab308",
    "#e11d48",
    "#14b8a6",
    "#94a3b8",
]

REGION_COORDS = {
    "Northeast": (43.0, -71.5),
    "Midwest": (42.0, -93.0),
    "South": (33.0, -86.5),
    "West": (37.5, -120.0),
    "Pacific": (38.0, -122.0),
    "Mountain": (39.0, -111.9),
    "Southeast": (32.0, -82.0),
    "Mid-Atlantic": (39.0, -76.0),
    "Southwest": (34.5, -106.0),
}


def to_plotly(fig: go.Figure) -> Dict[str, object]:
    """Convert Plotly figure to JSON-safe dict."""
    return json.loads(fig.to_json())


def discrete_colors(series: pd.Series) -> Tuple[List[str], List[str], Dict[str, str], pd.Series]:
    cleaned = series.fillna("Unknown").astype(str)
    uniques: List[str] = list(dict.fromkeys(cleaned))
    if not uniques:
        uniques = ["Unknown"]
    mapping = {label: COLOR_POOL[i % len(COLOR_POOL)] for i, label in enumerate(uniques)}
    colors = [mapping[val] for val in cleaned]
    return colors, uniques, mapping, cleaned


def annotation(text: str) -> List[Dict[str, object]]:
    return [
        dict(
            text=text,
            x=0,
            xanchor="left",
            y=1.08,
            yanchor="bottom",
            align="left",
            showarrow=False,
            font=dict(size=14, color="#0f172a"),
        )
    ]


# Instantiate VizSync BEFORE decorators use it
vs = VizSync(
    presentation_id="study",
    presentation_name="Study",
    presentation_author="Anonymous",
    presentation_password="",
    default_view_path=PRESENTATION_ROOT / "default_views.json",
)


# ---------- Slide 1 ----------
viztitle(
    vs,
    title="Digital Health",
    subtitle="An Interactive Study",
    author="Anonymous",
    context_md=str(SLIDES_DIR / "digital_health.md"),
)
vizsection(
    vs,
    title="Behavior Overview",
    subtitle="Understand general digital behavior patterns across demographics.",
    context_md=str(SLIDES_DIR / "behavior_overview.md"),
)


# ---------- Slide 3 ----------
@vizslide(
    vs,
    title="Device Hours vs Mental Health",
    kind="plotly",
    subtitle="Slide the age band and zoom device hours to see trend shifts.",
    context_md=str(SLIDES_DIR / "distribution_sliders.md"),
    layout="side-context",
)
def slide_distribution_sliders():
    slider_metrics = [
        "stress_level",
        "anxiety_score",
        "happiness_score",
        "depression_score",
        "focus_score",
        "productivity_score",
        "digital_dependence_score",
        "sleep_quality",
    ]
    metric_styles = {
        "stress_level": dict(label="Stress", color="#ef4444"),
        "anxiety_score": dict(label="Anxiety", color="#8b5cf6"),
        "happiness_score": dict(label="Happiness", color="#16a34a"),
        "depression_score": dict(label="Depression", color="#0ea5e9"),
        "focus_score": dict(label="Focus", color="#f97316"),
        "productivity_score": dict(label="Productivity", color="#2563eb"),
        "digital_dependence_score": dict(label="Digital dependence", color="#ec4899"),
        "sleep_quality": dict(label="Sleep quality", color="#0f766e"),
    }
    metric_scalers: Dict[str, Tuple[float, float]] = {}
    for metric in slider_metrics:
        if metric in ("stress_level", "anxiety_score", "happiness_score"):
            metric_scalers[metric] = (0.0, 10.0)
            continue
        series = health_df[metric].dropna()
        if series.empty:
            metric_scalers[metric] = (0.0, 10.0)
            continue
        min_val = float(series.min())
        max_val = float(series.max())
        if abs(max_val - min_val) < 1e-6:
            max_val = min_val + 1.0
        metric_scalers[metric] = (min_val, max_val)
    age_options = ["All"] + AGE_LABELS
    device_range = list(range(0, 15))
    line_payload: Dict[str, pd.DataFrame] = {}

    for age_label in age_options:
        subset = health_df
        if age_label != "All":
            subset = subset[subset["age_band"] == age_label]
        subset = subset.dropna(subset=slider_metrics + ["hours_bucket"])
        if subset.empty:
            summary = pd.DataFrame(
                {m: [np.nan] * len(device_range) for m in slider_metrics},
                index=device_range,
            )
        else:
            summary = (
                subset.groupby("hours_bucket")[slider_metrics]
                .mean()
                .reindex(device_range)
                .interpolate(method="linear", limit_direction="both")
            )
            for metric in slider_metrics:
                min_val, max_val = metric_scalers[metric]
                summary[metric] = (
                    (summary[metric] - min_val) / (max_val - min_val) * 10.0
                ).clip(lower=0.0, upper=10.0)
        line_payload[age_label] = summary

    default_age = age_options[0]
    fig = go.Figure()

    for metric in slider_metrics:
        label_text = metric_styles[metric]["label"]
        fig.add_trace(
            go.Scatter(
                x=device_range,
                y=line_payload[default_age][metric],
                mode="lines+markers",
                name=metric_styles[metric]["label"],
                marker=dict(color=metric_styles[metric]["color"], size=7),
                line=dict(color=metric_styles[metric]["color"], width=2.5),
                hovertemplate=f"Device hours: %{{x}}<br>{label_text}: %{{y:.2f}}<extra></extra>",
            )
        )

    steps = []
    for label in age_options:
        y_arrays = [line_payload[label][metric].tolist() for metric in slider_metrics]
        steps.append(
            dict(
                label=label,
                method="update",
                args=[
                    {"y": y_arrays},
                    {
                        "annotations": annotation(f"Age filter: {label}"),
                        "yaxis": dict(
                            range=[0, 10.4],
                            autorange=False,
                            dtick=2,
                            title=dict(text="Normalized average score (0-10)"),
                        ),
                    },
                ],
            )
        )

    fig.update_layout(
        template="plotly_white",
        height=560,
        margin=dict(l=70, r=40, t=80, b=80),
        sliders=[
            dict(
                active=0,
                y=-0.06,
                x=0.08,
                len=0.84,
                pad=dict(t=20),
                currentvalue=dict(prefix="Age band: "),
                steps=steps,
            )
        ],
        annotations=annotation(f"Age filter: {default_age}"),
    )
    fig.update_xaxes(
        title="Device hours per day",
        rangeslider=dict(visible=True, thickness=0.07),
        range=[0, 14],
    )
    fig.update_layout(
        yaxis=dict(
            title=dict(text="Normalized average score (0-10)"),
            range=[0, 10.4],
            autorange=False,
            dtick=2,
        )
    )

    return {"figure": to_plotly(fig)}


# ---------- Slide 5 ----------
vizsection(
    vs,
    title="Mental Health & Digital Use Correlations",
    subtitle="Goal: Reveal links between device habits and well-being.",
    context_md=str(SLIDES_DIR / "mental_health_intro.md"),
)


# ---------- Slide 6 ----------
@vizslide(
    vs,
    title="Device Hours vs Stress or Anxiety",
    kind="plotly",
    subtitle="Use the legend to choose a cohort and toggle regression lines as needed.",
    context_md=str(SLIDES_DIR / "device_stress.md"),
    layout="side-context",
)
def slide_device_vs_stress():
    cols = [
        "device_hours_per_day",
        "stress_level",
        "anxiety_score",
        "sleep_hours",
        "high_risk_flag",
        "happiness_score",
        "age",
        "age_band",
    ]
    scatter_df = health_df.dropna(subset=cols).copy()
    if len(scatter_df) > 1400:
        scatter_df = scatter_df.sample(1400, random_state=12)
    scatter_df = scatter_df.reset_index(drop=True)
    scatter_df["risk_label"] = np.where(scatter_df["high_risk_flag"] == 1, "High risk", "Balanced")
    scatter_df["sample_id"] = np.arange(len(scatter_df))

    def regression_points(df: pd.DataFrame, target: str) -> Tuple[np.ndarray, np.ndarray]:
        if df.empty:
            return np.array([]), np.array([])
        ordered = df.sort_values("device_hours_per_day")
        x = ordered["device_hours_per_day"].to_numpy()
        y = ordered[target].to_numpy()
        if len(x) < 2:
            return x, y
        coeffs = np.polyfit(x, y, deg=1)
        x_line = np.linspace(x.min(), x.max(), 50)
        y_line = coeffs[0] * x_line + coeffs[1]
        return x_line, y_line

    def build_payload(df: pd.DataFrame) -> Dict[str, List[object]]:
        if df.empty:
            return dict(
                x=[[], [], [], []],
                y=[[], [], [], []],
                customdata=[[], None, [], None],
                ids=[[], None, [], None],
            )
        ordered = df.sort_values("device_hours_per_day")
        stress_x = ordered["device_hours_per_day"].tolist()
        stress_y = ordered["stress_level"].tolist()
        anxiety_x = ordered["device_hours_per_day"].tolist()
        anxiety_y = ordered["anxiety_score"].tolist()
        custom = [
            [
                int(sid),
                risk,
                float(sleep),
                float(age),
            ]
            for sid, risk, sleep, age in zip(
                ordered["sample_id"],
                ordered["risk_label"],
                ordered["sleep_hours"],
                ordered["age"],
            )
        ]
        ids = ordered["sample_id"].astype(str).tolist()
        stress_line_x, stress_line_y = regression_points(ordered, "stress_level")
        anxiety_line_x, anxiety_line_y = regression_points(ordered, "anxiety_score")
        return dict(
            x=[stress_x, stress_line_x.tolist(), anxiety_x, anxiety_line_x.tolist()],
            y=[stress_y, stress_line_y.tolist(), anxiety_y, anxiety_line_y.tolist()],
            customdata=[custom, None, custom, None],
            ids=[ids, None, ids, None],
        )

    age_filters: List[Tuple[str, pd.DataFrame]] = [("All ages", scatter_df)]
    for label in AGE_LABELS:
        subset = scatter_df[scatter_df["age_band"] == label]
        if not subset.empty:
            age_filters.append((label, subset))

    default_label, default_df = age_filters[0]
    default_payload = build_payload(default_df)

    fig = make_subplots(
        rows=1,
        cols=2,
        shared_yaxes=False,
        horizontal_spacing=0.08,
        subplot_titles=("Stress vs device hours", "Anxiety vs device hours"),
    )
    stress_hover = (
        "Stress %{y:.1f}<br>Device %{x:.1f}h<br>"
        "Sleep %{customdata[2]:.1f}h · %{customdata[1]}<br>"
        "Age %{customdata[3]:.0f}<extra></extra>"
    )
    anxiety_hover = (
        "Anxiety %{y:.1f}<br>Device %{x:.1f}h<br>"
        "Sleep %{customdata[2]:.1f}h · %{customdata[1]}<br>"
        "Age %{customdata[3]:.0f}<extra></extra>"
    )
    fig.add_trace(
        go.Scatter(
            x=default_payload["x"][0],
            y=default_payload["y"][0],
            mode="markers",
            name="Stress",
            cliponaxis=False,
            marker=dict(color="rgba(239,68,68,0.8)", size=9, line=dict(color="#0f172a", width=0.6)),
            selected=dict(marker=dict(color="rgba(239,68,68,1.0)", size=11)),
            unselected=dict(marker=dict(opacity=0.25)),
            customdata=default_payload["customdata"][0],
            ids=default_payload["ids"][0],
            meta={"vs_link_field": 0},
            hovertemplate=stress_hover,
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=default_payload["x"][1],
            y=default_payload["y"][1],
            mode="lines",
            name="Stress regression",
            line=dict(color="#b91c1c", width=3, dash="dot"),
            hoverinfo="skip",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=default_payload["x"][2],
            y=default_payload["y"][2],
            mode="markers",
            name="Anxiety",
            cliponaxis=False,
            marker=dict(color="rgba(59,130,246,0.85)", size=9, line=dict(color="#0f172a", width=0.6)),
            selected=dict(marker=dict(color="rgba(59,130,246,1.0)", size=11)),
            unselected=dict(marker=dict(opacity=0.25)),
            customdata=default_payload["customdata"][2],
            ids=default_payload["ids"][2],
            meta={"vs_link_field": 0},
            hovertemplate=anxiety_hover,
        ),
        row=1,
        col=2,
    )
    fig.add_trace(
        go.Scatter(
            x=default_payload["x"][3],
            y=default_payload["y"][3],
            mode="lines",
            name="Anxiety regression",
            line=dict(color="#1d4ed8", width=3, dash="dot"),
            hoverinfo="skip",
        ),
        row=1,
        col=2,
    )

    slider_steps = []
    for label, subset in age_filters:
        payload = build_payload(subset)
        slider_steps.append(
            dict(
                label=label,
                method="update",
                args=[
                    {
                        "x": payload["x"],
                        "y": payload["y"],
                        "customdata": payload["customdata"],
                        "ids": payload["ids"],
                    },
                    {"annotations": annotation(f"Age filter: {label}")},
                ],
            )
        )

    fig.update_layout(
        template="plotly_white",
        height=660,
        margin=dict(l=60, r=40, t=90, b=110),
        legend=dict(orientation="h", y=1.12, x=0.5, xanchor="center"),
        dragmode="select",
        hovermode="closest",
        annotations=annotation(f"Age filter: {default_label}"),
        sliders=[
            dict(
                active=0,
                y=-0.1,
                x=0.08,
                len=0.84,
                pad=dict(t=30),
                currentvalue=dict(prefix="Age: "),
                steps=slider_steps,
            )
        ],
    )
    fig.update_xaxes(title="Device hours per day", range=[0, 14], row=1, col=1)
    fig.update_xaxes(title="Device hours per day", range=[0, 14], row=1, col=2)
    fig.update_yaxes(title="Stress score (0-10)", range=[-0.5, 10.5], row=1, col=1)
    fig.update_yaxes(title="Anxiety score (0-10)", range=[-0.5, 10.5], row=1, col=2)

    return {"figure": to_plotly(fig)}


# ---------- Slide 9 ----------
vizsection(
    vs,
    title="Lifestyle Patterns",
    subtitle="Goal: Explore routines and balance.",
    context_md=str(SLIDES_DIR / "lifestyle_patterns.md"),
)


# ---------- Slide 10 ----------
@vizslide(
    vs,
    title="Sleep vs Activity · Bubble Lens",
    kind="plotly",
    subtitle="Filter by region or age to see how stress and happiness trade off.",
    context_md=str(SLIDES_DIR / "balance_bubbles.md"),
    layout="side-context",
)
def slide_sleep_activity_bubbles():
    cols = [
        "sleep_hours",
        "physical_activity_days",
        "happiness_score",
        "stress_level",
        "region",
        "age_band",
        "age",
    ]
    bubble_df = health_df.dropna(subset=cols).copy()
    if len(bubble_df) > 900:
        bubble_df = bubble_df.sample(900, random_state=6)
    bubble_df = bubble_df.reset_index(drop=True)
    bubble_df["age_display"] = bubble_df["age"].fillna(bubble_df["age"].median())

    stress_values = bubble_df["stress_level"].dropna()
    if stress_values.empty:
        stress_floor, stress_ceiling = 0.0, 10.0
    else:
        stress_floor = float(np.floor(stress_values.min()))
        stress_ceiling = float(np.ceil(stress_values.max()))
        if stress_ceiling - stress_floor < 1e-3:
            stress_ceiling = stress_floor + 1.0
    stress_bins = np.linspace(stress_floor, stress_ceiling, num=6)
    stress_labels = [f"{start:.1f} – {end:.1f}" for start, end in zip(stress_bins[:-1], stress_bins[1:])]
    bubble_df["stress_bucket"] = pd.cut(
        bubble_df["stress_level"],
        bins=stress_bins,
        labels=stress_labels,
        include_lowest=True,
    ).astype(str)

    age_filters: List[str] = ["All age groups"]
    for label in AGE_LABELS:
        if label in bubble_df["age_band"].values:
            age_filters.append(label)

    age_min = bubble_df["age_display"].min()
    age_max = bubble_df["age_display"].max()
    if age_max - age_min < 1e-6:
        age_max = age_min + 1.0

    def size_from_age(values: pd.Series) -> List[float]:
        if values.empty:
            return []
        return np.interp(values, (age_min, age_max), (14, 42)).tolist()

    payloads: Dict[str, Dict[str, Dict[str, List[object]]]] = {}
    for age_label in age_filters:
        if age_label == "All age groups":
            age_df = bubble_df
        else:
            age_df = bubble_df[bubble_df["age_band"] == age_label]
        bucket_payload: Dict[str, Dict[str, List[object]]] = {}
        for bucket in stress_labels:
            bucket_df = age_df[age_df["stress_bucket"] == bucket]
            if bucket_df.empty:
                bucket_payload[bucket] = dict(x=[], y=[], size=[], text=[], custom=[])
                continue
            bucket_payload[bucket] = dict(
                x=bucket_df["sleep_hours"].tolist(),
                y=bucket_df["physical_activity_days"].tolist(),
                size=size_from_age(bucket_df["age_display"]),
                text=[bucket] * len(bucket_df),
                custom=np.stack(
                    [
                        bucket_df["region"],
                        bucket_df["stress_level"],
                        bucket_df["age_display"],
                        bucket_df["age_band"].fillna("Unknown"),
                    ],
                    axis=-1,
                ).tolist(),
            )
        payloads[age_label] = bucket_payload

    color_map = {bucket: COLOR_POOL[idx % len(COLOR_POOL)] for idx, bucket in enumerate(stress_labels)}
    default_age = age_filters[0]
    fig = go.Figure()
    hover_tpl = (
        "Stress band %{text}<br>"
        "Sleep %{x:.1f}h · Active %{y:.0f}d<br>"
        "Actual stress %{customdata[1]:.1f}<br>"
        "Region %{customdata[0]}<br>"
        "Age %{customdata[2]:.0f} (%{customdata[3]})<extra></extra>"
    )
    for bucket in stress_labels:
        payload = payloads[default_age][bucket]
        fig.add_trace(
            go.Scatter(
                x=payload["x"],
                y=payload["y"],
                mode="markers",
                name=bucket,
                showlegend=True,
                marker=dict(
                    size=payload["size"],
                    color=color_map[bucket],
                    sizemode="diameter",
                    opacity=0.85,
                    line=dict(color="#0f172a", width=0.4),
                ),
                customdata=payload["custom"],
                text=payload["text"],
                hovertemplate=hover_tpl,
            )
        )

    def bubble_annotations() -> List[Dict[str, object]]:
        notes = []
        notes.append(
            dict(
                text="Bubble size encodes respondent age (years)",
                x=0,
                y=1.12,
                xref="paper",
                yref="paper",
                xanchor="left",
                yanchor="bottom",
                showarrow=False,
                font=dict(size=12, color="#334155"),
            )
        )
        return notes

    slider_steps: List[Dict[str, object]] = []
    for age_label in age_filters:
        x_updates = []
        y_updates = []
        size_updates = []
        custom_updates = []
        text_updates = []
        for bucket in stress_labels:
            payload = payloads[age_label][bucket]
            x_updates.append(payload["x"])
            y_updates.append(payload["y"])
            size_updates.append(payload["size"])
            custom_updates.append(payload["custom"])
            text_updates.append(payload["text"])
        slider_steps.append(
            dict(
                label=age_label,
                method="update",
                args=[
                    {
                        "x": x_updates,
                        "y": y_updates,
                        "marker.size": size_updates,
                        "customdata": custom_updates,
                        "text": text_updates,
                    },
                    {"annotations": bubble_annotations()},
                ],
            )
        )

    fig.update_layout(
        template="plotly_white",
        height=640,
        margin=dict(l=60, r=40, t=80, b=90),
        legend=dict(title="Stress level (binned)", orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        sliders=[
            dict(
                active=0,
                y=-0.08,
                x=0.1,
                len=0.8,
                pad=dict(t=18),
                currentvalue=dict(prefix="Age band: "),
                steps=slider_steps,
            )
        ],
        annotations=bubble_annotations(),
    )
    fig.update_xaxes(title="Sleep hours (avg/night)")
    fig.update_yaxes(title="Physical activity days/week", range=[-0.5, 7.5])

    return {"figure": to_plotly(fig)}


# ---------- Slide 12 ----------
vizsection(
    vs,
    title="Digital Dependence & Productivity",
    subtitle="Goal: Identify dependence patterns across demographics.",
    context_md=str(SLIDES_DIR / "digital_dependence_intro.md"),
)


# ---------- Slide 13 ----------
@vizslide(
    vs,
    title="Dependence vs Productivity Quadrants",
    kind="plotly",
    subtitle="Locate high-dependence, low-productivity personas.",
    context_md=str(SLIDES_DIR / "dependence_scatter.md"),
    layout="side-context",
)
def slide_dependence_quadrants():
    cols = [
        "digital_dependence_score",
        "productivity_score",
        "region",
        "daily_role",
        "sleep_hours",
        "stress_level",
    ]
    sample = health_df[cols].dropna()
    if len(sample) > 1200:
        sample = sample.sample(1200, random_state=11)
    sample = sample.reset_index(drop=True)

    x_med = float(sample["digital_dependence_score"].median())
    y_med = float(sample["productivity_score"].median())

    sleep_values = sample["sleep_hours"].dropna()
    if sleep_values.empty:
        sleep_slider_values = [12.0]
    else:
        min_sleep = float(sleep_values.min())
        max_sleep = float(sleep_values.max())
        start_val = max(0, int(np.floor(min_sleep)))
        base_values = list(range(start_val, int(np.floor(max_sleep)) + 1))
        base_values.append(max_sleep)
        sleep_slider_values = sorted({float(val) for val in base_values})

    def build_payload(threshold: float) -> Dict[str, List[object]]:
        subset = sample[sample["sleep_hours"] <= threshold]
        if subset.empty:
            return dict(x=[], y=[], stress=[], custom=[])
        return dict(
            x=subset["digital_dependence_score"].tolist(),
            y=subset["productivity_score"].tolist(),
            stress=subset["stress_level"].tolist(),
            custom=np.stack(
                [
                    subset["region"],
                    subset["daily_role"],
                    subset["sleep_hours"],
                    subset["stress_level"],
                ],
                axis=-1,
            ).tolist(),
        )

    payloads = {value: build_payload(value) for value in sleep_slider_values}
    default_sleep_threshold = sleep_slider_values[-1]

    fig = go.Figure()
    hover_tpl = (
        "Dependence: %{x:.1f}<br>"
        "Productivity: %{y:.1f}<br>"
        "Region: %{customdata[0]}<br>"
        "Role: %{customdata[1]}<br>"
        "Sleep: %{customdata[2]:.1f}h<br>"
        "Stress: %{customdata[3]:.1f}<extra></extra>"
    )
    default_payload = payloads[default_sleep_threshold]
    fig.add_trace(
        go.Scatter(
            x=default_payload["x"],
            y=default_payload["y"],
            mode="markers",
            name="Respondents",
            marker=dict(
                size=9,
                color=default_payload["stress"],
                colorscale="RdYlGn_r",
                cmin=0,
                cmax=10,
                colorbar=dict(title="Stress score"),
                opacity=0.85,
                line=dict(width=0.4, color="#0f172a"),
            ),
            customdata=default_payload["custom"],
            hovertemplate=hover_tpl,
        )
    )

    slider_steps: List[Dict[str, object]] = []
    for value in sleep_slider_values:
        payload = payloads[value]
        slider_steps.append(
            dict(
                label=f"≤ {value:g}h",
                method="update",
                args=[
                    {
                        "x": [payload["x"]],
                        "y": [payload["y"]],
                        "customdata": [payload["custom"]],
                        "marker.color": [payload["stress"]],
                    },
                    {},
                ],
            )
        )

    sleep_slider = dict(
        active=len(sleep_slider_values) - 1,
        y=-0.12,
        x=0.1,
        len=0.8,
        pad=dict(t=20),
        currentvalue=dict(prefix="Sleep ≤ "),
        steps=slider_steps,
    )
    fig.add_hline(y=y_med, line=dict(color="#94a3b8", dash="dash"))
    fig.add_vline(x=x_med, line=dict(color="#94a3b8", dash="dash"))
    fig.update_layout(
        template="plotly_white",
        height=600,
        margin=dict(l=60, r=40, t=70, b=110),
        showlegend=False,
        sliders=[sleep_slider],
        xaxis_title="Digital dependence score",
        yaxis_title="Productivity score",
    )
    return {"figure": to_plotly(fig)}


# ---------- Slide 19 ----------
viztitle(
    vs,
    title="Thank You!",
    subtitle="Thanks for exploring VizSync.",
    context_md=str(SLIDES_DIR / "thank_you.md"),
)


# Expose ASGI app for Uvicorn
app: FastAPI = vs.app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
