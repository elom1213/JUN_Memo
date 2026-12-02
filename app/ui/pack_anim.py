# -*- coding: utf-8 -*-
# Python Script by Ji Hun Park
# last Update date : 2026-12-02
# JUN_Memo - Shrink 중의 "Corkboard" 애니메이션: 스카이라인 빈 패킹 (v01.16, 이웃과 다른 색 v01.17)
"""
스티커 메모판을 **스카이라인 빈 패킹(Skyline Bottom-Left)** 으로 채운다.

    판 = 12 칸 너비. 쌓인 노트들의 윗선 = 스카이라인(칸마다 높이) - 은은하게 빛난다.
    새 노트 하나:  ① 스캔  - 들어갈 수 있는 x 자리를 빛이 왼쪽부터 훑고, 자리마다 놓일 높이(그 구간 스카이라인의 최댓값)에
                            옅은 테두리를 그린다. 가장 낮은 자리(같으면 왼쪽)를 금색으로 고른다.
                   ② 낙하  - 위에서 그 자리로 떨어져 착지(살짝 튐 + 빛).  스카이라인이 그 노트 윗변까지 올라간다.
    끊기지 않게: 더미가 높아지면 판 전체가 아래로 천천히 흐르고 오래된 노트는 아래로 빠져나간다(리셋 없음).

기능과 이어진 것:
    - 평소 떨어지는 노트의 색 = **그래프 색칠(greedy)** - 맞닿은 노트들과 다른 스티커 색 중 가장 덜 쓴 색 (v01.17).
      v01.16 은 실제 노트 색 비율(colors_fn)을 따랐는데, 노트가 모두 같은 색이면 판 전체가 한 색이었다(사용자: 전부 회색).
    - **노트를 저장 · 새로 만들면**(note_event) 그 색 노트가 곧바로 떨어지며 강하게 빛난다. Shared 노트엔 파란 점.
    - 오른쪽 위 동기화 점(Pull 파랑 / Push 주황) - MemoAnim 과 같은 set_hint.

바탕 = 짙은 숯색 - 다른 툴들(A00240 남색 · A00210 자두색 · A00220 숲 녹색 · JUN_DeathCalendar 호박색)과 겹치지 않고 7 색 스티커가 잘 보인다.
시간은 가상 시각(달리는 동안만 흐름). 시험은 advance(sec) 로 아무 장면이나 만든다. 그림은 전부 QPainter.
"""

import math
import random

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QSizePolicy, QWidget

from app.core import store as st

TICK_MS = 33
COLS = 12                 # 판 너비 (칸)
SPAWN_SEC = 0.95          # 평소 새 노트 간격
SCAN_SEC = 0.40           # ① 스캔
DROP_SEC = 0.42           # ② 낙하
FLASH_SEC = 0.6           # 착지 빛
EVENT_FLASH_SEC = 1.1     # 저장 · 새 노트 착지 빛 (더 길고 세게)
FILL = 0.70               # 더미 꼭대기를 판 높이의 이만큼에 두도록 흘린다

PANEL_TOP = "#1B1D21"
PANEL_BOTTOM = "#272A31"
PANEL_EDGE = (255, 255, 255, 40)
SKYLINE = (255, 236, 170)
SCAN = (120, 220, 255)
BEST = "#FFC857"
SHARED_DOT = st.SCOPE_COLORS.get("shared", "#1A73E8")
HINT = {"pull": "#1A73E8", "push": "#E8710A"}


def clamp(x, lo=0.0, hi=1.0):
    return lo if x < lo else hi if x > hi else x


def seg(t, a, b):
    if b <= a:
        return 1.0 if t >= b else 0.0
    return clamp((t - a) / (b - a))


def ease_out_bounce(x):
    x = clamp(x)
    n1, d1 = 7.5625, 2.75
    if x < 1 / d1:
        return n1 * x * x
    if x < 2 / d1:
        x -= 1.5 / d1
        return n1 * x * x + 0.75
    if x < 2.5 / d1:
        x -= 2.25 / d1
        return n1 * x * x + 0.9375
    x -= 2.625 / d1
    return n1 * x * x + 0.984375


