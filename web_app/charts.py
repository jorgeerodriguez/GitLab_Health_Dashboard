"""Interactive Plotly visualization suite for GitLab Health & Engineering Intelligence."""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots

# Unified Design Tokens
BRAND = "#2563eb"
BRAND_LIGHT = "#93c5fd"
OK = "#059669"
WARN = "#d97706"
ERR = "#dc2626"
CRITICAL = "#991b1b"
PURPLE = "#7c3aed"
SLATE = "#64748b"
GRID = "#e2e8f0"
INK = "#0f172a"

RISK_COLORS = {
    "critical": CRITICAL,
    "high": ERR,
    "warn": WARN,
    "medium": WARN,
    "low": OK,
    "info": BRAND,
    "unknown": SLATE,
}


def _apply_clean_layout(fig: go.Figure, height: int = 340, title: str | None = None) -> go.Figure:
    fig.update_layout(
        template="plotly_white",
        height=height,
        title=dict(text=title, font=dict(size=14, color=INK)) if title else None,
        margin=dict(l=16, r=16, t=38 if title else 16, b=24),
        font=dict(family="-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, sans-serif", size=12, color=INK),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
    )
    fig.update_xaxes(gridcolor=GRID, zeroline=False)
    fig.update_yaxes(gridcolor=GRID, zeroline=False)
    return fig


def sparkline_figure(history: list[tuple[str, float]], good: str, trend: str) -> go.Figure:
    """Compact inline sparkline for KPI cards."""
    xs = [p for p, _ in history]
    ys = [v for _, v in history]
    line_color = OK if trend == "better" else (ERR if trend == "worse" else BRAND)
    fill_rgba = (
        "rgba(5, 150, 105, 0.12)" if trend == "better"
        else "rgba(220, 38, 38, 0.12)" if trend == "worse"
        else "rgba(37, 99, 235, 0.10)"
    )
    fig = go.Figure(
        go.Scatter(
            x=xs,
            y=ys,
            mode="lines+markers",
            line=dict(color=line_color, width=2),
            marker=dict(size=[4] * (len(xs) - 1) + [7], color=line_color),
            fill="tozeroy",
            fillcolor=fill_rgba,
            hovertemplate="%{x}: <b>%{y:,.1f}</b><extra></extra>",
        )
    )
    fig.update_layout(
        template="plotly_white",
        height=54,
        margin=dict(l=2, r=2, t=4, b=2),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        showlegend=False,
        xaxis=dict(visible=False, fixedrange=True),
        yaxis=dict(visible=False, fixedrange=True),
    )
    return fig


