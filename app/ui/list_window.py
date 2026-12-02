# -*- coding: utf-8 -*-
# Python Script by Ji Hun Park
# last Update date : 2026-11-26
# JUN_Memo - 노트 목록 창
"""
윈도우 스티커 메모의 "노트 목록" 과 같은 창: [+] 새 노트 · Pin · [...] · 검색 · 범위 필터 · 노트 카드.
카드를 클릭하면 그 노트가 스티커 창으로 열린다(이미 열려 있으면 앞으로). 우클릭 = Open · Color · Shared · Delete.

v01.01
- 창 색을 고른다(노트와 같은 7색 + 사용자 색). 창의 **모든** 부분(배경 · 글자 · 검색칸 · 버튼)을 그 팔레트로 직접 칠한다 -
  윈도우 다크 모드에서 Qt 가 흰 글자를 주는데 배경만 밝게 칠해 글자가 안 보이던 것.
- Pin = 늘 맨 위. 범위 필터 All / Shared / This PC, 카드마다 범위 표시.
- [...] 에 Reload shared notes · Add to Start Menu · Pin to Taskbar (0110_JUN_Video_Tool 과 같은 셸 통합).

v01.14 동기화 알림 (A000080 JUN_Library 와 같은 방식)
- 원격에 새 커밋이 있으면 `Pull Shared ●`(파란 테두리) + 알림 막대 `Pull now`.
- 안 올린 공유 노트가 있으면 `Push Shared ●`(주황 테두리), 10분 넘게 남으면(시작 때 남아 있던 것은 바로) 알림 막대 `Push now`.
- `Later` = 감춤(받을 것이 더 늘거나 안 올린 것이 다 올라간 뒤 새로 생기면 다시). 줄인 창은 애니메이션 오른쪽 위 점.

모든 UI 문자열은 영어 (한국어는 주석만).
"""

import time

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QFont, QFontMetrics
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QColorDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QRadioButton, QSizePolicy,
                               QStackedWidget, QToolButton, QVBoxLayout, QWidget, QWidgetAction)

from app.config.version import VERSION
from app.core import store as st
from app.ui.memo_anim import MemoAnim
from app.ui.pack_anim import PackAnim

#: Shrink 애니메이션 (v01.16) - (list_view 값, 메뉴 라벨, 툴팁). 첫 항목이 기본.
SHRINK_ANIMS = (
    ("cork", "Corkboard (Skyline Packing)",
     "Sticky notes packed onto a corkboard by the skyline bin-packing algorithm - a saved or new note drops in and lights up."),
    ("note", "Sticky Note",
     "The classic sticky note animation."),
)

SHRINK_WIDTH = 272          # A00220 · A00240 · A00370 과 같은 줄인 크기
SHRINK_HEIGHT = 155

PIN_ON = "#FFB3B3"
SCOPE_ALL = "all"
SCOPE_LABEL = {st.SCOPE_SHARED: "Shared", st.SCOPE_LOCAL: "This PC"}

PULL_COLOR = "#1A73E8"      # v01.14 받을 것 (Shared 와 같은 파랑)
PUSH_COLOR = "#E8710A"      # v01.14 올릴 것 (주황)
PUSH_REMIND_SEC = 10 * 60   # 안 올린 공유 노트가 이만큼 지나면 Push 알림 (치는 동안 매번 띄우지 않게)
STARTUP_SEC = 30.0          # 시작 직후 발견한 안 올린 노트 = 지난번에 남긴 것 → 바로 알림


def when(ts, now=None):
    """고친 시각 - 오늘이면 시:분, 올해면 월 일, 그 밖은 연-월-일."""
    now = now or time.time()
    t, n = time.localtime(ts), time.localtime(now)
    if t.tm_year == n.tm_year and t.tm_yday == n.tm_yday:
        return time.strftime("%H:%M", t)
    if t.tm_year == n.tm_year:
        return time.strftime("%b %d", t)
    return time.strftime("%Y-%m-%d", t)


