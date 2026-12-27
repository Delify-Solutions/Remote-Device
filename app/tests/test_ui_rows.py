#!/usr/bin/env python3
"""
Hàng MÁY trong trang nhóm (groups.js renderMembers + style.css .mem-row): dựng trang thật trên API giả (_test.html) bằng Edge / Chrome KHÔNG CỬA SỔ rồi đo.

  Lỗi canh ở đây: máy dừng chờ kiểm tra có lời giữ dài và nhiều nút. Nút không co, chữ thì co → lời giữ bị ép thành cột một chữ, hàng cao hàng nghìn px, nút
  «Đã kiểm tra xong» trôi khỏi màn hình. Muốn: lời giữ một dòng riêng rộng hết hàng, đủ chữ; nút ở dòng trên, trong khung; hàng máy bình thường như cũ.

    ./.venv/bin/python app/tests/test_ui_rows.py        (cần Edge / Chrome; không có thì chỉ chạy phần tĩnh)
"""
from __future__ import annotations
import json, os, pathlib, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(os.path.dirname(HERE), "web")
PASS = FAIL = 0
WIDTHS = (1280, 1024, 650)

UNSURE = ("Máy còn CHƯA RÕ có đang giữ đơn khác của khách không: sổ đơn từng hỏng, đã cất thành api_state.json.corrupt-20261227-101112, api_state.json.corrupt-20261227-111213, "
          "api_state.json.corrupt-20261227-121314 (xem cả 3 tệp) — chỉ người gỡ được")
LOCK = ("trước hết gỡ lỗi tệp khoá «app/data/orders.lock» (Permission denied): đóng chương trình đang giữ tệp đó, bỏ dấu «chỉ đọc» của tệp / thư mục app/data, hoặc chuyển nó đi chỗ khác "
        "nếu nó là một thư mục; app mở lại được tệp đó rồi thì kiểm tra máy rồi bấm Chạy lại, hoặc «Đã kiểm tra xong»")           # (đúng lời Runner._do)
REVIEW = "đơn SG-20261227-000123 bị ngắt GIỮA LÚC MUA (tool tắt) — có thể đã trừ tiền, cần đối soát; %s · %s" % (LOCK, UNSURE)
TREO = "đơn SG-20261227-000124 đang TREO «kẹt sau đăng nhập» (bước «Vào gói 2. Chờ chữ «eFootball Coins»») chờ quản trị — game vẫn ở tài khoản của khách; %s · %s" % (LOCK, UNSURE)
ONLY = "CHƯA RÕ máy có đang giữ đơn của khách không — sổ đơn của tool đã hỏng lúc 10:11 27-12 (đã cất thành api_state.json.corrupt-20261227-101112). Kiểm tra máy rồi bấm «Đã kiểm tra xong», hoặc chạy kịch bản nhận đơn để tool hỏi web nạp."
HOLD = {"ref": "SG-20261227-000124", "job": "124", "step": "Vào gói 2. Chờ chữ «eFootball Coins»", "steps": ["Vào gói 1. Mở app", "Vào gói 2. Chờ chữ «eFootball Coins»"], "can_resume": False}
RUN = {
    "may-chay": {"running": True, "status": "đang chạy · vòng 3 · Chờ 2 giây trước khi mở lại trò chơi từ màn hình chính", "group_id": "g1", "group_name": "iPhone 8", "script_name": "Kịch bản 1", "mode": "loop",
                 "last_msg": "bước 4 xong", "counts": {}},
    "may-treo-mo-lai": {"running": False, "status": "DỪNG: " + TREO, "hold": TREO, "group_id": "g1", "mode": "api", "login_hold": HOLD, "counts": {"done": 0, "failed": 0, "review": 0}},
    "may-doi-soat": {"running": False, "status": "DỪNG: " + REVIEW, "hold": REVIEW, "group_id": "g1", "mode": "api", "counts": {"done": 12, "failed": 1, "review": 1}, "parked": True},
    "may-chua-ro": {"running": False, "status": "DỪNG: " + ONLY, "hold": ONLY, "unsure": True},
    # kịch bản còn chạy, đang ngồi chờ quản trị: thêm ô chọn bước + «Tiếp tục từ bước này» + «Xử lý tay»
    "may-treo": {"running": True, "status": "TREO «kẹt sau đăng nhập» — chờ quản trị (bước «Vào gói 2. Chờ chữ «eFootball Coins»»)", "group_id": "g1", "group_name": "iPhone 8", "script_name": "Kịch bản 1",
                 "mode": "api", "login_hold": dict(HOLD, can_resume=True), "counts": {}},
}
HELD, NORMAL = ("may-treo-mo-lai", "may-doi-soat", "may-chua-ro"), ("may-chay", "may-nghi")
LONG = HELD + ("may-treo",)                              # các hàng lời dài + nhiều nút
TEXT = {n: RUN[n]["status"] for n in LONG}

