"""Who is who: merge one person's usernames/emails, set bots and outsiders aside, and manage mappings."""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
import re
import shutil
import tomllib

import pandas as pd

_QUOTES = re.compile(r"[“”\"'’‘]")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def norm(username: object) -> str:
    return _QUOTES.sub("", str(username)).strip().lower()


def _tokens(text: str) -> set[str]:
    cleaned = _NON_ALNUM.sub(" ", norm(text).split("@", 1)[0])
    return {t for t in cleaned.split() if len(t) >= 2}


@dataclass
class Identities:
    people: dict[str, str] = field(default_factory=dict)  # normalised username -> person
    bots: set[str] = field(default_factory=set)
    outside: set[str] = field(default_factory=set)
    raw_people: dict[str, list[str]] = field(default_factory=dict)

    def classify(self, username: object, name: object = "") -> tuple[str, str]:
        """Return (kind, person). kind is person | bot | outside | unmapped."""
        key = norm(username)
        if key in self.bots:
            return "bot", str(name or username)
        if key in self.outside:
            return "outside", str(name or username)
        if key in self.people:
            return "person", self.people[key]
        return "unmapped", str(name or username)

    def canonical_names(self) -> list[str]:
        return sorted(set(self.people.values()) | set(self.raw_people.keys()))


def load_identities(path: Path) -> Identities:
    if not path.exists():
        return Identities()
    cfg = tomllib.loads(path.read_text(encoding="utf-8"))
    raw_people = {str(person): [str(u) for u in users] for person, users in cfg.get("people", {}).items()}
    people = {norm(u): person for person, users in raw_people.items() for u in users}
    return Identities(
        people=people,
        bots={norm(u) for u in cfg.get("bots", {}).get("usernames", [])},
        outside={norm(u) for u in cfg.get("outside", {}).get("usernames", [])},
        raw_people=raw_people,
    )


def _toml_quote(val: str) -> str:
    escaped = val.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def save_identities_config(path: Path, people_map: dict[str, list[str]], bots: set[str], outside: set[str]) -> None:
    """Write identities.toml cleanly (keeping a .bak backup when overwriting)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        shutil.copyfile(path, path.with_suffix(".toml.bak"))

    lines = [
        "# Identity mapping for GitLab Web Analysis & Reporting",
        "# Maps GitLab usernames, commit emails, and display names to canonical people.",
        "",
        "[bots]",
        "usernames = [" + ", ".join(_toml_quote(u) for u in sorted(bots)) + "]",
        "",
        "[outside]",
        "usernames = [" + ", ".join(_toml_quote(u) for u in sorted(outside)) + "]",
        "",
        "[people]",
    ]
    for person in sorted(people_map):
        aliases = sorted({norm(u): u.strip() for u in people_map[person] if str(u).strip()}.values(), key=str.lower)
        if aliases:
            lines.append(f"{_toml_quote(person)} = [" + ", ".join(_toml_quote(a) for a in aliases) + "]")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def apply_identity_updates(
    path: Path,
    updates: list[dict],
) -> int:
    """Apply a batch of identity mapping actions to identities.toml.

    Each item in `updates` has:
      - username: str
      - action: "person" | "new_person" | "bot" | "outside"
      - target: canonical person name (required when action in {"person", "new_person"})
    Returns count of applied mappings.
    """
    cfg = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    people_map: dict[str, list[str]] = {
        str(p): [str(u) for u in us] for p, us in cfg.get("people", {}).items()
    }
    bots: set[str] = {norm(u) for u in cfg.get("bots", {}).get("usernames", [])}
    outside: set[str] = {norm(u) for u in cfg.get("outside", {}).get("usernames", [])}

    applied = 0
    for item in updates:
        raw_u = str(item.get("username", "")).strip()
        key = norm(raw_u)
        action = item.get("action", "")
        target = str(item.get("target", "")).strip()
        if not key or action not in {"person", "new_person", "bot", "outside"}:
            continue
        if action in {"person", "new_person"} and not target:
            continue

        # Remove from any prior bucket first
        bots.discard(key)
        outside.discard(key)
        for p in list(people_map):
            people_map[p] = [u for u in people_map[p] if norm(u) != key]

        if action == "bot":
            bots.add(key)
        elif action == "outside":
            outside.add(key)
        else:
            people_map.setdefault(target, []).append(raw_u)
        applied += 1

    if applied:
        save_identities_config(path, people_map, bots, outside)
    return applied


def suggest_identity_matches(unmapped_df: pd.DataFrame, ident: Identities) -> pd.DataFrame:
    """Return deduplicated unmapped accounts with fuzzy-matched suggested canonical people."""
    if unmapped_df.empty:
        return pd.DataFrame(columns=["username", "display_name", "signals", "projects", "suggested_person", "confidence"])

    df = unmapped_df.copy()
    if "signals" not in df.columns:
        df["signals"] = 1
    grouped = (
        df.groupby("username", as_index=False)
        .agg(
            display_name=("name", lambda s: next((str(x) for x in s if pd.notna(x) and str(x).strip()), "")),
            signals=("signals", "sum"),
            projects=("project", "nunique"),
        )
        .sort_values(["signals", "projects"], ascending=False)
    )

    candidates: list[tuple[str, set[str], str]] = []
    for canonical in ident.canonical_names():
        aliases = ident.raw_people.get(canonical, [])
        tok = _tokens(canonical)
        for a in aliases:
            tok |= _tokens(a)
        candidates.append((canonical, tok, norm(canonical)))

    bot_rx = re.compile(r"(bot|renovate|dependabot|gitlab-ci|automation|service[-_]?account|ci[-_])", re.I)
    suggestions = []
    confidences = []
    for row in grouped.itertuples(index=False):
        u_str = str(row.username)
        d_str = str(row.display_name)
        if bot_rx.search(u_str) or bot_rx.search(d_str):
            suggestions.append("[Bot]")
            confidences.append(0.9)
            continue

        row_tokens = _tokens(u_str) | _tokens(d_str)
        best_person = ""
        best_score = 0.0
        for canonical, c_tokens, c_norm in candidates:
            overlap = len(row_tokens & c_tokens) / max(len(row_tokens), 1) if row_tokens else 0.0
            seq = max(
                SequenceMatcher(None, norm(d_str), c_norm).ratio() if d_str else 0.0,
                SequenceMatcher(None, norm(u_str).split("@", 1)[0], c_norm).ratio(),
            )
            score = max(overlap * 0.9, seq)
            if score > best_score:
                best_score = score
                best_person = canonical
        if best_score >= 0.58:
            suggestions.append(best_person)
            confidences.append(round(best_score, 2))
        else:
            suggestions.append("")
            confidences.append(0.0)

    grouped["suggested_person"] = suggestions
    grouped["confidence"] = confidences
    return grouped.reset_index(drop=True)
