from __future__ import annotations

import pandas as pd
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple


REQUIRED_COLUMNS = [
	"subject",
	"body",
	"sender",
	"receiver",
	"timestamp",
	"thread_id",
]


@dataclass
class ResponseRecord:
	received_from: str
	received_by: str
	thread_id: str
	received_ts: pd.Timestamp
	replied_ts: Optional[pd.Timestamp]
	response_seconds: Optional[float]


def load_emails(df: pd.DataFrame) -> pd.DataFrame:
	"""Validate and normalize the email dataframe.

	- Ensures required columns
	- Converts timestamp to pandas datetime (UTC-naive preserved)
	- Sorts by thread_id (or subject) and timestamp
	"""
	missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
	if missing:
		raise ValueError(f"Missing required columns: {missing}")

	df = df.copy()
	df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
	if df["timestamp"].isna().any():
		raise ValueError("Some timestamps could not be parsed.")

	# Fallback thread grouping by subject if thread_id missing values
	if df["thread_id"].isna().any():
		df["thread_id"] = df["thread_id"].fillna(df["subject"].fillna(""))

	# Standardize text fields to strings
	for col in ["subject", "body", "sender", "receiver", "thread_id"]:
		df[col] = df[col].astype(str)

	return df.sort_values(["thread_id", "timestamp"]).reset_index(drop=True)


def _find_first_reply_time(thread_df: pd.DataFrame, received_idx: int) -> Optional[pd.Timestamp]:
	"""Given a thread slice and index of a received message, find the next message in the
	thread where sender == original receiver and receiver == original sender.
	"""
	row = thread_df.iloc[received_idx]
	orig_sender = row["sender"]
	orig_receiver = row["receiver"]
	orig_ts = row["timestamp"]

	later = thread_df.iloc[received_idx + 1 :]
	mask = (later["sender"] == orig_receiver) & (later["receiver"] == orig_sender) & (later["timestamp"] > orig_ts)
	candidates = later.loc[mask]
	if candidates.empty:
		return None
	return candidates.iloc[0]["timestamp"]


def compute_conversation_metrics(df: pd.DataFrame, unanswered_threshold: str = "48h") -> Tuple[List[ResponseRecord], pd.DataFrame]:
	"""Compute per-message reply mapping within threads and return response records and unanswered flags.

	Returns:
	- list of ResponseRecord for each received message (from X to Y)
	- DataFrame with an "answered_within_threshold" boolean
	"""
	normalized = load_emails(df)

	# Parse threshold like "48h", "2d", "72h"
	th = unanswered_threshold.strip().lower()
	if th.endswith("h"):
		num = float(th[:-1])
		threshold_delta = timedelta(hours=num)
	elif th.endswith("d"):
		num = float(th[:-1])
		threshold_delta = timedelta(days=num)
	else:
		threshold_delta = timedelta(hours=48)

	response_records: List[ResponseRecord] = []
	answered_flags: List[bool] = []

	for tid, g in normalized.groupby("thread_id", sort=False):
		g = g.reset_index(drop=True)
		for i in range(len(g)):
			# Treat every message as a potential received item for the receiver
			reply_ts = _find_first_reply_time(g, i)
			received_ts = g.iloc[i]["timestamp"]
			resp_seconds = (reply_ts - received_ts).total_seconds() if reply_ts is not None else None

			record = ResponseRecord(
				received_from=g.iloc[i]["sender"],
				received_by=g.iloc[i]["receiver"],
				thread_id=str(tid),
				received_ts=received_ts,
				replied_ts=reply_ts,
				response_seconds=resp_seconds,
			)
			response_records.append(record)

			answered = False
			if reply_ts is not None:
				answered = (reply_ts - received_ts) <= threshold_delta
			answered_flags.append(answered)

	# Build a per-message DF for convenience
	records_df = pd.DataFrame([
		{
			"received_from": r.received_from,
			"received_by": r.received_by,
			"thread_id": r.thread_id,
			"received_ts": r.received_ts,
			"replied_ts": r.replied_ts,
			"response_seconds": r.response_seconds,
		}
		for r in response_records
	])
	records_df["answered_within_threshold"] = answered_flags
	return response_records, records_df


def compute_employee_metrics(df: pd.DataFrame, unanswered_threshold: str = "48h") -> pd.DataFrame:
	"""Compute per-employee metrics:
	- response_rate: replied / received
	- replies_sent: count of replies sent
	- avg_response_seconds: average response time for replies
	- unanswered_count: received with no reply within threshold
	"""
	_, records_df = compute_conversation_metrics(df, unanswered_threshold=unanswered_threshold)

	# For response rate, consider messages RECEIVED by employee
	received = records_df.rename(columns={"received_by": "employee"})
	received["was_replied"] = received["replied_ts"].notna()

	received_counts = received.groupby("employee")["thread_id"].count().rename("received_count")
	replied_counts = received.groupby("employee")["was_replied"].sum().rename("replied_count")
	unanswered_counts = (~received["answered_within_threshold"]).groupby(received["employee"]).sum().rename("unanswered_count")

	# Average response time for messages the employee replied to
	resp_times = (
		received[received["was_replied"]]
		.groupby("employee")["response_seconds"]
		.mean()
		.rename("avg_response_seconds")
	)

	# Replies sent: count messages that are replies by employee
	replies_sent = []
	for tid, g in load_emails(df).groupby("thread_id", sort=False):
		g = g.reset_index(drop=True)
		for i in range(1, len(g)):
			prev = g.iloc[i - 1]
			cur = g.iloc[i]
			# reply heuristic: responding to a previous opposite-direction message
			if cur["sender"] == prev["receiver"] and cur["receiver"] == prev["sender"]:
				replies_sent.append(cur["sender"])
	replies_sent_series = pd.Series(replies_sent, name="replies_sent").value_counts()

	metrics = (
		pd.concat([received_counts, replied_counts, unanswered_counts, resp_times], axis=1)
		.fillna(0)
	)
	metrics["response_rate"] = metrics.apply(
		lambda r: (r["replied_count"] / r["received_count"]) if r["received_count"] > 0 else 0.0,
		axis=1,
	)
	metrics = metrics.join(replies_sent_series, how="left").fillna({"replies_sent": 0})
	metrics["replies_sent"] = metrics["replies_sent"].astype(int)

	return metrics.reset_index().rename(columns={"index": "employee"})


def compute_trends(df: pd.DataFrame, freq: str = "W") -> pd.DataFrame:
	"""Compute response rate trends over time by period.

	freq: 'W' for weekly, 'M' for monthly
	"""
	_, records_df = compute_conversation_metrics(df)
	# Expand to a time series of received and replied flags
	series = records_df[["received_ts", "replied_ts"]].copy()
	series["received"] = 1
	series["replied"] = series["replied_ts"].notna().astype(int)
	series = series.set_index("received_ts").sort_index()

	by_period = series.resample(freq).sum()
	by_period["response_rate"] = by_period.apply(
		lambda r: (r["replied"] / r["received"]) if r["received"] > 0 else 0.0,
		axis=1,
	)
	return by_period.reset_index().rename(columns={"received_ts": "period_start"})