class _Card(QFrame):
    """목록의 노트 하나 - 위쪽 색 띠 + 범위 표시 + 앞부분 3줄 + 오른쪽 위 시각. zoom = 목록 글자 배율(v01.05)."""

    def __init__(self, note, parent=None, zoom=1.0):
        super().__init__(parent)
        pal = st.palette(note["color"])
        self.setObjectName("card")
        self.setAttribute(Qt.WA_StyledBackground, True)
        scope_color = st.SCOPE_COLORS[note["scope"]]
        # v01.07 카드 왼쪽 띠 + 배지 = 범위 색 (Shared 파랑 / This PC 초록) - 목록을 훑어볼 때 바로 구분된다
        self.setStyleSheet(
            "#card {{ background: {body}; border-top: 5px solid {header}; border-left: 5px solid {scope}; "
            "border-radius: 2px; }}"
            "QLabel {{ color: {text}; background: transparent; }}"
            "#scopeTag {{ background: {scope}; color: #FFFFFF; border: none; border-radius: 3px; padding: 0 5px; "
            "font-weight: bold; }}".format(scope=scope_color, **pal))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 8)
        lay.setSpacing(2)
        top = QHBoxLayout()
        self.lbl_scope = QLabel(st.SCOPE_TEXT[note["scope"]])
        self.lbl_scope.setObjectName("scopeTag")
        self.lbl_scope.setToolTip("Shared: kept in the GitHub repository (shared/notes).\n"
                                  "This PC: kept only on this computer.")
        f = self.lbl_scope.font()
        f.setPointSizeF(7 * zoom)
        self.lbl_scope.setFont(f)
        # v01.09 배지 높이를 글꼴로 고정 - 안 그러면 같은 줄의 시각(📌 이모지 등) 높이만큼 늘어나 카드마다 달랐다
        self.lbl_scope.setFixedHeight(QFontMetrics(f).height() + 4)
        top.addWidget(self.lbl_scope, 0, Qt.AlignVCenter)
        # v01.09 제목 - 범위 배지 옆 (없으면 비운다). 좁으면 잘리고 시각은 늘 보인다
        title = note.get("title", "")
        # v01.10 부모(self)를 꼭 준다 - 부모 없이 setVisible(True) 하면 잠깐 독립 창으로 떴다 사라졌다(글 칠 때마다 목록을 다시 그려 반복)
        self.lbl_title = QLabel(title if len(title) <= 60 else title[:59] + "…", self)
        self.lbl_title.setObjectName("cardTitle")
        self.lbl_title.setToolTip(title)
        self.lbl_title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        f = QFont("Segoe UI")
        f.setPointSizeF(9 * zoom)
        f.setBold(True)
        self.lbl_title.setFont(f)
        if not title:
            self.lbl_title.hide()
        top.addSpacing(4)
        top.addWidget(self.lbl_title, 1, Qt.AlignVCenter)
        if not title:
            top.addStretch(1)
        self.lbl_time = QLabel(when(note["modified"]) + ("   📌" if note["pinned"] else ""))
        f = self.lbl_time.font()
        f.setPointSizeF(8 * zoom)
        self.lbl_time.setFont(f)
        top.addWidget(self.lbl_time)
        lay.addLayout(top)
        self.lbl_text = QLabel(st.preview(note["text"]) or "(empty note)")
        self.lbl_text.setWordWrap(True)
        tf = QFont("Segoe UI")
        tf.setPointSizeF(10 * zoom)                          # 정수로 잘리지 않게
        self.lbl_text.setFont(tf)
        lay.addWidget(self.lbl_text)