def skyline_place(skyline, w):
    """스카이라인 Bottom-Left: 너비 w 노트가 놓일 (x, y) 와 모든 후보 [(x, y)].
    자리 x 의 높이 = skyline[x:x+w] 의 최댓값(노트 밑면이 그 구간에서 가장 높은 곳에 걸린다). 가장 낮은 것, 같으면 왼쪽."""
    cands = [(x, max(skyline[x:x + w])) for x in range(len(skyline) - w + 1)]
    best = min(cands, key=lambda c: (c[1], c[0]))
    return best, cands


MIN_W = 2                 # 가장 좁은 노트 (칸)


def fill_waste(skyline):
    """쓸 수 없는 틈(waste)을 메운다 - 양옆보다 낮은데 폭이 MIN_W 보다 좁은 구간은 낮은 이웃 높이로 올린다.
    스카이라인 알고리즘의 waste 처리. 안 하면 폭 1 칸 틈(특히 가장자리)이 영원히 못 채워지는 우물이 된다."""
    n = len(skyline)
    changed = True
    while changed:
        changed = False
        i = 0
        while i < n:
            j = i
            while j + 1 < n and skyline[j + 1] == skyline[i]:
                j += 1
            left = skyline[i - 1] if i > 0 else float("inf")
            right = skyline[j + 1] if j + 1 < n else float("inf")
            if (j - i + 1) < MIN_W and left > skyline[i] and right > skyline[i]:
                level = min(left, right)
                for c in range(i, j + 1):
                    skyline[c] = level
                changed = True
            i = j + 1
    return skyline


