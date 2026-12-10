"""Scrollable chat transcript with markdown answer bubbles."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QTextBrowser,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from models.entities import utc_now_iso
from ui import icons
from ui.theme import COLORS
from ui.utils import format_time


@dataclass
class _Entry:
    role: str
    content: str
    meta: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""
    row: QWidget | None = None


class MarkdownView(QTextBrowser):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("MarkdownView")
        self.setFrameShape(QFrame.NoFrame)
        self.setOpenExternalLinks(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFont(QFont("Segoe UI", 10))
        self.document().setDocumentMargin(0)
        self.document().setDefaultStyleSheet(
            "a { color: #9B8CFF; text-decoration: none; }"
            "p { margin: 0 0 6px 0; }"
            "ul { margin: 0 0 6px 18px; }"
            "ol { margin: 0 0 6px 18px; }"
            "li { margin: 0 0 3px 0; }"
            "code { background-color: #0C1017; color: #C9D6FF; }"
            "pre { background-color: #0C1017; padding: 8px; }"
        )

    def wheelEvent(self, event) -> None:  # noqa: N802 - let the outer scroll area scroll
        event.ignore()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._adjust_height()

    def set_markdown(self, text: str) -> None:
        self.setMarkdown(text or "")
        QTimer.singleShot(0, self._adjust_height)

    def _adjust_height(self) -> None:
        width = self.viewport().width()
        if width < 40:
            return
        self.document().setTextWidth(width)
        height = int(self.document().size().height()) + 6
        self.setFixedHeight(max(22, height))


class MessageBubble(QFrame):
    def __init__(self, entry: _Entry, tr, parent=None) -> None:
        super().__init__(parent)
        self._tr = tr
        self._entry = entry
        self.setObjectName("BubbleUser" if entry.role == "user" else "BubbleAssistant")
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 12, 12)
        layout.setSpacing(6)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(7)
        self.dot = QLabel()
        self.dot.setFixedSize(7, 7)
        color = COLORS["ACCENT_HOVER"] if entry.role == "user" else COLORS["SUCCESS"]
        self.dot.setStyleSheet(f"background-color: {color}; border-radius: 3px;")
        header.addWidget(self.dot, 0, Qt.AlignVCenter)

        self.role_label = QLabel()
        self.role_label.setObjectName("BubbleRole")
        self.role_label.setProperty("role", entry.role)
        header.addWidget(self.role_label, 0, Qt.AlignVCenter)

        self.time_label = QLabel(format_time(entry.created_at or utc_now_iso()))
        self.time_label.setObjectName("BubbleTime")
        header.addWidget(self.time_label, 0, Qt.AlignVCenter)
        header.addStretch(1)

        self.copy_button = QToolButton()
        self.copy_button.setObjectName("IconButton")
        self.copy_button.setIcon(icons.icon("copy", COLORS["FAINT"], 14))
        self.copy_button.setIconSize(QSize(14, 14))
        self.copy_button.setCursor(Qt.PointingHandCursor)
        self.copy_button.clicked.connect(self._copy)
        header.addWidget(self.copy_button, 0, Qt.AlignVCenter)
        layout.addLayout(header)

        self.body = MarkdownView()
        self.body.set_markdown(entry.content)
        layout.addWidget(self.body)

        self.match_label = QLabel()
        self.match_label.setObjectName("BubbleMatch")
        self.match_label.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        layout.addWidget(self.match_label, 0, Qt.AlignLeading)

        sources = entry.meta.get("sources") if isinstance(entry.meta, dict) else None
        self.sources_label = QLabel()
        self.sources_label.setObjectName("BubbleSources")
        self.sources_label.setWordWrap(True)
        self.sources_label.setVisible(bool(sources))
        if sources:
            self.sources_label.setText(
                tr.tr("copilot.answer_sources", sources=", ".join(map(str, sources)))
            )
        layout.addWidget(self.sources_label)

        needs_confirmation = bool(
            entry.meta.get("needs_confirmation") if isinstance(entry.meta, dict) else False
        )
        self.confirmation_label = QLabel()
        self.confirmation_label.setObjectName("BubbleWarning")
        self.confirmation_label.setWordWrap(True)
        self.confirmation_label.setVisible(needs_confirmation)
        if needs_confirmation:
            self.confirmation_label.setText(tr.tr("copilot.needs_confirmation"))
        layout.addWidget(self.confirmation_label)

        self.retranslate()

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self._entry.content)
        self.copy_button.setIcon(icons.icon("check", COLORS["SUCCESS"], 14))
        QTimer.singleShot(1400, lambda: self.copy_button.setIcon(icons.icon("copy", COLORS["FAINT"], 14)))

    def retranslate(self) -> None:
        self.role_label.setText(
            self._tr.tr("copilot.assistant" if self._entry.role != "user" else "copilot.you")
        )
        self.copy_button.setToolTip(self._tr.tr("copilot.copy_tooltip"))
        self._sync_match_label()

    def _sync_match_label(self) -> None:
        meta = self._entry.meta if isinstance(self._entry.meta, dict) else {}
        source = str(meta.get("answer_source") or "")
        if source not in {"saved_qa", "grounded", "cv", "portfolio", "ai"}:
            self.match_label.setVisible(False)
            return
        confidence = meta.get("confidence", meta.get("match_confidence"))
        try:
            score = max(0, min(100, round(float(confidence) * 100)))
        except (TypeError, ValueError):
            score = 0

        parts: list[str] = []
        topic = str(meta.get("topic") or "")
        if topic and topic != "general":
            topic_label = self._tr.tr(f"copilot.topic_{topic}")
            if topic_label and topic_label != f"copilot.topic_{topic}":
                parts.append(topic_label)
        if bool(meta.get("follow_up")):
            parts.append(self._tr.tr("copilot.badge_followup"))

        if source == "saved_qa":
            badge = self._tr.tr("copilot.badge_saved", score=score or 100)
            kind = "saved"
        elif source == "cv":
            key = "copilot.badge_cv" if score else "copilot.badge_cv_none"
            badge = self._tr.tr(key, score=score)
            kind = "grounded"
        elif source == "portfolio":
            key = (
                "copilot.badge_portfolio"
                if score
                else "copilot.badge_portfolio_none"
            )
            badge = self._tr.tr(key, score=score)
            kind = "grounded"
        elif source == "ai":
            badge = self._tr.tr("copilot.badge_ai")
            kind = "ai"
        elif score:
            badge = self._tr.tr("copilot.match_grounded", score=score)
            kind = "grounded"
        else:
            badge = self._tr.tr("copilot.match_grounded_none")
            kind = "grounded"
        parts.append(badge)
        text = " · ".join(parts)

        self.match_label.setText(text)
        self.match_label.setProperty("kind", kind)
        self.match_label.style().unpolish(self.match_label)
        self.match_label.style().polish(self.match_label)
        matched = str(meta.get("matched_question") or "")
        if matched:
            tip = self._tr.tr("copilot.match_tooltip", question=matched)
        elif source == "ai":
            tip = self._tr.tr("copilot.badge_ai_tooltip")
        else:
            tip = text
        self.match_label.setToolTip(tip)
        self.match_label.setVisible(True)


class ChatView(QScrollArea):
    def __init__(self, tr, parent=None) -> None:
        super().__init__(parent)
        self._tr = tr
        self._entries: list[_Entry] = []
        self._rows: list[QWidget] = []
        self._typing: QWidget | None = None
        self._typing_row: QWidget | None = None
        self._typing_label: QLabel | None = None
        self._typing_base = ""
        self._dot_count = 0
        self._stream_entry: _Entry | None = None
        self._stream_row: QWidget | None = None
        self._stream_bubble: MessageBubble | None = None

        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self._container = QWidget()
        self._container.setObjectName("ChatContainer")
        self._vbox = QVBoxLayout(self._container)
        self._vbox.setContentsMargins(4, 4, 10, 8)
        self._vbox.setSpacing(10)

        self.empty_state = self._build_empty_state()
        self._vbox.addWidget(self.empty_state, 0, Qt.AlignTop)
        self._vbox.addStretch(1)

        self._typing_timer = QTimer(self)
        self._typing_timer.setInterval(380)
        self._typing_timer.timeout.connect(self._animate_typing)

        self.setWidget(self._container)
        self.retranslate()

    def _build_empty_state(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(24, 48, 24, 24)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignCenter)

        icon_label = QLabel()
        icon_label.setPixmap(icons.pixmap("sparkles", COLORS["ACCENT_HOVER"], 40))
        icon_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(icon_label)

        self.empty_title = QLabel()
        self.empty_title.setObjectName("EmptyTitle")
        self.empty_title.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.empty_title)

        self.empty_body = QLabel()
        self.empty_body.setObjectName("EmptyBody")
        self.empty_body.setWordWrap(True)
        self.empty_body.setAlignment(Qt.AlignCenter)
        self.empty_body.setMaximumWidth(480)
        self.empty_body.setMinimumHeight(72)
        layout.addWidget(self.empty_body, 0, Qt.AlignCenter)
        return widget

    # -- public API --------------------------------------------------------
    def add_message(
        self,
        role: str,
        content: str,
        meta: dict[str, Any] | None = None,
        created_at: str = "",
    ) -> None:
        entry = _Entry(role=role, content=content, meta=meta or {}, created_at=created_at)
        self._entries.append(entry)
        self.empty_state.setVisible(False)
        self._add_bubble(entry)
        self._scroll_bottom()

    def load(self, messages) -> None:
        self.clear()
        for message in messages:
            if message.role not in {"user", "assistant"}:
                continue
            self.add_message(message.role, message.content, message.meta, message.created_at)
        self._scroll_bottom()

    def begin_stream(self) -> None:
        if self._stream_entry is not None:
            return
        self.hide_typing()
        self.empty_state.setVisible(False)
        entry = _Entry(role="assistant", content="", meta={})
        self._entries.append(entry)
        bubble = MessageBubble(entry, self._tr)
        max_width = self._bubble_max_width()
        bubble.setMaximumWidth(max_width)
        bubble.setMinimumWidth(max_width)
        self._stream_entry = entry
        self._stream_bubble = bubble
        self._stream_row = self._add_row(bubble, align_right=False)
        self._scroll_bottom()

    def append_stream(self, delta: str) -> None:
        if not delta:
            return
        if self._stream_entry is None or self._stream_bubble is None:
            self.begin_stream()
        if self._stream_entry is None or self._stream_bubble is None:
            return
        self._stream_entry.content += delta
        self._stream_bubble.body.set_markdown(self._stream_entry.content)
        self._scroll_bottom()

    def finish_stream(
        self,
        content: str,
        meta: dict[str, Any] | None = None,
        created_at: str = "",
    ) -> None:
        partial = self._stream_entry.content if self._stream_entry is not None else ""
        self._remove_stream_row()
        self.add_message(
            "assistant",
            content or partial,
            meta or {},
            created_at or utc_now_iso(),
        )

    def cancel_stream(self) -> None:
        self._remove_stream_row()
        if not self._entries:
            self.empty_state.setVisible(True)

    def discard_last_user(self) -> None:
        """Remove the most recent user bubble (a replaced auto-question)."""
        if not self._entries or self._entries[-1].role != "user":
            return
        entry = self._entries.pop()
        row = entry.row
        if row is not None:
            if row in self._rows:
                self._rows.remove(row)
            row.setParent(None)
            row.deleteLater()
        if not self._entries:
            self.empty_state.setVisible(True)

    def _remove_stream_row(self) -> None:
        if self._stream_row is not None:
            if self._stream_row in self._rows:
                self._rows.remove(self._stream_row)
            self._stream_row.setParent(None)
            self._stream_row.deleteLater()
        if self._stream_entry is not None and self._stream_entry in self._entries:
            self._entries.remove(self._stream_entry)
        self._stream_entry = None
        self._stream_row = None
        self._stream_bubble = None

    def clear(self) -> None:
        self._typing_timer.stop()
        self._typing = None
        self._typing_row = None
        self._typing_label = None
        self._stream_entry = None
        self._stream_row = None
        self._stream_bubble = None
        for row in self._rows:
            row.setParent(None)
            row.deleteLater()
        self._rows.clear()
        self._entries.clear()
        self.empty_state.setVisible(True)

    def show_typing(self) -> None:
        if self._typing is not None:
            return
        frame = QFrame()
        frame.setObjectName("BubbleTyping")
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(14, 9, 14, 9)
        self._typing_label = QLabel()
        self._typing_label.setObjectName("Muted")
        layout.addWidget(self._typing_label)
        self._typing_base = self._tr.tr("copilot.thinking")
        self._typing_label.setText(self._typing_base)
        self._typing = frame
        self._typing_row = self._add_row(frame, align_right=False)
        self._dot_count = 0
        self._typing_timer.start()
        self._scroll_bottom()

    def hide_typing(self) -> None:
        self._typing_timer.stop()
        if self._typing_row is not None:
            if self._typing_row in self._rows:
                self._rows.remove(self._typing_row)
            self._typing_row.setParent(None)
            self._typing_row.deleteLater()
            self._typing_row = None
        if self._typing is not None:
            self._typing.setParent(None)
            self._typing.deleteLater()
            self._typing = None
        self._typing_label = None

    def retranslate(self) -> None:
        self.empty_title.setText(self._tr.tr("copilot.empty_title"))
        self.empty_body.setText(self._tr.tr("copilot.empty_body"))
        if self._typing_label is not None:
            self._typing_base = self._tr.tr("copilot.thinking")
            self._typing_label.setText(self._typing_base)
        for row in list(self._rows):
            for child in row.findChildren(MessageBubble):
                child.retranslate()
                child.sources_label.setVisible(bool(child._entry.meta.get("sources")))  # noqa: SLF001
                if child._entry.meta.get("sources"):  # noqa: SLF001
                    child.sources_label.setText(
                        self._tr.tr(
                            "copilot.answer_sources",
                            sources=", ".join(map(str, child._entry.meta["sources"])),  # noqa: SLF001
                        )
                    )
                needs_confirmation = bool(child._entry.meta.get("needs_confirmation"))  # noqa: SLF001
                child.confirmation_label.setVisible(needs_confirmation)
                if needs_confirmation:
                    child.confirmation_label.setText(self._tr.tr("copilot.needs_confirmation"))

    # -- internals ---------------------------------------------------------
    def _add_bubble(self, entry: _Entry) -> None:
        bubble = MessageBubble(entry, self._tr)
        max_width = self._bubble_max_width()
        bubble.setMaximumWidth(max_width)
        if entry.role == "assistant":
            bubble.setMinimumWidth(max_width)
        entry.row = self._add_row(bubble, align_right=entry.role == "user")

    def _add_row(self, widget: QWidget, align_right: bool) -> QWidget:
        row = QWidget()
        row.setObjectName("Transparent")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        if align_right:
            layout.addStretch(1)
            layout.addWidget(widget, 0)
        else:
            layout.addWidget(widget, 0)
            layout.addStretch(1)
        self._vbox.insertWidget(self._vbox.count() - 1, row)
        self._rows.append(row)
        return row

    def _bubble_max_width(self) -> int:
        width = self.viewport().width()
        if width <= 0:
            width = 720
        return max(300, min(780, int(width * 0.86)))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        max_width = self._bubble_max_width()
        for row in self._rows:
            for bubble in row.findChildren(MessageBubble):
                bubble.setMaximumWidth(max_width)
                if bubble._entry.role == "assistant":  # noqa: SLF001
                    bubble.setMinimumWidth(max_width)
                bubble.updateGeometry()

    def _scroll_bottom(self) -> None:
        # Markdown heights settle on later event-loop passes; re-pin twice.
        QTimer.singleShot(30, self._do_scroll)
        QTimer.singleShot(150, self._do_scroll)

    def _do_scroll(self) -> None:
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _animate_typing(self) -> None:
        if self._typing_label is None:
            return
        self._dot_count = (self._dot_count + 1) % 4
        self._typing_label.setText(self._typing_base + " " + "•" * self._dot_count)