class ListWindow(QWidget):

    openRequested = Signal(str)
    newRequested = Signal(str)                  # 범위 (shared / local)
    deleteRequested = Signal(str)
    colorRequested = Signal(str, str)
    scopeRequested = Signal(str, str)           # 노트 id, 범위
    viewChanged = Signal()                      # 목록 창 색 · 핀 · 자리 (저장)
    reloadRequested = Signal()
    startMenuRequested = Signal()
    taskbarRequested = Signal()
    pushSharedRequested = Signal()              # v01.03 공유 노트만 GitHub 로
    pullSharedRequested = Signal()              # v01.13 다른 PC 가 올린 공유 노트 받기
    activated = Signal()                        # v01.14 창을 다시 봄 (원격 확인)
    checkRemoteToggled = Signal(bool)           # v01.14 GitHub 확인 켜기 / 끄기
    checkNowRequested = Signal()

    def __init__(self, store):
        super().__init__(None, Qt.Window)
        self.store = store
        self.scope_filter = SCOPE_ALL
        self.setWindowTitle("JUN Memo v{0}".format(VERSION))
        self.setObjectName("listWindow")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.resize(380, 540)              # v01.04 머리 줄에 Shrink · Pin(72 px 둘)이 들어가 조금 넓게
        self.pinned = False
        self.shrunk = False
        self._full_size = None
        self._shrink_switching = False   # v01.15 Shrink 전환 중      # 줄이기 전 크기 (되돌릴 때)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        row = QHBoxLayout()
        self.header_row = row
        # v01.04 Shrink 동안만 보이는 아이콘 애니메이션 (헤더 왼쪽, 클릭하면 펴기)
        # v01.16 Shrink 애니메이션 둘을 한 묶음(anim_stack)에 - 고른 것만 보이고 돈다. self.anim = 지금 고른 위젯.
        self.anims = {
            "cork": PackAnim(self, colors_fn=lambda: [n.get("color") for n in self.store.notes.values()]),
            "note": MemoAnim(self),
        }
        self.anim_stack = QStackedWidget(self)
        for key, _label, _tip in SHRINK_ANIMS:
            self.anim_stack.addWidget(self.anims[key])
            self.anims[key].clicked.connect(lambda: self.set_shrunk(False))
        kind = store.list_view.get("shrink_anim", SHRINK_ANIMS[0][0])
        self._anim_kind = kind if kind in self.anims else SHRINK_ANIMS[0][0]
        self.anim = self.anims[self._anim_kind]
        self.anim_stack.setCurrentWidget(self.anim)
        self.anim_stack.hide()
        row.addWidget(self.anim_stack)
        self.lbl_title = QLabel("Sticky Notes")
        tf = self.lbl_title.font()
        tf.setPointSize(14)
        tf.setBold(True)
        self.lbl_title.setFont(tf)
        row.addWidget(self.lbl_title)
        row.addStretch(1)
        self.btn_new = self._tool("+", "New note (Ctrl+N) - in the scope picked below (All = This PC)")
        self.btn_new.setShortcut("Ctrl+N")
        self.btn_new.clicked.connect(lambda: self.newRequested.emit(
            st.SCOPE_SHARED if self.scope_filter == st.SCOPE_SHARED else st.SCOPE_LOCAL))
        row.addWidget(self.btn_new)
        # v01.04 Shrink · Pin 은 작은 그리드에 - 평소엔 한 줄 [Shrink][Pin], 줄였을 땐 Pin 을 Shrunk 아래로 (A00220 과 같다)
        self.btn_shrink = self._tool("Shrink", "Shrink the notes list to a small animated icon "
                                               "(click Shrunk or the icon to open it again)")
        self.btn_shrink.setCheckable(True)
        self.btn_shrink.setObjectName("shrinkBtn")       # v01.05 켜져도 빨갛지 않게 (사용자) - 아래 스타일
        self.btn_shrink.setFixedSize(72, 28)
        self.btn_shrink.toggled.connect(lambda on: self.set_shrunk(on))
        self.btn_pin = self._tool("Pin", "Keep the notes list on top of other windows")
        self.btn_pin.setObjectName("pinBtn")
        self.btn_pin.setCheckable(True)
        self.btn_pin.setFixedSize(72, 28)
        self.btn_pin.toggled.connect(lambda on: self.set_pinned(on))
        self.button_grid = QGridLayout()
        self.button_grid.setContentsMargins(0, 0, 0, 0)
        self.button_grid.setSpacing(4)
        self.button_grid.addWidget(self.btn_shrink, 0, 0)
        self.button_grid.addWidget(self.btn_pin, 0, 1)
        row.addLayout(self.button_grid)
        row.setAlignment(self.button_grid, Qt.AlignTop)
        self.btn_menu = self._tool("…", "Color, shared notes, Start menu / taskbar")
        self.btn_menu.setPopupMode(QToolButton.InstantPopup)
        self.btn_menu.setMenu(self._build_menu())
        row.addWidget(self.btn_menu)
        root.addLayout(row)

        self.ipf_search = QLineEdit()
        self.ipf_search.setObjectName("search")
        self.ipf_search.setPlaceholderText("Search...")
        self.ipf_search.setClearButtonEnabled(True)
        self.ipf_search.setToolTip("Show the notes that contain every word typed here.")
        self.ipf_search.textChanged.connect(lambda *_: self.refresh())
        root.addWidget(self.ipf_search)

        scope_row = QHBoxLayout()
        self.scope_buttons = QButtonGroup(self)
        for label, value, tip in (("All", SCOPE_ALL, "Every note."),
                                  ("Shared", st.SCOPE_SHARED, "Notes kept in the GitHub repository (shared/notes) - "
                                                              "the same on every PC after git pull."),
                                  ("This PC", st.SCOPE_LOCAL, "Notes kept only on this computer.")):
            rb = QRadioButton(label)
            rb.setToolTip(tip)
            rb.setProperty("scope", value)
            rb.setChecked(value == SCOPE_ALL)
            self.scope_buttons.addButton(rb)
            scope_row.addWidget(rb)
        scope_row.addStretch(1)
        self.scope_buttons.buttonClicked.connect(self._on_scope_filter)
        root.addLayout(scope_row)

        self.list = QListWidget()
        self.list.setObjectName("notes")
        self.list.setSpacing(4)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        # v01.08 카드를 끌어 놓아 순서 바꾸기 - 놓은 뒤 순서를 저장소에 넘기고 카드를 다시 그린다
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        self.list.setDefaultDropAction(Qt.MoveAction)
        self.list.setDropIndicatorShown(True)
        self.list.model().rowsMoved.connect(lambda *_: QTimer.singleShot(0, self._on_reordered))
        self.list.setToolTip("Click a note to open it. Drag a note up or down to change the order.\n"
                             "Right-click: open, color, shared / this PC, delete.\n"
                             "Ctrl + mouse wheel: bigger / smaller text.")
        self.list.viewport().installEventFilter(self)            # v01.05 Ctrl + 휠 = 목록 글자 크기
        self.list.itemClicked.connect(self._on_clicked)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._on_menu)
        root.addWidget(self.list, 1)

        # v01.14 동기화 알림 막대 - Pull 할 것 / 오래된 안 올린 공유 노트
        self.notice = QFrame(self)
        self.notice.setObjectName("syncNotice")
        self.notice.setAttribute(Qt.WA_StyledBackground, True)
        nl = QHBoxLayout(self.notice)
        nl.setContentsMargins(8, 3, 4, 3)
        self.lbl_notice = QLabel()
        self.lbl_notice.setWordWrap(True)
        self.lbl_notice.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.btn_notice = QToolButton(self.notice)
        self.btn_notice.setObjectName("noticeAction")
        self.btn_notice.setCursor(Qt.PointingHandCursor)
        self.btn_notice.clicked.connect(self._notice_action)
        self.btn_notice_close = QToolButton(self.notice)
        self.btn_notice_close.setObjectName("noticeLater")
        self.btn_notice_close.setText("Later")
        self.btn_notice_close.setToolTip("Hide this notice until something new happens")
        self.btn_notice_close.setCursor(Qt.PointingHandCursor)
        self.btn_notice_close.clicked.connect(self._notice_dismiss)
        nl.addWidget(self.lbl_notice, 1)
        nl.addWidget(self.btn_notice)
        nl.addWidget(self.btn_notice_close)
        self.notice.hide()
        self.notice_kind = ""
        self.sync = {"behind": 0, "incoming": [], "app_files": [], "pending": [], "error": "", "checked": False}
        self._pull_text = ""
        self._push_text = ""
        self._dismiss_pull = 0                  # 이 수 이하로 behind 면 안 띄움 (Later 누른 때의 수)
        self._dismiss_push = False              # 안 올린 노트가 0 이 될 때까지 안 띄움
        self._pending_since = None
        self._born = time.monotonic()
        root.addWidget(self.notice)

        bottom = QHBoxLayout()
        self.lbl_count = QLabel("")
        self.lbl_count.setObjectName("count")
        bottom.addWidget(self.lbl_count, 1)
        # v01.13 Pull Shared - Push Shared 옆. 다른 PC 가 올린 공유 노트를 받아 목록 · 열린 노트에 반영 (커밋 · 푸시 없음)
        self.btn_pull = QToolButton(self)
        self.btn_pull.setObjectName("pullShared")
        self.btn_pull.setText("Pull Shared")
        self.btn_pull.setToolTip("Get the Shared notes another PC pushed to GitHub (git pull).\n"
                                 "Open notes are saved first; your unpushed edits are kept and merged.\n"
                                 "Nothing is committed or pushed.")
        self.btn_pull.setCursor(Qt.PointingHandCursor)
        self.btn_pull.clicked.connect(self.pullSharedRequested.emit)
        bottom.addWidget(self.btn_pull)
        # v01.03 Push Shared - 공유 노트(shared/notes)만 커밋해 GitHub 로 (이 PC 노트 · 다른 파일은 안 올라간다)
        self.btn_push = QToolButton(self)
        self.btn_push.setObjectName("pushShared")
        self.btn_push.setText("Push Shared")
        self.btn_push.setToolTip("Send the Shared notes to GitHub (only shared/notes - This PC notes stay here).\n"
                                 "If another PC pushed first, its shared notes are pulled in, then this pushes.")
        self.btn_push.setCursor(Qt.PointingHandCursor)
        self.btn_push.clicked.connect(self.pushSharedRequested.emit)
        bottom.addWidget(self.btn_push)
        root.addLayout(bottom)

        # Shrink 가 감추는 것들 (애니메이션 · Shrunk · Pin 만 남는다)
        self._shrink_hidden = [self.lbl_title, self.btn_new, self.btn_menu, self.ipf_search, self.list,
                               self.lbl_count, self.btn_pull, self.btn_push] + list(self.scope_buttons.buttons())

        view = store.list_view
        self.set_color(view.get("color") or st.DEFAULT_LIST_COLOR, emit=False)
        self.set_pinned(view.get("pinned", False), emit=False)
        geo = view.get("geometry")
        if geo:                                     # 바깥(테두리 포함) 위치 + 안쪽 크기 - geometry_list 와 같은 기준
            self.resize(max(geo[2], 260), max(geo[3], 300))
            self.move(geo[0], geo[1])
        self.refresh()

    # ---------------------------------------------------------------- 만들기
    def _tool(self, text, tip):
        b = QToolButton(self)
        b.setText(text)
        b.setToolTip(tip)
        b.setAutoRaise(True)
        b.setFixedHeight(30)
        b.setMinimumWidth(34)
        b.setCursor(Qt.PointingHandCursor)
        return b

    def _build_menu(self):
        menu = QMenu(self)
        holder = QWidget(menu)
        grid = QGridLayout(holder)
        grid.setContentsMargins(8, 6, 8, 6)
        grid.setSpacing(4)
        self.swatches = {}
        for i, (name, pal) in enumerate(st.COLORS.items()):
            b = QToolButton(holder)
            b.setFixedSize(30, 30)
            b.setToolTip("List color: " + name)
            b.setStyleSheet("QToolButton {{ background: {0}; border: 1px solid #00000033; }}"
                            "QToolButton:hover {{ border: 2px solid #00000088; }}".format(pal["header"]))
            b.clicked.connect(lambda _=False, n=name: (self.set_color(n), menu.close()))
            grid.addWidget(b, 0, i)
            self.swatches[name] = b
        act = QWidgetAction(menu)
        act.setDefaultWidget(holder)
        menu.addAction(act)
        self.act_custom = QAction("Custom list color...", menu)
        self.act_custom.triggered.connect(self.pick_custom_color)
        menu.addAction(self.act_custom)
        menu.addSeparator()
        # v01.05 목록 글자 크기
        self.act_larger = QAction("Larger text  (Ctrl + wheel)", menu)
        self.act_larger.triggered.connect(lambda: self.step_text_zoom(1))
        menu.addAction(self.act_larger)
        self.act_smaller = QAction("Smaller text", menu)
        self.act_smaller.triggered.connect(lambda: self.step_text_zoom(-1))
        menu.addAction(self.act_smaller)
        self.act_reset_zoom = QAction("Reset text size", menu)
        self.act_reset_zoom.triggered.connect(lambda: self.set_text_zoom(1.0))
        menu.addAction(self.act_reset_zoom)
        menu.addSeparator()
        self.act_reload = QAction("Reload shared notes", menu)
        self.act_reload.setToolTip("Read shared/notes again (after git pull).")
        self.act_reload.triggered.connect(self.reloadRequested.emit)
        menu.addAction(self.act_reload)
        # v01.14 GitHub 확인 (알림)
        self.act_check = QAction("Check GitHub for new shared notes every few minutes", menu)
        self.act_check.setCheckable(True)
        self.act_check.setChecked(bool(self.store.list_view.get("check_remote", True)))
        self.act_check.setToolTip("Shows a notice when another PC pushed notes (Pull) or when you have notes to push")
        self.act_check.toggled.connect(self.checkRemoteToggled.emit)
        menu.addAction(self.act_check)
        self.act_check_now = QAction("Check GitHub now", menu)
        self.act_check_now.triggered.connect(self.checkNowRequested.emit)
        menu.addAction(self.act_check_now)
        menu.addSeparator()
        self.act_start = QAction("Add to Start Menu", menu)
        self.act_start.triggered.connect(self.startMenuRequested.emit)
        menu.addAction(self.act_start)
        self.act_taskbar = QAction("Pin to Taskbar", menu)
        self.act_taskbar.triggered.connect(self.taskbarRequested.emit)
        menu.addAction(self.act_taskbar)
        # v01.16 Shrink 애니메이션 고르기 (list_view.shrink_anim)
        menu.addSeparator()
        anim_menu = menu.addMenu("Shrink Animation")
        anim_menu.setToolTipsVisible(True)
        self.anim_group = QActionGroup(self)
        self.anim_group.setExclusive(True)
        self.anim_actions = {}
        for key, label, tip in SHRINK_ANIMS:
            act = anim_menu.addAction(label)
            act.setCheckable(True)
            act.setToolTip(tip)
            act.setData(key)
            act.setChecked(key == self._anim_kind)
            self.anim_group.addAction(act)
            self.anim_actions[key] = act
        self.anim_group.triggered.connect(lambda act: self.set_shrink_anim(act.data()))
        return menu

    # ---------------------------------------------------------------- Shrink 애니메이션 (v01.16)
    def set_shrink_anim(self, kind, emit=True):
        """Shrink 애니메이션을 바꾼다 ('cork' / 'note'). 줄여 둔 중이면 바로 새 것으로."""
        if kind not in self.anims:
            return
        self.anim_actions[kind].setChecked(True)
        if kind == self._anim_kind:
            return
        self.anim.set_running(False)
        self._anim_kind = kind
        self.anim = self.anims[kind]
        self.anim_stack.setCurrentWidget(self.anim)
        if self.shrunk:
            self._start_anim()
        if emit:
            self.store.list_view["shrink_anim"] = kind
            self.viewChanged.emit()

    def _start_anim(self):
        if isinstance(self.anim, PackAnim):
            self.anim.reset()
            self.anim.advance(8.0)              # 판이 어느 정도 찬 모습으로 시작
        self.anim.set_running(True)

    def notes_saved(self, notes):
        """노트를 저장 · 새로 만든 순간 (controller.save_now) - 메모판에 그 색 노트가 빛나며 떨어진다."""
        if not (self.shrunk and isinstance(self.anim, PackAnim)):
            return
        for note in notes[:3]:
            self.anim.note_event(note.get("color") or st.DEFAULT_COLOR, note.get("scope") == st.SCOPE_SHARED)

    # ---------------------------------------------------------------- 색 · 핀
    def set_color(self, color, emit=True):
        """창 색. 모든 부분을 같은 팔레트로 칠한다 (다크 모드의 흰 글자가 밝은 배경에 묻히지 않게)."""
        pal = st.palette(color)
        self.color = color
        dark = pal["text"] == "#FFFFFF"
        field = "#4A4A4A" if dark else "#FFFFFF"
        ring = "#C8C8C8" if dark else "#7A7A7A"          # 안 고른 라디오 테두리 (글자보다 조금 옅게)
        sel_bg, sel_fg = st.selection_colors(color)     # v01.03 검색칸 선택도 불투명하게
        self.setStyleSheet(
            "#listWindow {{ background: {body}; }}"
            "#listWindow QLabel, #listWindow QRadioButton {{ color: {text}; background: transparent; }}"
            # v01.02 - 라디오 동그라미를 직접 그린다. 창을 통째로 칠하면 다크 모드 스타일의 동그라미가 안 보였다(사용자).
            #          안 고름 = 빈 원, 고름 = 원 안에 진한 점 + 굵은 글자.
            "#listWindow QRadioButton {{ spacing: 6px; padding: 2px 4px; }}"
            "#listWindow QRadioButton::indicator {{ width: 12px; height: 12px; border-radius: 8px; "
            "border: 2px solid {ring}; background: {field}; }}"
            "#listWindow QRadioButton::indicator:hover {{ border-color: {text}; }}"
            "#listWindow QRadioButton::indicator:checked {{ border-color: {text}; background: qradialgradient("
            "cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5, stop:0 {text}, stop:0.5 {text}, stop:0.56 {field}, stop:1 {field}); }}"
            "#listWindow QRadioButton:checked {{ font-weight: bold; }}"
            "#search {{ background: {field}; color: {text}; border: 1px solid {header}; border-radius: 3px; "
            "padding: 3px 6px; selection-background-color: {sel_bg}; selection-color: {sel_fg}; }}"
            "#notes {{ background: transparent; border: none; }}"
            "#notes::item:selected {{ background: #00000018; }}"
            "#listWindow > QToolButton {{ color: {text}; background: transparent; border: none; font-size: 13px; "
            "padding: 0 6px; }}"
            "#listWindow > QToolButton:hover {{ background: #0000001F; }}"
            "#listWindow > QToolButton:checked {{ background: {pin}; color: #202020; }}"
            "#listWindow > QToolButton::menu-indicator {{ image: none; width: 0; }}"
            # Shrunk 는 켜져 있어도 연한 빨강이 아니다(사용자) - 평소 버튼과 같은 모양, 마우스를 올리면만 옅게
            # v01.06 Shrink · Pin 은 배경과 구분되는 버튼 모양 (목록 색과 같아 안 보이는 때가 있었다 - 사용자).
            #        입력칸과 같은 바탕 + 테두리. Shrunk 는 켜져도 빨갛지 않고 테두리만 진하게, 켜진 Pin 만 연한 빨강.
            "#listWindow > QToolButton#shrinkBtn, #listWindow > QToolButton#pinBtn {{ background: {field}; color: {text}; "
            "border: 1px solid {ring}; border-radius: 4px; }}"
            "#listWindow > QToolButton#shrinkBtn:hover, #listWindow > QToolButton#pinBtn:hover {{ border-color: {text}; }}"
            "#listWindow > QToolButton#shrinkBtn:checked {{ background: {field}; color: {text}; border: 2px solid {text}; "
            "font-weight: bold; }}"
            "#listWindow > QToolButton#pinBtn:checked {{ background: {pin}; color: #202020; border: 1px solid {ring}; }}"
            # v01.07 '#listWindow > QToolButton'(투명)이 더 구체적이라 Push Shared 테두리가 안 보였다 → 같은 구체성으로
            # v01.13 Pull Shared 도 같은 모양
            "#listWindow > QToolButton#pushShared, #listWindow > QToolButton#pullShared {{ color: {text}; background: {field}; "
            "border: 1px solid {ring}; border-radius: 3px; padding: 3px 10px; }}"
            "#listWindow > QToolButton#pushShared:hover, #listWindow > QToolButton#pullShared:hover {{ border-color: {text}; }}"
            "#listWindow > QToolButton#pushShared:disabled, #listWindow > QToolButton#pullShared:disabled {{ color: {ring}; }}"
            # v01.14 할 일이 있으면 굵은 색 테두리 (받을 것 = 파랑, 올릴 것 = 주황)
            "#listWindow > QToolButton#pullShared[hint=\"true\"] {{ border: 2px solid {pull}; font-weight: bold; }}"
            "#listWindow > QToolButton#pushShared[hint=\"true\"] {{ border: 2px solid {push}; font-weight: bold; }}"
            "#syncNotice {{ background: {field}; border: 2px solid {pull}; border-radius: 4px; }}"
            "#syncNotice[kind=\"push\"] {{ border-color: {push}; }}"
            "#syncNotice QToolButton {{ color: {text}; background: {field}; border: 1px solid {ring}; border-radius: 3px; "
            "padding: 2px 8px; }}"
            "#syncNotice QToolButton:hover {{ border-color: {text}; }}"
            "#syncNotice QToolButton#noticeAction {{ font-weight: bold; }}"
            "#count {{ color: {text}; }}".format(field=field, ring=ring, pin=PIN_ON, sel_bg=sel_bg, sel_fg=sel_fg,
                                               pull=PULL_COLOR, push=PUSH_COLOR, **pal))
        if emit:
            self.store.list_view["color"] = color
            self.viewChanged.emit()

    def pick_custom_color(self):
        color = QColorDialog.getColor(QColor(st.palette(self.color)["body"]), self, "List color")
        if color.isValid():
            self.set_color(color.name().upper())

    def set_pinned(self, on, emit=True):
        on = bool(on)
        self.pinned = on
        if self.btn_pin.isChecked() != on:
            self.btn_pin.blockSignals(True)
            self.btn_pin.setChecked(on)
            self.btn_pin.blockSignals(False)
        self.btn_pin.setText("Pinned" if on else "Pin")
        visible = self.isVisible()
        geo = self.geometry()
        self.setWindowFlag(Qt.WindowStaysOnTopHint, on)
        if visible:
            self.setGeometry(geo)
            self.show()
        if emit:
            self.store.list_view["pinned"] = on
            self.viewChanged.emit()

    # ---------------------------------------------------------------- 목록
    def _on_scope_filter(self, btn):
        self.scope_filter = btn.property("scope")
        self.refresh()

    def refresh(self):
        keep = self.current_id()
        scope = None if self.scope_filter == SCOPE_ALL else self.scope_filter
        notes = self.store.ordered(self.ipf_search.text(), scope=scope)
        self.list.clear()
        for note in notes:
            item = QListWidgetItem()
            item.setData(Qt.UserRole, note["id"])
            card = _Card(note, zoom=self.text_zoom())
            item.setSizeHint(QSize(100, card.sizeHint().height() + 4))
            self.list.addItem(item)
            self.list.setItemWidget(item, card)
            if note["id"] == keep:
                item.setSelected(True)
        total = len(self.store.notes)
        shared = sum(1 for n in self.store.notes.values() if n["scope"] == st.SCOPE_SHARED)
        if not total:
            self.lbl_count.setText("No notes yet - click + to make one.")
        elif self.ipf_search.text().strip() or scope is not None:
            self.lbl_count.setText("{0} of {1} note(s)  ·  {2} shared, {3} this PC".format(
                len(notes), total, shared, total - shared))
        else:
            self.lbl_count.setText("{0} note(s)  ·  {1} shared, {2} this PC".format(total, shared, total - shared))

    def current_id(self):
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item is not None else None

    def item_ids(self):
        return [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())]

    def _on_reordered(self):
        """v01.08 끌어 놓은 뒤 - 보이는 순서를 저장하고(viewChanged = 저장) 카드를 다시 만든다(옮긴 칸의 카드가 비지 않게)."""
        if self.store.set_order(self.item_ids()):
            self.viewChanged.emit()
        self.refresh()

    def _on_clicked(self, item):
        self.openRequested.emit(item.data(Qt.UserRole))

    def _on_menu(self, pos):
        item = self.list.itemAt(pos)
        if item is None:
            return
        note_id = item.data(Qt.UserRole)
        note = self.store.get(note_id)
        menu = QMenu(self)
        menu.addAction("Open").triggered.connect(lambda: self.openRequested.emit(note_id))
        colors = menu.addMenu("Color")
        for name in st.COLORS:
            act = QAction(name, colors)
            act.triggered.connect(lambda _=False, n=name: self.colorRequested.emit(note_id, n))
            colors.addAction(act)
        shared = QAction("Shared (GitHub)", menu)
        shared.setCheckable(True)
        shared.setChecked(note is not None and note["scope"] == st.SCOPE_SHARED)
        shared.triggered.connect(lambda on: self.scopeRequested.emit(
            note_id, st.SCOPE_SHARED if on else st.SCOPE_LOCAL))
        menu.addAction(shared)
        menu.addSeparator()
        menu.addAction("Delete").triggered.connect(lambda: self._confirm_delete(note_id))
        menu.exec(self.list.viewport().mapToGlobal(pos))

    def _confirm_delete(self, note_id):
        answer = QMessageBox.question(self, "Delete note", "Delete this note?",
                                      QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer == QMessageBox.Yes:
            self.deleteRequested.emit(note_id)

    def bring_to_front(self):
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def geometry_list(self):
        """[x, y, w, h] - 위치는 **바깥**(제목 표시줄 포함, move() 와 같은 기준), 크기는 안쪽.
        geometry() 의 안쪽 위치로 저장하고 move() 로 되살리면 켤 때마다 테두리만큼 밀린다(시험이 잡음).
        줄여 둔 동안은 줄이기 전 크기를 돌려준다(다시 켜서 펼 때 작은 창이 되지 않게)."""
        w, h = self._full_size if (self.shrunk and self._full_size) else (self.width(), self.height())
        return [self.x(), self.y(), w, h]

    # ---------------------------------------------------------------- 글자 크기 (v01.05)
    def text_zoom(self):
        return st.clamp_zoom(self.store.list_view.get("zoom", 1.0))

    def set_text_zoom(self, value, emit=True):
        value = st.clamp_zoom(value)
        if value == self.text_zoom() and emit:
            return
        self.store.list_view["zoom"] = value
        self.refresh()
        if emit:
            self.viewChanged.emit()

    def step_text_zoom(self, steps):
        self.set_text_zoom(self.text_zoom() + steps * st.ZOOM_STEP)

    def eventFilter(self, obj, event):
        if obj is self.list.viewport() and event.type() == QEvent.Wheel and event.modifiers() & Qt.ControlModifier:
            dy = event.angleDelta().y()
            if dy:
                self.step_text_zoom(1 if dy > 0 else -1)
            return True
        return super().eventFilter(obj, event)

    # ---------------------------------------------------------------- Shrink (v01.04)
    def _title_stretch_index(self):
        """머리 줄의 빈 공간(제목 뒤 addStretch) 자리."""
        row = self.header_row
        for i in range(row.count()):
            if row.itemAt(i).spacerItem() is not None:
                return i
        return -1

    def set_shrunk(self, on, emit=True):
        """Shrink 토글 (v01.15) - 줄였을 때의 크기를 기억한다.

        줄여 둔 창을 사용자가 늘이거나 줄이면 resizeEvent 가 그 크기를 상태의 `shrunk_size` 에 적고, 다음 Shrink 는
        SHRINK_WIDTH x SHRINK_HEIGHT 가 아니라 그 크기로 줄인다(상태 파일에 함께 저장돼 다시 켜도 그대로).
        전환 중(감추기 · resize)의 크기 변화는 사용자가 정한 크기가 아니므로 `_shrink_switching` 으로 뺀다.
        실제 감추기 · 크기 바꾸기는 `_apply_shrunk`.
        """
        self._shrink_switching = True
        try:
            self._apply_shrunk(on, emit)
        finally:
            self._shrink_switching = False

    def _shrink_target(self):
        """Shrink 할 때의 크기 - 기억한 크기, 없으면 SHRINK_WIDTH x SHRINK_HEIGHT."""
        size = self.store.list_view.get("shrunk_size")
        if (isinstance(size, (list, tuple)) and len(size) == 2
                and all(isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in size)):
            return int(size[0]), int(size[1])
        return SHRINK_WIDTH, SHRINK_HEIGHT

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # v01.15 줄여 둔 동안 사용자가 바꾼 크기를 기억 (전환 중은 제외)
        if getattr(self, "shrunk", False) and not getattr(self, "_shrink_switching", False):
            self.store.list_view["shrunk_size"] = [self.width(), self.height()]

    def _apply_shrunk(self, on, emit=True):
        """애니메이션 · Shrunk · Pin 만 남기고 SHRINK_WIDTH x SHRINK_HEIGHT 로 (A00220_BackupTool 과 같은 방식).

        감추는 위젯은 지우지 않고 hide / show 만 - 검색어 · 필터 · 스크롤이 그대로 돌아온다. Pin 은 그리드에서 Shrunk 아래 칸으로.
        숨긴 뒤 layout().invalidate() + activate() 를 해야 창이 실제로 줄어든다(옛 최소 크기에 막힌다 - A00220 의 교훈).
        애니메이션 타이머는 줄여 둔 동안에만 돈다.
        """
        on = bool(on)
        if on == self.shrunk and self.btn_shrink.isChecked() == on:
            return
        self.shrunk = on
        if self.btn_shrink.isChecked() != on:
            self.btn_shrink.blockSignals(True)
            self.btn_shrink.setChecked(on)
            self.btn_shrink.blockSignals(False)
        self.button_grid.removeWidget(self.btn_pin)
        if on:
            self._full_size = (self.width(), self.height())
            for w in self._shrink_hidden:
                w.hide()
            self.notice.hide()                      # v01.14 줄인 동안은 애니메이션 점으로
            self.button_grid.addWidget(self.btn_pin, 1, 0)
            self.anim_stack.show()
            self._start_anim()
            # v01.16 줄인 동안은 애니메이션이 남는 폭을 다 쓴다 (빈 공간 0) - 줄인 창을 키우면 따라 커진다
            self.header_row.setStretch(self.header_row.indexOf(self.anim_stack), 1)
            self.header_row.setStretch(self._title_stretch_index(), 0)
        else:
            self.anim.set_running(False)
            self.anim_stack.hide()
            self.header_row.setStretch(self.header_row.indexOf(self.anim_stack), 0)
            self.header_row.setStretch(self._title_stretch_index(), 1)
            self.button_grid.addWidget(self.btn_pin, 0, 1)
            for w in self._shrink_hidden:
                w.show()
            self._update_notice()                   # v01.14 알림 막대는 할 일이 있을 때만
        self.btn_shrink.setText("Shrunk" if on else "Shrink")
        lay = self.layout()
        lay.invalidate()
        lay.activate()
        if on:
            self.setMinimumSize(0, 0)
            self.resize(*self._shrink_target())       # v01.15 기억한 크기 (없으면 272 x 155)
        elif self._full_size:
            self.resize(*self._full_size)
        if emit:
            self.store.list_view["shrunk"] = on
            self.viewChanged.emit()

    # ---------------------------------------------------------------- v01.14 동기화 알림
    def set_sync(self, remote, pull_text, push_text):
        """controller 가 원격 확인 결과를 넘긴다 → 버튼 점 · 툴팁 · 알림 막대 · 줄인 창 점."""
        self.sync = dict(remote)
        self._pull_text = pull_text
        self._push_text = push_text
        behind = self.sync.get("behind", 0)
        pending = self.sync.get("pending", [])
        self.btn_pull.setText("Pull Shared ●" if behind else "Pull Shared")
        self.btn_push.setText("Push Shared ●" if pending else "Push Shared")
        for btn, on in ((self.btn_pull, bool(behind)), (self.btn_push, bool(pending))):
            btn.setProperty("hint", on)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        tip = ("Get the Shared notes another PC pushed to GitHub (git pull).\n"
               "Open notes are saved first; your unpushed edits are kept and merged.\n"
               "Nothing is committed or pushed.")
        if behind:
            tip += "\n\n" + pull_text
        elif self.sync.get("error"):
            tip += "\n\nLast check: " + self.sync["error"]
        elif self.sync.get("checked"):
            tip += "\n\nUp to date with GitHub."
        self.btn_pull.setToolTip(tip)
        tip = ("Send the Shared notes to GitHub (only shared/notes - This PC notes stay here).\n"
               "If another PC pushed first, its shared notes are pulled in, then this pushes.")
        if pending:
            tip += "\n\nNot pushed yet:\n" + "\n".join(pending[:12]) + ("\n..." if len(pending) > 12 else "")
        self.btn_push.setToolTip(tip)
        self._update_notice()

    def sync_hint(self):
        """'pull' / 'push' / '' - 알림 막대와 줄인 창 점이 같이 쓴다. 받을 것이 먼저."""
        now = time.monotonic()
        pending = self.sync.get("pending", [])
        if pending:
            if self._pending_since is None:          # 시작할 때부터 있던 것은 바로, 새로 생긴 것은 잠시 뒤에 알림
                self._pending_since = 0.0 if now - self._born < STARTUP_SEC else now
        else:
            self._pending_since = None
            self._dismiss_push = False
        behind = self.sync.get("behind", 0)
        if not behind:
            self._dismiss_pull = 0
        if behind > self._dismiss_pull:
            return "pull"
        if pending and not self._dismiss_push and now - self._pending_since >= PUSH_REMIND_SEC:
            return "push"
        return ""

    def _update_notice(self):
        kind = self.sync_hint()
        self.notice_kind = kind
        if kind == "pull":
            self.lbl_notice.setText("⬇  " + self._pull_text)
            self.btn_notice.setText("Pull now")
        elif kind == "push":
            self.lbl_notice.setText("⬆  " + self._push_text)
            self.btn_notice.setText("Push now")
        if kind:
            self.lbl_notice.setToolTip(self.lbl_notice.text())
            self.notice.setProperty("kind", kind)
            self.notice.style().unpolish(self.notice)
            self.notice.style().polish(self.notice)
        self.notice.setVisible(bool(kind) and not self.shrunk)
        for anim in self.anims.values():          # v01.16 두 애니메이션 모두 (바꿔도 점이 그대로)
            anim.set_hint(kind, self.lbl_notice.text() if kind else "")

    def _notice_action(self):
        kind = self.notice_kind
        if kind == "pull":
            self.pullSharedRequested.emit()
        elif kind == "push":
            self.pushSharedRequested.emit()

    def _notice_dismiss(self):
        if self.notice_kind == "pull":
            self._dismiss_pull = self.sync.get("behind", 0)
        elif self.notice_kind == "push":
            self._dismiss_push = True
        self._update_notice()

    def changeEvent(self, e):
        if e.type() == QEvent.ActivationChange and self.isActiveWindow():
            self.activated.emit()
            self._update_notice()                   # 안 올린 노트가 오래됐으면 이때 알림
        super().changeEvent(e)
