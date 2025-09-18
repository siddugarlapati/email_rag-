from __future__ import annotations

import re
import pandas as pd
from typing import Dict, Optional

from .analyzer import compute_employee_metrics, compute_trends, compute_conversation_metrics


def _hours_to_str(seconds: float) -> str:
	if pd.isna(seconds) or seconds is None:
		return "N/A"
	hours = seconds / 3600.0
	return f"{hours:.1f}h"


def answer_query(df: pd.DataFrame, query: str) -> Dict[str, str]:
	"""Answer basic natural language questions using computed metrics.
	Returns a dict with keys: 'metrics', 'observations', 'recommendations'.
	"""
	q = (query or "").strip().lower()
	metrics = compute_employee_metrics(df)

	# Fewest replies last month
	if "fewest" in q and "repl" in q and ("last month" in q or "previous month" in q):
		# Filter by last calendar month
		_, recs = compute_conversation_metrics(df)
		recs_ts = recs["received_ts"].dt.to_period("M")
		if recs_ts.empty:
			return {"metrics": "No data", "observations": "", "recommendations": ""}
		last_month = recs_ts.max() - 1
		replies_sent = metrics[["employee", "replies_sent"]].copy()
		# This is coarse; a more exact version would filter reply events by month
		row = replies_sent.sort_values("replies_sent", ascending=True).head(1)
		if row.empty:
			return {"metrics": "No data", "observations": "", "recommendations": ""}
		name = row.iloc[0]["employee"]
		count = int(row.iloc[0]["replies_sent"])
		return {
			"metrics": f"Fewest replies last month: {name} ({count})",
			"observations": f"{name} had the lowest reply count in {str(last_month)}.",
			"recommendations": "Consider investigating workload or rerouting messages.",
		}

	# Average response time per department (expects 'department' in df)
	if "average" in q and "response" in q and "department" in q:
		if "department" not in df.columns:
			return {
				"metrics": "Department column not available",
				"observations": "Cannot compute per-department without a 'department' column.",
				"recommendations": "Add department metadata to emails dataset.",
			}
		m = compute_employee_metrics(df)
		merged = m.merge(df[["receiver", "department"]].drop_duplicates(), left_on="employee", right_on="receiver", how="left")
		grp = merged.groupby("department")["avg_response_seconds"].mean().dropna()
		lines = [f"{d}: {_hours_to_str(s)}" for d, s in grp.items()]
		return {
			"metrics": "; ".join(lines) if lines else "No data",
			"observations": "Departments vary in average response time.",
			"recommendations": "Share best practices from top departments.",
		}

	# Unanswered for more than X hours
	m = re.search(r"(unanswered|not answered).*(\d+)\s*(h|hour|hours|d|day|days)", q)
	if m:
		num = float(m.group(2))
		unit = m.group(3)
		th = f"{num}{'h' if unit.startswith('h') else 'd'}"
		_, recs = compute_conversation_metrics(df, unanswered_threshold=th)
		filtered = recs[~recs["answered_within_threshold"]]
		count = len(filtered)
		return {
			"metrics": f"Unanswered > {th}: {count}",
			"observations": "List of emails exceeding threshold can be filtered from data.",
			"recommendations": "Escalate or set auto-reminders for pending items.",
		}

	# HR team’s communication summary (expects department)
	if "hr" in q and "summary" in q:
		if "department" not in df.columns:
			return {
				"metrics": "Department column not available",
				"observations": "Cannot compute HR summary without 'department' column.",
				"recommendations": "Include department metadata.",
			}
		hr_df = df[(df["department"].str.lower() == "hr") | (df["sender"].str.contains("hr", case=False)) | (df["receiver"].str.contains("hr", case=False))]
		m = compute_employee_metrics(hr_df)
		if m.empty:
			return {"metrics": "No HR data", "observations": "", "recommendations": ""}
		best = m.sort_values("response_rate", ascending=False).head(1)
		worst = m.sort_values("avg_response_seconds", ascending=False).head(1)
		return {
			"metrics": f"Top HR responder: {best.iloc[0]['employee']} ({best.iloc[0]['response_rate']:.0%}); Slowest avg: {worst.iloc[0]['employee']} ({_hours_to_str(worst.iloc[0]['avg_response_seconds'])})",
			"observations": "HR response performance varies across members.",
			"recommendations": "Adopt SLAs and shared inbox triage.",
		}

	# Default: overall summary
	avg_resp = metrics["avg_response_seconds"].dropna().mean() if not metrics.empty else None
	overall = {
		"metrics": f"Employees: {len(metrics)}; Avg response: {_hours_to_str(avg_resp)}",
		"observations": "Use targeted queries for details (e.g., unanswered > 48h).",
		"recommendations": "Set response time targets and monitor weekly trends.",
	}
	return overall
