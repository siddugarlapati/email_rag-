# Email Analysis Assistant

Analyze company emails to compute response rates, average response times, unanswered emails by threshold, trends, and answer natural language queries.

## Install

```bash
python -m venv .venv
. .venv/Scripts/activate  # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Input Options

- CSV with columns: `subject, body, sender, receiver, timestamp, thread_id` (optional: `department`).
- IMAP (directly from mailbox): provide IMAP credentials.

### CSV Input

```bash
python cli.py analyze --input emails.csv --threshold 48h --freq W
```

### IMAP Input

Set via flags or environment variables:
- `IMAP_SERVER` — e.g., `imap.gmail.com`
- `IMAP_USER` — your email/username
- `IMAP_PASS` — your password or app password

```bash
# Using flags
python cli.py analyze --imap-server imap.gmail.com --imap-user you@example.com --imap-pass **** --since 2025-08-01 --before 2025-09-01 --limit 200

# Or using env vars
$env:IMAP_SERVER="imap.gmail.com"; $env:IMAP_USER="you@example.com"; $env:IMAP_PASS="xxxx-xxxx"
python cli.py analyze --since 2025-08-01 --before 2025-09-01 --limit 200
```

Notes:
- For Gmail or Outlook, consider using an App Password and enabling IMAP.
- The tool normalizes threads using `Thread-Index`, `References`/`In-Reply-To`, or subject fallback.

## Queries

```bash
python cli.py analyze --query "Who replied to the fewest emails last month?"
python cli.py analyze --query "Which emails are unanswered for more than 48 hours?"
python cli.py analyze --query "Show me average response time per department."
```

## Output Structure

- Key Metrics
- Observations
- Recommendations (if applicable)

The CLI prints in the requested structured format.