def monthly_activity_chart(monthly_df: pd.DataFrame) -> go.Figure:
    """12-month Delivery & Review Depth dual-axis chart."""
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    if monthly_df.empty:
        return _apply_clean_layout(fig, height=320, title="No monthly activity history")

    fig.add_trace(
        go.Bar(
            x=monthly_df["month"],
            y=monthly_df["mrs_merged"],
            name="MRs Merged",
            marker_color=BRAND,
            hovertemplate="%{x}<br>MRs Merged: <b>%{y:,}</b><extra></extra>",
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Bar(
            x=monthly_df["month"],
            y=monthly_df["approvals"],
            name="Human Approvals",
            marker_color=BRAND_LIGHT,
            hovertemplate="%{x}<br>Approvals: <b>%{y:,}</b><extra></extra>",
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=monthly_df["month"],
            y=monthly_df["comments_per_100_approvals"],
            name="Comments / 100 Approvals",
            mode="lines+markers",
            line=dict(color=WARN, width=2.5),
            marker=dict(size=7, color=WARN),
            hovertemplate="%{x}<br>Comments / 100 Approvals: <b>%{y:.1f}</b><extra></extra>",
        ),
        secondary_y=True,
    )
    fig.update_layout(barmode="group")
    fig.update_yaxes(title_text="Volume (MRs / Approvals)", secondary_y=False)
    fig.update_yaxes(title_text="Comments per 100 Approvals", secondary_y=True, showgrid=False)
    return _apply_clean_layout(fig, height=350, title="Monthly Delivery Throughput & Review Depth (12M)")


def ownership_quadrant_chart(projects_df: pd.DataFrame, named: bool, single_threshold: float = 70.0, stale_days: int = 90) -> go.Figure:
    """Scatter plot separating active high-risk single-owner repos from shared or dormant repos."""
    df = projects_df.dropna(subset=["owner_share"]).copy()
    if df.empty:
        return _apply_clean_layout(go.Figure(), height=380, title="No project ownership data")

    is_single = df["owner_share"] >= single_threshold
    is_active = df["last_active_days"].fillna(9999) <= stale_days
    df["risk_zone"] = np.select(
        [is_single & is_active, is_single & ~is_active],
        ["Active Single-Owner (Pair Now)", "Dormant Single-Owner (Archive/Reassign)"],
        default="Shared Ownership (Healthy)",
    )
    df["commits_size"] = df["commits"].fillna(1).clip(lower=3, upper=250)

    # Strictly strip person columns before passing to Plotly in Team view
    cols = ["short", "mrs", "owner_share", "commits_size", "contributors", "bus_factor", "last_active_days", "risk_zone"]
    hover_data = {"short": False, "mrs": True, "owner_share": ":.1f", "contributors": True, "bus_factor": True, "last_active_days": ":.0f", "commits_size": False}
    if named and "owner" in df.columns:
        cols.append("owner")
        hover_data["owner"] = True

    plot_df = df[cols].copy()
    color_map = {
        "Active Single-Owner (Pair Now)": ERR,
        "Dormant Single-Owner (Archive/Reassign)": WARN,
        "Shared Ownership (Healthy)": OK,
    }
    fig = px.scatter(
        plot_df,
        x="mrs",
        y="owner_share",
        size="commits_size",
        color="risk_zone",
        color_discrete_map=color_map,
        hover_name="short",
        hover_data=hover_data,
        labels={"mrs": "Merged MRs (12M)", "owner_share": "Top Maintainer Share (%)", "risk_zone": "Posture"},
    )
    fig.add_hline(
        y=single_threshold,
        line_dash="dash",
        line_color=ERR,
        annotation_text=f"Single-Owner Threshold ({single_threshold:.0f}%)",
        annotation_position="top right",
    )
    return _apply_clean_layout(fig, height=400, title="Repository Bus-Factor & Ownership Risk Quadrant")


def lorenz_gini_chart(lorenz_df: pd.DataFrame, review_gini: float, mr_gini: float) -> go.Figure:
    """Lorenz inequality curve for human approvals and merged MRs."""
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=[0, 100],
            y=[0, 100],
            mode="lines",
            line=dict(color=SLATE, dash="dot", width=1.5),
            name="Equal Distribution (Gini = 0.00)",
        )
    )
    if not lorenz_df.empty:
        fig.add_trace(
            go.Scatter(
                x=lorenz_df["pop_share"] * 100,
                y=lorenz_df["mr_share"] * 100,
                mode="lines",
                line=dict(color=BRAND, width=2.5),
                name=f"Merged MRs (Gini = {mr_gini:.2f})",
                hovertemplate="Bottom %{x:.0f}% of contributors produce %{y:.1f}% of MRs<extra></extra>",
            )
        )
        fig.add_trace(
            go.Scatter(
                x=lorenz_df["pop_share"] * 100,
                y=lorenz_df["approval_share"] * 100,
                mode="lines",
                fill="tonexty",
                fillcolor="rgba(217, 119, 6, 0.12)",
                line=dict(color=WARN, width=2.5),
                name=f"Code Reviews (Gini = {review_gini:.2f})",
                hovertemplate="Bottom %{x:.0f}% of contributors give %{y:.1f}% of approvals<extra></extra>",
            )
        )
    fig.update_xaxes(title_text="Cumulative % of Contributors", range=[0, 100])
    fig.update_yaxes(title_text="Cumulative % of Work / Reviews", range=[0, 100])
    return _apply_clean_layout(fig, height=360, title="CHAOSS Contribution & Review Concentration (Lorenz Curve)")


