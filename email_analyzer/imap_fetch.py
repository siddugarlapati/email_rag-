from __future__ import annotations

import imaplib
import email
from email.header import decode_header, make_header
from typing import Optional, List
from datetime import datetime
import pandas as pd


def _decode_header_value(raw: str) -> str:
	try:
		return str(make_header(decode_header(raw))) if raw else ""
	except Exception:
		return raw or ""


def _normalize_subject(subject: str) -> str:
	if not subject:
		return ""
	s = subject.strip()
	# Remove common reply/forward prefixes
	prefixes = ["re:", "fw:", "fwd:"]
	while True:
		lower = s.lower().strip()
		matched = False
		for p in prefixes:
			if lower.startswith(p):
				s = s[len(p):].strip()
				matched = True
				break
		if not matched:
			break
	return s


def _extract_thread_id(msg: email.message.Message, subject: str) -> str:
	# Prefer 'Thread-Index' (Outlook), then 'References'/In-Reply-To', else normalized subject
	thread_index = msg.get('Thread-Index')
	if thread_index:
		return thread_index.strip()
	refs = (msg.get('References') or msg.get('In-Reply-To') or '').strip()
	if refs:
		return refs
	return _normalize_subject(subject)


def _parse_address(raw: Optional[str]) -> str:
	if not raw:
		return ""
	# Keep the email address part if available
	from email.utils import parseaddr
	name, addr = parseaddr(raw)
	return addr or _decode_header_value(raw)


def fetch_emails_imap(
	server: str,
	username: str,
	password: str,
	mailbox: str = "INBOX",
	since: Optional[str] = None,
	before: Optional[str] = None,
	limit: Optional[int] = None,
	ssl: bool = True,
	port: Optional[int] = None,
) -> pd.DataFrame:
	"""Fetch emails over IMAP and return a DataFrame with required columns.

	Dates (since/before) should be YYYY-MM-DD. Uses RFC3501 date format internally.
	"""
	if ssl:
		port = port or 993
		M = imaplib.IMAP4_SSL(server, port)
	else:
		port = port or 143
		M = imaplib.IMAP4(server, port)

	M.login(username, password)
	try:
		M.select(mailbox)

		criteria: List[str] = ["ALL"]
		def to_rfc3501(d: str) -> str:
			dt = datetime.strptime(d, "%Y-%m-%d")
			return dt.strftime("%d-%b-%Y")

		if since:
			criteria = ["SINCE", to_rfc3501(since)]
		if before:
			criteria = criteria + ["BEFORE", to_rfc3501(before)]

		status, data = M.search(None, *criteria)
		if status != 'OK' or not data or not data[0]:
			return pd.DataFrame(columns=["subject", "body", "sender", "receiver", "timestamp", "thread_id"]) 

		ids = data[0].split()
		if limit is not None:
			ids = ids[-int(limit):]

		rows = []
		for num in ids:
			status, msg_data = M.fetch(num, '(RFC822)')
			if status != 'OK' or not msg_data:
				continue
			for part in msg_data:
				if not isinstance(part, tuple):
					continue
				raw = part[1]
				msg = email.message_from_bytes(raw)

				subject = _decode_header_value(msg.get('Subject', ''))
				sender = _parse_address(msg.get('From'))
				receiver = _parse_address(msg.get('To'))
				date_raw = msg.get('Date') or ''
				try:
					ts = pd.to_datetime(date_raw)
				except Exception:
					ts = pd.NaT

				# Extract body (prefer text/plain)
				body = ""
				if msg.is_multipart():
					for p in msg.walk():
						ctype = p.get_content_type()
						disp = str(p.get("Content-Disposition") or "")
						if ctype == 'text/plain' and 'attachment' not in disp.lower():
							try:
								body = p.get_payload(decode=True).decode(p.get_content_charset() or 'utf-8', errors='replace')
							except Exception:
								body = p.get_payload(decode=True).decode('utf-8', errors='replace') if p.get_payload(decode=True) else ""
							break
				else:
					try:
						body = msg.get_payload(decode=True).decode(msg.get_content_charset() or 'utf-8', errors='replace')
					except Exception:
						payload = msg.get_payload(decode=True)
						body = payload.decode('utf-8', errors='replace') if payload else ""

				thread_id = _extract_thread_id(msg, subject)

				rows.append({
					"subject": subject,
					"body": body,
					"sender": sender,
					"receiver": receiver,
					"timestamp": ts,
					"thread_id": thread_id,
				})

		return pd.DataFrame(rows)
	finally:
		try:
			M.close()
		except Exception:
			pass
		M.logout()