PROBE = """<script>(async () => {
  const RUN = %(run)s, NAMES = %(names)s, nap = (ms) => new Promise(r => setTimeout(r, ms));
  const put = (v) => { const p = document.createElement("pre"); p.id = "KETQUA"; p.hidden = true; p.textContent = encodeURIComponent(JSON.stringify(v)); document.body.appendChild(p); };
  try {
    for (let i = 0; i < 100 && !(typeof GROUPS !== "undefined" && GROUPS.length && DEVICES.length); i++) await nap(50);
    await nap(300);
    const devs = NAMES.map((n, i) => Object.assign({}, DEVICES[0], { name: n, label: "Máy 0" + (i + 1), groups: ["g1"] }));
    window.pywebview.api.run_status = () => Promise.resolve(JSON.parse(JSON.stringify(RUN)));
    window.pywebview.api.list_devices = () => Promise.resolve(JSON.parse(JSON.stringify(devs)));
    location.hash = "#flows"; await nap(200);
    DEVICES = devs; RUN_STATUS = JSON.parse(JSON.stringify(RUN));
    GROUPS.find(g => g.id === "g1").devices = NAMES.slice();
    openGroup("g1", false); GROUP.devices = NAMES.slice(); renderMembers();
    await document.fonts.ready; await nap(100);
    const box = document.querySelector("#group-members"), b = box.getBoundingClientRect(), out = { w: innerWidth, box: [b.left, b.right], rows: {} };
    [...box.children].forEach((row, i) => {
      const r = row.getBoundingClientRect(), sub = row.querySelector(".mem-sub"), s = sub.getBoundingClientRect(), nm = row.querySelector(".mem-name").getBoundingClientRect();
      out.rows[NAMES[i]] = { h: r.height, w: r.width, text: sub.textContent, sub: [s.left - r.left, s.top - r.top, s.width, s.height], cut: sub.scrollWidth > sub.clientWidth + 1 || sub.scrollHeight > sub.clientHeight + 1,
        name: [nm.top - r.top, nm.bottom - r.top, nm.width],
        btn: [...row.querySelectorAll("button, select, .mem-act .pill")].map(x => { const q = x.getBoundingClientRect(); return [x.textContent.trim().slice(0, 40), q.left - b.left, q.right - b.right, q.top - r.top, q.bottom - r.top]; }) };
    });
    box.scrollIntoView({ block: "start" }); window.scrollBy(0, -140);
    put(out);
  } catch (e) { put({ error: String(e && e.stack || e) }); }
})();</script>"""


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗", name, "→", json.dumps(ctx, ensure_ascii=False)[:900] if ctx is not None else "")


