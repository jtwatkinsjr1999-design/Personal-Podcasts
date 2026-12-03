#!/usr/bin/env python3
"""
Configuration loader — loads shared config and per-show podcast profiles.

The multi-podcast creator is entirely config-driven: everything a show needs
lives in its profile (config/profiles/<name>.json) plus the shared host pack
(config/hosts.json) and prompt templates (config/prompts.json). No show
strings are hard-coded in the pipeline.
"""

import json
import os
import tempfile
from functools import lru_cache
from pathlib import Path

CONFIG_DIR = Path(__file__).parent / "config"
PROFILES_DIR = CONFIG_DIR / "profiles"

# One switch for every Haiku role (ranking, clustering). Haiku 5.5 is 10x
# cheaper than Haiku 4.5 ($0.10/$0.50 vs $1/$5 per MTok) — ported from the
# Cariboo Signals move of every Haiku role to 5.5.
HAIKU_MODEL = os.getenv("CLAUDE_HAIKU_MODEL", "claude-haiku-5-5")


def thinking_off(model: str) -> dict:
    """The lowest thinking setting `model` accepts, for small structured calls.

    Haiku 5.5 and Sonnet 5 think when `thinking` is omitted, and thinking shares
    `max_tokens` with the answer: a 600-token JSON call comes back empty. They
    take {"type": "disabled"}; Sonnet 5.5 rejects that with a 400 and takes
    {"type": "between_tools"}. Opus 5.5 cannot turn thinking off at all, so
    never route a small call to it. Follow the model, never hard-code.
    """
    if model.startswith("claude-sonnet-5-5"):
        return {"type": "between_tools"}
    return {"type": "disabled"}


def atomic_write_text(path, text: str, encoding: str = "utf-8") -> None:
    """Write text via a sibling temp file + os.replace.

    A crash mid-write would otherwise leave a truncated feed.xml or citations
    file (the dedup history). os.replace is atomic within a filesystem, so a
    reader sees either the old file or the new one.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding=encoding) as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def atomic_write_json(path, data, **dump_kwargs) -> None:
    """json.dump to path atomically (indent=2 by default)."""
    dump_kwargs.setdefault("indent", 2)
    atomic_write_text(path, json.dumps(data, **dump_kwargs))


@lru_cache(maxsize=1)
def load_hosts_config():
    """Load host personalities and settings (cached)."""
    with open(CONFIG_DIR / "hosts.json", 'r') as f:
        return json.load(f)


@lru_cache(maxsize=1)
def load_prompts_config():
    """Load shared Claude prompt templates (cached)."""
    with open(CONFIG_DIR / "prompts.json", 'r') as f:
        return json.load(f)


# MVP picker fields and their allowed values / defaults. Single source of truth
# for validation so the generator, tests, and CLI stay in sync.
PROFILE_DEFAULTS = {
    "scope": "regional",        # "regional" | "global"
    "cadence": "dialog",        # "news" | "dialog"
    "depth": "deep_dive",       # "titles" | "deep_dive"
    "length_minutes": 15,       # 5–30
    "schedule": "weekly",       # "daily" | "weekly"
    "schedule_day": "sunday",   # weekday name, used when schedule == "weekly"
    "voices": "cariboo_signals",
    "psa": False,               # include a community-spotlight PSA segment
}
_PROFILE_ENUMS = {
    "scope": {"regional", "global"},
    "cadence": {"news", "dialog"},
    "depth": {"titles", "deep_dive"},
    "schedule": {"daily", "weekly"},
}
_WEEKDAYS = {
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
}


@lru_cache(maxsize=None)
def load_podcast_profile(name="sample"):
    """Load a single podcast recipe from config/profiles/<name>.json (cached per name).

    A profile collapses every MVP picker (topic sources, scope, cadence, depth,
    length, schedule, voices) into one file so the same generator can drive many
    personal podcasts. Missing picker fields fall back to PROFILE_DEFAULTS;
    enum fields are validated so a typo fails fast rather than silently changing
    the episode format.
    """
    path = PROFILES_DIR / f"{name}.json"
    if not path.exists():
        available = ", ".join(p.stem for p in PROFILES_DIR.glob("*.json")) or "none"
        raise FileNotFoundError(
            f"No podcast profile '{name}' in {PROFILES_DIR} (available: {available})"
        )
    with open(path, "r") as f:
        profile = json.load(f)

    merged = {**PROFILE_DEFAULTS, **profile}
    for field, allowed in _PROFILE_ENUMS.items():
        if merged[field] not in allowed:
            raise ValueError(
                f"Profile '{name}' field '{field}'={merged[field]!r} "
                f"must be one of {sorted(allowed)}"
            )
    if not 5 <= int(merged["length_minutes"]) <= 30:
        raise ValueError(
            f"Profile '{name}' length_minutes={merged['length_minutes']} out of range 5–30"
        )
    if merged["schedule"] == "weekly" and merged["schedule_day"] not in _WEEKDAYS:
        raise ValueError(
            f"Profile '{name}' schedule_day={merged['schedule_day']!r} "
            f"must be a weekday name"
        )

    # TRACE enforcement: no profile loads without a structurally valid assessment.
    # The publish gate (trace.assert_publishable) is applied by the generator
    # before an episode is written; here we fail fast on a malformed block.
    import trace as trace_mod
    merged["trace"] = trace_mod.validate_trace(merged.get("trace"))

    merged["name"] = name
    return merged


def list_podcast_profiles():
    """Return the names of all available profiles (config/profiles/*.json)."""
    if not PROFILES_DIR.exists():
        return []
    return sorted(p.stem for p in PROFILES_DIR.glob("*.json"))


def get_voice_for_host(host_key):
    """Get TTS voice for a host."""
    return load_hosts_config()[host_key]["voice"]


def get_azure_voice_for_host(host_key):
    """Get Azure Neural TTS voice name for a host."""
    return load_hosts_config()[host_key]["azure_voice"]


def get_voice_instructions_for_host(host_key):
    """Get OpenAI TTS delivery/emotion instructions for a host."""
    return load_hosts_config()[host_key]["voice_instructions"]


def get_speed_for_host(host_key):
    """Get OpenAI TTS speed multiplier for a host (defaults to 1.0)."""
    return load_hosts_config()[host_key].get("speed", 1.0)


def message_text(response) -> str:
    """Concatenate all text blocks from an Anthropic message response.

    Reasoning-capable models (e.g. claude-sonnet-5) may lead with a
    ThinkingBlock, so response.content[0] is not guaranteed to be a text block.
    Join every text block instead of indexing, which crashes on non-text leads.
    A refusal is a 200 with no text block: this returns "" and every caller
    treats "" as a failure (fallback scores, raw script), never as an answer.
    """
    return "".join(block.text for block in response.content if block.type == "text")


if __name__ == "__main__":
    print("Available podcast profiles:")
    for prof_name in list_podcast_profiles():
        p = load_podcast_profile(prof_name)
        print(f"  - {prof_name}: {p['title']} "
              f"({p['scope']}/{p['cadence']}/{p['depth']}, "
              f"{p['length_minutes']} min, {p['schedule']})")