def skill_heatmap_chart(skill_clusters_df: pd.DataFrame, named: bool, top_n: int = 18) -> go.Figure:
    """Skill domain heatmap: individual contributors in Named view, K-Means archetypes in Team view."""
    if skill_clusters_df.empty:
        return _apply_clean_layout(go.Figure(), height=360, title="No skill taxonomy data")

    skill_cols = [c for c in skill_clusters_df.columns if c not in {"person", "cluster", "archetype"}]
    if not skill_cols:
        return _apply_clean_layout(go.Figure(), height=360, title="No skill columns")

    active_skills = [c for c in skill_cols if skill_clusters_df[c].sum() > 0]
    if not active_skills:
        active_skills = skill_cols

    if named:
        df = skill_clusters_df.copy()
        df["_tot"] = df[active_skills].sum(axis=1)
        df = df.sort_values(["cluster", "_tot"], ascending=[True, False]).head(top_n)
        y_labels = [f"{r.person} · {r.archetype}" for r in df.itertuples()]
        z = np.log1p(df[active_skills].to_numpy(dtype=float))
        raw_vals = df[active_skills].to_numpy(dtype=float)
        title = f"Top {len(df)} Contributors × Skill Domain Matrix (Log-Scaled Expertise)"
    else:
        grouped = skill_clusters_df.groupby("archetype", as_index=True)[active_skills].sum()
        counts = skill_clusters_df.groupby("archetype").size()
        y_labels = [f"{arch} ({counts[arch]} engineers)" for arch in grouped.index]
        raw_vals = grouped.to_numpy(dtype=float)
        z = np.log1p(raw_vals)
        title = "Team Skill Archetypes × Domain Coverage (Anonymized)"

    fig = go.Figure(
        go.Heatmap(
            z=z,
            x=active_skills,
            y=y_labels,
            customdata=raw_vals,
            colorscale="Blues",
            showscale=True,
            colorbar=dict(title="Log Score"),
            hovertemplate="<b>%{y}</b><br>Skill: %{x}<br>Weighted Score: <b>%{customdata:.1f}</b><extra></extra>",
        )
    )
    return _apply_clean_layout(fig, height=max(320, 28 * len(y_labels) + 110), title=title)


def iam_sankey_chart(sankey_df: pd.DataFrame) -> go.Figure:
    """Interactive Sankey flow: Principal Type -> Role Risk Tier -> Environment."""
    if sankey_df.empty:
        return _apply_clean_layout(go.Figure(), height=380, title="No readable IAM grant flows")

    p_nodes = list(dict.fromkeys(sankey_df["principal_label"]))
    r_nodes = list(dict.fromkeys(sankey_df["risk_label"]))
    e_nodes = list(dict.fromkeys(sankey_df["env_label"]))
    all_nodes = p_nodes + r_nodes + e_nodes
    idx = {name: i for i, name in enumerate(all_nodes)}

    node_colors = []
    for n in all_nodes:
        nl = n.lower()
        if "high risk" in nl or "individual user" in nl:
            node_colors.append(ERR)
        elif "medium risk" in nl:
            node_colors.append(WARN)
        elif "low risk" in nl:
            node_colors.append(OK)
        elif n in e_nodes:
            node_colors.append(PURPLE if n == "PROD" else SLATE)
        else:
            node_colors.append(BRAND)

    # Link 1: Principal -> Risk Tier; Link 2: Risk Tier -> Environment
    l1 = sankey_df.groupby(["principal_label", "risk_label"], as_index=False)["grants"].sum()
    l2 = sankey_df.groupby(["risk_label", "env_label"], as_index=False)["grants"].sum()

    sources = [idx[r.principal_label] for r in l1.itertuples()] + [idx[r.risk_label] for r in l2.itertuples()]
    targets = [idx[r.risk_label] for r in l1.itertuples()] + [idx[r.env_label] for r in l2.itertuples()]
    values = list(l1["grants"]) + list(l2["grants"])

    fig = go.Figure(
        go.Sankey(
            node=dict(
                pad=16,
                thickness=18,
                line=dict(color="#ffffff", width=1),
                label=all_nodes,
                color=node_colors,
            ),
            link=dict(
                source=sources,
                target=targets,
                value=values,
                color="rgba(148, 163, 184, 0.32)",
            ),
        )
    )
    return _apply_clean_layout(fig, height=420, title="GCP IAM Access Flow: Principal Type → Risk Tier → Environment")


