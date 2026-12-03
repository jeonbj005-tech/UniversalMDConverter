"""Tkinter desktop interface for incremental clipboard conversion."""

from __future__ import annotations

import copy
import hashlib
from pathlib import Path
import queue
import threading
import tkinter as tk
import traceback
from tkinter import filedialog, messagebox, simpledialog, ttk

from config import APP_NAME, APP_VERSION
from core.cancellation import OperationCancelled, check_cancelled
from core.clipboard_reader import read_clipboard_snapshot
from core.document_model import PasteItem
from core.image_extractor import ImageStore
from core.markdown_writer import assemble_markdown, convert_snapshot, create_paste_item
from core.validation_engine import build_report, validate_item
from ui.markdown_preview import format_table_preview, render_markdown_preview
from ui.image_preview import make_thumbnail
from utils.file_manager import build_section_documents, safe_filename, save_project
from utils.logger import get_app_logger
from utils.session_manager import SessionState, load_session, save_session


class MainWindow:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.logger = get_app_logger()
        self.logger.info("Application started (%s).", APP_VERSION)
        self.root.title(APP_NAME)
        self.root.geometry("1280x800")
        self.root.minsize(1120, 690)
        self.root.state("zoomed")
        self.root.configure(bg="#F3F5F8")
        self.items: list[PasteItem] = []
        self.undo_stack: list[list[PasteItem]] = []
        self.image_store = ImageStore()
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.busy = False
        self.close_when_done = False
        self.cancel_event: threading.Event | None = None
        self.worker_widgets: list[tk.Widget] = []
        self._saved_widget_states: list[tuple[tk.Widget, str]] = []
        self.category = tk.StringVar(value="자동")
        self.preview_mode = tk.StringVar(value="전체 문서")
        self.document_name = tk.StringVar(value="문서")
        self.output_directory = tk.StringVar(value=str(Path(__file__).resolve().parents[1] / "Output"))
        self.first_row_header = tk.BooleanVar(value=False)
        self.split_sections = tk.BooleanVar(value=False)
        self.section_mode = tk.StringVar(value="붙여넣은 항목")
        self.section_max_chars = tk.StringVar(value="0")
        self.status = tk.StringVar(value="원본에서 복사한 뒤 Ctrl+V로 항목을 추가하세요.")
        self.item_count = tk.StringVar(value="0개")
        self.advanced_options_open = False

        self._configure_styles()
        self._build_ui()
        self.section_mode.trace_add("write", lambda *_: self._toggle_section_options())
        self._toggle_section_options()
        self._update_category_options()
        self.document_name.trace_add("write", lambda *_: self._refresh_preview())
        self.preview_mode.trace_add("write", lambda *_: self._refresh_preview())
        self._refresh()
        self.root.bind_all("<Control-v>", self._paste_key)
        self.root.bind_all("<Control-V>", self._paste_key)
        self.root.bind_all("<Control-z>", self._undo_key)
        self.root.bind_all("<Control-Z>", self._undo_key)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._poll_events)

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        white = "#FFFFFF"
        muted = "#64748B"
        style.configure("App.TFrame", background="#F3F5F8")
        style.configure("Card.TFrame", background=white, bordercolor="#E2E8F0", relief="solid", borderwidth=1)
        style.configure("CardInner.TFrame", background=white)
        style.configure("Title.TLabel", background="#F3F5F8", foreground="#172033",
                        font=("Segoe UI", 21, "bold"))
        style.configure("Subtitle.TLabel", background="#F3F5F8", foreground=muted,
                        font=("Segoe UI", 9))
        style.configure("BrandMark.TLabel", background="#1D4ED8", foreground=white,
                        font=("Segoe UI", 10, "bold"), padding=(11, 9))
        style.configure("SectionTitle.TLabel", background=white, foreground="#172033",
                        font=("Segoe UI", 11, "bold"))
        style.configure("FieldLabel.TLabel", background=white, foreground=muted,
                        font=("Segoe UI", 9, "bold"))
        style.configure("Muted.TLabel", background=white, foreground=muted, font=("Segoe UI", 9))
        style.configure("Metric.TFrame", background="#F8FAFC", bordercolor="#E8EDF4",
                        relief="solid", borderwidth=1)
        style.configure("MetricLabel.TLabel", background="#F8FAFC", foreground=muted,
                        font=("Segoe UI", 9))
        style.configure("MetricValue.TLabel", background="#F8FAFC", foreground="#172033",
                        font=("Segoe UI", 16, "bold"))
        style.configure("TButton", font=("Segoe UI", 9), padding=(10, 7), background=white,
                        foreground="#263247", bordercolor="#D6DEE9")
        style.map("TButton", background=[("active", "#F1F5F9"), ("disabled", "#F1F3F6")],
                  foreground=[("disabled", "#94A3B8")])
        style.configure("Primary.TButton", font=("Segoe UI", 10, "bold"), padding=(18, 9),
                        background="#1D4ED8", foreground=white, bordercolor="#1D4ED8")
        style.map("Primary.TButton", background=[("active", "#1E40AF"), ("disabled", "#93AEEB")],
                  foreground=[("disabled", white)])
        style.configure("Quiet.TButton", background="#F8FAFC", foreground="#334155")
        style.map("Quiet.TButton", background=[("active", "#E8EEF7")])
        style.configure("TEntry", fieldbackground=white, foreground="#172033", padding=(8, 7))
        style.configure("TCombobox", fieldbackground=white, foreground="#172033", padding=(7, 6))
        style.configure("TCheckbutton", background=white, foreground="#334155", font=("Segoe UI", 9))
        style.map("TCheckbutton", background=[("active", white)])
        style.configure("TNotebook", background=white, borderwidth=0, tabmargins=(0, 0, 0, 0))
        style.configure("TNotebook.Tab", background="#F1F5F9", foreground="#475569",
                        padding=(15, 9), font=("Segoe UI", 9, "bold"))
        style.map("TNotebook.Tab", background=[("selected", white)],
                  foreground=[("selected", "#1D4ED8")])
        style.configure("StatusIdle.TLabel", background="#EAF1FF", foreground="#1D4ED8",
                        padding=(10, 7), font=("Segoe UI", 9, "bold"))
        style.configure("StatusPass.TLabel", background="#E8F7EE", foreground="#137A43",
                        padding=(10, 7), font=("Segoe UI", 9, "bold"))
        style.configure("StatusWarning.TLabel", background="#FFF5DD", foreground="#9A6500",
                        padding=(10, 7), font=("Segoe UI", 9, "bold"))
        style.configure("StatusFail.TLabel", background="#FDECEC", foreground="#B42318",
                        padding=(10, 7), font=("Segoe UI", 9, "bold"))
        style.configure("TProgressbar", troughcolor="#E2E8F0", background="#2563EB",
                        bordercolor="#E2E8F0", lightcolor="#2563EB", darkcolor="#2563EB")

    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, style="App.TFrame", padding=(20, 16))
        outer.pack(fill="both", expand=True)

        header = ttk.Frame(outer, style="App.TFrame")
        header.pack(fill="x", pady=(0, 14))
        ttk.Label(header, text="MD", style="BrandMark.TLabel").pack(side="left", padx=(0, 12))
        title_group = ttk.Frame(header, style="App.TFrame")
        title_group.pack(side="left", fill="y")
        ttk.Label(title_group, text=APP_NAME, style="Title.TLabel").pack(anchor="w")
        ttk.Label(title_group, text="문서 구조와 이미지를 Markdown으로 정리합니다.",
                  style="Subtitle.TLabel").pack(anchor="w", pady=(2, 0))
        session_actions = ttk.Frame(header, style="App.TFrame")
        session_actions.pack(side="right", anchor="center")
        self.load_session_button = ttk.Button(session_actions, text="작업 열기", command=self._load_session)
        self.load_session_button.pack(side="left", padx=(0, 6))
        self.save_session_button = ttk.Button(session_actions, text="작업 저장", command=self._save_session)
        self.save_session_button.pack(side="left")

        settings = ttk.Frame(outer, style="Card.TFrame", padding=(14, 12))
        settings.pack(fill="x")
        fields = ttk.Frame(settings, style="CardInner.TFrame")
        fields.pack(fill="x")
        name_field = ttk.Frame(fields, style="CardInner.TFrame")
        name_field.pack(side="left", fill="x", expand=True, padx=(0, 14))
        ttk.Label(name_field, text="문서 이름", style="FieldLabel.TLabel").pack(anchor="w", pady=(0, 5))
        self.document_name_entry = ttk.Entry(name_field, textvariable=self.document_name)
        self.document_name_entry.pack(fill="x")
        category_field = ttk.Frame(fields, style="CardInner.TFrame")
        category_field.pack(side="left", fill="x", expand=True)
        ttk.Label(category_field, text="원본 종류", style="FieldLabel.TLabel").pack(anchor="w", pady=(0, 5))
        self.category_box = ttk.Combobox(category_field, textvariable=self.category, state="readonly",
                                         values=("자동", "Word", "한글", "Excel", "PDF", "PowerPoint", "웹 문서"))
        self.category_box.pack(fill="x")
        self.category_box.bind("<<ComboboxSelected>>", self._update_category_options)

        pathbar = ttk.Frame(settings, style="CardInner.TFrame")
        pathbar.pack(fill="x", pady=(12, 0))
        ttk.Label(pathbar, text="결과 저장 위치", style="FieldLabel.TLabel").pack(side="left", padx=(0, 10))
        self.output_entry = ttk.Entry(pathbar, textvariable=self.output_directory)
        self.output_entry.pack(side="left", fill="x", expand=True)
        self.directory_button = ttk.Button(pathbar, text="폴더 선택", command=self._choose_directory)
        self.directory_button.pack(side="left", padx=(8, 0))

        body = ttk.Panedwindow(outer, orient="horizontal")
        body.pack(fill="both", expand=True, pady=(14, 10))
        left = ttk.Frame(body, style="Card.TFrame", padding=12, width=265)
        center = ttk.Frame(body, style="Card.TFrame", padding=12)
        right = ttk.Frame(body, style="Card.TFrame", padding=12, width=230)
        body.add(left, weight=1)
        body.add(center, weight=5)
        body.add(right, weight=1)

        list_header = ttk.Frame(left, style="CardInner.TFrame")
        list_header.pack(fill="x", pady=(0, 8))
        ttk.Label(list_header, text="입력 항목", style="SectionTitle.TLabel").pack(side="left")
        ttk.Label(list_header, textvariable=self.item_count, style="Muted.TLabel").pack(side="right")
        list_area = ttk.Frame(left, style="CardInner.TFrame")
        list_area.pack(fill="both", expand=True)
        self.item_list = tk.Listbox(
            list_area, activestyle="none", exportselection=False, relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground="#E2E8F0", highlightcolor="#93B4F4",
            background="#FFFFFF", foreground="#263247", selectbackground="#DBEAFE",
            selectforeground="#1D4ED8", font=("Segoe UI", 10),
        )
        list_scroll = ttk.Scrollbar(list_area, orient="vertical", command=self.item_list.yview)
        self.item_list.configure(yscrollcommand=list_scroll.set)
        self.item_list.pack(side="left", fill="both", expand=True)
        list_scroll.pack(side="right", fill="y")
        self.item_list.bind("<<ListboxSelect>>", self._selection_changed)
        row_actions = ttk.Frame(left, style="CardInner.TFrame")
        row_actions.pack(fill="x", pady=(8, 4))
        self.management_buttons: list[ttk.Button] = []
        for label, command in (("이름", self._rename_item), ("↑", lambda: self._move_item(-1)),
                               ("↓", lambda: self._move_item(1)), ("삭제", self._delete_item)):
            button = ttk.Button(row_actions, text=label, command=command, style="Quiet.TButton")
            button.pack(side="left", fill="x", expand=True, padx=2)
            self.management_buttons.append(button)
        ttk.Label(left, text="원본에서 복사한 내용이 여기에 쌓입니다.", style="Muted.TLabel",
                  wraplength=220, justify="left").pack(fill="x", pady=(4, 0))

        center_header = ttk.Frame(center, style="CardInner.TFrame")
        center_header.pack(fill="x", pady=(0, 8))
        ttk.Label(center_header, text="미리보기", style="SectionTitle.TLabel").pack(side="left")
        ttk.Label(center_header, text="보기 범위", style="Muted.TLabel").pack(side="right", padx=(8, 6))
        self.preview_mode_box = ttk.Combobox(
            center_header, textvariable=self.preview_mode, state="readonly", width=13,
            values=("전체 문서", "선택 항목"),
        )
        self.preview_mode_box.pack(side="right")
        self.tabs = ttk.Notebook(center)
        self.tabs.pack(fill="both", expand=True)
        render_tab = ttk.Frame(self.tabs, style="CardInner.TFrame")
        source_tab = ttk.Frame(self.tabs, style="CardInner.TFrame")
        table_tab = ttk.Frame(self.tabs, style="CardInner.TFrame")
        image_tab = ttk.Frame(self.tabs, style="CardInner.TFrame")
        self.tabs.add(render_tab, text="문서 보기")
        self.tabs.add(source_tab, text="Markdown")
        self.tabs.add(table_tab, text="표 미리보기")
        self.tabs.add(image_tab, text="이미지")
        self.rendered_preview = self._text_area(render_tab, wrap="word")
        self.markdown_source_preview = self._text_area(source_tab, wrap="none", monospace=True)
        self.markdown_source_preview.configure(state="disabled")
        self.table_preview = self._text_area(table_tab, wrap="none", monospace=True)
        self.table_preview.configure(state="disabled")
        ttk.Label(table_tab, text="표와 이미지는 선택한 항목 기준으로 표시됩니다.",
                  style="Muted.TLabel").pack(anchor="w", padx=8, pady=(0, 6))
        image_controls = ttk.Frame(image_tab, style="CardInner.TFrame", padding=8)
        image_controls.pack(fill="x")
        ttk.Label(image_controls, text="항목 이미지", style="FieldLabel.TLabel").pack(side="left")
        self.image_choice = tk.StringVar(value="")
        self.image_combo = ttk.Combobox(image_controls, textvariable=self.image_choice, state="readonly")
        self.image_combo.pack(side="left", fill="x", expand=True, padx=(10, 0))
        self.image_combo.bind("<<ComboboxSelected>>", lambda _event: self._render_selected_image())
        self.image_status = ttk.Label(image_tab, text="선택 항목에 이미지가 없습니다.",
                                      style="Muted.TLabel", anchor="w")
        self.image_status.pack(fill="x", padx=8, pady=(2, 6))
        self.image_display = ttk.Label(image_tab, anchor="center", background="#F8FAFC")
        self.image_display.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self._image_photo = None

        ttk.Label(right, text="문서 요약", style="SectionTitle.TLabel").pack(anchor="w", pady=(0, 10))
        self.validation_status_var = tk.StringVar(value="붙여넣기 전")
        self.validation_status_label = ttk.Label(right, textvariable=self.validation_status_var,
                                                 style="StatusIdle.TLabel", anchor="center")
        self.validation_status_label.pack(fill="x", pady=(0, 8))
        self.format_summary_var = tk.StringVar(value="원본 종류 —")
        ttk.Label(right, textvariable=self.format_summary_var, style="Muted.TLabel",
                  wraplength=190).pack(anchor="w", pady=(0, 10))
        metrics = ttk.Frame(right, style="CardInner.TFrame")
        metrics.pack(fill="x")
        metrics.columnconfigure(0, weight=1, uniform="metric")
        metrics.columnconfigure(1, weight=1, uniform="metric")
        self.text_count_var = tk.StringVar(value="0")
        self.table_count_var = tk.StringVar(value="0")
        self.cell_count_var = tk.StringVar(value="0")
        self.image_count_var = tk.StringVar(value="0")
        self._metric_tile(metrics, "텍스트", self.text_count_var, 0, 0)
        self._metric_tile(metrics, "표", self.table_count_var, 0, 1)
        self._metric_tile(metrics, "셀", self.cell_count_var, 1, 0)
        self._metric_tile(metrics, "이미지", self.image_count_var, 1, 1)
        ttk.Label(right, text="확인 사항", style="FieldLabel.TLabel").pack(anchor="w", pady=(8, 6))
        self.notice_summary_var = tk.StringVar(
            value="원본 문서를 복사한 뒤 붙여넣으면 변환 정보가 여기에 표시됩니다."
        )
        self.notice_summary = ttk.Label(right, textvariable=self.notice_summary_var,
                                        style="Muted.TLabel", wraplength=195, justify="left")
        self.notice_summary.pack(anchor="w", fill="x")

        advanced_header = ttk.Frame(outer, style="App.TFrame")
        advanced_header.pack(fill="x", pady=(0, 4))
        self.advanced_button = ttk.Button(advanced_header, text="고급 저장 옵션  ▾",
                                          command=self._toggle_advanced_options, style="Quiet.TButton")
        self.advanced_button.pack(side="left")
        self.advanced_options = ttk.Frame(outer, style="Card.TFrame", padding=(12, 9))
        advanced_content = ttk.Frame(self.advanced_options, style="CardInner.TFrame")
        advanced_content.pack(fill="x")
        self.header_checkbox = ttk.Checkbutton(
            advanced_content, text="Excel 첫 행을 표 머리글로 사용", variable=self.first_row_header
        )
        self.header_checkbox.pack(side="left", padx=(0, 16))
        self.section_checkbox = ttk.Checkbutton(
            advanced_content, text="항목을 sections 파일로도 저장", variable=self.split_sections
        )
        self.section_checkbox.pack(side="left", padx=(0, 8))
        self.section_mode_box = ttk.Combobox(
            advanced_content, textvariable=self.section_mode, state="disabled", width=15,
            values=("붙여넣은 항목", "Markdown 제목"),
        )
        self.section_mode_box.pack(side="left", padx=(0, 10))
        self.section_max_chars_label = ttk.Label(advanced_content, text="청크 목표 문자", style="Muted.TLabel")
        self.section_max_chars_label.pack(side="left", padx=(4, 6))
        self.section_max_chars_box = ttk.Spinbox(
            advanced_content, from_=0, to=1_000_000, increment=500,
            textvariable=self.section_max_chars, width=9,
        )
        self.section_max_chars_box.pack(side="left")
        self.section_checkbox.configure(command=self._toggle_section_options)

        buttons = ttk.Frame(outer, style="App.TFrame")
        buttons.pack(fill="x", pady=(4, 6))
        self.paste_button = ttk.Button(buttons, text="붙여넣기   Ctrl+V", command=self._paste,
                                       style="Primary.TButton")
        self.paste_button.pack(side="left")
        self.append_button = ttk.Button(buttons, text="선택 항목에 이어 붙이기", command=self._paste_append)
        self.append_button.pack(side="left", padx=(8, 4))
        self.undo_button = ttk.Button(buttons, text="실행 취소", command=self._undo, style="Quiet.TButton")
        self.undo_button.pack(side="left", padx=4)
        self.clear_button = ttk.Button(buttons, text="새 작업", command=self._clear, style="Quiet.TButton")
        self.clear_button.pack(side="right", padx=(8, 0))
        self.save_button = ttk.Button(buttons, text="변환 및 저장", command=self._save,
                                      style="Primary.TButton")
        self.save_button.pack(side="right")

        statusbar = ttk.Frame(outer, style="App.TFrame")
        statusbar.pack(fill="x")
        self.progress = ttk.Progressbar(statusbar, mode="indeterminate", length=130)
        self.progress.pack(side="left", padx=(0, 10))
        ttk.Label(statusbar, textvariable=self.status, style="Subtitle.TLabel", anchor="w").pack(
            side="left", fill="x", expand=True
        )
        self.cancel_button = ttk.Button(statusbar, text="취소", command=self._cancel_worker,
                                        state="disabled", style="Quiet.TButton")
        self.worker_widgets = [
            self.paste_button, self.append_button, self.undo_button, self.save_button, self.clear_button,
            self.load_session_button, self.save_session_button,
            self.document_name_entry, self.category_box, self.header_checkbox, self.advanced_button,
            self.output_entry, self.directory_button, self.section_checkbox, self.section_mode_box,
            # Tk ignores Listbox insert/selection_set while disabled; worker events refresh it.
            self.section_max_chars_label, self.section_max_chars_box,
            *self.management_buttons,
        ]

    @staticmethod
    def _metric_tile(parent: ttk.Frame, label: str, value: tk.StringVar, row: int, column: int) -> None:
        tile = ttk.Frame(parent, style="Metric.TFrame", padding=(10, 9))
        tile.grid(row=row, column=column, sticky="nsew", padx=(0, 5) if column == 0 else (5, 0),
                  pady=(0, 8))
        ttk.Label(tile, text=label, style="MetricLabel.TLabel").pack(anchor="w")
        ttk.Label(tile, textvariable=value, style="MetricValue.TLabel").pack(anchor="w", pady=(2, 0))

    @staticmethod
    def _text_area(parent: tk.Widget, *, wrap: str = "none", monospace: bool = False) -> tk.Text:
        frame = ttk.Frame(parent, style="CardInner.TFrame", padding=1)
        frame.pack(fill="both", expand=True)
        font = ("Consolas", 9) if monospace else ("Segoe UI", 10)
        view = tk.Text(frame, wrap=wrap, undo=False, font=font, padx=14, pady=12,
                       background="#FFFFFF", foreground="#263247", borderwidth=0,
                       highlightthickness=0, insertbackground="#1D4ED8", selectbackground="#DBEAFE",
                       selectforeground="#172033", spacing1=2, spacing3=2)
        ybar = ttk.Scrollbar(frame, orient="vertical", command=view.yview)
        view.configure(yscrollcommand=ybar.set)
        view.pack(side="left", fill="both", expand=True)
        ybar.pack(side="right", fill="y")
        if wrap == "none":
            xbar = ttk.Scrollbar(parent, orient="horizontal", command=view.xview)
            view.configure(xscrollcommand=xbar.set)
            xbar.pack(fill="x")
        return view
    def _paste_key(self, _event: tk.Event) -> str | None:
        if self.busy:
            return "break"
        if isinstance(_event.widget, (tk.Entry, ttk.Entry, ttk.Combobox)):
            return None
        if isinstance(_event.widget, tk.Text) and str(_event.widget.cget("state")) != "disabled":
            return None
        self._paste()
        return "break"

    def _undo_key(self, _event: tk.Event) -> str | None:
        if self.busy:
            return "break"
        if isinstance(_event.widget, (tk.Entry, ttk.Entry, ttk.Combobox)):
            return None
        if isinstance(_event.widget, tk.Text) and str(_event.widget.cget("state")) != "disabled":
            return None
        self._undo()
        return "break"

    def _next_title(self, category: str) -> str:
        titles = {"Excel": "시트", "PDF": "페이지", "PowerPoint": "슬라이드", "Word": "붙여넣기", "HWP": "붙여넣기", "Web": "붙여넣기", "Auto": "붙여넣기"}
        label = titles.get(category, "붙여넣기")
        existing = {item.title for item in self.items}
        count = sum(item.category == category for item in self.items) + 1
        while f"{label} {count}" in existing:
            count += 1
        return f"{label} {count}"

    def _selected_category(self) -> str:
        return {"자동": "Auto", "Word": "Word", "한글": "HWP", "Excel": "Excel",
                "PDF": "PDF", "PowerPoint": "PowerPoint", "웹 문서": "Web"}.get(self.category.get(), "Auto")

    def _start_worker(self, label: str, function, *, cancellable: bool = True) -> None:
        if self.busy:
            return
        self.busy = True
        cancel_event = threading.Event()
        self.cancel_event = cancel_event
        self.status.set(label)
        self.progress.start(12)
        self._saved_widget_states = []
        for control in self.worker_widgets:
            self._saved_widget_states.append((control, str(control.cget("state"))))
            control.configure(state="disabled")
        self.cancel_button.configure(state="normal" if cancellable else "disabled")
        if cancellable:
            self.cancel_button.pack(side="right", padx=(8, 0))
        else:
            self.cancel_button.pack_forget()

        def run() -> None:
            try:
                function(cancel_event)
            except OperationCancelled:
                self.events.put(("cancelled", None))
            except Exception as exc:  # Keep exceptions visible to the UI without writing document data to logs.
                self.logger.error("Background conversion task failed (%s).\n%s",
                                  type(exc).__name__, "".join(traceback.format_tb(exc.__traceback__)))
                self.events.put(("error", str(exc)))
            finally:
                self.events.put(("done", None))

        threading.Thread(target=run, name="UniversalMDConverterWorker", daemon=True).start()

    def _paste(self) -> None:
        self._paste_to_item(append_to_selected=False)

    def _paste_append(self) -> None:
        if self._selected_index() is None:
            messagebox.showinfo(APP_NAME, "이어 붙일 항목을 먼저 선택하세요.")
            return
        self._paste_to_item(append_to_selected=True)

    def _paste_to_item(self, *, append_to_selected: bool) -> None:
        selected = self._selected_index()
        target_id = self.items[selected].item_id if append_to_selected and selected is not None else None
        category = self.items[selected].category if append_to_selected and selected is not None else self._selected_category()
        first_header = self.first_row_header.get()
        title = self.items[selected].title if append_to_selected and selected is not None else self._next_title(category)

        def work(cancel_event: threading.Event) -> None:
            snapshot = read_clipboard_snapshot(cancel_event=cancel_event)
            output = convert_snapshot(snapshot, category=category, first_row_is_header=first_header,
                                      image_store=self.image_store, cancel_event=cancel_event)
            item = create_paste_item(output, title=title, category=category)
            item.formats = snapshot.formats
            self.events.put(("append", (target_id, item)) if target_id else ("paste", item))

        self._start_worker("클립보드 내용을 읽고 변환하고 있습니다…", work)

    @staticmethod
    def _append_item(existing: PasteItem, addition: PasteItem) -> None:
        old_rows = int(existing.stats.get("rows", sum(len(table) for table in existing.table_rows)))
        old_columns = int(existing.stats.get("columns", max((len(row) for table in existing.table_rows for row in table), default=0)))
        new_rows = int(addition.stats.get("rows", sum(len(table) for table in addition.table_rows)))
        new_columns = int(addition.stats.get("columns", max((len(row) for table in addition.table_rows for row in table), default=0)))
        if existing.markdown and addition.markdown:
            existing.markdown += "\n\n" + addition.markdown
        elif addition.markdown:
            existing.markdown = addition.markdown
        if existing.source_text and addition.source_text:
            existing.source_text += "\n" + addition.source_text
        elif addition.source_text:
            existing.source_text = addition.source_text
        existing.table_rows.extend(addition.table_rows)
        existing.stats["table_shapes"] = [
            {"rows": len(table), "columns": max((len(row) for row in table), default=0)}
            for table in existing.table_rows
        ]
        existing.warnings = list(dict.fromkeys(existing.warnings + addition.warnings))
        existing.image_assets = list({asset.sha256: asset for asset in existing.image_assets + addition.image_assets}.values())
        formats = {(fmt.format_id, fmt.name): fmt for fmt in existing.formats + addition.formats}
        existing.formats = list(formats.values())
        if existing.source_format != addition.source_format:
            existing.source_format = "혼합 클립보드 형식"
        if old_rows or new_rows:
            existing.stats["rows"] = old_rows + new_rows
            existing.stats["columns"] = max(old_columns, new_columns)
        existing.stats["table_count"] = len(existing.table_rows)
        existing.stats["table_cells"] = sum(len(row) for table in existing.table_rows for row in table)
        existing.stats["image_count"] = len(existing.image_assets)
        image_hashes = "\0".join(asset.sha256 for asset in existing.image_assets)
        existing.fingerprint = hashlib.sha256((existing.source_format + "\0" + existing.source_text + "\0" + existing.markdown + "\0" + image_hashes).encode("utf-8")).hexdigest()

    def _save(self) -> None:
        if not self.items:
            messagebox.showinfo(APP_NAME, "저장하기 전에 항목을 하나 이상 붙여넣으세요.")
            return
        parent = self.output_directory.get().strip()
        if not parent:
            self._choose_directory()
            parent = self.output_directory.get().strip()
            if not parent:
                return
        document = self.document_name.get().strip() or "문서"
        safe = safe_filename(document)
        target_md = Path(parent) / safe / f"{safe}.md"
        overwrite = False
        if target_md.exists():
            overwrite = messagebox.askyesno(APP_NAME, f"{target_md}\n\nMarkdown 파일이 이미 있습니다. 교체할까요?")
            if not overwrite:
                return
        items = copy.deepcopy(self.items)
        split_sections = self.split_sections.get()
        section_mode = self.section_mode.get()
        section_max_chars = (
            self._read_section_max_chars()
            if split_sections and section_mode == "Markdown 제목"
            else 0
        )
        if section_max_chars is None:
            return

        def work(cancel_event: threading.Event) -> None:
            markdown = assemble_markdown(document, items, cancel_event=cancel_event)
            section_documents = build_section_documents(
                items, mode=section_mode, max_chars=section_max_chars,
                document_name=document, cancel_event=cancel_event
            ) if split_sections else None
            section_files = [name for name, _ in section_documents] if section_documents is not None else None
            _, report = build_report(document, items, section_files=section_files, cancel_event=cancel_event)
            assets = {asset.sha256: asset for item in items for asset in item.image_assets}
            check_cancelled(cancel_event)
            commit_ack = threading.Event()
            self.events.put(("commit", commit_ack))
            commit_ack.wait()
            check_cancelled(cancel_event)
            result = save_project(parent, document, markdown, report, assets.values(),
                                  overwrite=overwrite, section_documents=section_documents)
            self.events.put(("saved", str(result)))

        self._start_worker("UTF-8 Markdown, 변환 보고서, 이미지를 저장하고 있습니다…", work)

    def _save_session(self) -> None:
        selected = filedialog.asksaveasfilename(
            parent=self.root,
            title="작업 세션 저장",
            defaultextension=".umdc",
            filetypes=(("Universal MD Converter 세션", "*.umdc"), ("모든 파일", "*.*")),
        )
        if not selected:
            return
        path = Path(selected)
        if path.exists() and not messagebox.askyesno(APP_NAME, f"{path}\n\n작업 세션 파일을 교체할까요?", parent=self.root):
            return
        items = copy.deepcopy(self.items)
        section_max_chars = self._read_section_max_chars()
        if section_max_chars is None:
            return
        settings = {
            "document_name": self.document_name.get(),
            "category": self.category.get(),
            "output_directory": self.output_directory.get(),
            "first_row_is_header": self.first_row_header.get(),
            "split_sections": self.split_sections.get(),
            "section_mode": self.section_mode.get(),
            "section_max_chars": section_max_chars,
        }

        def work(_cancel_event: threading.Event) -> None:
            result = save_session(selected, items=items, **settings)
            self.events.put(("session-saved", str(result)))

        self._start_worker("작업 항목과 확보한 이미지를 로컬 세션 파일에 저장하고 있습니다…",
                           work, cancellable=False)

    def _load_session(self) -> None:
        selected = filedialog.askopenfilename(
            parent=self.root,
            title="작업 세션 열기",
            filetypes=(("Universal MD Converter 세션", "*.umdc"), ("모든 파일", "*.*")),
        )
        if not selected:
            return
        if self.items and not messagebox.askyesno(
            APP_NAME,
            "현재 붙여넣기 목록을 불러온 세션으로 교체할까요? 저장하지 않은 목록은 복구할 수 없습니다.",
            parent=self.root,
        ):
            return

        def work(_cancel_event: threading.Event) -> None:
            state = load_session(selected)
            self.events.put(("session-loaded", state))

        self._start_worker("로컬 작업 세션을 읽고 항목을 복원하고 있습니다…",
                           work, cancellable=False)

    def _cancel_worker(self) -> None:
        if self.cancel_event is not None and not self.cancel_event.is_set():
            self.cancel_event.set()
            self.cancel_button.configure(state="disabled")
            self.status.set("취소 요청을 처리하고 있습니다…")

    def _on_close(self) -> None:
        if self.busy:
            self.close_when_done = True
            if str(self.cancel_button.cget("state")) == "normal":
                self._cancel_worker()
                self.status.set("취소 후 작업이 정리되면 프로그램을 닫습니다…")
            else:
                self.status.set("출력 파일 저장이 끝나면 프로그램을 닫습니다…")
            return
        if self.items and not messagebox.askyesno(
            APP_NAME,
            "프로그램을 닫으면 현재 붙여넣기 목록은 다음 실행에서 자동 복구되지 않습니다. 필요한 경우 작업 세션을 먼저 저장하세요. 닫을까요?",
            parent=self.root,
        ):
            return
        self.root.destroy()

    def _choose_directory(self) -> None:
        chosen = filedialog.askdirectory(title="출력 프로젝트를 저장할 상위 폴더 선택")
        if chosen:
            self.output_directory.set(chosen)

    def _toggle_section_options(self) -> None:
        enabled = self.split_sections.get()
        self.section_mode_box.configure(state="readonly" if enabled else "disabled")
        size_enabled = enabled and self.section_mode.get() == "Markdown 제목"
        self.section_max_chars_box.configure(state="normal" if size_enabled else "disabled")
        self.section_max_chars_label.configure(state="normal" if size_enabled else "disabled")

    def _toggle_advanced_options(self) -> None:
        self.advanced_options_open = not self.advanced_options_open
        if self.advanced_options_open:
            self.advanced_options.pack(fill="x", pady=(0, 6), before=self.paste_button.master)
            self.advanced_button.configure(text="고급 저장 옵션  ▴")
        else:
            self.advanced_options.pack_forget()
            self.advanced_button.configure(text="고급 저장 옵션  ▾")

    def _update_category_options(self, _event: tk.Event | None = None) -> None:
        if self.category.get() in ("자동", "Excel"):
            self.header_checkbox.configure(state="normal")
        else:
            self.header_checkbox.configure(state="disabled")

    def _read_section_max_chars(self) -> int | None:
        try:
            value = int(self.section_max_chars.get().strip() or "0")
        except ValueError:
            messagebox.showerror(APP_NAME, "청크 목표 문자는 0 이상의 정수로 입력하세요.", parent=self.root)
            return None
        if not 0 <= value <= 1_000_000:
            messagebox.showerror(APP_NAME, "청크 목표 문자는 0에서 1,000,000 사이로 입력하세요.", parent=self.root)
            return None
        return value

    def _selected_index(self) -> int | None:
        selection = self.item_list.curselection()
        return int(selection[0]) if selection else None

    def _push_undo(self) -> None:
        self.undo_stack.append(copy.deepcopy(self.items))
        self.undo_stack = self.undo_stack[-20:]

    def _rename_item(self) -> None:
        index = self._selected_index()
        if index is None:
            return
        title = simpledialog.askstring("항목 이름 변경", "새 이름:", initialvalue=self.items[index].title, parent=self.root)
        if title is None or not title.strip():
            return
        self._push_undo()
        self.items[index].title = title.strip()
        self._refresh()
        self.item_list.selection_set(index)

    def _move_item(self, offset: int) -> None:
        index = self._selected_index()
        target = (index + offset) if index is not None else -1
        if index is None or target < 0 or target >= len(self.items):
            return
        self._push_undo()
        self.items[index], self.items[target] = self.items[target], self.items[index]
        self._refresh()
        self.item_list.selection_set(target)

    def _delete_item(self) -> None:
        index = self._selected_index()
        if index is None:
            return
        self._push_undo()
        del self.items[index]
        self._refresh()

    def _undo(self) -> None:
        if not self.undo_stack:
            self.status.set("취소할 변경 사항이 없습니다.")
            return
        self.items = self.undo_stack.pop()
        self._refresh()
        self.status.set("이전 항목 목록을 복원했습니다.")

    def _clear(self) -> None:
        if not self.items:
            return
        if not messagebox.askyesno(APP_NAME, "이 프로젝트의 붙여넣은 항목을 모두 지울까요?"):
            return
        self._push_undo()
        self.items.clear()
        self._refresh()

    def _selection_changed(self, _event: tk.Event | None = None) -> None:
        index = self._selected_index()
        if index is None:
            self._set_text(self.markdown_source_preview, "선택 항목이 없습니다.")
            self._set_text(self.table_preview, "선택 항목이 없습니다.")
            self._clear_image_preview()
            self._set_summary()
            self._refresh_preview()
            return
        item = self.items[index]
        self._set_text(self.markdown_source_preview, item.markdown)
        self._set_text(self.table_preview, format_table_preview(item.table_rows))
        self._refresh_image_choices(item)
        self._set_summary(item)
        self._refresh_preview()

    @staticmethod
    def _set_text(widget: tk.Text, value: str) -> None:
        previous_state = str(widget.cget("state"))
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        if previous_state == "disabled":
            widget.configure(state="disabled")

    def _set_summary(self, item: PasteItem | None = None) -> None:
        if item is None:
            self.validation_status_var.set("붙여넣기 전")
            self.validation_status_label.configure(style="StatusIdle.TLabel")
            self.format_summary_var.set("원본 종류 —")
            self.text_count_var.set("0")
            self.table_count_var.set("0")
            self.cell_count_var.set("0")
            self.image_count_var.set("0")
            self.notice_summary_var.set("원본 문서를 복사한 뒤 Ctrl+V를 눌러 항목을 추가하세요.")
            return
        validation = validate_item(item)
        status = str(validation["status"])
        labels = {
            "PASS": ("검증 통과", "StatusPass.TLabel"),
            "WARNING": ("확인 필요", "StatusWarning.TLabel"),
            "FAIL": ("누락 확인", "StatusFail.TLabel"),
        }
        label, style = labels.get(status, ("검증 대기", "StatusIdle.TLabel"))
        self.validation_status_var.set(label)
        self.validation_status_label.configure(style=style)
        category_names = {
            "Auto": "자동 인식", "Word": "Word", "HWP": "한글",
            "Excel": "Excel", "PDF": "PDF", "PowerPoint": "PowerPoint", "Web": "웹 문서",
        }
        self.format_summary_var.set(f"원본 종류  {category_names.get(item.category, item.category)}")
        self.text_count_var.set(f"{len(item.source_text):,}")
        self.table_count_var.set(f"{len(item.table_rows):,}")
        self.cell_count_var.set(f"{int(validation['table_cells']):,}")
        self.image_count_var.set(f"{len(item.image_assets):,}")
        if status == "FAIL":
            notice = "일부 내용이나 이미지 연결을 확인해야 합니다. 저장된 변환 보고서에서 항목별 결과를 확인하세요."
        elif item.warnings:
            notice = "\n".join(f"• {warning}" for warning in item.warnings[:3])
            if len(item.warnings) > 3:
                notice += f"\n외 {len(item.warnings) - 3}건"
        elif status == "WARNING":
            notice = "복사 데이터의 일부 구조는 자동으로 완전히 검증할 수 없습니다. 결과 보고서도 확인하세요."
        else:
            notice = "확인할 내용이 없습니다."
        self.notice_summary_var.set(notice)

    def _clear_image_preview(self) -> None:
        self.image_combo.configure(values=(), state="disabled")
        self.image_choice.set("")
        self.image_status.configure(text="선택 항목에 이미지가 없습니다.")
        self.image_display.configure(image="")
        self._image_photo = None

    def _refresh_image_choices(self, item: PasteItem) -> None:
        assets = item.image_assets
        if not assets:
            self._clear_image_preview()
            return
        names = [asset.filename for asset in assets]
        self.image_combo.configure(values=names, state="readonly")
        self.image_choice.set(names[0])
        self._render_selected_image()

    def _render_selected_image(self) -> None:
        index = self._selected_index()
        if index is None:
            self._clear_image_preview()
            return
        item = self.items[index]
        asset = next((entry for entry in item.image_assets if entry.filename == self.image_choice.get()), None)
        if asset is None:
            self._clear_image_preview()
            return
        extension = Path(asset.filename).suffix.lstrip(".").upper() or asset.mime_type
        size_kb = len(asset.data) / 1024
        self.image_status.configure(text=f"{asset.filename}  ·  {extension}  ·  {size_kb:,.1f} KB")
        thumbnail, warning = make_thumbnail(asset.data)
        if warning:
            self._image_photo = None
            self.image_display.configure(image="")
            self.image_status.configure(text=f"{self.image_status.cget('text')} · {warning}")
            return
        from PIL import ImageTk
        try:
            self._image_photo = ImageTk.PhotoImage(thumbnail, master=self.root)
            self.image_display.configure(image=self._image_photo)
        except tk.TclError:
            self._image_photo = None
            self.image_display.configure(image="")
            self.image_status.configure(text=f"{self.image_status.cget('text')} · Tk에서 이미지를 표시할 수 없습니다.")

    def _refresh(self) -> None:
        selected = self._selected_index()
        self.item_list.delete(0, "end")
        self.item_count.set(f"{len(self.items):,}개")
        for index, item in enumerate(self.items, 1):
            counts = ""
            if item.stats.get("rows") is not None:
                counts = f" — {item.stats['rows']}×{item.stats.get('columns', 0)}"
            elif item.table_rows:
                rows = sum(len(table) for table in item.table_rows)
                cols = max((len(row) for table in item.table_rows for row in table), default=0)
                counts = f" — {rows}×{cols}"
            self.item_list.insert("end", f"{index}. {item.title}{counts}")
        if self.items:
            selected = min(selected if selected is not None else len(self.items) - 1, len(self.items) - 1)
            self.item_list.selection_set(selected)
            self._selection_changed()
        else:
            self._set_text(self.markdown_source_preview, "Markdown 소스가 여기에 표시됩니다.")
            self._set_text(self.table_preview, "선택 항목이 없습니다.")
            self._clear_image_preview()
            self._set_summary()
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        if not hasattr(self, "rendered_preview"):
            return
        if self.preview_mode.get() == "선택 항목":
            selected = self._selected_index()
            markdown = self.items[selected].markdown if selected is not None else ""
        else:
            markdown = assemble_markdown(self.document_name.get(), self.items) if self.items else ""
        if not markdown:
            self._set_text(self.markdown_source_preview, "Markdown 소스가 여기에 표시됩니다.")
            self._set_text(
                self.rendered_preview,
                "원본 문서에서 Ctrl+C를 누른 뒤, 붙여넣기 버튼이나 Ctrl+V로 내용을 추가하세요.",
            )
            self.rendered_preview.configure(state="disabled")
            return
        preview_limit = 500_000
        preview = markdown
        if len(preview) > preview_limit:
            preview = preview[:preview_limit] + f"\n\n… 미리보기에서 {len(markdown) - preview_limit:,}자 생략"
        self._set_text(self.markdown_source_preview, preview)
        render_markdown_preview(self.rendered_preview, preview)

    def _poll_events(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "paste":
                    item = payload
                    assert isinstance(item, PasteItem)
                    duplicate = next((existing for existing in self.items if existing.fingerprint == item.fingerprint), None)
                    if duplicate:
                        add_duplicate = messagebox.askyesno(APP_NAME, f"{duplicate.title} 항목과 같은 내용입니다. 중복 항목으로 추가할까요?")
                        if not add_duplicate:
                            self.status.set("중복 붙여넣기를 건너뛰고 기존 항목을 유지했습니다.")
                            continue
                        item.warnings.append(f"{duplicate.title} 항목과 같은 내용을 다시 붙여넣었습니다.")
                    self._push_undo()
                    self.items.append(item)
                    self._refresh()
                    self.status.set(f"{item.title} 항목을 추가했습니다.")
                elif kind == "append":
                    target_id, addition = payload
                    target = next((entry for entry in self.items if entry.item_id == target_id), None)
                    if not isinstance(addition, PasteItem):
                        continue
                    if target is None:
                        addition.warnings.append("이어 붙일 대상 항목이 작업 중 삭제되어 새 항목으로 추가했습니다.")
                        self._push_undo()
                        self.items.append(addition)
                        self._refresh()
                        self.status.set(f"대상 항목이 없어 {addition.title}을 새 항목으로 추가했습니다.")
                        continue
                    if target.fingerprint == addition.fingerprint:
                        if not messagebox.askyesno(APP_NAME, "선택 항목과 같은 내용입니다. 같은 데이터를 이어 붙일까요?"):
                            self.status.set("중복 이어 붙이기를 취소했습니다.")
                            continue
                        addition.warnings.append("선택 항목과 같은 내용이 다시 이어 붙여졌습니다.")
                    self._push_undo()
                    self._append_item(target, addition)
                    self._refresh()
                    self.status.set(f"{target.title} 항목에 내용을 이어 붙였습니다.")
                elif kind == "saved":
                    self.status.set(f"프로젝트를 저장했습니다: {payload}")
                    messagebox.showinfo(APP_NAME, f"Markdown, 변환 보고서, 확보한 이미지를 저장했습니다.\n{payload}")
                elif kind == "session-saved":
                    self.status.set(f"작업 세션을 저장했습니다: {payload}")
                    messagebox.showinfo(APP_NAME, f"작업 목록을 로컬 세션 파일에 저장했습니다.\n{payload}")
                elif kind == "session-loaded":
                    state = payload
                    if not isinstance(state, SessionState):
                        continue
                    self.items = state.items
                    self.undo_stack.clear()
                    self.document_name.set(state.document_name)
                    self.category.set(state.category)
                    self._update_category_options()
                    self.output_directory.set(state.output_directory)
                    self.first_row_header.set(state.first_row_is_header)
                    self.split_sections.set(state.split_sections)
                    self.section_mode.set(state.section_mode)
                    self.section_max_chars.set(str(state.section_max_chars))
                    self._toggle_section_options()
                    assets = {asset.sha256: asset for item in state.items for asset in item.image_assets}
                    self.image_store = ImageStore()
                    self.image_store.seed(assets.values())
                    self._refresh()
                    self.status.set(f"작업 세션에서 항목 {len(self.items)}개를 복원했습니다.")
                elif kind == "commit":
                    self.cancel_button.configure(state="disabled")
                    self.status.set("출력 파일을 안전하게 기록하고 있습니다…")
                    if isinstance(payload, threading.Event):
                        payload.set()
                elif kind == "cancelled":
                    self.status.set("작업을 취소했습니다. 저장 커밋은 시작되지 않았습니다.")
                elif kind == "error":
                    self.status.set("작업을 완료하지 못했습니다.")
                    messagebox.showerror(APP_NAME, str(payload))
                elif kind == "done":
                    self.busy = False
                    self.cancel_event = None
                    self.progress.stop()
                    for control, previous_state in self._saved_widget_states:
                        control.configure(state=previous_state)
                    self._saved_widget_states = []
                    self._toggle_section_options()
                    self.cancel_button.configure(state="disabled")
                    self.cancel_button.pack_forget()
                    if self.close_when_done:
                        self.root.destroy()
                        return
        except queue.Empty:
            pass
        self.root.after(100, self._poll_events)


def run() -> None:
    root = tk.Tk()
    MainWindow(root)
    root.mainloop()
