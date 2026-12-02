# -*- coding: utf-8 -*-
# JUN_Memo v01.16 Corkboard(스카이라인 빈 패킹) Shrink 애니메이션 시험 (오프스크린 PySide6)   python tests/test_corkboard.py
# 스카이라인 배치 · waste 메우기 · 끊김 없는 흐름 · 저장 / 새 노트 이벤트 · 메뉴 전환 · 저장 / 복원 · 줄인 창 폭 따라가기
import os
import shutil
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="jun_memo_cork_")
os.environ["JUN_MEMO_SHARED"] = os.path.join(TMP, "shared")

from PySide6.QtWidgets import QApplication   # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)

from app.core import store as st   # noqa: E402
from app.ui import controller as ctl   # noqa: E402
from app.ui import pack_anim as pa   # noqa: E402

R = []


def check(name, cond, extra=""):
    R.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("  | " + str(extra) if extra != "" else ""))


try:
    # ---- 알고리즘
    (x, y), cands = pa.skyline_place([3, 1, 1, 2, 0, 0], 2)
    check("skyline: lowest spot wins (bottom-left)", (x, y) == (4, 0) and len(cands) == 5, (x, y))
    (x, y), _c = pa.skyline_place([2, 1, 1, 2], 2)
    check("skyline: a note rests on the highest column it covers", (x, y) == (1, 1), (x, y))
    (x, y), _c = pa.skyline_place([1, 1, 1, 1], 2)
    check("skyline: ties go left", (x, y) == (0, 1))
    check("waste: a 1-column well is filled to the lower neighbour",
          pa.fill_waste([5, 2, 4]) == [5, 4, 4] and pa.fill_waste([5, 5, 5, 2]) == [5, 5, 5, 5])
    check("waste: a gap wide enough for a note stays", pa.fill_waste([3, 0, 0, 3]) == [3, 0, 0, 3])

    # ---- 위젯
    a = pa.PackAnim(colors_fn=lambda: ["#474747"] * 3, seed=1)     # v01.17 실제 노트가 모두 같은 회색이어도
    a.resize(150, 118)
    a.advance(0.2)
    check("starts empty, first note is scanning", len(a._notes) <= 1)
    pairs = clash = 0
    seen = set()
    for _ in range(120):
        a.advance(0.5)
        for n in a._notes:
            seen.add(n["color"])
            for m in a.neighbours(n["x"], n["y"], n["w"], n["h"]):
                if m is not n:
                    pairs += 1
                    clash += m["color"] == n["color"]
    check("v01.17 touching notes never share a color (greedy coloring)", pairs > 100 and clash == 0, (pairs, clash))
    check("v01.17 all 7 sticky colors are used even if every real note is gray", seen == set(st.COLORS), sorted(seen))
    s0 = a._scroll
    a.advance(60.0)
    check("endless: the board keeps scrolling, old notes leave, never resets",
          a._scroll > s0 + 5 and 3 <= len(a._notes) <= 40, (s0, a._scroll, len(a._notes)))
    tops = [v - a._scroll for v in a._skyline]
    check("pile stays inside the view", max(tops) <= a._view_units()[1] + 0.5, tops)
    before = a._events
    a.note_event("Charcoal", shared=True)
    a.advance(0.2)
    newest = a._notes[-1]
    check("save event: a note of that color drops at once, marked as an event + shared",
          a._events == before + 1 and newest["event"] and newest["shared"] and
          newest["body"].name() == st.palette("Charcoal")["body"].lower())
    phases = [a.note_phase(newest, newest["t0"] + d)[0] for d in (0.1, pa.SCAN_SEC + 0.1, pa.SCAN_SEC + pa.DROP_SEC + 0.1)]
    check("each note: scan -> drop -> landed", phases == ["scan", "drop", "landed"], phases)
    for t in range(0, 40):
        a.advance(0.05)
        a.grab()
    check("every moment paints without error", True)

    # ---- 목록 창에 연결
    local = os.path.join(TMP, "local")
    c = ctl.Controller(st.NoteStore(local))
    c.quiet = True
    c.start()
    app.processEvents()
    lw = c.list_window
    check("default Shrink animation = Corkboard", lw._anim_kind == "cork" and isinstance(lw.anim, pa.PackAnim))
    lw.set_shrunk(True)
    app.processEvents()
    check("shrunk: corkboard visible and running, pre-filled", lw.anim.isVisible() and lw.anim.is_running() and
          len(lw.anim._notes) >= 3)
    def dropped():
        """떨어진(또는 곧 떨어질) 저장 이벤트 노트 수 - note_event 는 대기열에 넣고 다음 프레임에 떨어뜨린다."""
        return lw.anim._events + len(lw.anim._queue)

    events = dropped()
    nid = c.new_note(color="Green")
    app.processEvents()
    check("new note -> drops on the corkboard", dropped() == events + 1, (events, dropped()))
    c.store.set_content(nid, "hello", "hello")
    c.save_now()
    check("saving a changed note -> drops again", dropped() == events + 2)
    c.save_now()
    check("saving with no change -> nothing", dropped() == events + 2)
    lw.anim.advance(1.0)
    green = st.palette("Green")["body"].lower()
    check("the dropped notes are Green and marked as events",
          [n["body"].name() for n in lw.anim._notes if n["event"]][-2:] == [green, green])
    lw.resize(420, 160)
    app.processEvents()
    check("widening the shrunk window widens the animation", lw.anim_stack.width() > 300, lw.anim_stack.width())
    lw.anim_actions["note"].trigger()
    app.processEvents()
    check("menu: switch to Sticky Note while shrunk", lw._anim_kind == "note" and lw.anim.is_running() and
          not lw.anims["cork"].is_running() and c.store.list_view.get("shrink_anim") == "note")
    lw.set_shrunk(False)
    app.processEvents()
    check("open: no animation runs", not any(x.is_running() for x in lw.anims.values()) and not lw.anim_stack.isVisible())
    c.shutdown()
    lw.close()
    app.processEvents()
    c2 = ctl.Controller(st.NoteStore(local))
    c2.quiet = True
    c2.start()
    app.processEvents()
    check("restart: the choice is kept", c2.list_window._anim_kind == "note")
    c2.list_window.close()
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("\nRESULT: {0}/{1} passed".format(sum(R), len(R)))
sys.exit(0 if all(R) else 1)