def iam_net_privilege_chart(monthly_grants_df: pd.DataFrame) -> go.Figure:
    """Monthly IAM grants added by risk tier vs grants removed + net privilege delta."""
    fig = go.Figure()
    if monthly_grants_df.empty:
        return _apply_clean_layout(fig, height=350, title="No monthly IAM grant data")

    df = monthly_grants_df.copy()
    fig.add_trace(go.Bar(x=df["month"], y=df["high_added"], name="Added (High Risk)", marker_color=ERR))
    fig.add_trace(go.Bar(x=df["month"], y=df["medium_added"], name="Added (Medium Risk)", marker_color=WARN))
    fig.add_trace(go.Bar(x=df["month"], y=df["low_added"], name="Added (Low Risk)", marker_color=OK))
    if "unknown_added" in df.columns and df["unknown_added"].sum() > 0:
        fig.add_trace(go.Bar(x=df["month"], y=df["unknown_added"], name="Added (Diff Context Unresolved)", marker_color=SLATE))
    fig.add_trace(go.Bar(x=df["month"], y=-df["removed"], name="Removed / Revoked", marker_color="#0ea5e9"))
    fig.add_trace(
        go.Scatter(
            x=df["month"],
            y=df["net"],
            name="Net Privilege Delta",
            mode="lines+markers",
            line=dict(color=INK, width=2, dash="dot"),
        )
    )
    fig.update_layout(barmode="relative")
    fig.update_yaxes(title_text="Grant Bindings (+Added / -Removed)")
    return _apply_clean_layout(fig, height=370, title="Monthly IAM Grant Additions by Risk Tier vs. Revocations")


def iam_lead_time_boxplot(mrs_df: pd.DataFrame) -> go.Figure:
    """Box plot of IAM MR lead time (hours, log scale) across environments."""
    merged = mrs_df[(mrs_df["state"] == "merged") & mrs_df["lead_time_hours"].notna() & (mrs_df["lead_time_hours"] > 0)].copy()
    if merged.empty:
        return _apply_clean_layout(go.Figure(), height=340, title="No merged IAM lead-time data")

    top_envs = merged["env"].value_counts().head(7).index.tolist()
    sub = merged[merged["env"].isin(top_envs)].copy()
    sub["self_merge_label"] = np.where(sub["author"] == sub["merged_by"], "Self-Merged", "Peer-Merged")
    # Drop author/merged_by columns before passing to Plotly
    sub = sub[["env", "lead_time_hours", "self_merge_label", "repo", "iid"]].copy()

    fig = px.box(
        sub,
        x="env",
        y="lead_time_hours",
        color="self_merge_label",
        color_discrete_map={"Self-Merged": WARN, "Peer-Merged": BRAND},
        log_y=True,
        points="outliers",
        labels={"env": "Environment", "lead_time_hours": "Lead Time (Hours, Log Scale)", "self_merge_label": "Merge Mode"},
    )
    fig.add_hline(y=24, line_dash="dot", line_color=OK, annotation_text="24h SLA")
    return _apply_clean_layout(fig, height=360, title="IAM Merge Lead-Time Distribution by Environment & Review Mode")


