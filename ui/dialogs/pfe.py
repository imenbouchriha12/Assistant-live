"""Dialogs for creating, editing and reviewing final-year project briefs."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from core.exceptions import KnowledgeBaseError, ValidationError
from services.pfe_service import PfeProject, PfeService
from ui.utils import format_datetime


class PfeEditorDialog(QDialog):
    def __init__(
        self,
        parent: QWidget | None,
        tr,
        pfe: PfeService,
        project: PfeProject | None = None,
    ) -> None:
        super().__init__(parent)
        self._tr = tr
        self._pfe = pfe
        self._project = project
        self.saved_project: PfeProject | None = None
        key = "pfe.edit_title" if project else "pfe.new_title"
        self.setWindowTitle(tr.tr(key))
        self.setModal(True)
        self.setMinimumWidth(640)
        self.resize(700, 760)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(8)

        heading = QLabel(tr.tr(key))
        heading.setObjectName("EmptyTitle")
        layout.addWidget(heading)

        self.title_label = QLabel(tr.tr("pfe.field_title"))
        self.title_label.setObjectName("FormLabel")
        layout.addWidget(self.title_label)
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText(tr.tr("pfe.title_placeholder"))
        layout.addWidget(self.title_edit)

        self.tools_label = QLabel(tr.tr("pfe.field_tools"))
        self.tools_label.setObjectName("FormLabel")
        layout.addWidget(self.tools_label)
        self.tools_edit = QLineEdit()
        self.tools_edit.setPlaceholderText(tr.tr("pfe.tools_placeholder"))
        layout.addWidget(self.tools_edit)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(12)
        company_block = QVBoxLayout()
        company_block.setSpacing(4)
        self.company_label = QLabel(tr.tr("pfe.field_company"))
        self.company_label.setObjectName("FormLabel")
        company_block.addWidget(self.company_label)
        self.company_edit = QLineEdit()
        self.company_edit.setPlaceholderText(tr.tr("pfe.company_placeholder"))
        company_block.addWidget(self.company_edit)
        meta_row.addLayout(company_block, 2)

        year_block = QVBoxLayout()
        year_block.setSpacing(4)
        self.year_label = QLabel(tr.tr("pfe.field_year"))
        self.year_label.setObjectName("FormLabel")
        year_block.addWidget(self.year_label)
        self.year_edit = QLineEdit()
        self.year_edit.setPlaceholderText(tr.tr("pfe.year_placeholder"))
        year_block.addWidget(self.year_edit)
        meta_row.addLayout(year_block, 1)
        layout.addLayout(meta_row)

        self.context_label = QLabel(tr.tr("pfe.field_context"))
        self.context_label.setObjectName("FormLabel")
        layout.addWidget(self.context_label)
        self.context_edit = QPlainTextEdit()
        self.context_edit.setMinimumHeight(92)
        self.context_edit.setPlaceholderText(tr.tr("pfe.context_placeholder"))
        self.context_edit.setTabChangesFocus(True)
        layout.addWidget(self.context_edit)

        self.role_label = QLabel(tr.tr("pfe.field_role"))
        self.role_label.setObjectName("FormLabel")
        layout.addWidget(self.role_label)
        self.role_edit = QPlainTextEdit()
        self.role_edit.setMinimumHeight(92)
        self.role_edit.setPlaceholderText(tr.tr("pfe.role_placeholder"))
        self.role_edit.setTabChangesFocus(True)
        layout.addWidget(self.role_edit)

        self.results_label = QLabel(tr.tr("pfe.field_results"))
        self.results_label.setObjectName("FormLabel")
        layout.addWidget(self.results_label)
        self.results_edit = QPlainTextEdit()
        self.results_edit.setMinimumHeight(78)
        self.results_edit.setPlaceholderText(tr.tr("pfe.results_placeholder"))
        self.results_edit.setTabChangesFocus(True)
        layout.addWidget(self.results_edit)

        hint = QLabel(tr.tr("pfe.indexed_hint"))
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.error_label = QLabel()
        self.error_label.setObjectName("FormError")
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)
        layout.addWidget(self.error_label)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        cancel = QPushButton(tr.tr("common.cancel"))
        cancel.setObjectName("Ghost")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.save_button = QPushButton(tr.tr("common.save"))
        self.save_button.setObjectName("Primary")
        self.save_button.setCursor(Qt.PointingHandCursor)
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self._save)
        buttons.addWidget(self.save_button)
        layout.addLayout(buttons)

        if project is not None:
            self.title_edit.setText(project.title)
            self.tools_edit.setText(project.tools_text)
            self.company_edit.setText(project.company)
            self.year_edit.setText(project.year)
            self.context_edit.setPlainText(project.context)
            self.role_edit.setPlainText(project.role)
            self.results_edit.setPlainText(project.results)

    def _show_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(True)

    def _save(self) -> None:
        self.error_label.setVisible(False)
        if not self.title_edit.text().strip() or not self.tools_edit.text().strip():
            self._show_error(self._tr.tr("pfe.required"))
            return
        try:
            saved = self._pfe.save_project(
                title=self.title_edit.text(),
                tools=self.tools_edit.text(),
                context=self.context_edit.toPlainText(),
                role=self.role_edit.toPlainText(),
                results=self.results_edit.toPlainText(),
                company=self.company_edit.text(),
                year=self.year_edit.text(),
                entry_id=self._project.entry_id if self._project else None,
            )
        except (ValidationError, KnowledgeBaseError) as exc:
            self._show_error(str(exc))
            return
        except Exception as exc:  # noqa: BLE001 - keep the dialog usable on unexpected errors
            self._show_error(f"{self._tr.tr('common.error')} ({exc.__class__.__name__})")
            return
        self.saved_project = saved
        self.accept()


class PfeDetailDialog(QDialog):
    def __init__(
        self,
        parent: QWidget | None,
        tr,
        project: PfeProject,
        start_tab: int = 0,
    ) -> None:
        super().__init__(parent)
        self._tr = tr
        self.project = project
        self.action: str | None = None
        self.setWindowTitle(tr.tr("pfe.detail_title"))
        self.setModal(True)
        self.setMinimumWidth(680)
        self.resize(760, 680)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(10)

        title = QLabel(project.title)
        title.setObjectName("EmptyTitle")
        title.setWordWrap(True)
        layout.addWidget(title)

        meta_parts = [
            part
            for part in (project.company, project.year, project.tools_text)
            if part.strip()
        ]
        if meta_parts:
            meta = QLabel(" · ".join(meta_parts))
            meta.setObjectName("Hint")
            meta.setWordWrap(True)
            layout.addWidget(meta)

        self.tabs = QTabWidget()
        self.project_browser = QTextBrowser()
        self.project_browser.setObjectName("PreviewBody")
        self.project_browser.setOpenExternalLinks(True)
        self.project_browser.setMarkdown(project.content)
        self.tabs.addTab(self.project_browser, tr.tr("pfe.tab_project"))

        analysis_page = QWidget()
        analysis_layout = QVBoxLayout(analysis_page)
        analysis_layout.setContentsMargins(0, 8, 0, 0)
        analysis_layout.setSpacing(6)
        if project.analysis:
            generated = QLabel(tr.tr("pfe.analysis_generated_at", date=format_datetime(
                project.analysis_at, tr.language
            )))
            generated.setObjectName("Hint")
            analysis_layout.addWidget(generated)
            disclaimer = QLabel(tr.tr("pfe.analysis_disclaimer"))
            disclaimer.setObjectName("Hint")
            disclaimer.setWordWrap(True)
            analysis_layout.addWidget(disclaimer)
            analysis_browser = QTextBrowser()
            analysis_browser.setObjectName("PreviewBody")
            analysis_browser.setOpenExternalLinks(True)
            analysis_browser.setMarkdown(project.analysis)
            analysis_layout.addWidget(analysis_browser, 1)
        else:
            empty = QLabel(tr.tr("pfe.no_analysis"))
            empty.setObjectName("EmptyBody")
            empty.setWordWrap(True)
            analysis_layout.addWidget(empty)
            analysis_layout.addStretch(1)
        self.tabs.addTab(analysis_page, tr.tr("pfe.tab_analysis"))
        self.tabs.setCurrentIndex(1 if start_tab == 1 else 0)
        layout.addWidget(self.tabs, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        close = QPushButton(tr.tr("common.close"))
        close.setObjectName("Ghost")
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        buttons.addStretch(1)
        edit = QPushButton(tr.tr("knowledge.edit"))
        edit.setObjectName("Ghost")
        edit.clicked.connect(lambda: self._finish("edit"))
        buttons.addWidget(edit)
        analyze = QPushButton(tr.tr("pfe.analyze"))
        analyze.setObjectName("Primary")
        analyze.setCursor(Qt.PointingHandCursor)
        analyze.clicked.connect(lambda: self._finish("analyze"))
        buttons.addWidget(analyze)
        layout.addLayout(buttons)

    def _finish(self, action: str) -> None:
        self.action = action
        self.accept()
