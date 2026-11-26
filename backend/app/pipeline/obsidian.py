"""Obsidian Markdown exporter with YAML frontmatter and wikilinks."""

import re
from datetime import UTC, datetime
from pathlib import Path

from app.db.schemas import SessionDetailResponse


def _slugify(value: str, max_len: int = 48) -> str:
    slug = re.sub(r"[^\w\s-]", "", value.lower(), flags=re.UNICODE)
    slug = re.sub(r"[\s_]+", "-", slug).strip("-")
    return (slug[:max_len].strip("-")) or "recording"


def _source_wikilink(source_type: str) -> str:
    mapping = {
        "duet": "[[Galaxy Watch]] and [[Galaxy S25]]",
        "watch_only": "[[Galaxy Watch]]",
        "phone_only": "[[Galaxy S25]]",
        "plaud_notepin": "[[Plaud NotePin]]",
        "soundcore_work": "[[Soundcore Work]]",
    }
    return mapping.get(source_type, f"[[{source_type}]]")


def _fmt_timestamp(sec: float) -> str:
    total = max(0, int(sec))
    mm, ss = divmod(total, 60)
    return f"{mm:02d}:{ss:02d}"


class ObsidianExporter:
    """Exports completed recording sessions as standalone Obsidian notes."""

    def __init__(self, export_dir: str | Path) -> None:
        self.export_dir = Path(export_dir)

    def render_markdown(self, session: SessionDetailResponse) -> str:
        """Render Obsidian-flavored markdown with YAML frontmatter and wikilinks."""
        dt = datetime.fromtimestamp(session.started_at_ms / 1000.0, tz=UTC)
        date_str = dt.strftime("%Y-%m-%d")
        time_str = dt.strftime("%H:%M UTC")

        note_type = session.category or "note"
        tags = list(dict.fromkeys(session.tags or ["voice-note", note_type]))
        if len(tags) < 2:
            tags.append(note_type)

        tags_yaml = ", ".join(tags)
        source_link = _source_wikilink(session.source_type)

        lines: list[str] = [
            "---",
            f"type: {note_type}",
            f"date: {date_str}",
            "project: Watch AI Recorder",
            f"status: {session.status}",
            f"tags: [{tags_yaml}]",
            f"source: {session.source_type}",
            f"session_id: {session.session_id}",
            "---",
            "",
            f"Captured at {time_str} via [[Watch AI Recorder]] using {source_link}. "
            f"Selected audio track: `{session.audio.selected_track or 'unknown'}`.",
            "",
            "> [!abstract] Summary",
            f"> {session.summary or 'No summary available.'}",
            "",
        ]

        if session.speakers:
            speaker_summary = ", ".join(
                f"{sp.display_name} ({sp.talk_time_sec:.1f}s)" for sp in session.speakers
            )
            lines.append(f"Speakers ({len(session.speakers)}): {speaker_summary}.")
            lines.append("")

        if session.key_decisions:
            lines.append("## Key Decisions")
            lines.append("")
            for decision in session.key_decisions:
                lines.append(f"- {decision}")
            lines.append("")

        if session.action_items:
            lines.append("## Action Items")
            lines.append("")
            for item in session.action_items:
                box = "[x]" if item.done else "[ ]"
                lines.append(f"- {box} {item.text}")
            lines.append("")

        lines.append("## Transcript")
        lines.append("")
        if session.utterances:
            for utt in session.utterances:
                ts = _fmt_timestamp(utt.start_sec)
                label = utt.speaker_name or utt.speaker_id
                ov = " *(overlap)*" if utt.is_overlap else ""
                lines.append(f"- **[{ts}] {label}{ov}:** {utt.text}")
            lines.append("")
        else:
            lines.append(session.transcript or "_No transcript generated._")
            lines.append("")

        return "\n".join(lines)

    def export(self, session: SessionDetailResponse) -> Path:
        """Write markdown note to export_dir and return the created file path."""
        self.export_dir.mkdir(parents=True, exist_ok=True)
        dt = datetime.fromtimestamp(session.started_at_ms / 1000.0, tz=UTC)
        date_str = dt.strftime("%Y-%m-%d")
        slug = _slugify(session.title or "recording")
        short_id = session.session_id[:8]
        filename = f"{date_str}_{slug}_{short_id}.md"
        target_path = self.export_dir / filename
        target_path.write_text(self.render_markdown(session), encoding="utf-8")
        return target_path
