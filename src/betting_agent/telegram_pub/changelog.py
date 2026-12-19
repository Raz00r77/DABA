"""Automated user-facing changelog builder for Telegram (RUNNER-01)."""

from __future__ import annotations

import html
import json
import os
import re
import subprocess
import urllib.request
from pathlib import Path
from typing import Any

_NOTEWORTHY_PREFIXES = ("feat", "fix", "perf", "style")
_IGNORED_PREFIXES = ("chore", "ci", "test", "docs", "build", "refactor", "revert", "merge")
_IGNORED_AUTHORS = ("github-actions[bot]", "dependabot[bot]")
_USER_FACING_PATHS = ("src/betting_agent/", "bot_webhook/", "docs/app/")
_REDACTED_LITERALS = ("neural",)


def collect_git_commits(
    since_sha: str | None = None,
    days: int = 7,
    repo_dir: str | Path = ".",
) -> list[dict[str, Any]]:
    """Collect recent git commits with their touched files."""
    sep = "<<<COMMIT>>>"
    field_sep = "<<<FIELD>>>"
    cmd = ["git", "-C", str(repo_dir), "log", f"--pretty=format:{sep}%H{field_sep}%an{field_sep}%s", "--name-only"]
    if since_sha:
        cmd.append(f"{since_sha.strip()}..HEAD")
    else:
        cmd.append(f"--since={max(1, int(days))}.days.ago")

    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not proc.stdout.strip():
        return []

    commits: list[dict[str, Any]] = []
    for block in proc.stdout.split(sep):
        block = block.strip()
        if not block:
            continue
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines or field_sep not in lines[0]:
            continue
        parts = lines[0].split(field_sep, 2)
        if len(parts) != 3:
            continue
        sha, author, subject = parts
        files = lines[1:]
        commits.append({"sha": sha.strip(), "author": author.strip(), "subject": subject.strip(), "files": files})
    return commits


