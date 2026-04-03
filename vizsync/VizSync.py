from __future__ import annotations
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request, HTTPException, UploadFile, File, Form
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from typing import Callable, Dict, Any, List, Optional, Literal, Union, Tuple
from pydantic import BaseModel
from pathlib import Path
from urllib.parse import parse_qs
import html
import json
import os, uuid, time, csv, io, random, string
import importlib.util
import re
import shutil
import tempfile
import zipfile

SlideKind = Literal["plotly", "d3", "title", "section"]
PRESET_SLOTS: Tuple[str, ...] = ("1", "2", "3", "4")


def _render_markdown(md_text: str) -> str:
    lines = (md_text or "").splitlines()
    parts: List[str] = []
    in_list = False
    for raw in lines:
        line = raw.strip()
        if not line:
            if in_list:
                parts.append("</ul>")
                in_list = False
            continue
        if line.startswith("- "):
            if not in_list:
                parts.append("<ul>")
                in_list = True
            parts.append(f"<li>{html.escape(line[2:].strip())}</li>")
        else:
            if in_list:
                parts.append("</ul>")
                in_list = False
            parts.append(f"<p>{html.escape(line)}</p>")
    if in_list:
        parts.append("</ul>")
    return "".join(parts)


def _load_context_html(context_path: Optional[Union[str, os.PathLike[str]]]) -> Optional[str]:
    if not context_path:
        return None
    try:
        text = Path(context_path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    return _render_markdown(text)


def _resolve_context_html(
    *,
    context: Optional[str],
    context_md: Optional[Union[str, os.PathLike[str]]],
) -> Optional[str]:
    if context_md:
        return _load_context_html(context_md)
    if context:
        return _render_markdown(context)
    return None


class Slide(BaseModel):
    id: str
    title: str
    kind: SlideKind
    payload: Dict[str, Any]
    subtitle: Optional[str] = None
    layout: Optional[str] = None
    context_html: Optional[str] = None


class AnalyticsTracker:
    def __init__(self):
        self.by_slide: Dict[str, Dict[str, Any]] = {}
        self.slide_presence: Dict[str, Dict[str, Any]] = {}
        self.presence_ttl_sec = 20.0

    def _ensure(self, slide_id: str) -> Dict[str, Any]:
        entry = self.by_slide.get(slide_id)
        if entry is None:
            entry = {
                "interaction_count": 0,
                "interaction_types": {},
                "interaction_users": set(),
                "submission_count": 0,
                "done_users": set(),
                "presence_users": set(),
                "time_ms": 0.0,
                "time_samples": 0,
                "time_by_user": {},
            }
            self.by_slide[slide_id] = entry
        return entry

    def record_submission(self, slide_id: str):
        self._ensure(slide_id)["submission_count"] += 1

    def record_done(self, slide_id: str, user_token: str, *, done: bool = True):
        token = (user_token or "").strip()
        if not token:
            return
        entry = self._ensure(slide_id)
        done_users = entry["done_users"]
        if done:
            done_users.add(token)
        else:
            done_users.discard(token)

    def record_interactions(self, slide_id: str, counts: Dict[str, int], *, user_token: Optional[str] = None):
        if not counts:
            return
        entry = self._ensure(slide_id)
        for raw_kind, raw_count in counts.items():
            try:
                amt = int(raw_count)
            except (TypeError, ValueError):
                continue
            if amt <= 0:
                continue
            label = str(raw_kind or "unknown")
            entry["interaction_count"] += amt
            entry["interaction_types"][label] = entry["interaction_types"].get(label, 0) + amt
        if user_token:
            entry["interaction_users"].add(user_token)

    def record_time(self, slide_id: str, duration_ms: float, *, user_token: Optional[str] = None):
        try:
            duration = float(duration_ms)
        except (TypeError, ValueError):
            return
        if duration <= 0:
            return
        duration = max(0.0, min(duration, 3_600_000.0))  # clamp to 1 hour
        entry = self._ensure(slide_id)
        entry["time_ms"] += duration
        entry["time_samples"] += 1
        if user_token:
            time_by_user = entry["time_by_user"]
            time_by_user[user_token] = time_by_user.get(user_token, 0.0) + duration

    def record_presence(self, slide_id: str, user_token: str):
        token = (user_token or "").strip()
        if not token:
            return
        self._ensure(slide_id)["presence_users"].add(token)
        self.slide_presence[token] = {"slide_id": slide_id, "updated_at": time.time()}

    def clear_presence(self, user_token: str):
        token = (user_token or "").strip()
        if not token:
            return
        self.slide_presence.pop(token, None)

    def build_summary(self, slides: List[Slide]) -> List[Dict[str, Any]]:
        now = time.time()
        live_by_slide: Dict[str, int] = {}
        stale_tokens: List[str] = []
        for token, info in self.slide_presence.items():
            slide_id = info.get("slide_id")
            updated_at = float(info.get("updated_at") or 0.0)
            if not slide_id:
                stale_tokens.append(token)
                continue
            if now - updated_at > self.presence_ttl_sec:
                stale_tokens.append(token)
                continue
            live_by_slide[slide_id] = live_by_slide.get(slide_id, 0) + 1
        for token in stale_tokens:
            self.slide_presence.pop(token, None)

        summary: List[Dict[str, Any]] = []
        for idx, slide in enumerate(slides):
            entry = self.by_slide.get(slide.id)
            if not entry:
                summary.append({
                    "slide_id": slide.id,
                    "index": idx,
                    "title": slide.title,
                    "subtitle": slide.subtitle,
                    "interaction_count": 0,
                    "interaction_types": {},
                    "unique_interactors": 0,
                    "submission_count": 0,
                    "participants": 0,
                    "all_time_on_slide": 0,
                    "current_on_slide": live_by_slide.get(slide.id, 0),
                    "total_time_ms": 0.0,
                    "average_time_ms": 0.0,
                    "time_samples": 0,
                })
                continue
            participants = entry.get("time_by_user", {})
            participant_count = len(participants)
            total_time = entry.get("time_ms", 0.0)
            time_samples = entry.get("time_samples", 0)
            active_users = set(entry.get("interaction_users", set()))
            done_users = set(entry.get("done_users", set()))
            # "Done" progress is based only on users who have actively interacted
            # with the slide, not passive viewers who only generated time samples.
            done_total = len(active_users)
            done_count = len(done_users.intersection(active_users))
            if done_total:
                done_count = min(done_count, done_total)
                done_percent = (done_count / done_total) * 100.0
            else:
                done_percent = 0.0
            if participant_count:
                avg_time = total_time / participant_count
            elif time_samples:
                avg_time = total_time / time_samples
            else:
                avg_time = 0.0
            summary.append({
                "slide_id": slide.id,
                "index": idx,
                "title": slide.title,
                "subtitle": slide.subtitle,
                "interaction_count": entry.get("interaction_count", 0),
                "interaction_types": dict(entry.get("interaction_types", {})),
                "unique_interactors": len(entry.get("interaction_users", set())),
                "submission_count": entry.get("submission_count", 0),
                "done_count": done_count,
                "done_total": done_total,
                "done_percent": done_percent,
                "participants": participant_count,
                "all_time_on_slide": len(entry.get("presence_users", set())),
                "current_on_slide": live_by_slide.get(slide.id, 0),
                "total_time_ms": total_time,
                "average_time_ms": avg_time,
                "time_samples": time_samples,
            })
        return summary

class InMemoryState:
    def __init__(self):
        self.active_presentation_id: str = "default"
        self.presentation_slides: Dict[str, List[Slide]] = {}
        self.loaded_presentations: List[Dict[str, Any]] = []
        self.sessions: Dict[str, Dict[str, Any]] = {}
        self.temporary_presentations: Dict[str, Dict[str, str]] = {}
        self.presentation_default_views: Dict[str, Dict[str, Any]] = {}

    def set_active_presentation(
        self,
        presentation_id: str,
        name: Optional[str] = None,
        author: Optional[str] = None,
        password: Optional[str] = None,
    ):
        pid = (presentation_id or "default").strip() or "default"
        self.active_presentation_id = pid
        if pid not in self.presentation_slides:
            self.presentation_slides[pid] = []
        self.presentation_default_views.setdefault(pid, {})
        password_value = (password or "").strip()
        if not any((p.get("id") == pid) for p in self.loaded_presentations):
            self.loaded_presentations.append(
                {
                    "id": pid,
                    "name": name or pid,
                    "author": (author or "").strip(),
                    "password": password_value,
                }
            )
        elif name:
            for p in self.loaded_presentations:
                if p.get("id") == pid:
                    p["name"] = name
                    if author is not None:
                        p["author"] = (author or "").strip()
                    if password is not None:
                        p["password"] = password_value
                    break
        elif password is not None:
            for p in self.loaded_presentations:
                if p.get("id") == pid:
                    p["password"] = password_value
                    break

    def get_slides(self, presentation_id: Optional[str]) -> List[Slide]:
        pid = (presentation_id or "").strip()
        return self.presentation_slides.get(pid, [])

    def add_slide(self, slide: Slide):
        self.presentation_slides.setdefault(self.active_presentation_id, []).append(slide)

    def create_session(self, presentation_id: str, presenter_name: str, presenter_token: str) -> str:
        session_id = str(uuid.uuid4())
        access_code = "".join(random.choice(string.ascii_lowercase) for _ in range(5))
        slides = self.get_slides(presentation_id)
        max_idx = max(0, len(slides) - 1)
        defaults_snapshot: Dict[str, Any] = {}
        presentation_defaults = self.presentation_default_views.setdefault(presentation_id, {})
        if presentation_defaults:
            try:
                defaults_snapshot = json.loads(json.dumps(presentation_defaults))
            except Exception:
                defaults_snapshot = dict(presentation_defaults)
        self.sessions[session_id] = {
            "session_id": session_id,
            "presentation_id": presentation_id,
            "started_at": time.time(),
            "presenter_name": presenter_name,
            "presenter_token": presenter_token,
            "audience_access_enabled": False,
            "audience_access_code": access_code,
            "presenter_banner_enabled": True,
            "audience_url_banner_enabled": True,
            "qr_banner_position": "none",
            "analytics_enabled": True,
            "current_index": 0,
            "max_revealed_index": min(0, max_idx),
            "queue": [],
            "presentation_state": {},
            "presenter_default_views": defaults_snapshot,
            "analytics": AnalyticsTracker(),
        }
        return session_id

    def get_session(self, session_id: Optional[str]) -> Optional[Dict[str, Any]]:
        if not session_id:
            return None
        return self.sessions.get(session_id)

    def remove_session(self, session_id: str):
        self.sessions.pop(session_id, None)

    def register_temporary_presentation(
        self,
        presentation_id: str,
        name: str,
        author: str,
        slides: List[Slide],
        *,
        source_dir: str,
        module_name: str,
        password: Optional[str] = None,
    ) -> None:
        pid = (presentation_id or "").strip()
        if not pid:
            raise ValueError("Missing presentation id")
        self.presentation_slides[pid] = list(slides)
        password_value = (password or "").strip()
        existing = next((p for p in self.loaded_presentations if p.get("id") == pid), None)
        if existing is None:
            self.loaded_presentations.append(
                {
                    "id": pid,
                    "name": name or pid,
                    "author": (author or "").strip(),
                    "password": password_value,
                }
            )
        else:
            existing["name"] = name or pid
            existing["author"] = (author or "").strip()
            existing["password"] = password_value
        self.temporary_presentations[pid] = {
            "source_dir": source_dir,
            "module_name": module_name,
        }

    def is_temporary_presentation(self, presentation_id: Optional[str]) -> bool:
        pid = (presentation_id or "").strip()
        return bool(pid and pid in self.temporary_presentations)

    def cleanup_temporary_presentation(self, presentation_id: Optional[str]) -> None:
        pid = (presentation_id or "").strip()
        if not pid:
            return
        meta = self.temporary_presentations.pop(pid, None) or {}
        self.presentation_slides.pop(pid, None)
        self.loaded_presentations = [p for p in self.loaded_presentations if p.get("id") != pid]
        source_dir = str(meta.get("source_dir") or "").strip()
        if source_dir:
            try:
                shutil.rmtree(source_dir)
            except Exception:
                pass

class ConnectionManager:
    def __init__(self):
        self.groups: Dict[str, set[WebSocket]] = {"audience": set(), "presenter": set(), "presentation": set()}

    async def connect(self, group: str, websocket: WebSocket):
        await websocket.accept()
        self.groups.setdefault(group, set()).add(websocket)

    def disconnect(self, group: str, websocket: WebSocket):
        self.groups.get(group, set()).discard(websocket)

    async def broadcast(self, group: str, message: Dict[str, Any]):
        dead = []
        for ws in list(self.groups.get(group, set())):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.groups[group].discard(ws)

    async def fanout_all(self, message: Dict[str, Any]):
        for group in list(self.groups.keys()):
            await self.broadcast(group, message)

class VizSync:
    def __init__(
        self,
        presenter_key: Optional[str] = None,
        mount_path: str = "",
        *,
        presentation_id: str = "default",
        presentation_name: Optional[str] = None,
        presentation_author: Optional[str] = None,
        presentation_password: Optional[str] = None,
        default_view_path: Optional[str | Path] = None,
    ):
        self.presenter_key = presenter_key or os.environ.get("VIZSYNC_PRESENTER_KEY", "letmein")
        self.presentation_password = (presentation_password or "").strip()
        self.state = InMemoryState()
        self.state.set_active_presentation(
            presentation_id,
            presentation_name or presentation_id,
            presentation_author,
            password=self.presentation_password,
        )
        self._slide_counter = 0
        self.default_view_path = Path(default_view_path).resolve() if default_view_path else None
        self._load_default_views_from_disk()
        self.conn = ConnectionManager()

        self.app = FastAPI(title="VizSync")
        here = os.path.dirname(__file__)
        templates_path = os.path.join(here, "templates")
        static_path = os.path.join(here, "static")
        self.templates = Jinja2Templates(directory=templates_path)
        if os.path.isdir(static_path):
            self.app.mount(f"{mount_path}/static", StaticFiles(directory=static_path), name="static")

        self._install_routes(mount_path)

    def register_slide(
        self,
        title: str,
        kind: SlideKind,
        payload: Dict[str, Any],
        *,
        subtitle: Optional[str] = None,
        layout: Optional[str] = None,
        context_html: Optional[str] = None,
    ):
        slide = Slide(
            id=self._make_slide_id(title),
            title=title,
            kind=kind,
            payload=payload,
            subtitle=subtitle,
            layout=layout,
            context_html=context_html,
        )
        self.state.add_slide(slide)
        return slide

    def _make_slide_id(self, title: str) -> str:
        self._slide_counter += 1
        slug = self._slugify(title)
        return f"{self.state.active_presentation_id}-{self._slide_counter:04d}-{slug}"

    def _slugify(self, text: str) -> str:
        value = (text or "").strip().lower()
        value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
        if not value:
            value = "slide"
        trimmed = value[:48].strip("-")
        return trimmed or "slide"

    def _normalize_presets_entry(self, value: Any) -> Dict[str, Dict[str, Any]]:
        if isinstance(value, dict) and "presets" in value and isinstance(value["presets"], dict):
            normalized: Dict[str, Any] = {}
            for slot in PRESET_SLOTS:
                if slot in value["presets"] and value["presets"][slot] is not None:
                    normalized[slot] = value["presets"][slot]
            return {"presets": normalized}
        if value is None:
            return {"presets": {}}
        if isinstance(value, dict):
            return {"presets": {"1": value}}
        return {"presets": {"1": value}}

    def _clone_presets_entry(self, value: Any) -> Dict[str, Dict[str, Any]]:
        normalized = self._normalize_presets_entry(value)
        try:
            return json.loads(json.dumps(normalized))
        except Exception:
            return {"presets": dict(normalized.get("presets", {}))}

    def _load_default_views_from_disk(self):
        if not self.default_view_path:
            return
        try:
            raw = self.default_view_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        except Exception:
            return
        try:
            data = json.loads(raw)
        except Exception:
            return
        if isinstance(data, dict):
            normalized: Dict[str, Dict[str, Dict[str, Any]]] = {}
            for slide_id, entry in data.items():
                normalized[slide_id] = self._clone_presets_entry(entry)
            self.state.presentation_default_views[self.state.active_presentation_id] = normalized

    def _persist_default_views_to_disk(self):
        if not self.default_view_path:
            return
        payload = self.state.presentation_default_views.get(self.state.active_presentation_id, {})
        serialized = {slide_id: self._clone_presets_entry(entry) for slide_id, entry in payload.items()}
        try:
            self.default_view_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.default_view_path.with_suffix(self.default_view_path.suffix + ".tmp")
            tmp_path.write_text(json.dumps(serialized, indent=2), encoding="utf-8")
            tmp_path.replace(self.default_view_path)
        except Exception:
            pass

    def add_title_slide(
        self,
        title: str,
        *,
        subtitle: Optional[str] = None,
        author: Optional[str] = None,
        context: Optional[str] = None,
        context_md: Optional[str] = None,
    ):
        context_html = _resolve_context_html(context=context, context_md=context_md)
        payload: Dict[str, Any] = {}
        if author:
            payload["author"] = author
        return self.register_slide(
            title,
            "title",
            payload,
            subtitle=subtitle,
            layout="title-only",
            context_html=context_html,
        )

    def add_section_slide(
        self,
        title: str,
        *,
        subtitle: Optional[str] = None,
        context: Optional[str] = None,
        context_md: Optional[str] = None,
    ):
        context_html = _resolve_context_html(context=context, context_md=context_md)
        return self.register_slide(
            title,
            "section",
            {},
            subtitle=subtitle,
            layout="section-only",
            context_html=context_html,
        )

    def slide(
        self,
        title: str,
        kind: SlideKind,
        *,
        subtitle: Optional[str] = None,
        layout: Optional[str] = None,
        context: Optional[str] = None,
        context_md: Optional[str] = None,
    ):
        def decorator(func: Callable[[], Dict[str, Any]]):
            payload = func()
            context_html = _resolve_context_html(context=context, context_md=context_md)
            self.register_slide(
                title,
                kind,
                payload,
                subtitle=subtitle,
                layout=layout,
                context_html=context_html,
            )
            return func
        return decorator

    def _install_routes(self, mount_path: str):
        app, templates, expected_key, state, conn = self.app, self.templates, self.presenter_key, self.state, self.conn

        def slide_exists(slide_id: Optional[str], *, session: Optional[Dict[str, Any]] = None) -> bool:
            if not slide_id:
                return False
            if session is not None:
                slides = state.get_slides(session.get("presentation_id"))
                return any(s.id == slide_id for s in slides)
            return any(s.id == slide_id for slides in state.presentation_slides.values() for s in slides)

        def session_slides(session: Dict[str, Any]) -> List[Slide]:
            return state.get_slides(session.get("presentation_id"))

        def resolve_session_id(req: Request, *, required: bool = True) -> Optional[str]:
            session_id = req.query_params.get("session")
            if session_id and state.get_session(session_id):
                return session_id
            if required:
                raise HTTPException(status_code=404, detail="Session not found")
            return None

        def session_group(role: str, session_id: str) -> str:
            return f"{role}:{session_id}"

        def _is_presenter_request(req: Request) -> bool:
            return req.query_params.get("key") == expected_key

        def _audience_code_is_valid(session: Dict[str, Any], code: Optional[str]) -> bool:
            if not session.get("audience_access_enabled"):
                return True
            supplied = (code or "").strip().lower()
            expected = (session.get("audience_access_code") or "").strip().lower()
            return bool(supplied and expected and supplied == expected)

        def _require_audience_access(req: Request, session: Dict[str, Any]):
            if _is_presenter_request(req):
                return
            code = req.query_params.get("aud_code")
            if _audience_code_is_valid(session, code):
                return
            raise HTTPException(status_code=403, detail="Audience access code required")

        async def broadcast_session(session_id: str, message: Dict[str, Any]):
            await conn.broadcast(session_group("audience", session_id), message)
            await conn.broadcast(session_group("presenter", session_id), message)
            await conn.broadcast(session_group("presentation", session_id), message)

        def parse_owned_session_cookie(raw: Optional[str]) -> set[str]:
            if not raw:
                return set()
            return {part.strip() for part in raw.split(",") if part and part.strip()}

        def active_presentations(viewer_sessions: Optional[set[str]] = None) -> List[Dict[str, Any]]:
            items: List[Dict[str, Any]] = []
            for session in state.sessions.values():
                match = next(
                    (p for p in state.loaded_presentations if p.get("id") == session.get("presentation_id")),
                    None,
                )
                if not match:
                    continue
                sid = session["session_id"]
                items.append({
                    "id": match.get("id"),
                    "session_id": sid,
                    "name": match.get("name"),
                    "author": match.get("author") or "",
                    "audience_url": f"{mount_path}/audience?session={sid}",
                    "audience_mobile_url": f"{mount_path}/audience_mobile?session={sid}",
                    "presenter_url": f"{mount_path}/presenter?key={expected_key}&session={sid}",
                    "terminate_url": f"{mount_path}/api/presentation/terminate?key={expected_key}&session={sid}",
                    "started_at": session.get("started_at"),
                    "presenter_name": session.get("presenter_name") or "Presenter",
                    "can_rejoin_as_presenter": bool(viewer_sessions and sid in viewer_sessions),
                })
            items.sort(key=lambda row: row.get("started_at") or 0.0, reverse=True)
            return items

        def serialize_loaded_presentations() -> List[Dict[str, Any]]:
            return [
                {
                    "id": p.get("id"),
                    "name": p.get("name"),
                    "author": p.get("author") or "",
                    "slide_count": len(state.get_slides(p.get("id"))),
                    "start_url": f"{mount_path}/api/presentation/start/{p.get('id')}",
                    "locked": bool(str(p.get("password") or "").strip()),
                }
                for p in state.loaded_presentations
            ]

        def _normalize_uploaded_presentation_id(raw_id: str, fallback_stem: str) -> str:
            base = (raw_id or "").strip().lower()
            if not base:
                base = (fallback_stem or "upload").strip().lower()
            safe = "".join(ch if (ch.isalnum() or ch in {"_", "-"}) else "_" for ch in base).strip("_")
            if not safe:
                safe = "upload"
            candidate = f"upload_{safe}"
            if not any(p.get("id") == candidate for p in state.loaded_presentations):
                return candidate
            return f"{candidate}_{uuid.uuid4().hex[:8]}"

        def _safe_extract_zip(zip_path: str, dest_dir: str) -> None:
            with zipfile.ZipFile(zip_path, "r") as zf:
                for member in zf.infolist():
                    member_name = member.filename or ""
                    if not member_name:
                        continue
                    if member_name.startswith("/") or ".." in Path(member_name).parts:
                        raise HTTPException(status_code=400, detail="Invalid zip paths")
                    target_path = Path(dest_dir, member_name).resolve()
                    if not str(target_path).startswith(str(Path(dest_dir).resolve())):
                        raise HTTPException(status_code=400, detail="Invalid zip paths")
                zf.extractall(dest_dir)

        def _load_uploaded_presentation(extract_root: str, zip_name: str) -> Dict[str, Any]:
            root = Path(extract_root)
            candidates = sorted(root.rglob("presentation.py"))
            if not candidates:
                raise HTTPException(status_code=400, detail="Zip must contain a presentation.py file")
            entry = candidates[0]
            module_name = f"vizsync_uploaded_{uuid.uuid4().hex}"
            spec = importlib.util.spec_from_file_location(module_name, entry)
            if spec is None or spec.loader is None:
                raise HTTPException(status_code=400, detail="Unable to load uploaded presentation")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            mod_vs = getattr(module, "vs", None)
            if mod_vs is None:
                raise HTTPException(status_code=400, detail="Uploaded presentation.py must define a `vs` instance")
            mod_state = getattr(mod_vs, "state", None)
            if mod_state is None:
                raise HTTPException(status_code=400, detail="Uploaded presentation has invalid state")
            active_id = str(getattr(mod_state, "active_presentation_id", "") or "").strip()
            getter = getattr(mod_state, "get_slides", None)
            if not callable(getter):
                raise HTTPException(status_code=400, detail="Uploaded presentation state is missing get_slides()")
            slides = list(getter(active_id))
            if not slides:
                raise HTTPException(status_code=400, detail="Uploaded presentation has no slides")

            deck_name = active_id or Path(zip_name).stem or "Uploaded Presentation"
            deck_author = ""
            deck_password = ""
            loaded = getattr(mod_state, "loaded_presentations", None)
            if isinstance(loaded, list):
                match = next((p for p in loaded if isinstance(p, dict) and p.get("id") == active_id), None)
                if isinstance(match, dict):
                    deck_name = str(match.get("name") or deck_name)
                    deck_author = str(match.get("author") or "").strip()
                    deck_password = str(match.get("password") or deck_password).strip()
            if not deck_name:
                deck_name = "Uploaded Presentation"
            if not deck_password:
                deck_password = str(getattr(mod_vs, "presentation_password", "")).strip()

            presentation_id = _normalize_uploaded_presentation_id(active_id, Path(zip_name).stem)
            return {
                "presentation_id": presentation_id,
                "name": deck_name,
                "author": deck_author,
                "slides": slides,
                "module_name": module_name,
                "password": deck_password,
            }

        @app.get(f"{mount_path}/", response_class=HTMLResponse)
        async def root(request: Request):
            viewer_sessions = parse_owned_session_cookie(request.cookies.get("vizsync_presenter_sessions"))
            return templates.TemplateResponse(
                "index.html",
                {
                    "request": request,
                    "active_presentations": active_presentations(viewer_sessions),
                    "loaded_presentations": serialize_loaded_presentations(),
                    "status_url": f"{mount_path}/api/presentation/status",
                    "upload_start_url": f"{mount_path}/api/presentation/upload",
                },
            )

        @app.get(f"{mount_path}/api/presentation/status")
        async def presentation_status(request: Request):
            viewer_sessions = parse_owned_session_cookie(request.cookies.get("vizsync_presenter_sessions"))
            return {
                "active_presentations": active_presentations(viewer_sessions),
                "loaded_presentations": serialize_loaded_presentations(),
            }

        @app.post(f"{mount_path}/api/presentation/start/{{presentation_id}}")
        async def start_presentation(presentation_id: str, request: Request):
            match = next((p for p in state.loaded_presentations if p.get("id") == presentation_id), None)
            if not match:
                raise HTTPException(status_code=404, detail="Presentation not found")
            if not state.get_slides(presentation_id):
                raise HTTPException(status_code=409, detail="Presentation has no slides loaded")
            presenter_name = ""
            require_audience_code = False
            analytics_enabled = True
            submitted_password = ""
            try:
                form = await request.form()
                presenter_name = str(form.get("presenter_name") or "").strip()
                require_audience_code = str(form.get("require_audience_code") or "").strip().lower() in {"1", "true", "on", "yes"}
                analytics_raw = str(form.get("analytics_enabled") or "1").strip().lower()
                analytics_enabled = analytics_raw not in {"0", "false", "off", "no"}
                submitted_password = str(form.get("presentation_password") or "").strip()
            except Exception:
                content_type = (request.headers.get("content-type") or "").lower()
                if "application/x-www-form-urlencoded" in content_type:
                    raw_body = (await request.body()).decode("utf-8", errors="ignore")
                    parsed = parse_qs(raw_body)
                    presenter_name = str((parsed.get("presenter_name") or [""])[0]).strip()
                    require_raw = str((parsed.get("require_audience_code") or [""])[0]).strip().lower()
                    require_audience_code = require_raw in {"1", "true", "on", "yes"}
                    analytics_raw = str((parsed.get("analytics_enabled") or ["1"])[0]).strip().lower()
                    analytics_enabled = analytics_raw not in {"0", "false", "off", "no"}
                    submitted_password = str((parsed.get("presentation_password") or [""])[0]).strip()
            if not presenter_name:
                presenter_name = "Presenter"
            if len(presenter_name) > 60:
                presenter_name = presenter_name[:60]
            deck_password = str(match.get("password") or "").strip()
            if deck_password:
                if not submitted_password or submitted_password != deck_password:
                    raise HTTPException(status_code=403, detail="Password required to start this presentation")
            presenter_token = str(uuid.uuid4())
            session_id = state.create_session(
                presentation_id=presentation_id,
                presenter_name=presenter_name,
                presenter_token=presenter_token,
            )
            session = state.get_session(session_id)
            if session is not None:
                session["audience_access_enabled"] = bool(require_audience_code)
                session["analytics_enabled"] = bool(analytics_enabled)
            status_msg = {
                "type": "presentation_status",
                "active_presentations": active_presentations({session_id}),
            }
            await conn.fanout_all(status_msg)
            resp = RedirectResponse(
                url=f"{mount_path}/presenter?key={expected_key}&session={session_id}",
                status_code=303,
            )
            owned = parse_owned_session_cookie(request.cookies.get("vizsync_presenter_sessions"))
            owned.add(session_id)
            resp.set_cookie(
                "vizsync_presenter_sessions",
                ",".join(sorted(owned)),
                max_age=60 * 60 * 12,
                samesite="lax",
                path=mount_path or "/",
            )
            return resp

        @app.post(f"{mount_path}/api/presentation/upload")
        async def upload_and_start_presentation(
            request: Request,
            presenter_name: str = Form(default=""),
            require_audience_code: Optional[str] = Form(default=None),
            analytics_enabled: Optional[str] = Form(default="1"),
            upload_zip: UploadFile = File(...),
        ):
            filename = str(upload_zip.filename or "").strip()
            if not filename.lower().endswith(".zip"):
                raise HTTPException(status_code=400, detail="Only .zip uploads are supported")
            base_tmp_dir = tempfile.mkdtemp(prefix="vizsync-upload-")
            zip_path = os.path.join(base_tmp_dir, "upload.zip")
            extract_dir = os.path.join(base_tmp_dir, "extracted")
            try:
                payload = await upload_zip.read()
                with open(zip_path, "wb") as fp:
                    fp.write(payload)
                os.makedirs(extract_dir, exist_ok=True)
                _safe_extract_zip(zip_path, extract_dir)
                loaded = _load_uploaded_presentation(extract_dir, filename)
                state.register_temporary_presentation(
                    loaded["presentation_id"],
                    loaded["name"],
                    loaded["author"],
                    loaded["slides"],
                    source_dir=base_tmp_dir,
                    module_name=loaded["module_name"],
                    password=loaded.get("password"),
                )
            except HTTPException:
                shutil.rmtree(base_tmp_dir, ignore_errors=True)
                raise
            except Exception as exc:
                shutil.rmtree(base_tmp_dir, ignore_errors=True)
                raise HTTPException(status_code=400, detail=f"Unable to process uploaded zip: {exc}")

            pname = (presenter_name or "").strip() or "Presenter"
            if len(pname) > 60:
                pname = pname[:60]
            require_code = str(require_audience_code or "").strip().lower() in {"1", "true", "on", "yes"}
            analytics_flag = str(analytics_enabled or "1").strip().lower()
            analytics_on = analytics_flag not in {"0", "false", "off", "no"}

            presenter_token = str(uuid.uuid4())
            session_id = state.create_session(
                presentation_id=loaded["presentation_id"],
                presenter_name=pname,
                presenter_token=presenter_token,
            )
            session = state.get_session(session_id)
            if session is not None:
                session["audience_access_enabled"] = bool(require_code)
                session["analytics_enabled"] = bool(analytics_on)

            status_msg = {
                "type": "presentation_status",
                "active_presentations": active_presentations({session_id}),
            }
            await conn.fanout_all(status_msg)
            resp = RedirectResponse(
                url=f"{mount_path}/presenter?key={expected_key}&session={session_id}",
                status_code=303,
            )
            owned = parse_owned_session_cookie(request.cookies.get("vizsync_presenter_sessions"))
            owned.add(session_id)
            resp.set_cookie(
                "vizsync_presenter_sessions",
                ",".join(sorted(owned)),
                max_age=60 * 60 * 12,
                samesite="lax",
                path=mount_path or "/",
            )
            return resp

        @app.post(f"{mount_path}/api/presentation/terminate")
        async def terminate_presentation(request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            presentation_id = session.get("presentation_id") if session else None
            state.remove_session(session_id)
            if presentation_id and state.is_temporary_presentation(presentation_id):
                still_in_use = any(
                    s.get("presentation_id") == presentation_id
                    for s in state.sessions.values()
                )
                if not still_in_use:
                    state.cleanup_temporary_presentation(presentation_id)
            msg = {"type": "presentation_terminated"}
            await broadcast_session(session_id, msg)
            resp = RedirectResponse(url=f"{mount_path}/", status_code=303)
            owned = parse_owned_session_cookie(request.cookies.get("vizsync_presenter_sessions"))
            if session_id in owned:
                owned.remove(session_id)
            if owned:
                resp.set_cookie(
                    "vizsync_presenter_sessions",
                    ",".join(sorted(owned)),
                    max_age=60 * 60 * 12,
                    samesite="lax",
                    path=mount_path or "/",
                )
            else:
                resp.delete_cookie("vizsync_presenter_sessions", path=mount_path or "/")
            return resp

        @app.get(f"{mount_path}/audience", response_class=HTMLResponse)
        async def audience_page(request: Request):
            session_id = resolve_session_id(request, required=False)
            if not session_id:
                return RedirectResponse(url=f"{mount_path}/", status_code=303)
            return templates.TemplateResponse("audience.html", {"request": request})

        @app.get(f"{mount_path}/presenter", response_class=HTMLResponse)
        async def presenter_page(request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request, required=False)
            if not session_id:
                return RedirectResponse(url=f"{mount_path}/", status_code=303)
            return templates.TemplateResponse("presenter.html", {"request": request, "key": expected_key})

        @app.get(f"{mount_path}/presentation", response_class=HTMLResponse)
        async def presentation_page(request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request, required=False)
            if not session_id:
                return RedirectResponse(url=f"{mount_path}/", status_code=303)
            return templates.TemplateResponse("presentation.html", {"request": request, "key": expected_key})

        @app.get(f"{mount_path}/audience_mobile", response_class=HTMLResponse)
        async def audience_mobile_page(request: Request):
            session_id = resolve_session_id(request, required=False)
            if not session_id:
                return RedirectResponse(url=f"{mount_path}/", status_code=303)
            return templates.TemplateResponse("audience_mobile.html", {"request": request})

        @app.get(f"{mount_path}/api/audience/access/status")
        async def audience_access_status(request: Request):
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            enabled = bool(session.get("audience_access_enabled"))
            authorized = _is_presenter_request(request) or _audience_code_is_valid(session, request.query_params.get("aud_code"))
            return {
                "enabled": enabled,
                "authorized": authorized,
            }

        @app.get(f"{mount_path}/api/audience/access/config")
        async def audience_access_config(request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            return {
                "enabled": bool(session.get("audience_access_enabled")),
                "code": session.get("audience_access_code") or "",
            }

        @app.post(f"{mount_path}/api/audience/access/config")
        async def set_audience_access_config(request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            try:
                body = await request.json()
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid JSON body")
            enabled = bool(body.get("enabled", False))
            if enabled and not session.get("audience_access_code"):
                session["audience_access_code"] = "".join(random.choice(string.ascii_lowercase) for _ in range(5))
            session["audience_access_enabled"] = enabled
            presenter_msg = {
                "type": "audience_access_update",
                "enabled": enabled,
                "code": session.get("audience_access_code") or "",
            }
            audience_msg = {
                "type": "audience_access_update",
                "enabled": enabled,
            }
            await conn.broadcast(session_group("presenter", session_id), presenter_msg)
            await conn.broadcast(session_group("presentation", session_id), presenter_msg)
            await conn.broadcast(session_group("audience", session_id), audience_msg)
            return {"ok": True, "enabled": enabled, "code": session.get("audience_access_code") or ""}

        @app.get(f"{mount_path}/api/presenter/banner")
        async def presenter_banner_status(request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            return {
                "enabled": bool(session.get("presenter_banner_enabled", True)),
                "presenter_name": session.get("presenter_name") or "",
            }

        @app.post(f"{mount_path}/api/presenter/banner")
        async def set_presenter_banner_status(request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            try:
                body = await request.json()
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid JSON body")
            enabled = bool(body.get("enabled", True))
            session["presenter_banner_enabled"] = enabled
            msg = {
                "type": "presenter_banner_update",
                "enabled": enabled,
                "presenter_name": session.get("presenter_name") or "",
            }
            await broadcast_session(session_id, msg)
            return {"enabled": enabled}

        @app.get(f"{mount_path}/api/presenter/join_banner")
        async def presenter_join_banner_status(request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            return {"enabled": bool(session.get("audience_url_banner_enabled", True))}

        @app.post(f"{mount_path}/api/presenter/join_banner")
        async def set_presenter_join_banner_status(request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            try:
                body = await request.json()
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid JSON body")
            enabled = bool(body.get("enabled", True))
            session["audience_url_banner_enabled"] = enabled
            msg = {
                "type": "audience_url_banner_update",
                "enabled": enabled,
            }
            await broadcast_session(session_id, msg)
            return {"enabled": enabled}

        @app.get(f"{mount_path}/api/presenter/qr_banner")
        async def presenter_qr_banner_status(request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            return {"position": session.get("qr_banner_position") or "none"}

        @app.post(f"{mount_path}/api/presenter/qr_banner")
        async def set_presenter_qr_banner_status(request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            try:
                body = await request.json()
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid JSON body")
            raw_position = str(body.get("position") or "none").lower()
            allowed_positions = {"none", "top-left", "top-right", "bottom-left", "bottom-right"}
            if raw_position not in allowed_positions:
                raise HTTPException(status_code=400, detail="Invalid QR banner position")
            session["qr_banner_position"] = raw_position
            msg = {
                "type": "qr_banner_update",
                "position": raw_position,
            }
            await broadcast_session(session_id, msg)
            return {"position": raw_position}

        @app.get(f"{mount_path}/api/analytics/status")
        async def analytics_status(request: Request):
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            _require_audience_access(request, session)
            return {"enabled": bool(session.get("analytics_enabled", True))}

        @app.get(f"{mount_path}/api/analytics/config")
        async def analytics_config(request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            return {"enabled": bool(session.get("analytics_enabled", True))}

        @app.post(f"{mount_path}/api/analytics/config")
        async def set_analytics_config(request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            try:
                body = await request.json()
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid JSON body")
            enabled = bool(body.get("enabled", True))
            session["analytics_enabled"] = enabled
            msg = {"type": "analytics_config_update", "enabled": enabled}
            await broadcast_session(session_id, msg)
            return {"ok": True, "enabled": enabled}

        # ---------- APIs ----------
        @app.get(f"{mount_path}/api/slides")
        async def get_slides(request: Request):
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            _require_audience_access(request, session)
            return [s.model_dump() for s in session_slides(session)]

        @app.get(f"{mount_path}/api/slide/current")
        async def get_current(request: Request):
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            _require_audience_access(request, session)
            defaults = session.setdefault("presenter_default_views", {})
            slides = session_slides(session)
            if not slides:
                raise HTTPException(status_code=404, detail="No slides loaded for this session")
            idx = max(0, min(session["current_index"], len(slides) - 1))
            session["current_index"] = idx
            s = slides[idx]
            slide_defaults = defaults.get(s.id) or {"presets": {}}
            if "presets" not in slide_defaults:
                slide_defaults = defaults[s.id] = self._clone_presets_entry(slide_defaults)
            presets_payload = slide_defaults.get("presets", {})
            default_state = presets_payload.get("1")
            return {
                "index": idx,
                "max_revealed": session["max_revealed_index"],
                "slide": s.model_dump(),
                "presentation_state": session["presentation_state"].get(s.id),
                "presenter_default_state": default_state,
                "presenter_presets": presets_payload,
            }

        @app.get(f"{mount_path}/api/slide/{{idx}}")
        async def get_slide(idx: int, request: Request):
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            _require_audience_access(request, session)
            slides = session_slides(session)
            if not (0 <= idx < len(slides)):
                raise HTTPException(status_code=404, detail="Slide not found")
            return slides[idx].model_dump()

        @app.post(f"{mount_path}/api/slide/current/next")
        async def next_slide(request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            slides = session_slides(session)
            if session["current_index"] < len(slides) - 1:
                session["current_index"] += 1
                if session["current_index"] > session["max_revealed_index"]:
                    session["max_revealed_index"] = session["current_index"]
            await broadcast_session(session_id, {"type": "slide_change", "index": session["current_index"], "max_revealed": session["max_revealed_index"]})
            return {"ok": True, "index": session["current_index"], "max_revealed": session["max_revealed_index"]}

        @app.post(f"{mount_path}/api/slide/current/prev")
        async def prev_slide(request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            if session["current_index"] > 0:
                session["current_index"] -= 1
            await broadcast_session(session_id, {"type": "slide_change", "index": session["current_index"], "max_revealed": session["max_revealed_index"]})
            return {"ok": True, "index": session["current_index"], "max_revealed": session["max_revealed_index"]}

        @app.post(f"{mount_path}/api/slide/current/set")
        async def set_current_slide(request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            slides = session_slides(session)
            if not slides:
                raise HTTPException(status_code=404, detail="No slides loaded for this session")
            try:
                body = await request.json()
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid JSON body")
            try:
                idx = int(body.get("index"))
            except (TypeError, ValueError):
                raise HTTPException(status_code=422, detail="'index' must be an integer")
            if not (0 <= idx < len(slides)):
                raise HTTPException(status_code=404, detail="Slide not found")
            reveal = bool(body.get("reveal", True))
            session["current_index"] = idx
            if reveal and idx > session["max_revealed_index"]:
                session["max_revealed_index"] = idx
            await broadcast_session(
                session_id,
                {
                    "type": "slide_change",
                    "index": session["current_index"],
                    "max_revealed": session["max_revealed_index"],
                },
            )
            return {
                "ok": True,
                "index": session["current_index"],
                "max_revealed": session["max_revealed_index"],
            }

        @app.post(f"{mount_path}/api/slide/current/reset")
        async def reset_current_slide(request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            slides = session_slides(session)
            if not slides:
                raise HTTPException(status_code=404, detail="No slides loaded for this session")
            current = slides[session["current_index"]]
            if current.id in session["presentation_state"]:
                del session["presentation_state"][current.id]
            # notify both presentation AND presenter (presenter preview listens) AND audience (for sidebar reset)
            msg = {"type": "state_update", "slide_id": current.id, "state": None, "reset": True}
            await broadcast_session(session_id, msg)
            return {"ok": True, "reset": True, "slide_id": current.id}

        # Audience submit: accept flexible JSON (avoid strict Pydantic 422s)
        @app.post(f"{mount_path}/api/submit")
        async def submit(request: Request):
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            _require_audience_access(request, session)
            try:
                body = await request.json()
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid JSON body")

            slide_id = body.get("slide_id")
            user_id = body.get("user_id") or "anon"
            state_payload = body.get("state", {})
            user_token = body.get("user_token")

            if not slide_id:
                raise HTTPException(status_code=422, detail="Missing 'slide_id'")

            # Ensure slide exists
            if not slide_exists(slide_id, session=session):
                raise HTTPException(status_code=404, detail="Slide not found")

            # Require state to be a JSON object (dict), not list/primitive
            if not isinstance(state_payload, dict):
                raise HTTPException(status_code=422, detail="'state' must be a JSON object")

            if user_token is not None and not isinstance(user_token, str):
                raise HTTPException(status_code=422, detail="'user_token' must be a string")
            user_token = (user_token or "").strip()
            if not user_token:
                user_token = str(uuid.uuid4())
            if len(user_token) > 120:
                user_token = user_token[:120]

            sub_id = str(uuid.uuid4())
            payload = {
                "submission_id": sub_id,
                "slide_id": slide_id,
                "user_id": user_id,
                "user_token": user_token,
                "state": state_payload,
                "ts": time.time(),
            }

            session["queue"].append(payload)
            session["analytics"].record_submission(slide_id)
            # broadcast to both presenter and audience so both sidebars update live
            await conn.broadcast(session_group("presenter", session_id), {"type": "queue_new", "item": payload})
            await conn.broadcast(session_group("audience", session_id), {"type": "queue_new", "item": payload})
            return {"ok": True, "submission_id": sub_id}

        @app.post(f"{mount_path}/api/accept/{{submission_id}}")
        async def accept_submission(submission_id: str, request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            match = next((q for q in session["queue"] if q["submission_id"] == submission_id), None)
            if not match:
                raise HTTPException(status_code=404, detail="Submission not found")
            session["presentation_state"][match["slide_id"]] = match["state"]
            # Broadcast accepted state to BOTH the presentation and presenter preview; audience listens only for sidebar
            msg = {"type": "state_update", "slide_id": match["slide_id"], "state": match["state"]}
            await broadcast_session(session_id, msg)
            return {"ok": True}

        @app.delete(f"{mount_path}/api/submit/{{submission_id}}")
        async def delete_submission(submission_id: str, request: Request, token: Optional[str] = None):
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            _require_audience_access(request, session)
            token = token or request.query_params.get("token")
            key_param = request.query_params.get("key")

            match = next((q for q in session["queue"] if q["submission_id"] == submission_id), None)
            if not match:
                raise HTTPException(status_code=404, detail="Submission not found")

            is_presenter = key_param == expected_key
            owns_submission = token and match.get("user_token") == token

            if not (is_presenter or owns_submission):
                raise HTTPException(status_code=403, detail="Forbidden to delete submission")

            session["queue"] = [q for q in session["queue"] if q["submission_id"] != submission_id]

            msg = {"type": "queue_delete", "submission_id": submission_id, "slide_id": match["slide_id"]}
            await conn.broadcast(session_group("presenter", session_id), msg)
            await conn.broadcast(session_group("audience", session_id), msg)
            return {"ok": True, "submission_id": submission_id}

        @app.post(f"{mount_path}/api/submit/clear-slide")
        async def clear_slide_submissions(request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            try:
                body = await request.json()
            except Exception:
                body = {}
            slide_id = body.get("slide_id")
            if not slide_id:
                slides = session_slides(session)
                if not slides:
                    raise HTTPException(status_code=404, detail="No slides loaded for this session")
                current = slides[session["current_index"]]
                slide_id = current.id
            if not slide_exists(slide_id, session=session):
                raise HTTPException(status_code=404, detail="Slide not found")
            before = len(session["queue"])
            session["queue"] = [q for q in session["queue"] if q.get("slide_id") != slide_id]
            removed = before - len(session["queue"])
            msg = {"type": "queue_clear_slide", "slide_id": slide_id}
            await conn.broadcast(session_group("presenter", session_id), msg)
            await conn.broadcast(session_group("audience", session_id), msg)
            return {"ok": True, "slide_id": slide_id, "removed": removed}

        @app.post(f"{mount_path}/api/presenter/default_view")
        async def set_presenter_default_view(req: Request):
            _require_key(req, expected_key)
            session_id = resolve_session_id(req)
            session = state.get_session(session_id)
            defaults = session.setdefault("presenter_default_views", {})
            presentation_id = session.get("presentation_id")
            try:
                body = await req.json()
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid JSON body")
            slide_id = body.get("slide_id")
            if not slide_id:
                slides = session_slides(session)
                if not slides:
                    raise HTTPException(status_code=404, detail="No slides loaded for this session")
                slide_id = slides[session["current_index"]].id
            if not slide_exists(slide_id, session=session):
                raise HTTPException(status_code=404, detail="Slide not found")
            state_payload = body.get("state")
            preset_slot = str(body.get("preset") or "1").strip() or "1"
            if preset_slot not in PRESET_SLOTS:
                raise HTTPException(status_code=422, detail="`preset` must be 1-4")
            slide_defaults = defaults.setdefault(slide_id, {"presets": {}})
            if "presets" not in slide_defaults or not isinstance(slide_defaults["presets"], dict):
                slide_defaults = defaults[slide_id] = {"presets": dict(slide_defaults.get("presets", {}))}
            slide_presets = slide_defaults["presets"]
            if state_payload is None:
                slide_presets.pop(preset_slot, None)
                if not slide_presets:
                    defaults.pop(slide_id, None)
                else:
                    defaults[slide_id] = self._clone_presets_entry(slide_defaults)
                if presentation_id:
                    pres_defaults = state.presentation_default_views.setdefault(presentation_id, {})
                    entry = pres_defaults.get(slide_id)
                    if entry and isinstance(entry.get("presets"), dict):
                        entry["presets"].pop(preset_slot, None)
                        if not entry["presets"]:
                            pres_defaults.pop(slide_id, None)
                    else:
                        pres_defaults.pop(slide_id, None)
            else:
                if not isinstance(state_payload, dict):
                    raise HTTPException(status_code=422, detail="`state` must be a JSON object")
                try:
                    serialized = json.loads(json.dumps(state_payload))
                except Exception:
                    serialized = state_payload
                slide_presets[preset_slot] = serialized
                defaults[slide_id] = self._clone_presets_entry(slide_defaults)
                if presentation_id:
                    pres_entry = self._clone_presets_entry(slide_defaults)
                    state.presentation_default_views.setdefault(presentation_id, {})[slide_id] = pres_entry
            msg = {
                "type": "presenter_default_update",
                "slide_id": slide_id,
                "presets": defaults.get(slide_id, {}).get("presets", {}),
            }
            self._persist_default_views_to_disk()
            await conn.broadcast(session_group("presenter", session_id), msg)
            return {"ok": True, "slide_id": slide_id, "presets": msg["presets"]}

        # Presenter direct apply (bypass queue) — flexible JSON
        @app.post(f"{mount_path}/api/presenter/apply")
        async def presenter_apply(req: Request):
            _require_key(req, expected_key)
            session_id = resolve_session_id(req)
            session = state.get_session(session_id)

            try:
                body = await req.json()
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid JSON body")

            slide_id = body.get("slide_id")
            state_payload = body.get("state", None)  # None means reset

            # Default to current slide if slide_id missing/empty
            if not slide_id:
                slides = session_slides(session)
                if not slides:
                    raise HTTPException(status_code=404, detail="No slides loaded for this session")
                slide_id = slides[session["current_index"]].id

            if not slide_exists(slide_id, session=session):
                raise HTTPException(status_code=404, detail="Slide not found")

            if state_payload is None:
                session["presentation_state"].pop(slide_id, None)
                msg = {"type": "state_update", "slide_id": slide_id, "state": None, "reset": True}
                await broadcast_session(session_id, msg)
                return {"ok": True, "reset": True, "slide_id": slide_id}

            if not isinstance(state_payload, dict):
                raise HTTPException(status_code=422, detail="`state` must be a JSON object")

            session["presentation_state"][slide_id] = state_payload
            msg = {"type": "state_update", "slide_id": slide_id, "state": state_payload}
            await broadcast_session(session_id, msg)
            return {"ok": True}

        @app.post(f"{mount_path}/api/analytics/interaction")
        async def record_interaction(req: Request):
            session_id = resolve_session_id(req)
            session = state.get_session(session_id)
            _require_audience_access(req, session)
            if not session.get("analytics_enabled", True):
                return {"ok": True, "processed": 0, "analytics_enabled": False}
            try:
                body = await req.json()
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid JSON body")
            user_token = body.get("user_token")
            events_payload: List[Dict[str, Any]] = []
            raw_events = body.get("events")
            if isinstance(raw_events, list):
                for event in raw_events:
                    slide_id = event.get("slide_id") or body.get("slide_id")
                    counts = event.get("counts")
                    if isinstance(counts, dict):
                        events_payload.append({"slide_id": slide_id, "counts": counts})
                        continue
                    interaction_type = event.get("interaction_type") or body.get("interaction_type")
                    if interaction_type:
                        events_payload.append({
                            "slide_id": slide_id,
                            "counts": {interaction_type: event.get("count", 1)}
                        })
            else:
                slide_id = body.get("slide_id")
                counts = body.get("counts")
                interaction_type = body.get("interaction_type")
                if isinstance(counts, dict):
                    events_payload.append({"slide_id": slide_id, "counts": counts})
                elif slide_id and interaction_type:
                    events_payload.append({"slide_id": slide_id, "counts": {interaction_type: body.get("count", 1)}})

            processed = 0
            for payload in events_payload:
                slide_id = payload.get("slide_id")
                counts = payload.get("counts") or {}
                if not slide_exists(slide_id, session=session) or not counts:
                    continue
                session["analytics"].record_interactions(slide_id, counts, user_token=user_token)
                processed += 1
            return {"ok": True, "processed": processed}

        @app.post(f"{mount_path}/api/analytics/time")
        async def record_time_spent(req: Request):
            session_id = resolve_session_id(req)
            session = state.get_session(session_id)
            _require_audience_access(req, session)
            if not session.get("analytics_enabled", True):
                return {"ok": True, "analytics_enabled": False}
            try:
                body = await req.json()
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid JSON body")
            slide_id = body.get("slide_id")
            if not slide_exists(slide_id, session=session):
                raise HTTPException(status_code=404, detail="Slide not found")
            duration_ms = body.get("duration_ms", 0)
            session["analytics"].record_time(slide_id, duration_ms, user_token=body.get("user_token"))
            return {"ok": True}

        @app.post(f"{mount_path}/api/analytics/presence")
        async def record_presence(req: Request):
            session_id = resolve_session_id(req, required=False)
            if not session_id:
                return {"ok": True, "session_found": False}
            session = state.get_session(session_id)
            if not session:
                return {"ok": True, "session_found": False}
            _require_audience_access(req, session)
            if not session.get("analytics_enabled", True):
                return {"ok": True, "analytics_enabled": False}
            try:
                body = await req.json()
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid JSON body")
            user_token = body.get("user_token")
            if not isinstance(user_token, str) or not user_token.strip():
                raise HTTPException(status_code=422, detail="'user_token' must be a non-empty string")
            slide_id = body.get("slide_id")
            if slide_id is None:
                session["analytics"].clear_presence(user_token)
                return {"ok": True, "session_found": True, "slide_found": True}
            if not slide_exists(slide_id, session=session):
                session["analytics"].clear_presence(user_token)
                return {"ok": True, "session_found": True, "slide_found": False}
            session["analytics"].record_presence(slide_id, user_token)
            return {"ok": True, "session_found": True, "slide_found": True}

        @app.post(f"{mount_path}/api/analytics/done")
        async def record_done_status(req: Request):
            session_id = resolve_session_id(req)
            session = state.get_session(session_id)
            _require_audience_access(req, session)
            if not session.get("analytics_enabled", True):
                return {"ok": True, "analytics_enabled": False}
            try:
                body = await req.json()
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid JSON body")
            slide_id = body.get("slide_id")
            user_token = body.get("user_token")
            done = body.get("done", True)
            if not slide_exists(slide_id, session=session):
                raise HTTPException(status_code=404, detail="Slide not found")
            if not isinstance(user_token, str) or not user_token.strip():
                raise HTTPException(status_code=422, detail="'user_token' must be a non-empty string")
            session["analytics"].record_done(slide_id, user_token, done=bool(done))
            return {"ok": True}

        @app.get(f"{mount_path}/api/analytics/slides")
        async def get_slide_analytics(request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request, required=False)
            session = state.get_session(session_id) if session_id else None
            if not session:
                return {
                    "slides": [],
                    "generated_at": time.time(),
                    "session_missing": True,
                }
            if not session.get("analytics_enabled", True):
                return {
                    "slides": [],
                    "generated_at": time.time(),
                    "session_missing": False,
                    "analytics_enabled": False,
                }
            return {
                "slides": session["analytics"].build_summary(session_slides(session)),
                "generated_at": time.time(),
                "session_missing": False,
                "analytics_enabled": True,
            }

        @app.get(f"{mount_path}/api/analytics/export")
        async def export_slide_analytics(request: Request):
            _require_key(request, expected_key)
            session_id = resolve_session_id(request)
            session = state.get_session(session_id)
            if not session.get("analytics_enabled", True):
                raise HTTPException(status_code=409, detail="Analytics is disabled")
            summary = session["analytics"].build_summary(session_slides(session))
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow([
                "slide_number",
                "slide_id",
                "title",
                "done_count",
                "done_total",
                "done_percent",
                "interactions",
                "unique_interactors",
                "submissions",
                "participants",
                "total_time_seconds",
                "avg_time_seconds",
                "time_samples",
                "interaction_types",
            ])
            for row in summary:
                interaction_types = row.get("interaction_types", {})
                type_repr = "; ".join(f"{k}={v}" for k, v in sorted(interaction_types.items()))
                writer.writerow([
                    row.get("index", 0) + 1,
                    row.get("slide_id"),
                    row.get("title"),
                    row.get("done_count", 0),
                    row.get("done_total", 0),
                    round(row.get("done_percent", 0.0), 2),
                    row.get("interaction_count", 0),
                    row.get("unique_interactors", 0),
                    row.get("submission_count", 0),
                    row.get("participants", 0),
                    round((row.get("total_time_ms", 0.0) or 0.0) / 1000.0, 2),
                    round((row.get("average_time_ms", 0.0) or 0.0) / 1000.0, 2),
                    row.get("time_samples", 0),
                    type_repr,
                ])
            csv_data = buf.getvalue()
            headers = {
                "Content-Disposition": 'attachment; filename="vizsync-analytics.csv"'
            }
            return Response(content=csv_data, media_type="text/csv", headers=headers)

        # ---------- WebSockets ----------
        @app.websocket(f"{mount_path}/ws/audience")
        async def ws_audience(websocket: WebSocket):
            session_id = websocket.query_params.get("session")
            session = state.get_session(session_id)
            if not session_id or not session:
                await websocket.close(code=1008)
                return
            aud_code = websocket.query_params.get("aud_code")
            if session.get("audience_access_enabled") and not _audience_code_is_valid(session, aud_code):
                await websocket.close(code=1008)
                return
            group = session_group("audience", session_id)
            await conn.connect(group, websocket)
            # Send initial context so audience sidebar can render existing submissions and current slide
            await websocket.send_json({
                "type": "hello",
                "queue": session["queue"],
                "current_index": session["current_index"],
                "max_revealed": session["max_revealed_index"],
                "audience_access_enabled": bool(session.get("audience_access_enabled")),
                "analytics_enabled": bool(session.get("analytics_enabled", True)),
            })
            try:
                while True:
                    await websocket.receive_text()
            except WebSocketDisconnect:
                conn.disconnect(group, websocket)

        @app.websocket(f"{mount_path}/ws/presenter")
        async def ws_presenter(websocket: WebSocket):
            if websocket.query_params.get("key") != expected_key:
                await websocket.close(code=1008)
                return
            session_id = websocket.query_params.get("session")
            session = state.get_session(session_id)
            if not session_id or not session:
                await websocket.close(code=1008)
                return
            group = session_group("presenter", session_id)
            await conn.connect(group, websocket)
            await websocket.send_json({
                "type": "hello",
                "queue": session["queue"],
                "current_index": session["current_index"],
                "max_revealed": session["max_revealed_index"],
                "analytics_enabled": bool(session.get("analytics_enabled", True)),
            })
            try:
                while True:
                    await websocket.receive_text()
            except WebSocketDisconnect:
                conn.disconnect(group, websocket)

        @app.websocket(f"{mount_path}/ws/presentation")
        async def ws_presentation(websocket: WebSocket):
            if websocket.query_params.get("key") != expected_key:
                await websocket.close(code=1008)
                return
            session_id = websocket.query_params.get("session")
            session = state.get_session(session_id)
            if not session_id or not session:
                await websocket.close(code=1008)
                return
            group = session_group("presentation", session_id)
            await conn.connect(group, websocket)
            try:
                while True:
                    await websocket.receive_text()
            except WebSocketDisconnect:
                conn.disconnect(group, websocket)

        @app.websocket(f"{mount_path}/ws/presentation_preview")
        async def ws_presentation_preview(websocket: WebSocket):
            session_id = websocket.query_params.get("session")
            session = state.get_session(session_id)
            if not session_id or not session:
                await websocket.close(code=1008)
                return
            aud_code = websocket.query_params.get("aud_code")
            if session.get("audience_access_enabled") and not _audience_code_is_valid(session, aud_code):
                await websocket.close(code=1008)
                return
            group = session_group("presentation", session_id)
            await conn.connect(group, websocket)
            try:
                while True:
                    await websocket.receive_text()
            except WebSocketDisconnect:
                conn.disconnect(group, websocket)

def _require_key(request: Request, expected: str):
    key = request.query_params.get("key")
    if key != expected:
        raise HTTPException(status_code=403, detail="Forbidden: invalid key.")

def vizslide(
    vs: VizSync,
    title: str,
    kind: SlideKind,
    *,
    subtitle: Optional[str] = None,
    layout: Optional[str] = None,
    context: Optional[str] = None,
    context_md: Optional[str] = None,
):
    return vs.slide(
        title=title,
        kind=kind,
        subtitle=subtitle,
        layout=layout,
        context=context,
        context_md=context_md,
    )


def viztitle(
    vs: VizSync,
    title: str,
    *,
    subtitle: Optional[str] = None,
    author: Optional[str] = None,
    context: Optional[str] = None,
    context_md: Optional[str] = None,
):
    return vs.add_title_slide(
        title=title,
        subtitle=subtitle,
        author=author,
        context=context,
        context_md=context_md,
    )


def vizsection(
    vs: VizSync,
    title: str,
    *,
    subtitle: Optional[str] = None,
    context: Optional[str] = None,
    context_md: Optional[str] = None,
):
    return vs.add_section_slide(
        title=title,
        subtitle=subtitle,
        context=context,
        context_md=context_md,
    )
