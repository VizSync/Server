"""Primary application entrypoint.

Run:
  uvicorn app:app --reload --port 8000
"""

from __future__ import annotations

from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import List

from presentations.study.presentation import app, vs


def _discover_presentation_modules() -> List[str]:
    base = Path(__file__).resolve().parent / "presentations"
    modules: List[str] = []
    for child in sorted(base.iterdir()):
        if not child.is_dir() or child.name.startswith("_"):
            continue
        candidate = child / "presentation.py"
        if not candidate.exists():
            continue
        modules.append(f"presentations.{child.name}.presentation")
    return modules


def _extract_presentation_meta(module: ModuleType, fallback_id: str):
    mod_vs = getattr(module, "vs", None)
    if mod_vs is None:
        return fallback_id, fallback_id, "", []
    state = getattr(mod_vs, "state", None)
    if state is None:
        return fallback_id, fallback_id, "", []
    active_id = getattr(state, "active_presentation_id", "default")
    deck_id = str(active_id or fallback_id)
    deck_name = deck_id
    deck_author = ""
    deck_password = ""
    loaded = getattr(state, "loaded_presentations", None)
    if isinstance(loaded, list):
        match = next((p for p in loaded if isinstance(p, dict) and p.get("id") == deck_id), None)
        if match:
            deck_name = str(match.get("name") or deck_id)
            deck_author = str(match.get("author") or "").strip()
            deck_password = str(match.get("password") or deck_password).strip()
    if not deck_password:
        deck_password = str(getattr(mod_vs, "presentation_password", "")).strip()
    getter = getattr(state, "get_slides", None)
    if callable(getter):
        slides = list(getter(active_id))
    else:
        slides = list(getattr(state, "slides", []))
    return deck_id, deck_name, deck_author, deck_password, slides


def _register_all_presentations() -> None:
    discovered = _discover_presentation_modules()
    for module_name in discovered:
        module = import_module(module_name)
        fallback_id = module_name.split(".")[1]
        pid, deck_name, deck_author, deck_password, slides = _extract_presentation_meta(module, fallback_id)
        if not slides:
            continue

        vs.state.presentation_slides[pid] = slides

        existing = next((p for p in vs.state.loaded_presentations if p.get("id") == pid), None)
        if existing is None:
            vs.state.loaded_presentations.append(
                {"id": pid, "name": deck_name, "author": deck_author, "password": deck_password}
            )
        else:
            existing["name"] = deck_name
            existing["author"] = deck_author
            existing["password"] = deck_password

    # Ensure deterministic order in Home "Present On" list.
    vs.state.loaded_presentations.sort(key=lambda p: str(p.get("name") or p.get("id") or ""))


_register_all_presentations()

__all__ = ["app", "vs"]