def pulse_history_chart(trends_df: pd.DataFrame) -> go.Figure:
    """Multi-snapshot CI/CD reliability and repo-hygiene trend chart."""
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    if trends_df.empty:
        return _apply_clean_layout(fig, height=340, title="No historical Pulse snapshots yet")

    fig.add_trace(
        go.Scatter(
            x=trends_df["date_label"],
            y=trends_df["healthy_pct"],
            name="Healthy Projects (%)",
            mode="lines+markers",
            line=dict(color=OK, width=2.5),
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=trends_df["date_label"],
            y=trends_df["mean_success_rate"],
            name="Mean Pipeline Success (%)",
            mode="lines",
            line=dict(color=BRAND, width=2, dash="dash"),
        ),
        secondary_y=False,
    )
    if "unhealthy_projects" in trends_df.columns:
        fig.add_trace(
            go.Bar(
                x=trends_df["date_label"],
                y=trends_df["unhealthy_projects"],
                name="Unhealthy Projects",
                marker_color="rgba(220, 38, 38, 0.30)",
            ),
            secondary_y=True,
        )
    fig.update_yaxes(title_text="Percentage (%)", range=[0, 105], secondary_y=False)
    fig.update_yaxes(title_text="Unhealthy Repo Count", secondary_y=True, showgrid=False)
    return _apply_clean_layout(fig, height=360, title="CI/CD Fleet Reliability Over Time (Parquet History)")


def pulse_stage_pareto_chart(pareto_df: pd.DataFrame) -> go.Figure:
    """Pareto chart of CI stage failures + cumulative share of failures."""
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    if pareto_df.empty:
        return _apply_clean_layout(fig, height=340, title="No CI stage job data")

    top = pareto_df.head(12).copy()
    fig.add_trace(
        go.Bar(
            x=top["stage"],
            y=top["failures"],
            name="Failed Job Runs",
            marker_color=ERR,
            customdata=top[["failure_rate", "sampled"]],
            hovertemplate="Stage: <b>%{x}</b><br>Failures: %{y:,} / %{customdata[1]:,} (%{customdata[0]:.1f}%)<extra></extra>",
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=top["stage"],
            y=top["cum_failure_pct"],
            name="Cumulative % of Failures",
            mode="lines+markers",
            line=dict(color=INK, width=2.5),
        ),
        secondary_y=True,
    )
    fig.add_hline(y=80, line_dash="dot", line_color=WARN, secondary_y=True, annotation_text="80% Pareto Cutoff")
    fig.update_yaxes(title_text="Failed Jobs", secondary_y=False)
    fig.update_yaxes(title_text="Cumulative Share (%)", range=[0, 105], secondary_y=True, showgrid=False)
    return _apply_clean_layout(fig, height=360, title="CI Stage Failure Attribution (Pareto Analysis)")


def pulse_pipeline_matrix_chart(pipelines_df: pd.DataFrame) -> go.Figure:
    """Scatter of Pipeline Success Rate vs Latest Duration (minutes)."""
    df = pipelines_df.dropna(subset=["success_rate", "last_duration_seconds"]).copy()
    if df.empty:
        return _apply_clean_layout(go.Figure(), height=360, title="No pipeline duration data")
    df["duration_min"] = (df["last_duration_seconds"] / 60.0).round(2)
    df["queue_sec"] = df["last_queued_duration_seconds"].fillna(0).round(1)
    plot_df = df[["project_path", "category", "success_rate", "duration_min", "queue_sec", "last_status"]].copy()
    fig = px.scatter(
        plot_df,
        x="duration_min",
        y="success_rate",
        color="category",
        color_discrete_map={"healthy": OK, "unhealthy": ERR, "no_pipelines": SLATE},
        hover_name="project_path",
        hover_data={"duration_min": True, "success_rate": True, "queue_sec": True, "last_status": True},
        log_x=True,
        labels={"duration_min": "Latest Pipeline Duration (Minutes, Log Scale)", "success_rate": "Success Rate (%)"},
    )
    fig.add_hline(y=70, line_dash="dash", line_color=ERR, annotation_text="70% Health Floor")
    return _apply_clean_layout(fig, height=370, title="Pipeline Duration vs. Reliability Matrix")


