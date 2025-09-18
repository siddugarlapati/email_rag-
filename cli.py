import sys
import click
import pandas as pd

from email_analyzer import (
	load_emails,
	compute_employee_metrics,
	answer_query,
	compute_conversation_metrics,
)
from email_analyzer.imap_fetch import fetch_emails_imap


def _echo_structured(metrics_text: str, observations: str, recommendations: str):
	click.echo("\U0001F4CA **Key Metrics:**")
	for line in metrics_text.split("; "):
		if not line:
			continue
		click.echo(f"- {line}")
	click.echo("\n\U0001F50E **Observations:**")
	click.echo(f"- {observations}")
	if recommendations:
		click.echo("\n\u2705 **Recommendations (if applicable):**")
		click.echo(f"- {recommendations}")


@click.group()
def cli():
	"""Email Analysis Assistant CLI"""
	pass


@cli.command()
@click.option("--input", "input_path", required=False, help="Path to emails CSV file")
@click.option("--imap-server", envvar="IMAP_SERVER", help="IMAP server host")
@click.option("--imap-user", envvar="IMAP_USER", help="IMAP username/email")
@click.option("--imap-pass", envvar="IMAP_PASS", help="IMAP password", hide_input=True)
@click.option("--imap-mailbox", default="INBOX", help="IMAP mailbox (default INBOX)")
@click.option("--since", default=None, help="Fetch since YYYY-MM-DD")
@click.option("--before", default=None, help="Fetch before YYYY-MM-DD")
@click.option("--limit", default=None, type=int, help="Limit number of emails")
@click.option("--threshold", default="48h", help="Unanswered threshold, e.g., 48h or 2d")
@click.option("--freq", default="W", help="Trend frequency: W (weekly) or M (monthly)")
@click.option("--query", "query_text", default=None, help="Natural language question to answer")
def analyze(input_path: str, imap_server: str, imap_user: str, imap_pass: str, imap_mailbox: str, since: str, before: str, limit: int, threshold: str, freq: str, query_text: str):
	"""Run analysis on CSV or directly from IMAP and optionally answer a natural language query."""
	if input_path:
		df = pd.read_csv(input_path)
	else:
		if not (imap_server and imap_user and imap_pass):
			raise click.UsageError("Provide --input CSV or IMAP credentials via --imap-server/--imap-user/--imap-pass or env vars")
		df = fetch_emails_imap(imap_server, imap_user, imap_pass, mailbox=imap_mailbox, since=since, before=before, limit=limit)

	_ = load_emails(df)

	if query_text:
		res = answer_query(df, query_text)
		_echo_structured(res.get("metrics", ""), res.get("observations", ""), res.get("recommendations", ""))
		return

	metrics = compute_employee_metrics(df, unanswered_threshold=threshold)
	_, conv = compute_conversation_metrics(df, unanswered_threshold=threshold)

	# Key metrics summary
	lines = []
	for _, r in metrics.iterrows():
		name = r["employee"]
		rate = f"{r['response_rate']:.0%}"
		avg_h = (r["avg_response_seconds"]/3600.0) if pd.notna(r["avg_response_seconds"]) else None
		avg = f"{avg_h:.1f}h" if avg_h is not None else "N/A"
		lines.append(f"{name}: {rate} response rate (avg. response time: {avg})")

	# Observations
	obs = []
	if not metrics.empty:
		best = metrics.sort_values("response_rate", ascending=False).head(1)
		worst_time = metrics.sort_values("avg_response_seconds", ascending=False).head(1)
		obs.append(f"Top responder: {best.iloc[0]['employee']} ({best.iloc[0]['response_rate']:.0%}).")
		obs.append(f"Slowest avg response: {worst_time.iloc[0]['employee']} ({(worst_time.iloc[0]['avg_response_seconds']/3600):.1f}h).")
	
	unanswered = (~conv["answered_within_threshold"]).sum()
	obs.append(f"Unanswered beyond threshold: {int(unanswered)}.")

	rec = "Consider SLAs, shared inbox triage, and nudges for slow responders." if unanswered > 0 else "Maintain current practices."
	_echo_structured("; ".join(lines), " ".join(obs), rec)


if __name__ == "__main__":
	try:
		cli()
	except Exception as e:
		click.echo(f"Error: {e}")
		sys.exit(1)
