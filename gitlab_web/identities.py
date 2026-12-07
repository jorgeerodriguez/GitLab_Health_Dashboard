"""Who is who: merge one person's usernames/emails, and set bots and outsiders aside."""

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

_QUOTES = re.compile(r"[“”\"'’‘]")


def norm(username: object) -> str:
    return _QUOTES.sub("", str(username)).strip().lower()


@dataclass
class Identities:
    people: dict[str, str] = field(default_factory=dict)  # normalised username -> person
    bots: set[str] = field(default_factory=set)
    outside: set[str] = field(default_factory=set)

    def classify(self, username: object, name: object) -> tuple[str, str]:
        """Return (kind, person). kind is person | bot | outside | unmapped."""
        key = norm(username)
        if key in self.bots:
            return "bot", str(name)
        if key in self.outside:
            return "outside", str(name)
        if key in self.people:
            return "person", self.people[key]
        return "unmapped", str(name)


def load_identities(path: Path) -> Identities:
    if not path.exists():
        return Identities()
    cfg = tomllib.loads(path.read_text(encoding="utf-8"))
    people = {norm(u): person for person, users in cfg.get("people", {}).items() for u in users}
    return Identities(
        people=people,
        bots={norm(u) for u in cfg.get("bots", {}).get("usernames", [])},
        outside={norm(u) for u in cfg.get("outside", {}).get("usernames", [])},
    )