def sa_type_severity_chart(by_type_df: pd.DataFrame) -> go.Figure:
    """Horizontal stacked bar chart of non-human identity findings by type and severity."""
    if by_type_df.empty:
        return _apply_clean_layout(go.Figure(), height=340, title="No service account findings")
    top_types = by_type_df.groupby("identity_type")["findings"].sum().nlargest(12).index.tolist()
    sub = by_type_df[by_type_df["identity_type"].isin(top_types)].copy()
    fig = px.bar(
        sub,
        y="identity_type",
        x="findings",
        color="severity",
        orientation="h",
        color_discrete_map=RISK_COLORS,
        category_orders={"severity": ["critical", "high", "warn", "info"], "identity_type": top_types[::-1]},
        labels={"identity_type": "Identity / Credential Type", "findings": "Findings", "severity": "Severity"},
    )
    return _apply_clean_layout(fig, height=380, title="Non-Human Identities & Exposures by Type and Severity")


def review_heatmap_chart(matrix_df: pd.DataFrame) -> go.Figure:
    """Reviewer x Author approval concentration matrix."""
    if matrix_df.empty:
        return _apply_clean_layout(go.Figure(), height=360, title="No peer-review pairs recorded")
    fig = go.Figure(
        go.Heatmap(
            z=matrix_df.to_numpy(dtype=float),
            x=list(matrix_df.columns),
            y=list(matrix_df.index),
            colorscale="Blues",
            hovertemplate="Reviewer: <b>%{y}</b><br>Author: <b>%{x}</b><br>Approvals: <b>%{z:.0f}</b><extra></extra>",
        )
    )
    fig.update_xaxes(title_text="MR Author", tickangle=-35)
    fig.update_yaxes(title_text="Approving Reviewer", autorange="reversed")
    return _apply_clean_layout(fig, height=440, title="Peer-Review Concentration Matrix (Reviewer × Author)")


def network_plotly_chart(nodes_df: pd.DataFrame, edges_df: pd.DataFrame, title: str = "Interactive Knowledge Graph") -> go.Figure:
    """Interactive zoomable spring-layout network graph."""
    fig = go.Figure()
    if nodes_df.empty:
        return _apply_clean_layout(fig, height=460, title="No matching graph neighborhood")

    # Draw edges as one trace using None separators
    edge_x: list[float | None] = []
    edge_y: list[float | None] = []
    for r in edges_df.itertuples():
        edge_x.extend([r.x0, r.x1, None])
        edge_y.extend([r.y0, r.y1, None])
    fig.add_trace(
        go.Scatter(
            x=edge_x,
            y=edge_y,
            mode="lines",
            line=dict(width=1.1, color="#cbd5e1"),
            hoverinfo="none",
            showlegend=False,
        )
    )

    for ntype, grp in nodes_df.groupby("type"):
        sizes = np.clip(12 + np.log1p(grp["weighted_degree"]) * 5.0, 12, 34)
        border_w = [3 if c else 1 for c in grp["is_center"]]
        fig.add_trace(
            go.Scatter(
                x=grp["x"],
                y=grp["y"],
                mode="markers+text",
                name=ntype.capitalize(),
                text=[lbl[:22] for lbl in grp["label"]],
                textposition="top center",
                textfont=dict(size=10, color=INK),
                marker=dict(
                    size=sizes,
                    color=grp["color"].iloc[0],
                    line=dict(width=border_w, color=INK),
                ),
                customdata=grp[["label", "degree", "weighted_degree"]],
                hovertemplate="<b>%{customdata[0]}</b> (" + ntype + ")<br>Connections: %{customdata[1]}<br>Signal Weight: %{customdata[2]:.1f}<extra></extra>",
            )
        )

    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    return _apply_clean_layout(fig, height=520, title=title)