def get_head_sha(repo_dir: str | Path = ".") -> str:
    proc = subprocess.run(["git", "-C", str(repo_dir), "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
    return proc.stdout.strip() if proc.returncode == 0 else ""


def filter_noteworthy_commits(commits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep only user-facing feature/fix/UI commits, filtering out automated chores and CI noise."""
    kept: list[dict[str, Any]] = []
    for c in commits:
        author = str(c.get("author") or "").strip().lower()
        if author in _IGNORED_AUTHORS:
            continue
        subject = str(c.get("subject") or "").strip()
        if not subject:
            continue
        low = subject.lower()
        m = re.match(r"^([a-z]+)(?:\(([^)]+)\))?!?:\s*(.+)$", low)
        if m:
            ctype = m.group(1)
            scope = (m.group(2) or "").strip()
            if ctype in _IGNORED_PREFIXES:
                continue
            if ctype not in _NOTEWORTHY_PREFIXES:
                continue
            # Skip pure CI fixes unless they also touch user-facing code
            if scope == "ci":
                files = [str(f) for f in (c.get("files") or [])]
                if files and not any(f.startswith(_USER_FACING_PATHS) for f in files):
                    continue
        else:
            # Non-conventional commit: only include if it touches user-facing paths
            files = [str(f) for f in (c.get("files") or [])]
            if not files or not any(f.startswith(_USER_FACING_PATHS) for f in files):
                continue

        files = [str(f) for f in (c.get("files") or [])]
        if files and not any(f.startswith(_USER_FACING_PATHS) for f in files):
            continue
        kept.append(c)
    return kept


def _sanitize_subject(subject: str) -> str:
    """Strip passwords, passcodes, tokens, or secret literals before publishing a changelog."""
    text = str(subject or "").strip()
    # Remove parenthetical values right after password/passcode/token/secret keywords, e.g. "password gate (neural)"
    text = re.sub(
        r"(?i)\b((?:password|passcode|token|secret|key)(?:\s+gate)?)\s*\([^)]*\)",
        r"\1",
        text,
    )
    # Redact key=value / key: value secrets
    text = re.sub(
        r"(?i)\b(password|passcode|token|secret|api[_-]?key)\s*[:=]\s*[^\s,;)]+",
        r"\1=[REDACTED]",
        text,
    )
    # Redact explicit env password or known legacy secret literals
    env_pwd = os.environ.get("BOT_ACCESS_PASSWORD", "").strip()
    literals = list(_REDACTED_LITERALS) + ([env_pwd] if env_pwd else [])
    for lit in literals:
        if len(lit) >= 4:
            text = re.sub(re.escape(lit), "[REDACTED]", text, flags=re.IGNORECASE)
    return re.sub(r"\s{2,}", " ", text).strip()


def _clean_subject(subject: str) -> str:
    cleaned = re.sub(r"^[a-zA-Z]+(?:\([^)]+\))?!?:\s*", "", _sanitize_subject(subject))
    return cleaned[:1].upper() + cleaned[1:] if cleaned else _sanitize_subject(subject)


def _fallback_changelog_message(commits: list[dict[str, Any]]) -> str:
    feats = [c for c in commits if str(c.get("subject", "")).lower().startswith("feat")]
    fixes = [c for c in commits if not str(c.get("subject", "")).lower().startswith("feat")]
    lines = [
        "🚀 <b>AGGIORNAMENTO RUNNER-01 — NOVITÀ LIVE</b>",
        "<i>Nuove funzionalità e miglioramenti appena rilasciati su Bot &amp; Mini App</i>",
        "",
    ]
    if feats:
        lines.append("✨ <b>Novità principali</b>")
        for c in feats[:6]:
            lines.append(f"• {html.escape(_clean_subject(str(c['subject'])))}")
        lines.append("")
    if fixes:
        lines.append("🛠 <b>Miglioramenti &amp; Stabilità</b>")
        for c in fixes[:5]:
            lines.append(f"• {html.escape(_clean_subject(str(c['subject'])))}")
        lines.append("")
    lines.append("💡 <i>Prova le novità direttamente nel gruppo con <code>/piano</code>, <code>/schedina</code> o aprendo la Mini App con <code>/app</code>.</i>")
    return "\n".join(lines)


def generate_changelog_message(
    commits: list[dict[str, Any]],
    gemini_api_key: str = "",
) -> str:
    """Summarize noteworthy commits into a crisp, user-friendly Italian Telegram HTML bulletin."""
    if not commits:
        return ""

    if gemini_api_key:
        bullet_input = "\n".join(f"- {_sanitize_subject(c['subject'])}" for c in commits[:15])
        prompt = (
            "Sei l'assistente di KRONOS // RUNNER-01 (bot Telegram & Mini App di analisi calcistica quantitativa).\n"
            "Trasforma i seguenti aggiornamenti tecnici in un breve comunicato di changelog in ITALIANO chiaro per gli utenti del gruppo Telegram.\n"
            "REGOLE TASSATIVE:\n"
            "- Usa SOLO HTML Telegram valido (<b>, <i>, <code>). NON usare Markdown (** o #).\n"
            "- Inizia con: 🚀 <b>AGGIORNAMENTO RUNNER-01 — NOVITÀ LIVE</b>\n"
            "- Massimo 5-6 punti elenco brevi, chiari, orientati ai benefici per chi usa il bot e la Mini App.\n"
            "- NESSUN gergo tecnico (niente nomi di file, commit, API, KV, JSON, workflow).\n"
            "- NON includere MAI password, codici di accesso, token o segreti.\n"
            "- Se è presente un nuovo comando (es. /piano), spiega in 1 riga come usarlo.\n"
            "- Chiudi con una riga breve che invita a provare le novità con /app o /help.\n\n"
            f"Aggiornamenti:\n{bullet_input}"
        )
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"gemini-2.5-flash:generateContent?key={gemini_api_key}"
        )
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.35, "maxOutputTokens": 600},
        }
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=20.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            text = (
                data.get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [{}])[0]
                .get("text", "")
                .strip()
            )
            if text and len(text) >= 40:
                return text
        except Exception as exc:
            print(f"[CHANGELOG WARN] Gemini summary failed ({exc}), using deterministic formatter.")

    return _fallback_changelog_message(commits)
