"""Candidate profile: CV, links, skills, education and experience."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from services.container import ServiceContainer
from ui import icons
from knowledge_base.url_importer import normalize_url
from ui.base import (
    BasePage,
    PageHeader,
    StatusPill,
    icon_button,
    primary_button,
    secondary_button,
)
from ui.dialogs.knowledge import UrlImportDialog
from ui.theme import COLORS
from ui.widgets.cards import Meter, SectionCard

_FIELDS = (
    "full_name",
    "headline",
    "location",
    "portfolio_url",
    "github_url",
    "skills",
    "education",
    "experience",
    "summary",
)

_URL_FIELDS = {"portfolio_url", "github_url"}


class ProfilePage(BasePage):
    saved = Signal()

    def __init__(self, services: ServiceContainer, tr, parent=None) -> None:
        super().__init__(parent)
        self.services = services
        self._tr = tr
        self._fields: dict[str, QWidget] = {}
        self._field_labels: list[tuple[QLabel, str]] = []
        self._verify_checks: dict[str, QCheckBox] = {}
        self._cards: list[tuple[SectionCard, str, str]] = []
        self._save_task = None
        self._cv_task = None
        self._url_task = None
        self._busy = False
        self._loading = False
        self._doc_rows: list[QWidget] = []
        self.services.profile.ensure_initial_profile()
        self._build_ui()
        self.reload()
        self.retranslate()

    # -- construction ------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 16)
        layout.setSpacing(12)

        self.header = PageHeader(self._tr, "profile.title", "profile.subtitle")
        self.completion_pill = StatusPill()
        self.completion_pill.set_kind("accent", "")
        self.header.add_action(self.completion_pill)
        self.verify_pill = StatusPill()
        self.verify_pill.set_kind("warn", "")
        self.header.add_action(self.verify_pill)
        self.verify_all_button = secondary_button("", "check")
        self.verify_all_button.clicked.connect(self._verify_all)
        self.header.add_action(self.verify_all_button)
        self.save_button = primary_button("", "check")
        self.save_button.clicked.connect(self._save)
        self.header.add_action(self.save_button)
        layout.addWidget(self.header)

        self.review_hint = QLabel()
        self.review_hint.setObjectName("Hint")
        self.review_hint.setWordWrap(True)
        layout.addWidget(self.review_hint)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        content.setObjectName("Transparent")
        columns = QHBoxLayout(content)
        columns.setContentsMargins(0, 2, 8, 8)
        columns.setSpacing(14)

        left = QVBoxLayout()
        left.setSpacing(14)
        left.addWidget(self._build_identity_card())
        left.addWidget(self._build_online_card())
        left.addWidget(self._build_career_card())
        left.addWidget(self._build_summary_card())
        left.addStretch(1)
        columns.addLayout(left, 5)

        right = QVBoxLayout()
        right.setSpacing(14)
        right.addWidget(self._build_cv_card())
        right.addWidget(self._build_strength_card())
        right.addStretch(1)
        columns.addLayout(right, 3)

        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

    def _card(self, title_key: str, subtitle_key: str) -> SectionCard:
        card = SectionCard(self._tr.tr(title_key), self._tr.tr(subtitle_key))
        self._cards.append((card, title_key, subtitle_key))
        return card

    def _labeled(
        self, field: str, widget: QWidget, placeholder_key: str = ""
    ) -> QWidget:
        block = QWidget()
        box = QVBoxLayout(block)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        label = QLabel()
        label.setObjectName("FormLabel")
        self._field_labels.append((label, f"profile.field_{field}"))
        head.addWidget(label, 1)
        check = QCheckBox()
        check.setObjectName("VerifyCheck")
        check.setCursor(Qt.PointingHandCursor)
        check.setToolTip(self._tr.tr("profile.verify_hint"))
        check.toggled.connect(self._refresh_verification_summary)
        self._verify_checks[field] = check
        head.addWidget(check, 0, Qt.AlignRight)
        box.addLayout(head)
        if isinstance(widget, QLineEdit) and placeholder_key:
            widget.setProperty("placeholderKey", placeholder_key)
        if isinstance(widget, QLineEdit):
            widget.textEdited.connect(
                lambda _text, name=field: self._on_field_edited(name)
            )
        elif isinstance(widget, QPlainTextEdit):
            widget.textChanged.connect(
                lambda name=field: self._on_field_edited(name)
            )
        box.addWidget(widget)
        self._fields[field] = widget
        return block

    def _build_identity_card(self) -> SectionCard:
        card = self._card("profile.identity_title", "profile.identity_subtitle")

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)
        name = QLineEdit()
        headline = QLineEdit()
        location = QLineEdit()
        grid.addWidget(self._labeled("full_name", name, "profile.full_name_placeholder"), 0, 0)
        grid.addWidget(self._labeled("headline", headline, "profile.headline_placeholder"), 0, 1)
        grid.addWidget(
            self._labeled("location", location, "profile.location_placeholder"), 1, 0, 1, 2
        )
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        card.body.addLayout(grid)
        return card

    def _build_online_card(self) -> SectionCard:
        card = self._card("profile.links_title", "profile.links_subtitle")

        portfolio = QLineEdit()
        card.body.addWidget(
            self._labeled(
                "portfolio_url", portfolio, "profile.portfolio_placeholder"
            )
        )
        self.portfolio_import = icon_button(
            "globe", self._tr.tr("profile.import_link"), COLORS["ACCENT_HOVER"], 16
        )
        self.portfolio_import.clicked.connect(
            lambda: self._import_url(self._fields["portfolio_url"], "portfolio_url")
        )
        card.add_action(self.portfolio_import)

        github = QLineEdit()
        github_row = QWidget()
        github_layout = QVBoxLayout(github_row)
        github_layout.setContentsMargins(0, 0, 0, 0)
        github_layout.setSpacing(4)
        github_layout.addWidget(
            self._labeled("github_url", github, "profile.github_placeholder")
        )
        card.body.addWidget(github_row)
        self.github_import = icon_button(
            "code", self._tr.tr("profile.import_link"), COLORS["ACCENT_HOVER"], 16
        )
        self.github_import.clicked.connect(
            lambda: self._import_url(self._fields["github_url"], "github_url")
        )
        card.add_action(self.github_import)
        return card

    def _build_career_card(self) -> SectionCard:
        card = self._card("profile.career_title", "profile.career_subtitle")
        skills = QPlainTextEdit()
        skills.setFixedHeight(74)
        education = QPlainTextEdit()
        education.setFixedHeight(96)
        experience = QPlainTextEdit()
        experience.setFixedHeight(116)
        card.body.addWidget(
            self._labeled("skills", skills, "profile.skills_placeholder")
        )
        card.body.addWidget(
            self._labeled("education", education, "profile.education_placeholder")
        )
        card.body.addWidget(
            self._labeled("experience", experience, "profile.experience_placeholder")
        )
        return card

    def _build_summary_card(self) -> SectionCard:
        card = self._card("profile.summary_title", "profile.summary_subtitle")
        summary = QPlainTextEdit()
        summary.setFixedHeight(104)
        card.body.addWidget(
            self._labeled("summary", summary, "profile.summary_placeholder")
        )
        return card

    def _build_cv_card(self) -> SectionCard:
        card = self._card("profile.cv_title", "profile.cv_subtitle")
        self.cv_status = QFrame()
        self.cv_status.setObjectName("SoftPanel")
        status_layout = QVBoxLayout(self.cv_status)
        status_layout.setContentsMargins(14, 12, 14, 12)
        status_layout.setSpacing(5)
        status_head = QHBoxLayout()
        status_head.setSpacing(8)
        self.cv_icon = QLabel()
        status_head.addWidget(self.cv_icon, 0, Qt.AlignVCenter)
        self.cv_name = QLabel()
        self.cv_name.setObjectName("CardTitle")
        self.cv_name.setWordWrap(True)
        status_head.addWidget(self.cv_name, 1)
        self.cv_pill = StatusPill()
        status_head.addWidget(self.cv_pill, 0, Qt.AlignVCenter)
        status_layout.addLayout(status_head)
        self.cv_hint = QLabel()
        self.cv_hint.setObjectName("Hint")
        self.cv_hint.setWordWrap(True)
        status_layout.addWidget(self.cv_hint)
        card.add_widget(self.cv_status)

        self.import_cv_button = secondary_button("", "upload")
        self.import_cv_button.clicked.connect(self._import_cv)
        card.add_widget(self.import_cv_button)

        self.docs_label = QLabel()
        self.docs_label.setObjectName("FormLabel")
        card.add_widget(self.docs_label)
        self.docs_hint = QLabel()
        self.docs_hint.setObjectName("Hint")
        self.docs_hint.setWordWrap(True)
        card.add_widget(self.docs_hint)
        self.docs_body = QVBoxLayout()
        self.docs_body.setSpacing(2)
        card.body.addLayout(self.docs_body)
        return card

    def _build_strength_card(self) -> SectionCard:
        card = self._card("profile.strength_title", "profile.strength_subtitle")
        self.strength_percent = QLabel("0%")
        self.strength_percent.setObjectName("StrengthPercent")
        card.add_widget(self.strength_percent)
        self.strength_meter = Meter()
        card.add_widget(self.strength_meter)
        self.strength_hint = QLabel()
        self.strength_hint.setObjectName("Hint")
        self.strength_hint.setWordWrap(True)
        card.add_widget(self.strength_hint)
        self.missing_label = QLabel()
        self.missing_label.setObjectName("Hint")
        self.missing_label.setWordWrap(True)
        card.add_widget(self.missing_label)
        self.open_knowledge_button = secondary_button("", "book")
        self.open_knowledge_button.clicked.connect(
            lambda: self._open_knowledge()
        )
        card.add_widget(self.open_knowledge_button)
        return card

    # -- data --------------------------------------------------------------
    def _open_knowledge(self) -> None:
        window = self.window()
        navigate = getattr(window, "navigate", None)
        if callable(navigate):
            navigate("knowledge")

    def reload(self) -> None:
        values = self.services.profile.get()
        verified = self.services.profile.verification()
        sources = self.services.profile.sources()
        self._loading = True
        try:
            for field, widget in self._fields.items():
                text = values.get(field, "")
                if isinstance(widget, QPlainTextEdit):
                    widget.setPlainText(text)
                elif isinstance(widget, QLineEdit):
                    widget.setText(text)
                    widget.setCursorPosition(0)
                    widget.deselect()
                check = self._verify_checks.get(field)
                if check is not None:
                    has_text = bool(text.strip())
                    check.setChecked(bool(verified.get(field)) and has_text)
                    check.setEnabled(has_text and not self._busy)
                    check.setToolTip(self._verification_tooltip(field, sources))
        finally:
            self._loading = False
        self._refresh_completion()
        self._refresh_verification_summary()
        self._refresh_cv()
        self._refresh_documents()

    def _verification_tooltip(self, field: str, sources: dict[str, str]) -> str:
        source = sources.get(field)
        if source:
            return self._tr.tr("profile.verify_imported_hint", source=source)
        return self._tr.tr("profile.verify_hint")

    def _on_field_edited(self, field: str) -> None:
        if self._loading:
            return
        check = self._verify_checks.get(field)
        if check is not None and check.isChecked():
            check.setChecked(False)
        self._refresh_verification_summary()

    def _verification_choices(self) -> dict[str, bool]:
        choices: dict[str, bool] = {}
        values = self._collect()
        for field, check in self._verify_checks.items():
            choices[field] = bool(values.get(field, "").strip()) and check.isChecked()
        return choices

    def _verify_all(self) -> None:
        if self._busy:
            return
        values = self._collect()
        for field, check in self._verify_checks.items():
            if (values.get(field) or "").strip():
                check.setChecked(True)
        self._refresh_verification_summary()

    def _refresh_verification_summary(self) -> None:
        values = self._collect()
        filled = sum(1 for text in values.values() if text.strip())
        verified = sum(
            1
            for field, check in self._verify_checks.items()
            if check.isChecked() and (values.get(field) or "").strip()
        )
        total = len(self._verify_checks)
        kind = "ok" if filled and verified == filled else "warn"
        self.verify_pill.set_kind(
            kind,
            self._tr.tr(
                "profile.verified_pill", verified=verified, total=total
            ),
        )
        self.verify_all_button.setEnabled(not self._busy and verified < filled)
        pending = filled - verified
        self.review_hint.setText(
            self._tr.tr("profile.review_hint", count=pending)
        )
        self.review_hint.setVisible(pending > 0)

    def _refresh_completion(self) -> None:
        completion = self.services.profile.completion()
        self.completion_pill.set_kind(
            "ok" if completion == 100 else "accent",
            self._tr.tr("profile.completion_pill", percent=completion),
        )
        self.strength_percent.setText(f"{completion}%")
        self.strength_meter.set_value(completion)
        missing = self.services.profile.missing_fields()
        self.strength_hint.setText(
            self._tr.tr(
                "profile.strength_hint_complete"
                if completion == 100
                else "profile.strength_hint",
                missing=len(missing),
            )
        )
        if missing:
            labels = [
                self._tr.tr(f"profile.field_{field}") for field in missing[:6]
            ]
            self.missing_label.setText(
                self._tr.tr("profile.missing_fields", fields=" · ".join(labels))
            )
            self.missing_label.setVisible(True)
        else:
            self.missing_label.setVisible(False)

    def _refresh_cv(self) -> None:
        profile = self.services.profile
        has_cv = profile.has_cv()
        values = profile.get()
        name = values.get("cv_name") or self._tr.tr("profile.cv_missing_name")
        pending = False
        cv_path = values.get("cv_path") or ""
        if has_cv and cv_path:
            try:
                pending = any(
                    document.path == cv_path and not document.verified
                    for document in self.services.knowledge.list_documents()
                )
            except Exception:  # noqa: BLE001 - best-effort
                pending = False
        self.cv_name.setText(name)
        self.cv_icon.setPixmap(
            icons.pixmap("check" if has_cv else "upload",
                         COLORS["SUCCESS"] if has_cv else COLORS["FAINT"], 18)
        )
        if has_cv and pending:
            self.cv_pill.set_kind("warn", self._tr.tr("profile.cv_pending"))
            self.cv_hint.setText(self._tr.tr("profile.cv_pending_hint"))
        else:
            self.cv_pill.set_kind(
                "ok" if has_cv else "warn",
                self._tr.tr("profile.cv_ready" if has_cv else "profile.cv_missing"),
            )
            self.cv_hint.setText(
                self._tr.tr(
                    "profile.cv_ready_hint" if has_cv else "profile.cv_missing_hint"
                )
            )

    def _refresh_documents(self) -> None:
        for row in self._doc_rows:
            row.setParent(None)
            row.deleteLater()
        self._doc_rows.clear()
        self.docs_label.setText(self._tr.tr("profile.documents_label"))
        self.docs_hint.setText(self._tr.tr("profile.documents_hint"))
        try:
            documents = self.services.knowledge.list_documents()
        except Exception:  # noqa: BLE001 - best-effort
            documents = []
        cv_path = self.services.profile.get().get("cv_path") or ""
        cv_document = next(
            (doc for doc in documents if cv_path and doc.path == cv_path), None
        )
        documents = documents[:5]
        if cv_document is not None and cv_document not in documents:
            documents = [cv_document, *documents[:4]]
        if not documents:
            empty = QLabel(self._tr.tr("profile.documents_empty"))
            empty.setObjectName("Hint")
            empty.setWordWrap(True)
            self.docs_body.addWidget(empty)
            self._doc_rows.append(empty)
            return
        for document in documents:
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(6)
            label = QLabel(f"{document.filename}  ·  {document.chunks}")
            label.setObjectName("DocRow")
            label.setToolTip(document.filename)
            label.setTextFormat(Qt.PlainText)
            label.setWordWrap(False)
            row_layout.addWidget(label, 1)
            check = QCheckBox(self._tr.tr("profile.verified_label"))
            check.setObjectName("VerifyCheck")
            check.setCursor(Qt.PointingHandCursor)
            check.setChecked(bool(document.verified))
            check.setEnabled(not self._busy)
            check.setToolTip(self._tr.tr("profile.source_verify_hint"))
            check.toggled.connect(
                lambda checked, doc_id=document.id, name=document.filename: (
                    self._set_document_verified(doc_id, checked, name)
                )
            )
            row_layout.addWidget(check, 0, Qt.AlignRight)
            self.docs_body.addWidget(row)
            self._doc_rows.append(row)

    def _set_document_verified(
        self, document_id: str, verified: bool, name: str
    ) -> None:
        try:
            updated = self.services.knowledge.set_document_verified(
                document_id, verified
            )
        except Exception as exc:  # noqa: BLE001 - keep UI responsive
            self.notify.emit(str(exc), "error")
            return
        if not updated:
            return
        self._refresh_documents()
        self._refresh_cv()
        self.services.question_engine.invalidate_cache()
        self.notify.emit(
            self._tr.tr(
                "profile.source_verified" if verified else "profile.source_unverified",
                name=name,
            ),
            "success" if verified else "warning",
        )

    # -- actions -----------------------------------------------------------
    def _collect(self) -> dict[str, str]:
        values: dict[str, str] = {}
        for field, widget in self._fields.items():
            if isinstance(widget, QPlainTextEdit):
                values[field] = widget.toPlainText().strip()
            elif isinstance(widget, QLineEdit):
                values[field] = widget.text().strip()
        return values

    def _save(self) -> None:
        if self._busy:
            return
        values = self._collect()
        for field in _URL_FIELDS:
            url = values.get(field, "")
            if url and not (url.startswith("http://") or url.startswith("https://")):
                self.notify.emit(self._tr.tr("profile.invalid_url"), "error")
                return
        self._set_busy(True)
        handle = self.services.runner.submit_blocking(
            self.services.profile.save, values, self._verification_choices()
        )
        self._save_task = handle
        handle.succeeded.connect(self._on_saved)
        handle.failed.connect(self._on_save_failed)
        handle.finished.connect(self._on_save_finished)

    def _on_saved(self, _completion) -> None:
        if self.sender() is not self._save_task:
            return
        self.reload()
        self.services.question_engine.invalidate_cache()
        self.saved.emit()
        self.notify.emit(self._tr.tr("profile.saved"), "success")

    def _on_save_failed(self, message: str) -> None:
        if self.sender() is not self._save_task:
            return
        self.notify.emit(str(message), "error")

    def _on_save_finished(self) -> None:
        if self.sender() is not self._save_task:
            return
        self._save_task = None
        self._set_busy(False)

    def _import_cv(self) -> None:
        if self._busy:
            return
        path, _ = QFileDialog.getOpenFileName(
            self.window(),
            self._tr.tr("profile.import_cv"),
            "",
            "Documents (*.pdf *.docx *.txt *.md)",
        )
        if not path:
            return
        self._set_busy(True)
        handle = self.services.runner.submit_blocking(
            self.services.knowledge.ingest_file, Path(path)
        )
        self._cv_task = handle
        handle.succeeded.connect(self._on_cv_imported)
        handle.failed.connect(self._on_cv_failed)
        handle.finished.connect(self._on_cv_finished)

    def _on_cv_imported(self, document) -> None:
        if self.sender() is not self._cv_task:
            return
        name = getattr(document, "filename", "") or Path(str(getattr(document, "path", ""))).name
        path = getattr(document, "path", "")
        self.services.profile.set_cv(path, name)
        entries = self.services.knowledge.entries_for_document(
            getattr(document, "id", "")
        )
        result = self.services.profile.apply_import(
            entries, source_label=name, source_url=path
        )
        self.reload()
        self.saved.emit()
        self._notify_import_result(result, name)

    def _on_cv_failed(self, message: str) -> None:
        if self.sender() is not self._cv_task:
            return
        self.notify.emit(str(message), "error")

    def _on_cv_finished(self) -> None:
        if self.sender() is not self._cv_task:
            return
        self._cv_task = None
        self._set_busy(False)

    def _import_url(self, widget: QWidget, link_field: str) -> None:
        if self._busy or not isinstance(widget, QLineEdit):
            return
        raw = widget.text().strip()
        url = normalize_url(raw)
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            dialog = UrlImportDialog(self.window(), self._tr)
            if raw:
                dialog.url_edit.setText(raw)
            if dialog.exec() != QDialog.Accepted or not dialog.url:
                return
            url = dialog.url
        if url != raw:
            widget.setText(url)
            self._on_field_edited(link_field)
        self._set_busy(True)
        handle = self.services.runner.submit_blocking(
            self.services.knowledge.import_url, url
        )
        self._url_task = handle
        handle.succeeded.connect(
            lambda entries, field=link_field, source=url: self._on_url_imported(
                entries, field, source
            )
        )
        handle.failed.connect(self._on_url_failed)
        handle.finished.connect(self._on_url_finished)

    def _on_url_imported(self, entries, link_field: str, url: str) -> None:
        if self.sender() is not self._url_task:
            return
        entries = entries if isinstance(entries, list) else [entries]
        source = url
        if entries:
            source = getattr(entries[0], "source_name", "") or url
        result = self.services.profile.apply_import(
            entries,
            source_label=source,
            source_url=url,
            link_field=link_field,
        )
        self.reload()
        self.saved.emit()
        self._notify_import_result(result, source)

    def _notify_import_result(self, result, source: str) -> None:
        updated = len(getattr(result, "updated", []) or [])
        kept = len(getattr(result, "kept", []) or [])
        if updated:
            text = self._tr.tr(
                "profile.import_updated", count=updated, source=source
            )
            if kept:
                text = f"{text} {self._tr.tr('profile.import_kept', count=kept)}"
            kind = "success"
        else:
            text = self._tr.tr("profile.import_no_changes", source=source)
            kind = "info"
        self.notify.emit(text, kind)

    def _on_url_failed(self, message: str) -> None:
        if self.sender() is not self._url_task:
            return
        self.notify.emit(str(message), "error")

    def _on_url_finished(self) -> None:
        if self.sender() is not self._url_task:
            return
        self._url_task = None
        self._set_busy(False)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for widget in (
            self.save_button,
            self.import_cv_button,
            self.portfolio_import,
            self.github_import,
            *self._fields.values(),
        ):
            widget.setEnabled(not busy)
        for field, check in self._verify_checks.items():
            widget = self._fields.get(field)
            has_text = False
            if isinstance(widget, QPlainTextEdit):
                has_text = bool(widget.toPlainText().strip())
            elif isinstance(widget, QLineEdit):
                has_text = bool(widget.text().strip())
            check.setEnabled(not busy and has_text)
        for row in self._doc_rows:
            for check in row.findChildren(QCheckBox):
                check.setEnabled(not busy)
        self._refresh_verification_summary()

    def save_current(self) -> None:
        self._save()

    # -- lifecycle ---------------------------------------------------------
    def on_shown(self) -> None:
        self.reload()

    def retranslate(self) -> None:
        self.header.retranslate()
        self.save_button.setText(self._tr.tr("common.save"))
        self.verify_all_button.setText(self._tr.tr("profile.verify_all"))
        for card, title_key, subtitle_key in self._cards:
            card.set_title(self._tr.tr(title_key))
            card.set_subtitle(self._tr.tr(subtitle_key))
        for label, key in self._field_labels:
            label.setText(self._tr.tr(key))
        sources = self.services.profile.sources()
        for field, check in self._verify_checks.items():
            check.setText(self._tr.tr("profile.verified_label"))
            check.setToolTip(self._verification_tooltip(field, sources))
        for field, widget in self._fields.items():
            key = widget.property("placeholderKey")
            if isinstance(widget, QLineEdit) and key:
                widget.setPlaceholderText(self._tr.tr(str(key)))
            elif isinstance(widget, QPlainTextEdit) and key:
                widget.setPlaceholderText(self._tr.tr(str(key)))
        for field in ("skills", "education", "experience", "summary"):
            widget = self._fields[field]
            if isinstance(widget, QPlainTextEdit):
                key = f"profile.{field}_placeholder"
                widget.setPlaceholderText(self._tr.tr(key))
        self.portfolio_import.setToolTip(self._tr.tr("profile.import_link"))
        self.github_import.setToolTip(self._tr.tr("profile.import_link"))
        self.import_cv_button.setText(self._tr.tr("profile.import_cv"))
        self.strength_hint.setToolTip("")
        self.open_knowledge_button.setText(self._tr.tr("profile.open_knowledge"))
        self._refresh_completion()
        self._refresh_verification_summary()
        self._refresh_cv()
        self._refresh_documents()
