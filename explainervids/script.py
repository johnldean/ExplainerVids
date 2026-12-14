"""Parser and duration estimator for SCRIPT.md (single source of truth)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


@dataclass
class Cue:
    id: str
    kind: Literal["speech", "hold"]
    scene_id: str
    chapter_index: int
    speaker: str = "NARRATOR"
    text: str = ""
    hold_sec: float = 0.0
    note: str = ""
    line_no: int = 0


@dataclass
class SceneSpec:
    id: str
    title: str
    chapter_index: int
    chapter_title: str
    stop: int = 0
    stop_title: str = ""
    captions: bool = True
    visual_notes: list[str] = field(default_factory=list)
    cues: list[Cue] = field(default_factory=list)


@dataclass
class ChapterSpec:
    index: int
    title: str
    number: int | None = None
    scene_ids: list[str] = field(default_factory=list)


@dataclass
class ScriptDoc:
    title: str
    chapters: list[ChapterSpec]
    scenes: list[SceneSpec]
    metadata: dict[str, str] = field(default_factory=dict)

    @property
    def all_cues(self) -> list[Cue]:
        out: list[Cue] = []
        for s in self.scenes:
            out.extend(s.cues)
        return out

    @property
    def speech_cues(self) -> list[Cue]:
        return [c for c in self.all_cues if c.kind == "speech"]

    def word_count(self) -> int:
        return sum(len(re.findall(r"[A-Za-z0-9'-]+", c.text)) for c in self.speech_cues)

    def estimate_seconds(
        self,
        speed: float = 1.1,
        base_wpm: float = 152.0,
        line_gap: float = 0.28,
        scene_head: float = 0.35,
        scene_tail: float = 0.45,
    ) -> float:
        """Predict video runtime from word count before running TTS."""
        eff_wpm = base_wpm * max(0.5, speed)
        total = 0.0
        for s in self.scenes:
            total += scene_head + scene_tail
            for i, c in enumerate(s.cues):
                if c.kind == "hold":
                    total += c.hold_sec
                else:
                    words = len(re.findall(r"[A-Za-z0-9'-]+", c.text))
                    total += (words / eff_wpm) * 60.0
                    if i + 1 < len(s.cues):
                        total += line_gap
        return total


_RE_CHAPTER = re.compile(r"^#\s+(?:Chapter\s+(\d+)[\.\:\-\s]+)?(.+?)\s*$", re.IGNORECASE)
# A stop heading (`# Quiz 1`, `# Q`, `# Practice`, `# Question break`) marks a question stop inside the current chapter:
# its scenes stay in that chapter and draw as a marker on the top bar, not as a chapter segment.
_RE_STOP = re.compile(r"^#\s+(?:Q|Quiz|Practice|Questions?)(?:\b.*)?$", re.IGNORECASE)
_RE_SCENE = re.compile(r"^##\s+([A-Za-z0-9_\-]+)\s*(.*?)\s*$")
_RE_HOLD = re.compile(r"^-\s+`([^`]+)`\s+HOLD\s+([0-9]+(?:\.[0-9]+)?)\s*(?::\s*(.*))?$", re.IGNORECASE)
_RE_SPEECH = re.compile(r"^-\s+`([^`]+)`\s+([A-Z0-9_]+)\s*:\s*(.+?)\s*$")
_RE_TITLE = re.compile(r"^Title:\s*\*\*(.+?)\*\*\s*$|^Title:\s*(.+?)\s*$", re.IGNORECASE)
_RE_CAPTIONS = re.compile(r"^CAPTIONS:\s*(on|off)\s*$", re.IGNORECASE)
_RE_META = re.compile(r"^(Voice|Speed|FPS|Width|Height):\s*(.+?)\s*$", re.IGNORECASE)


def parse_script(path: str | Path) -> ScriptDoc:
    """Parse a SCRIPT.md file into chapters, scenes, and cues."""
    p = Path(path)
    lines = p.read_text(encoding="utf-8").splitlines()

    title = p.parent.name
    metadata: dict[str, str] = {}
    chapters: list[ChapterSpec] = []
    scenes: list[SceneSpec] = []
    seen_cue_ids: set[str] = set()
    seen_scene_ids: set[str] = set()

    cur_chapter: ChapterSpec | None = None
    cur_stop, cur_stop_title, n_stops = 0, "", 0
    cur_scene: SceneSpec | None = None
    in_body = False
    in_visual = False

    for idx, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line:
            in_visual = False
            continue

        if not in_body:
            if line == "---":
                in_body = True
                continue
            m_title = _RE_TITLE.match(line)
            if m_title:
                title = (m_title.group(1) or m_title.group(2)).strip()
                continue
            m_meta = _RE_META.match(line)
            if m_meta:
                metadata[m_meta.group(1).lower()] = m_meta.group(2).strip()
                continue
            # Also allow `# Chapter 1.` directly without a `---` separator
            if line.lower().startswith("# chapter") or line.startswith("## ") or _RE_STOP.match(line):
                in_body = True
            else:
                continue

        if line.startswith("# ") and not line.startswith("## "):
            in_visual = False
            if _RE_STOP.match(line):
                n_stops += 1
                cur_stop, cur_stop_title = n_stops, line[2:].strip()
                continue
            m_ch = _RE_CHAPTER.match(line)
            ch_title = m_ch.group(2).strip() if m_ch else line[2:].strip()
            ch_num = int(m_ch.group(1)) if m_ch and m_ch.group(1) else None
            cur_stop, cur_stop_title = 0, ""
            # Repeating the current chapter's heading after a stop resumes that chapter.
            if cur_chapter is not None and cur_chapter.title == ch_title and cur_chapter.number == ch_num:
                continue
            cur_chapter = ChapterSpec(index=len(chapters) + 1, title=ch_title, number=ch_num)
            chapters.append(cur_chapter)
            continue

        if line.startswith("## "):
            in_visual = False
            m_sc = _RE_SCENE.match(line)
            if not m_sc:
                raise ValueError(f"{p}:{idx}: invalid scene heading: {raw!r}")
            sid = m_sc.group(1).strip()
            stitle = m_sc.group(2).strip() or sid
            if sid in seen_scene_ids:
                raise ValueError(f"{p}:{idx}: duplicate scene id {sid!r}")
            seen_scene_ids.add(sid)
            if cur_chapter is None:
                cur_chapter = ChapterSpec(index=1, title=stitle)
                chapters.append(cur_chapter)
            cur_scene = SceneSpec(
                id=sid,
                title=stitle,
                chapter_index=cur_chapter.index,
                chapter_title=cur_chapter.title,
                stop=cur_stop,
                stop_title=cur_stop_title,
            )
            cur_chapter.scene_ids.append(sid)
            scenes.append(cur_scene)
            continue

        m_cap = _RE_CAPTIONS.match(line)
        if m_cap:
            in_visual = False
            if cur_scene is None:
                raise ValueError(f"{p}:{idx}: CAPTIONS line before any scene heading")
            cur_scene.captions = m_cap.group(1).lower() == "on"
            continue

        if line.startswith("VISUAL:"):
            in_visual = True
            if cur_scene is not None:
                cur_scene.visual_notes.append(line[len("VISUAL:") :].strip())
            continue

        m_hold = _RE_HOLD.match(line)
        if m_hold:
            in_visual = False
            if cur_scene is None:
                raise ValueError(f"{p}:{idx}: HOLD cue before any scene heading")
            cid = m_hold.group(1).strip()
            if cid in seen_cue_ids:
                raise ValueError(f"{p}:{idx}: duplicate cue id {cid!r}")
            seen_cue_ids.add(cid)
            cur_scene.cues.append(
                Cue(
                    id=cid,
                    kind="hold",
                    scene_id=cur_scene.id,
                    chapter_index=cur_scene.chapter_index,
                    hold_sec=float(m_hold.group(2)),
                    note=(m_hold.group(3) or "").strip(),
                    line_no=idx,
                )
            )
            continue

        m_sp = _RE_SPEECH.match(line)
        if m_sp:
            in_visual = False
            if cur_scene is None:
                raise ValueError(f"{p}:{idx}: speech cue before any scene heading")
            cid = m_sp.group(1).strip()
            if cid in seen_cue_ids:
                raise ValueError(f"{p}:{idx}: duplicate cue id {cid!r}")
            seen_cue_ids.add(cid)
            cur_scene.cues.append(
                Cue(
                    id=cid,
                    kind="speech",
                    scene_id=cur_scene.id,
                    chapter_index=cur_scene.chapter_index,
                    speaker=m_sp.group(2).strip(),
                    text=m_sp.group(3).strip(),
                    line_no=idx,
                )
            )
            continue

        if in_visual and cur_scene is not None:
            cur_scene.visual_notes.append(line)

    if not scenes:
        raise ValueError(f"{p}: no scenes found (expected `## S01 Title` headings)")

    return ScriptDoc(title=title, chapters=chapters, scenes=scenes, metadata=metadata)


def wrap_caption(text: str, max_chars: int = 44) -> str:
    """Wrap a spoken caption line into balanced 1-2 lines."""
    words = text.split()
    if len(text) <= max_chars or len(words) <= 1:
        return text
    lines: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for w in words:
        add = len(w) + (1 if cur else 0)
        if cur and cur_len + add > max_chars:
            lines.append(" ".join(cur))
            cur = [w]
            cur_len = len(w)
        else:
            cur.append(w)
            cur_len += add
    if cur:
        lines.append(" ".join(cur))
    return "\n".join(lines)


def format_vtt_ts(sec: float) -> str:
    ms = max(0, int(round(sec * 1000)))
    h, rem = divmod(ms, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def format_srt_ts(sec: float) -> str:
    return format_vtt_ts(sec).replace(".", ",")