def find_browser():
    """Edge / Chrome trên máy (chạy không cửa sổ), None = không có."""
    spots = [os.path.join(os.environ.get(k) or "", *p) for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")
             for p in (("Microsoft", "Edge", "Application", "msedge.exe"), ("Google", "Chrome", "Application", "chrome.exe")) if os.environ.get(k)]
    spots += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
    return next((p for p in spots if os.path.isfile(p)), None) or next(filter(None, map(shutil.which, ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"))), None)


_frame = [0]          # viền cửa sổ mà trình duyệt trừ vào bề rộng trang (đo được ở lần dựng đầu)


def render(browser, web, width, **kw):
    """Như _render, bề rộng TRANG đúng bằng `width`."""
    got = _render(browser, web, width + _frame[0], **kw)
    if got and got.get("w") and got["w"] != width:
        _frame[0] += width - got["w"]
        got = _render(browser, web, width + _frame[0], **kw)
    return got


def _render(browser, web, width, theme="dark", shot=None, height=1000, swap=None):
    """Dựng trang nhóm của thư mục giao diện `web` → số đo từng hàng máy. `swap`: {tên tệp: nội dung thay thế}; `shot`: chụp ảnh vào tệp đó."""
    tmp = tempfile.mkdtemp(prefix="uirows-")
    try:
        page = open(os.path.join(web, "_test.html"), encoding="utf-8").read()
        for name, text in (swap or {}).items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
            assert '="%s"' % name in page, name
            page = page.replace('="%s"' % name, '="%s"' % pathlib.Path(tmp, name).as_uri(), 1)
        names = [NORMAL[0], *LONG, NORMAL[1]]
        page = page.replace("<head>", '<head><base href="%s/"><script>localStorage.setItem("ipf-theme", "%s"); localStorage.removeItem("ipf-menu");</script>' % (pathlib.Path(web).as_uri(), theme), 1)
        page = page.replace("</body>", PROBE % {"run": json.dumps(RUN), "names": json.dumps(names)} + "</body>", 1)
        path = os.path.join(tmp, "p.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(page)
        cmd = [browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-sync", "--disable-background-networking", "--mute-audio",
               "--hide-scrollbars", "--force-device-scale-factor=1", "--user-data-dir=" + os.path.join(tmp, "u"), "--window-size=%d,%d" % (width, height), "--virtual-time-budget=6000"]
        p = subprocess.run(cmd + (["--screenshot=" + shot] if shot else ["--dump-dom"]) + [pathlib.Path(path).as_uri()], capture_output=True, timeout=90)
        if shot:
            return None
        m = re.search(r'<pre id="KETQUA"[^>]*>([^<]*)</pre>', p.stdout.decode("utf-8", "replace"))
        if not m:
            return {"error": "trang không ra số đo (rc %s): %s" % (p.returncode, p.stderr.decode("utf-8", "replace")[-400:])}
        from urllib.parse import unquote
        return json.loads(unquote(m[1]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def held_bad(got) -> list:
    """Những chỗ hỏng của các hàng lời dài + nhiều nút ([] = đạt)."""
    bad = []
    for n in LONG:
        r = (got.get("rows") or {}).get(n)
        if not r:
            bad.append((n, "không có hàng", got.get("error")))
            continue
        if not r["text"].endswith(TEXT[n]) or r["cut"]:
            bad.append((n, "lời giữ bị cắt"))
        if r["sub"][2] < r["w"] - 12:
            bad.append((n, "lời giữ không rộng hết hàng", round(r["sub"][2]), round(r["w"])))
        out = [b[0] for b in r["btn"] if b[1] < -1 or b[2] > 1]
        if out:
            bad.append((n, "nút lọt ra ngoài khung", out))
        if n in HELD and "Đã kiểm tra xong" not in [b[0] for b in r["btn"]]:
            bad.append((n, "thiếu nút «Đã kiểm tra xong»"))
        low = max(b[4] for b in r["btn"])
        if low > r["sub"][1] + 1 or low > 200:
            bad.append((n, "nút không nằm trên lời giữ, ngay đầu hàng", round(low), round(r["sub"][1])))
        if r["h"] > low + 21 * (len(TEXT[n]) * 6.6 / max(r["w"], 1) + 2):         # (chữ .74rem ≈ 5–6 px một chữ: cao hơn chừng này là chữ đang bị ép thành cột)
            bad.append((n, "hàng cao bất thường", round(r["h"])))
    return bad


def normal_view(got) -> dict:
    """Hàng máy bình thường: chiều cao, chỗ của tên / dòng trạng thái / nút."""
    return {n: [round(x) for x in (r["h"], *r["sub"], *r["name"])] + [[b[0]] + [round(x) for x in b[1:]] for b in r["btn"]] for n, r in (got.get("rows") or {}).items() if n in NORMAL}


def static_part():
    print("== a. Kiểm tĩnh ==")
    css = open(os.path.join(WEB, "style.css"), encoding="utf-8").read()
    js = open(os.path.join(WEB, "groups.js"), encoding="utf-8").read()
    rule = lambda sel: "; ".join(re.findall(r"(?m)^%s \{([^}]*)\}" % re.escape(sel), css))
    ok("flex-wrap: wrap" in rule(".mem-row.stack") and "display: contents" in rule(".mem-row.stack .mem-info") and "flex: 1 0 100%" in rule(".mem-row.stack .mem-sub")
       and "white-space: normal" in rule(".mem-row.stack .mem-sub") and "flex-wrap: wrap" in rule(".mem-row.stack .mem-act") and "flex: 0 1 auto" in rule(".mem-row.stack .mem-act"),
       "hàng máy đang giữ: xuống dòng được, lời giữ chiếm trọn một dòng, cụm nút co được", [rule(".mem-row.stack" + x) for x in ("", " .mem-info", " .mem-sub", " .mem-act")])
    ok(all(k in js for k in BREAK_JS), "mọi máy đang giữ (kể cả máy «chưa rõ», không thuộc nhóm nào) và máy đang treo đơn đều dùng hàng đó")


BREAK_JS = {"isHeld(st) || (!running": "(!running", "(halted || (stAny && stAny.login_hold) ?": "(halted ?"}      # hai điều kiện chọn hàng ở groups.js → bỏ đi từng cái


def main():
    static_part()
    browser = find_browser()
    if not browser:
        print("  (BỎ QUA phần dựng trang: máy không có Edge / Chrome)")
    else:
        print("== b. Dựng trang nhóm không cửa sổ, đo từng hàng máy ==")
        css = open(os.path.join(WEB, "style.css"), encoding="utf-8").read()
        # bản style.css bỏ mọi luật riêng của hàng đang giữ, trừ màu + cho xuống dòng chữ như trước khi sửa
        old = re.sub(r"(?m)^\.mem-row\.(?:halted|stack)[^{]*\{[^}]*\}\n", "", css) + "\n.mem-row.halted .mem-sub { white-space: normal; }\n"
        js = open(os.path.join(WEB, "groups.js"), encoding="utf-8").read()
        for w in WIDTHS:
            got = render(browser, WEB, w)
            ok(got.get("w") == w and not got.get("error"), "%d px: trang dựng được, đúng bề rộng" % w, got.get("error") or got.get("w"))
            ok(held_bad(got) == [], "%d px: máy đang giữ — lời giữ đủ chữ, một dòng riêng rộng hết hàng; mọi nút trong khung, «Đã kiểm tra xong» ở đầu hàng" % w, held_bad(got))
            was = render(browser, WEB, w, swap={"style.css": old})
            ok(len(normal_view(got)) == 2 and normal_view(got) == normal_view(was), "%d px: hàng máy đang chạy / đang nghỉ y như không có luật mới" % w, (normal_view(got), normal_view(was)))
            ok({b[0] for b in held_bad(was)} == set(LONG), "%d px: …tự chứng minh: bỏ luật của các hàng đó → phép kiểm ĐỎ ở cả %d máy" % (w, len(LONG)), held_bad(was))
        for (cut, put), who in zip(BREAK_JS.items(), ("may-chua-ro", "may-treo")):
            got = held_bad(render(browser, WEB, 1280, swap={"groups.js": js.replace(cut, put, 1)}))
            ok({b[0] for b in got} == {who}, "…tự chứng minh: bỏ điều kiện chọn hàng «%s» → ĐỎ đúng máy «%s»" % (cut, who), got)
    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