class PackAnim(QWidget):
    """스카이라인 빈 패킹 메모판. MemoAnim 과 같은 신호(clicked · set_hint · set_running · is_running)."""

    clicked = Signal()

    def __init__(self, parent=None, colors_fn=None, seed=None):
        super().__init__(parent)
        self._colors_fn = colors_fn or (lambda: [])          # () -> 실제 노트 색 목록 (v01.17 부터 평소 색에는 안 쓴다 - 호환용)
        self._rng = random.Random(seed)
        self.hint = ""
        self._running = False
        self._clock = QElapsedTimer()
        self._clock.start()
        self._last_ms = 0
        self._t = 0.0
        self.reset()
        self.setMinimumSize(150, 118)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Click to open the notes list again")
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)

    # ---------------------------------------------------------------- 상태
    def reset(self):
        """빈 판으로 (Shrink 를 켤 때마다)."""
        self._t = 0.0
        self._skyline = [0.0] * COLS          # 예약된 높이 (다음 노트 계획용 - 착지 전 노트 포함)
        self._notes = []                      # 판 위 노트들
        self._scroll = 0.0                    # 화면 맨 아래가 가리키는 높이 (칸)
        self._next_spawn = 0.25
        self._queue = []                      # 저장 · 새 노트 이벤트 (색, shared)
        self._events = 0
        self._used = {}                       # 색 이름 -> 지금까지 쓴 횟수 (v01.17 고르게 퍼지게)

    def set_hint(self, kind, tip=""):
        """동기화 알림 점 - 'pull'(파랑) / 'push'(주황) / ''(없음). MemoAnim 과 같다."""
        self.hint = kind
        self.setToolTip(tip or "Click to open the notes list")
        self.update()

    def set_running(self, on):
        on = bool(on)
        if on and not self._timer.isActive():
            self._last_ms = self._clock.elapsed()
            self._timer.start()
        elif not on:
            self._timer.stop()
        self._running = on
        self.update()

    def is_running(self):
        return self._timer.isActive()

    def sizeHint(self):
        return QSize(150, 118)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()

    def note_event(self, color, shared=False):
        """노트를 저장 · 새로 만든 순간 - 그 색 노트가 곧바로 떨어지며 강하게 빛난다."""
        self._queue.append((color, bool(shared)))
        self._next_spawn = min(self._next_spawn, self._t + 0.05)
        self.update()

    # ---------------------------------------------------------------- 시간
    def advance(self, seconds, step=1 / 30.0):
        """가상 시각을 앞으로 (시험 · 캡처용) - 작은 단계로 나눠 실제 재생과 같게."""
        left = float(seconds)
        while left > 1e-9:
            dt = min(step, left)
            self._update(dt)
            left -= dt
        self.update()

    def _tick(self):
        now = self._clock.elapsed()
        dt = min(0.1, (now - self._last_ms) / 1000.0)
        self._last_ms = now
        self._update(dt)
        self.update()

    def _update(self, dt):
        self._t += dt
        while self._t >= self._next_spawn:
            self._spawn(self._next_spawn)
        # 흐름: 더미 꼭대기가 판 높이의 FILL 에 오도록 화면 바닥을 올린다 (내려가지는 않는다)
        h_units = self._view_units()[1]
        target = max(self._skyline) - h_units * FILL
        if target > self._scroll:
            self._scroll += (target - self._scroll) * min(1.0, dt * 1.6)
        self._notes = [n for n in self._notes if n["y"] + n["h"] > self._scroll - 0.5]

    def _spawn(self, at):
        event = bool(self._queue)
        if event:
            color, shared = self._queue.pop(0)
            self._events += 1
            w = self._rng.choice((3, 3, 4))
            h = self._rng.choice((2, 3))
        else:
            color = None                      # 자리를 정한 뒤 이웃과 다른 색으로 (v01.17)
            shared = self._rng.random() < 0.2
            w = self._rng.choice((2, 2, 3, 3, 4))
            h = self._rng.choice((2, 2, 3))
        (x, y), cands = skyline_place(self._skyline, w)
        for c in range(x, x + w):
            self._skyline[c] = y + h
        fill_waste(self._skyline)
        if color is None:
            color = self._pick_color(x, y, w, h)
        self._used[color] = self._used.get(color, 0) + 1
        pal = st.palette(color)
        self._notes.append({
            "x": x, "y": y, "w": w, "h": h, "color": color,
            "body": QColor(pal["body"]), "header": QColor(pal["header"]),
            "text": QColor(pal["text"]), "shared": shared, "event": event, "t0": at, "cands": cands,
            "rot": self._rng.uniform(-3.5, 3.5), "lines": [self._rng.uniform(0.45, 0.9) for _ in range(3)],
        })
        self._next_spawn = at + (0.35 if self._queue else SPAWN_SEC)

    def neighbours(self, x, y, w, h):
        """칸 (x, y, w, h) 에 맞닿은(변이 붙거나 겹치는) 판 위 노트들."""
        out = []
        for n in self._notes:
            touch_x = n["x"] <= x + w and x <= n["x"] + n["w"]
            touch_y = n["y"] <= y + h and y <= n["y"] + n["h"]
            if not (touch_x and touch_y):
                continue
            corner = (n["x"] + n["w"] == x or x + w == n["x"]) and (n["y"] + n["h"] == y or y + h == n["y"])
            if not corner:                    # 꼭짓점만 닿은 것은 이웃이 아니다
                out.append(n)
        return out

    def _pick_color(self, x, y, w, h):
        """그래프 색칠(greedy) - 맞닿은 노트들이 쓰지 않은 스티커 색 중 지금까지 가장 덜 쓴 색 (v01.17).

        v01.16 은 실제 노트 색 비율을 따랐는데, 노트가 모두 같은 색이면(사용자: 전부 회색) 판 전체가 한 색이 되었다.
        7 색이라 이웃끼리 같은 색이 될 일은 거의 없고, 덜 쓴 색을 골라 판 전체에 고르게 퍼진다."""
        names = list(st.COLORS)
        taken = {n.get("color") for n in self.neighbours(x, y, w, h)}
        free = [c for c in names if c not in taken] or names
        low = min(self._used.get(c, 0) for c in free)
        return self._rng.choice([c for c in free if self._used.get(c, 0) == low])

    def note_phase(self, n, t=None):
        """('scan' | 'drop' | 'landed', 진행값 0..1)."""
        t = self._t if t is None else t
        a = n["t0"]
        if t < a + SCAN_SEC:
            return "scan", seg(t, a, a + SCAN_SEC)
        if t < a + SCAN_SEC + DROP_SEC:
            return "drop", seg(t, a + SCAN_SEC, a + SCAN_SEC + DROP_SEC)
        return "landed", 1.0

    def landed_skyline(self):
        """착지한 노트로만 만든 스카이라인 (그릴 때 - 아직 떨어지는 노트는 빼고)."""
        sky = [self._scroll] * COLS
        for n in self._notes:
            if self.note_phase(n)[0] == "landed":
                for c in range(n["x"], n["x"] + n["w"]):
                    sky[c] = max(sky[c], n["y"] + n["h"])
        return fill_waste(sky)

    # ---------------------------------------------------------------- 배치
    def _view_units(self):
        w, h = float(self.width()), float(self.height())
        unit = (w - 12.0) / COLS
        return unit, (h - 10.0) / unit

    def _rect(self, x, y, w, h):
        """칸 좌표(바닥 기준 높이) -> 화면 사각형."""
        unit, _hu = self._view_units()
        left = 6.0 + x * unit
        bottom = self.height() - 5.0
        top = bottom - (y - self._scroll + h) * unit
        return QRectF(left, top, w * unit, h * unit)

    # ---------------------------------------------------------------- 그리기
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        panel = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        clip = QPainterPath()
        clip.addRoundedRect(panel, 8, 8)
        grad = QLinearGradient(panel.topLeft(), panel.bottomLeft())
        grad.setColorAt(0.0, QColor(PANEL_TOP))
        grad.setColorAt(1.0, QColor(PANEL_BOTTOM))
        p.setPen(QPen(QColor(*PANEL_EDGE), 1))
        p.setBrush(QBrush(grad))
        p.drawPath(clip)
        p.setClipPath(clip)
        unit, _hu = self._view_units()
        t = self._t

        # 칸 눈금 (옅게) - 판이 흐르면 같이 흐른다
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 14))
        y0 = self._scroll - math.floor(self._scroll)
        for c in range(COLS + 1):
            for k in range(int(self.height() / unit) + 2):
                cx = 6.0 + c * unit
                cy = self.height() - 5.0 - (k - y0) * unit
                p.drawRect(QRectF(cx - 0.5, cy - 0.5, 1.0, 1.0))

        landed = [n for n in self._notes if self.note_phase(n)[0] == "landed"]
        moving = [n for n in self._notes if self.note_phase(n)[0] != "landed"]
        for n in landed:
            self._draw_note(p, n, self._rect(n["x"], n["y"], n["w"], n["h"]), t)

        # 스카이라인 (쌓인 더미의 윗선) - 은은하게 빛난다
        sky = self.landed_skyline()
        path = QPainterPath()
        for c in range(COLS):
            r = self._rect(c, sky[c], 1, 0)
            if c == 0:
                path.moveTo(r.left(), r.top())
            else:
                path.lineTo(r.left(), r.top())
            path.lineTo(r.right(), r.top())
        breath = 0.5 + 0.5 * math.sin(t * 2 * math.pi * 0.7)
        glow = QColor(*SKYLINE, int(40 + 30 * breath))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(glow, 4.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
        p.setPen(QPen(QColor(*SKYLINE, 190), 1.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)

        # 떨어지는 · 스캔 중인 노트
        for n in moving:
            phase, k = self.note_phase(n)
            if phase == "scan":
                self._draw_scan(p, n, k)
            else:
                start = self._scroll + self._view_units()[1] + 0.5
                y = start + (n["y"] - start) * ease_out_bounce(k)
                best = self._rect(n["x"], n["y"], n["w"], n["h"])
                p.setPen(QPen(QColor(BEST), 1.2, Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawRect(best)                       # 고른 자리 (착지할 곳)
                self._draw_note(p, n, self._rect(n["x"], y, n["w"], n["h"]), t, falling=True)

        # 착지 빛
        p.setCompositionMode(QPainter.CompositionMode_Plus)
        for n in self._notes:
            land = n["t0"] + SCAN_SEC + DROP_SEC
            dur = EVENT_FLASH_SEC if n["event"] else FLASH_SEC
            age = t - land
            if 0 <= age < dur:
                r = self._rect(n["x"], n["y"], n["w"], n["h"])
                k = 1.0 - age / dur
                col = QColor(BEST) if n["event"] else QColor(n["header"])
                self._halo(p, r.center(), max(r.width(), r.height()) * (0.9 if n["event"] else 0.7), col,
                           (0.9 if n["event"] else 0.45) * k)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        for n in self._notes:                          # 저장 · 새 노트 = 퍼지는 링
            if not n["event"]:
                continue
            age = t - (n["t0"] + SCAN_SEC + DROP_SEC)
            if 0 <= age < 0.6:
                r = self._rect(n["x"], n["y"], n["w"], n["h"])
                k = age / 0.6
                ring = QColor(BEST)
                ring.setAlphaF(0.9 * (1 - k))
                p.setPen(QPen(ring, 1.6))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(r.adjusted(-10 * k, -10 * k, 10 * k, 10 * k), 3, 3)

        if self.hint:                                  # 동기화 알림 점 (MemoAnim 과 같은 자리)
            p.setPen(QPen(QColor("#FFFFFF"), 2))
            p.setBrush(QColor(HINT.get(self.hint, "#1A73E8")))
            p.drawEllipse(QPointF(self.width() - 10.0, 10.0), 7.0, 7.0)
        p.end()

    def _draw_scan(self, p, n, k):
        """① 스캔: 후보 자리를 왼쪽부터 훑는다 - 지나간 후보는 옅은 테두리, 지금 후보는 밝게, 끝나면 고른 자리 금색."""
        cands = n["cands"]
        upto = int(k * len(cands))
        best = (n["x"], n["y"])
        for i, (x, y) in enumerate(cands[:upto + 1]):
            r = self._rect(x, y, n["w"], n["h"])
            if i == upto and k < 1.0:
                p.setPen(QPen(QColor(*SCAN, 230), 1.4))
                p.setBrush(QColor(*SCAN, 40))
                p.drawRect(r)
                p.setCompositionMode(QPainter.CompositionMode_Plus)
                self._halo(p, QPointF(r.center().x(), r.bottom()), r.width() * 0.6, QColor(*SCAN), 0.5)
                p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            elif (x, y) == best:
                p.setPen(QPen(QColor(BEST), 1.4, Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawRect(r)
            else:
                p.setPen(QPen(QColor(*SCAN, 70), 0.8, Qt.DotLine))
                p.setBrush(Qt.NoBrush)
                p.drawRect(r)

    def _draw_note(self, p, n, r, t, falling=False):
        p.save()
        p.translate(r.center())
        p.rotate(n["rot"] * (0.5 if falling else 1.0))
        rr = QRectF(-r.width() / 2 + 1.5, -r.height() / 2 + 1.5, r.width() - 3, r.height() - 3)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 70))
        p.drawRect(rr.translated(1.5, 2.0))           # 그림자
        p.setBrush(n["body"])
        p.drawRect(rr)
        band = QRectF(rr.left(), rr.top(), rr.width(), max(3.0, rr.height() * 0.2))
        p.setBrush(n["header"])
        p.drawRect(band)
        ink = QColor(n["text"])
        ink.setAlpha(70)
        p.setBrush(ink)
        lh = max(1.2, rr.height() * 0.07)
        gap = (rr.height() - band.height()) / 4.0
        for i, frac in enumerate(n["lines"][:3]):
            ly = band.bottom() + gap * (i + 0.7)
            if ly + lh < rr.bottom() - 1:
                p.drawRect(QRectF(rr.left() + 3, ly, (rr.width() - 6) * frac, lh))
        if n["shared"]:
            p.setBrush(QColor(SHARED_DOT))
            p.drawEllipse(QPointF(rr.right() - 3.5, rr.top() + band.height() / 2.0), 2.0, 2.0)
        p.restore()

    @staticmethod
    def _halo(p, centre, radius, color, strength):
        if strength <= 0 or radius <= 0:
            return
        g = QRadialGradient(centre, radius)
        c0 = QColor(color)
        c0.setAlphaF(clamp(strength))
        c1 = QColor(color)
        c1.setAlphaF(0.0)
        g.setColorAt(0.0, c0)
        g.setColorAt(1.0, c1)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(centre, radius, radius)
