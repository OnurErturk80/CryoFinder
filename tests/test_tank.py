import io
import re
from datetime import datetime
from pathlib import Path

import pytest
from openpyxl import load_workbook

from tank_haritasi import onedrive
from tank_haritasi.backup import Backuper, BackupError
from tank_haritasi.changelog import ChangeLog
from tank_haritasi.editor import parse_change, run_changes
from tank_haritasi.excel_api import ExcelApiBackend, probe
from tank_haritasi.graph import ForbiddenOperation, GraphClient
from tank_haritasi.memory import MemoryBackend
from tests.fake_onedrive import FakeOneDrive, make_xlsx

PATH = "TANK_HARITASI_TEST.xlsx"
SEED = {"A1": "Kanister 1", "B1": "Boş", "C3": "=1+1"}


def setup(excel_api=False, files=None):
    fake = FakeOneDrive(files or {PATH: make_xlsx(SEED)}, excel_api=excel_api)
    return fake, GraphClient(lambda: "tok", session=fake, sleep=lambda s: None)


def logger(tmp_path):
    return ChangeLog(tmp_path / "log.jsonl", {"file": PATH})


def test_no_delete_anywhere():
    _, c = setup()
    with pytest.raises(ForbiddenOperation):
        c.request("DELETE", "/me/drive/items/ID1")
    src = "\n".join(p.read_text(encoding="utf-8") for p in Path("tank_haritasi").glob("*.py"))
    methods = set(re.findall(r"""\.request\(\s*["'](\w+)["']""", src))
    assert methods and methods <= {"GET", "POST", "PUT", "PATCH"}
    assert not re.search(r"\.delete\(|os\.remove|unlink|rmtree|shutil\.move", src)


def test_probe_detects_missing_excel_api():
    fake, c = setup(excel_api=False)
    ok, steps = probe(c, "ID1")
    assert not ok and not steps[-1][0]


def test_probe_ok_when_supported():
    fake, c = setup(excel_api=True)
    assert probe(c, "ID1")[0]


def test_parse_change():
    ch = parse_change("Tank1!b3=Yeni = değer")
    assert (ch.sheet, ch.cell, ch.new_value) == ("Tank1", "B3", "Yeni = değer")
    with pytest.raises(ValueError):
        parse_change("B3=1")


def test_memory_flow_backup_commit_log_and_decline(tmp_path):
    fake, c = setup()
    meta, data = onedrive.download_consistent(c, PATH)
    be = MemoryBackend(c, meta, data)
    bk = Backuper(c, "Yedekler", meta["name"], lambda: data, now=lambda: datetime(2026, 10, 9, 12, 0, 0))
    answers = iter([True, False])
    changes = [parse_change("Tank1!B1=Dolu"), parse_change("Tank1!A1=Başka")]
    done = run_changes(be, changes, confirm=lambda q: next(answers), log=logger(tmp_path),
                       ensure_backup=bk.ensure, say=lambda *_: None)
    assert [d.cell for d in done] == ["B1"]
    problems, lost = be.verify(be.serialize())
    assert problems == [] and lost == []
    be.commit(be.serialize())
    wb = load_workbook(io.BytesIO(fake.items[fake.by_path(PATH)]["data"]))
    assert wb["Tank1"]["B1"].value == "Dolu" and wb["Tank1"]["A1"].value == "Kanister 1"
    backup = fake.items[fake.by_path("Yedekler/TANK_HARITASI_TEST_yedek_2026-10-09_120000.xlsx")]
    assert backup["data"] == data  # yedek, değişiklikten ÖNCEKİ içerik
    events = [l for l in (tmp_path / "log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any('"declined"' in e for e in events) and any('"staged"' in e for e in events)
    assert not any(m == "DELETE" for m, _ in fake.log)


def test_etag_conflict_writes_nothing(tmp_path):
    fake, c = setup()
    meta, data = onedrive.download_consistent(c, PATH)
    be = MemoryBackend(c, meta, data)
    be.set_cell("Tank1", "B1", "Benim")
    theirs = make_xlsx({"A1": "Başkasının düzenlemesi"})
    fake.external_edit(PATH, theirs)
    with pytest.raises(onedrive.ConflictError):
        be.commit(be.serialize())
    assert fake.items[fake.by_path(PATH)]["data"] == theirs


def test_no_write_without_approval_or_backup(tmp_path):
    fake, c = setup()
    meta, data = onedrive.download_consistent(c, PATH)
    be = MemoryBackend(c, meta, data)
    # onay yok → yedek de yazma da yok
    run_changes(be, [parse_change("Tank1!B1=X")], confirm=lambda q: False, log=logger(tmp_path),
                ensure_backup=lambda: pytest.fail("yedek istenmemeliydi"), say=lambda *_: None)
    assert be.staged == {}
    # yedek başarısız → yazma yok
    def boom(): raise BackupError("disk dolu")
    with pytest.raises(BackupError):
        run_changes(be, [parse_change("Tank1!B1=X")], confirm=lambda q: True, log=logger(tmp_path),
                    ensure_backup=boom, say=lambda *_: None)
    assert be.staged == {}


def test_formula_cells_and_values_refused(tmp_path):
    fake, c = setup()
    meta, data = onedrive.download_consistent(c, PATH)
    be = MemoryBackend(c, meta, data)
    done = run_changes(be, [parse_change("Tank1!C3=5"), parse_change("Tank1!B1==SUM(A1)")],
                       confirm=lambda q: True, log=logger(tmp_path), ensure_backup=lambda: {"path": "x"},
                       say=lambda *_: None)
    assert done == []


def test_verify_catches_unapproved_diff(tmp_path):
    fake, c = setup()
    meta, data = onedrive.download_consistent(c, PATH)
    be = MemoryBackend(c, meta, data)
    be.set_cell("Tank1", "B1", "ok")
    be.wb["Tank1"]["A1"] = "sızan değişiklik"
    problems, _ = be.verify(be.serialize())
    assert problems == ["Tank1!A1 onaylanmadığı hâlde değişti"]


def test_excel_api_mode_applies_and_logs(tmp_path):
    fake, c = setup(excel_api=True)
    be = ExcelApiBackend(c, "ID1"); be.open()
    bk = Backuper(c, "Yedekler", PATH, lambda: onedrive.download(c, "ID1"))
    done = run_changes(be, [parse_change("Tank1!B1=Excel API")], confirm=lambda q: True,
                       log=logger(tmp_path), ensure_backup=bk.ensure, say=lambda *_: None)
    be.close()
    assert len(done) == 1
    assert load_workbook(io.BytesIO(fake.items["ID1"]["data"]))["Tank1"]["B1"].value == "Excel API"
    assert fake.by_path(next(p for p in [i["path"] for i in fake.items.values()] if p.startswith("Yedekler/T")))


def test_gitignore_protects_secrets():
    text = Path(".gitignore").read_text()
    for pat in (".env", ".token_cache", "degisiklik_kaydi", "*.xlsx"):
        assert pat in text


# ---- arayüz servisi ve yerel sunucu güvenliği
import json
import urllib.error
import urllib.request

from tank_haritasi.service import EditService
from tank_haritasi.webui import make_server, serve_in_thread


def make_service(tmp_path, excel_api=True):
    fake, c = setup(excel_api=excel_api)
    if excel_api:
        be = ExcelApiBackend(c, "ID1")
        data = None
    else:
        meta, data = onedrive.download_consistent(c, PATH)
        be = MemoryBackend(c, meta, data)
    getter = (lambda: data) if data else (lambda: onedrive.download(c, "ID1"))
    bk = Backuper(c, "Yedekler", PATH, getter, now=lambda: datetime(2026, 10, 9, 12, 0, 0))
    return fake, EditService(be, bk, logger(tmp_path), PATH)


def test_service_propose_apply_backup_and_single_use(tmp_path):
    fake, svc = make_service(tmp_path)
    p = svc.propose("Tank1", "B1", "Yeni")
    assert p["ok"] and p["old"] == "Boş" and p["new"] == "Yeni"
    assert not any(v["path"].startswith("Yedekler/T") for v in fake.items.values())  # onaydan önce yedek/yazma yok
    r = svc.apply(p["id"])
    assert r["ok"] and r["backup"].startswith("Yedekler/")
    assert load_workbook(io.BytesIO(fake.items["ID1"]["data"]))["Tank1"]["B1"].value == "Yeni"
    assert not svc.apply(p["id"])["ok"]  # tek kullanımlık


def test_service_refuses_formula_and_detects_stale(tmp_path):
    fake, svc = make_service(tmp_path)
    assert not svc.propose("Tank1", "C3", "5")["ok"]
    assert not svc.propose("Tank1", "B1", "=1+1")["ok"]
    p = svc.propose("Tank1", "B1", "Yeni")
    fake.external_edit(PATH, make_xlsx({"B1": "başkası yazdı"}))
    assert not svc.apply(p["id"])["ok"]
    assert load_workbook(io.BytesIO(fake.items["ID1"]["data"]))["Tank1"]["B1"].value == "başkası yazdı"


def test_service_decline_writes_nothing(tmp_path):
    fake, svc = make_service(tmp_path)
    p = svc.propose("Tank1", "B1", "X")
    svc.decline(p["id"])
    assert not svc.apply(p["id"])["ok"]
    assert "declined" in (tmp_path / "log.jsonl").read_text(encoding="utf-8")


def test_service_memory_commit_flow(tmp_path):
    fake, svc = make_service(tmp_path, excel_api=False)
    svc.apply(svc.propose("Tank1", "B1", "Bellek")["id"])
    assert svc.state()["staged"] == 1
    assert svc.prepare_commit()["ok"]
    assert svc.commit()["ok"]
    assert load_workbook(io.BytesIO(fake.items["ID1"]["data"]))["Tank1"]["B1"].value == "Bellek"
    svc.apply(svc.propose("Tank1", "B1", "İkinci")["id"])
    assert svc.commit()["ok"]  # eTag güncellendiği için ikinci yükleme çakışmaz


def _call(url, token=None, host=None, body=None, origin=None, ctype="application/json"):
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(),
                                 method="POST" if body is not None else "GET")
    if token: req.add_header("X-Session-Token", token)
    if host: req.add_header("Host", host)
    if origin: req.add_header("Origin", origin)
    if body is not None: req.add_header("Content-Type", ctype)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_webui_security_and_happy_path(tmp_path):
    fake, svc = make_service(tmp_path)
    srv, token = make_server(svc, tmp_path / "log.jsonl")
    serve_in_thread(srv)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert _call(base + "/api/state")[0] == 403                                   # anahtarsız
        assert _call(base + "/api/state", token="yanlis")[0] == 403
        assert _call(base + "/api/state", token=token, host="evil.example")[0] == 403  # DNS rebinding
        assert _call(base + "/api/propose", token=token, body={}, origin="http://evil.example")[0] == 403
        assert _call(base + "/api/propose", token=token, body={"sheet": "Tank1", "cell": "B1"}, ctype="text/plain")[0] == 415
        code, page = _call(base + "/")
        assert code == 200 and token in page
        assert json.loads(_call(base + "/api/state", token=token)[1])["mode"] == "excel-api"
        view = json.loads(_call(base + "/api/sheet?name=Tank1", token=token)[1])
        assert view["rows"][0][0] == "Kanister 1"
        p = json.loads(_call(base + "/api/propose", token=token, body={"sheet": "Tank1", "cell": "B1", "value": "Web"})[1])
        assert json.loads(_call(base + "/api/apply", token=token, body={"id": p["id"]})[1])["ok"]
        assert _call(base + "/api/delete", token=token, body={})[0] == 404             # silme ucu yok
    finally:
        srv.shutdown()


def test_profile_hides_personal_data():
    from openpyxl import Workbook
    from openpyxl.styles import PatternFill
    from tank_haritasi.profile import profile_workbook
    wb = Workbook(); ws = wb.active; ws.title = "TANK 1"
    ws["A1"] = "TANK 1"; ws["A3"] = "CANISTER 1"
    for i, h in enumerate(["NO", "SOYAD", "AD", "TARİH", "VİAL"], 1):
        ws.cell(5, i, h)
    for r, (no, soyad, ad, vial) in enumerate([("1A", "GİZLİSOYAD", "GİZLİAD", "RAPIDI 1"),
                                               ("1B", "BAŞKASOYAD", "BAŞKAAD", "VİTRİFİT MAVİ")], 6):
        ws.cell(r, 1, no); ws.cell(r, 2, soyad); ws.cell(r, 3, ad); ws.cell(r, 4, 44597); ws.cell(r, 5, vial)
        ws.cell(r, 5).fill = PatternFill("solid", fgColor="0000FF")
    b = io.BytesIO(); wb.save(b)
    out = "\n".join(profile_workbook(b.getvalue()))
    for secret in ("GİZLİSOYAD", "GİZLİAD", "BAŞKASOYAD", "BAŞKAAD"):
        assert secret not in out
    assert "CANISTER 1" in out and "VİTRİFİT MAVİ" in out and "0000FF" in out and "SOYAD" in out


# ---- harita modeli ve yer önerisi
from tank_haritasi.harita import COLORS, scan_sheet, suggest, summarize, vial_color, vial_text


def make_map_cells():
    """Tek sayfa, TANK 1, iki canister bloğu (sütun A ve I); her blokta 1A..8A (4'er satır)."""
    cells = {(1, 1): "TANK 1", (3, 1): "CANISTER 1", (3, 9): "CANISTER 2"}
    def put(block_col, row, soyad, vial):
        cells[(row, block_col + 1)], cells[(row, block_col + 2)] = soyad, "Ad"
        cells[(row, block_col + 5)], cells[(row, block_col + 6)] = "D5 (4AA)", vial
    for col in (1, 9):
        for g in range(1, 9):
            for k in range(4):
                cells[(5 + (g - 1) * 4 + k, col)] = f"{g}A"
    filled = {1: ["1 RAPIDI 1", "1 RAPIDI 2", "1 RAPIDI 3", "1 RAPIDI 4"],           # 1A dolu (rapidi)
              6: ["1 RAPIDI 1", "1 RAPIDI 2", "1 RAPIDI 3", "1 RAPIDI 4"],           # 6A dolu (rapidi)
              2: ["1 VİTRİFİTMAVİ", "1 RAPIDI 2", "1 RAPIDI 3"],                       # 2A: 1 boş satır, mavi kullanılmış
              4: ["1 CRYOLOCKSARI", "1 VİTRİFİTMAVİ"]}                                   # 4A: 2 boş satır
    for g, vials in filled.items():
        for k, v in enumerate(vials):
            put(1, 5 + (g - 1) * 4 + k, "SOYAD" + "ABCDEFGH"[g - 1], v)
    for g in range(1, 9):  # 2. canister: tamamen boş, ama soyad sütununda yeterli metin olsun diye 5-8. goblet dolu
        if g >= 5:
            for k in range(4):
                put(9, 5 + (g - 1) * 4 + k, "BSOYAD" + "ABCDEFGH"[g - 1], f"1 RAPIDI {k + 1}")
    return cells


def test_vial_helpers():
    assert vial_color("1 VİTRİFİTMAVİ") == "MAVİ" and vial_color("1 CRYOLOCKSARI") == "SARI"
    assert vial_color("1 vitrifityeşil") == "YEŞİL" and vial_color("1 CRYOTOPTURUNCU") == "TURUNCU"
    assert vial_color("1 RAPIDI 1") is None
    assert vial_text("CRYOLOCK", "SARI") == "1 CRYOLOCKSARI"


def test_scan_finds_positions_and_state():
    ps = scan_sheet("S", make_map_cells())
    assert len(ps) == 16 and all(len(p.rows) == 4 for p in ps)
    p = {(x.canister, x.label): x for x in ps}
    assert p[(1, "1A")].free_rows == [] and p[(1, "3A")].free_colors == COLORS
    assert len(p[(1, "2A")].free_rows) == 1 and p[(1, "2A")].free_colors == ["SARI", "YEŞİL", "TURUNCU"]
    assert p[(1, "4A")].used_colors == {"SARI", "MAVİ"} and p[(1, "2A")].tank == 1
    text = "\n".join(summarize(ps))
    assert "SOYAD" not in text and "Canister 1" in text


def test_suggest_two_straws_different_colors_adjacent():
    ps = [p for p in scan_sheet("S", make_map_cells()) if p.canister == 1]
    plan = suggest(ps, 2)[0]
    pl = plan.placements[0]
    assert plan.span == 1 and pl.position.label == "3A" and pl.colors == ["MAVİ", "SARI"]
    assert pl.rows[1].row == pl.rows[0].row + 1  # yan yana satırlar


def test_suggest_never_repeats_color_in_a_goblet_and_spans_neighbours():
    ps = [p for p in scan_sheet("S", make_map_cells()) if p.canister == 1]
    for n in (1, 2, 3, 5, 6):
        for plan in suggest(ps, n, limit=50):
            assert sum(len(pl.rows) for pl in plan.placements) == n
            for pl in plan.placements:
                taken = pl.position.used_colors
                assert len(set(pl.colors)) == len(pl.colors) and not (set(pl.colors) & taken)
                assert all(not r.occupied for r in pl.rows)
            nums = [pl.position.number for pl in plan.placements]
            assert nums == list(range(nums[0], nums[0] + len(nums)))  # komşu gobletler
    five = suggest(ps, 5)[0]
    assert five.span == 2  # 4'ten fazla straw tek goblete sığmaz


def test_suggest_colorless_uses_free_rows_only():
    ps = [p for p in scan_sheet("S", make_map_cells()) if p.canister == 1]
    plan = suggest(ps, 3, colored=False)[0]
    assert plan.placements[0].colors == [None, None, None]


def test_level_comes_from_sheet_and_lower_levels_suggested_first():
    from tank_haritasi.harita import Position, Row
    def pos(sheet, can):
        return Position(sheet, 1, can, "1", 1, "", [Row(i, {}, False, None, "") for i in range(1, 5)])
    ps = [pos("Tank 1-5 üst", 1), pos("TANK 5", 2)]      # canister 1'in ÜST katı, canister 2'nin ALT katı
    assert [p.kat for p in ps] == ["üst", "alt"]
    first = suggest(ps, 2)[0].placements[0].position
    assert first.kat == "alt" and first.canister == 2


def test_tank_marker_in_other_column_is_ignored_and_small_tank_region_skipped():
    cells = make_map_cells()
    cells[(2, 53)] = "TANK 3"                      # küçük tank etiketi (başka sütun) - bölüm başlığı değil
    cells[(30, 1)] = "KÜÇÜK TANK"                  # bu satırdan sonrası haritaya dahil değil
    ps = scan_sheet("S", cells)
    assert {p.tank for p in ps} == {1}
    assert all(p.rows[0].row < 30 for p in ps)


def test_nonstandard_positions_are_never_suggested():
    from tank_haritasi.harita import Position, Row
    odd = Position("S", 1, 1, "9", 9, "", [Row(1, {}, False, None, "")])
    assert not odd.standard and suggest([odd], 1) == []


def test_layout_detail_and_rapidi_not_unknown():
    from tank_haritasi.harita import describe_layout
    cells = make_map_cells()
    ps = scan_sheet("S", cells)
    text = "\n".join(describe_layout("S", cells, ps))
    assert "A1='TANK 1'" in text and "A3='CANISTER 1'" in text and "satır 5–36" in text and "SOYAD" not in text
    assert next(p for p in ps if p.canister == 1 and p.label == "1A").unknown_occupied == 0  # rapidi renksiz, belirsiz değil


# ---- yeni hasta kaydı
def make_map_xlsx(sheet="TANK 5"):
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active; ws.title = sheet
    for (r, c), v in make_map_cells().items():
        ws.cell(r, c, v)
    ws.cell(5, 5, date(2025, 1, 2)); ws.cell(5, 5).number_format = "dd.mm.yyyy"   # biçim referansı (1A'nın ilk satırı)
    b = io.BytesIO(); wb.save(b); return b.getvalue()


from datetime import date


def make_reg_service(tmp_path, excel_api=True):
    fake = FakeOneDrive({PATH: make_map_xlsx()}, excel_api=excel_api)
    c = GraphClient(lambda: "tok", session=fake, sleep=lambda s: None)
    if excel_api:
        be, data = ExcelApiBackend(c, "ID1"), None
    else:
        meta, data = onedrive.download_consistent(c, PATH)
        be = MemoryBackend(c, meta, data)
    getter = (lambda: data) if data else (lambda: onedrive.download(c, "ID1"))
    bk = Backuper(c, "Yedekler", PATH, getter, now=lambda: datetime(2026, 10, 9, 12, 0, 0))
    return fake, EditService(be, bk, logger(tmp_path), PATH)


def sheet_of(fake):
    return load_workbook(io.BytesIO(fake.items["ID1"]["data"]))["TANK 5"]


PATIENT = {"soyad": "yılmaz", "ad": "ayşe", "esi": "", "tarih": "2026-10-09"}


def reg_req(devices=("CRYOLOCK", "CRYOLOCK"), hucre="D5 (4AA)", tanks=(1,), patient=PATIENT, sample="embryo", **extra):
    req = {"sample": sample, "tanks": list(tanks), "patient": patient,
           "straws": [{"device": d, "hucre": hucre} for d in devices]}
    req.update(extra)
    return req


def items_of(plan):
    return [{"color": it["color"], "hucre": it["hucre"]} for pl in plan["placements"] for it in pl["items"]]


def test_registration_end_to_end_excel_api(tmp_path):
    fake, svc = make_reg_service(tmp_path)
    assert [t["id"] for t in svc.reg_options()["tanks"]] == [1]
    sug = svc.reg_suggest(reg_req())
    assert sug["ok"] and 1 <= len(sug["plans"]) <= 3
    plan = sug["plans"][0]
    pl = plan["placements"][0]
    assert len(plan["placements"]) == 1 and "Goblet 4A" in pl["title"]       # yarı dolu goblet önce doldurulur
    assert [(it["pos"], it["color"], it["vial"]) for it in pl["items"]] == [
        (3, "TURUNCU", "1 CRYOLOCKTURUNCU 3"), (4, "YEŞİL", "1 CRYOLOCKYEŞİL 4")]   # renk gobletteki sıraya göre, sonda sıra no
    assert any("Yarı dolu" in w for w in pl["why"])
    prev = svc.reg_preview(plan["id"], items_of(plan))
    assert prev["ok"] and prev["count"] == 10                                  # 2 straw × (soyad, ad, tarih, hücre, vial)
    assert not any(v["path"].startswith("Yedekler/T") for v in fake.items.values())   # onaydan önce yazma/yedek yok
    res = svc.reg_apply(prev["id"])
    assert res["ok"] and res["backup"].startswith("Yedekler/")
    ws = sheet_of(fake)
    r0, r1 = [it["row"] for it in pl["items"]]
    assert (ws.cell(r0, 2).value, ws.cell(r0, 3).value) == ("YILMAZ", "AYŞE")            # Türkçe büyük harf
    assert ws.cell(r0, 7).value == "1 CRYOLOCKTURUNCU 3" and ws.cell(r1, 7).value == "1 CRYOLOCKYEŞİL 4"
    assert r1 == r0 + 1                                                                    # yan yana
    from datetime import datetime as _dt
    assert ws.cell(r0, 5).value in (46304, 46304.0, _dt(2026, 10, 9))                      # 2026-10-09 gerçek tarih (seri no)
    assert ws.cell(r0, 5).number_format == "dd.mm.yyyy"                                    # biçim komşu tarih hücresinden kopyalandı
    assert "registration" in (tmp_path / "log.jsonl").read_text(encoding="utf-8")
    assert not svc.reg_apply(prev["id"])["ok"]                                             # tek kullanımlık


def test_registration_validation(tmp_path):
    fake, svc = make_reg_service(tmp_path)
    assert not svc.reg_suggest(reg_req(patient={**PATIENT, "soyad": ""}))["ok"]
    assert not svc.reg_suggest(reg_req(patient={**PATIENT, "tarih": "09.10.2026"}))["ok"]
    assert not svc.reg_suggest(reg_req(tanks=()))["ok"]
    assert not svc.reg_suggest(reg_req(devices=("BILINMEYEN",)))["ok"]
    assert not svc.reg_suggest(reg_req(hucre="=1+1"))["ok"]
    assert not svc.reg_suggest(reg_req(devices=("CRYOLOCK",) * 13))["ok"]
    assert not svc.reg_suggest(reg_req(sample="bilinmeyen"))["ok"]
    plan = svc.reg_suggest(reg_req())["plans"][0]
    its = items_of(plan)
    assert not svc.reg_preview(plan["id"], [its[0], its[0]])["ok"]                                  # aynı renk iki kez
    assert not svc.reg_preview(plan["id"], [{"color": "MAVİ", "hucre": "D5"}, its[1]])["ok"]        # MAVİ bu gobletta kullanımda
    assert not svc.reg_preview(plan["id"], [{"color": "MOR", "hucre": "D5"}, its[1]])["ok"]
    assert not svc.reg_preview(plan["id"], [{"color": its[0]["color"], "hucre": "=1+1"}, its[1]])["ok"]
    assert not svc.reg_preview(plan["id"], its[:1])["ok"] and not svc.reg_preview("yok", its)["ok"]
    ok = svc.reg_preview(plan["id"], [{"color": it["color"], "hucre": ""} for it in its])          # HÜCRE boş olabilir (mevcut araç gibi)
    assert ok["ok"] and ok["count"] == 8


def test_registration_aborts_if_rows_filled_meanwhile(tmp_path):
    fake, svc = make_reg_service(tmp_path)
    plan = svc.reg_suggest(reg_req())["plans"][0]
    rows = [it["row"] for it in plan["placements"][0]["items"]]
    prev = svc.reg_preview(plan["id"], items_of(plan))
    wb = load_workbook(io.BytesIO(fake.items["ID1"]["data"]))
    wb["TANK 5"].cell(rows[1], 2).value = "BAŞKASI"              # biri aynı satıra yazdı
    b = io.BytesIO(); wb.save(b); fake.external_edit(PATH, b.getvalue())
    res = svc.reg_apply(prev["id"])
    assert not res["ok"] and "Hiçbir şey yazılmadı" in res["message"]
    assert sheet_of(fake).cell(rows[0], 2).value is None


def test_registration_memory_mode_stages_then_commits(tmp_path):
    fake, svc = make_reg_service(tmp_path, excel_api=False)
    plan = svc.reg_suggest(reg_req(devices=("VİTRİFİT",) * 3))["plans"][0]
    row0 = plan["placements"][0]["items"][0]["row"]
    prev = svc.reg_preview(plan["id"], items_of(plan))
    assert svc.reg_apply(prev["id"])["ok"] and svc.state()["staged"] == prev["count"]
    assert sheet_of(fake).cell(row0, 2).value is None            # henüz yüklenmedi
    assert svc.commit()["ok"]
    assert sheet_of(fake).cell(row0, 2).value == "YILMAZ"


def test_registration_http_endpoints(tmp_path):
    fake, svc = make_reg_service(tmp_path)
    srv, token = make_server(svc, tmp_path / "log.jsonl"); serve_in_thread(srv)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert _call(base + "/api/reg/options")[0] == 403
        opts = json.loads(_call(base + "/api/reg/options", token=token)[1])
        assert opts["tanks"][0]["id"] == 1 and "CRYOLOCK" in opts["devices"]
        sug = json.loads(_call(base + "/api/reg/suggest", token=token, body=reg_req(devices=("CRYOLOCK",)))[1])
        assert sug["ok"] and sug["plans"]
    finally:
        srv.shutdown()


# ---- hasta çıkarma (hücre temizleme)
def register_patient(svc, devices=("CRYOLOCK", "CRYOLOCK")):
    plan = svc.reg_suggest(reg_req(devices=devices))["plans"][0]
    prev = svc.reg_preview(plan["id"], items_of(plan))
    assert svc.reg_apply(prev["id"])["ok"]
    return [it["row"] for pl in plan["placements"] for it in pl["items"]]


def test_removal_clears_cells_keeps_label_makes_backup_and_logs(tmp_path):
    fake, svc = make_reg_service(tmp_path)
    rows = register_patient(svc)
    n_backups = lambda: sum(v["path"].startswith("Yedekler/T") for v in fake.items.values())
    hits = svc.rem_search("yilmaz")["hits"]                      # 'yilmaz' ~ 'YILMAZ' (Türkçe harf duyarsız)
    assert [h["row"] for h in hits] == rows and hits[0]["ad"] == "AYŞE" and hits[0]["kat"] == "alt"
    prev = svc.rem_preview([{"sheet": h["sheet"], "row": h["row"], "col": h["col"]} for h in hits])
    assert prev["ok"] and prev["rows"] == 2 and prev["count"] == 10 and all(c["new"] == "" for c in prev["changes"])
    before = fake.items["ID1"]["data"]
    res = svc.rem_apply(prev["id"])
    assert res["ok"] and res["count"] == 10
    ws = sheet_of(fake)
    for r in rows:
        assert [ws.cell(r, c).value for c in range(2, 8)] == [None] * 6      # SOYAD..VİAL boş
        assert ws.cell(r, 1).value == "4A"                                      # NO etiketi kalır
    assert svc.rem_search("yilmaz")["hits"] == []
    log = (tmp_path / "log.jsonl").read_text(encoding="utf-8")
    assert '"removal"' in log and "YILMAZ" in log                               # eski değerler kayıtta
    assert n_backups() >= 1 and fake.log and not any(m == "DELETE" for m, _ in fake.log)


def test_removal_frees_the_color_again(tmp_path):
    fake, svc = make_reg_service(tmp_path)
    rows = register_patient(svc)
    hits = svc.rem_search("yilmaz")["hits"]
    svc.rem_apply(svc.rem_preview([{"sheet": h["sheet"], "row": h["row"], "col": h["col"]} for h in hits])["id"])
    plan = svc.reg_suggest(reg_req())["plans"][0]
    assert [it["row"] for it in plan["placements"][0]["items"]] == rows
    assert [it["color"] for it in plan["placements"][0]["items"]] == ["TURUNCU", "YEŞİL"]        # boşalan renkler yeniden kullanılabilir


def test_removal_partial_selection_and_validation(tmp_path):
    fake, svc = make_reg_service(tmp_path)
    rows = register_patient(svc)
    first = svc.rem_search("yilmaz")["hits"][0]
    sheet, col = first["sheet"], first["col"]
    assert not svc.rem_search("y")["ok"]                                          # çok kısa
    assert not svc.rem_preview([])["ok"]
    assert not svc.rem_preview([{"sheet": sheet, "row": 999, "col": col}])["ok"]              # olmayan satır
    assert not svc.rem_preview([{"sheet": sheet, "row": rows[0], "col": col}] * 2)["ok"]
    assert not svc.rem_preview([{"sheet": sheet, "row": rows[0], "col": 9}])["ok"]                # başka blok: o satır boş  # yinelenen
    prev = svc.rem_preview([{"sheet": sheet, "row": rows[0], "col": col}])        # yalnızca ilk straw
    assert svc.rem_apply(prev["id"])["ok"]
    ws = sheet_of(fake)
    assert ws.cell(rows[0], 2).value is None and ws.cell(rows[1], 2).value == "YILMAZ"
    assert not svc.rem_apply(prev["id"])["ok"]                                    # tek kullanımlık


def test_removal_aborts_when_row_changed_before_approval(tmp_path):
    fake, svc = make_reg_service(tmp_path)
    rows = register_patient(svc)
    first = svc.rem_search("yilmaz")["hits"][0]
    prev = svc.rem_preview([{"sheet": first["sheet"], "row": rows[0], "col": first["col"]}])
    wb = load_workbook(io.BytesIO(fake.items["ID1"]["data"]))
    wb["TANK 5"].cell(rows[0], 2).value = "BAŞKASI"
    b = io.BytesIO(); wb.save(b); fake.external_edit(PATH, b.getvalue())
    res = svc.rem_apply(prev["id"])
    assert not res["ok"] and "Hiçbir şey silinmedi" in res["message"]
    assert sheet_of(fake).cell(rows[0], 2).value == "BAŞKASI"


def test_removal_memory_mode_and_http(tmp_path):
    fake, svc = make_reg_service(tmp_path, excel_api=False)
    rows = register_patient(svc)
    assert svc.commit()["ok"]
    hits = svc.rem_search("ayşe")["hits"]
    assert len(hits) == 2
    prev = svc.rem_preview([{"sheet": h["sheet"], "row": h["row"], "col": h["col"]} for h in hits])
    assert svc.rem_apply(prev["id"])["ok"] and svc.commit()["ok"]
    assert sheet_of(fake).cell(rows[0], 2).value is None
    srv, token = make_server(svc, tmp_path / "log.jsonl"); serve_in_thread(srv)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert _call(base + "/api/rem/search", body={"q": "ab"})[0] == 403
        ok = json.loads(_call(base + "/api/rem/search", token=token, body={"q": "soyad"})[1])
        assert ok["ok"]
    finally:
        srv.shutdown()


def test_sheet_view_can_return_whole_sheet(tmp_path):
    fake, svc = make_reg_service(tmp_path)
    v = svc.sheet_view("TANK 5", 1, 5000)
    assert v["max_row"] >= 36 and len(v["rows"]) == v["max_row"] and v["row0"] == 1


# ---- görsel tank haritası
def make_two_level_xlsx():
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active; ws.title = "TANK 1+2+3"
    for (r, c), v in make_map_cells().items():
        ws.cell(r, c, v)
    up = wb.create_sheet("Tank 1-5 üst")                      # üst kat: adında "üst" geçen sayfa
    for (r, c), v in make_map_cells().items():
        up.cell(r, c, v)
    for k in range(4):                                         # üstte 3. goblet 2 straw ile doldurulmuş
        pass
    up.cell(13, 2, "UYELIK"); up.cell(13, 3, "Ad"); up.cell(13, 6, "D5 (4AA)"); up.cell(13, 7, "1 VİTRİFİTYEŞİL")
    b = io.BytesIO(); wb.save(b); return b.getvalue()


def make_viz_service(tmp_path):
    fake = FakeOneDrive({PATH: make_two_level_xlsx()}, excel_api=True)
    c = GraphClient(lambda: "tok", session=fake, sleep=lambda s: None)
    bk = Backuper(c, "Yedekler", PATH, lambda: onedrive.download(c, "ID1"))
    return fake, EditService(ExcelApiBackend(c, "ID1"), bk, logger(tmp_path), PATH)


def test_map_view_structure_states_and_no_names(tmp_path):
    fake, svc = make_viz_service(tmp_path)
    m = svc.map_view(1)
    assert m["ok"] and m["has_ust"] and [c["canister"] for c in m["canisters"]] == [1, 2]
    g = {x["n"]: x for x in m["canisters"][0]["goblets"]}
    assert len(g) == 8
    assert [s["state"] for s in g[1]["alt"]["slots"]] == ["rapidi"] * 4
    assert [s["state"] for s in g[2]["alt"]["slots"]] == ["color", "rapidi", "rapidi", "empty"]
    assert g[2]["alt"]["slots"][0]["color"] == "MAVİ" and g[3]["alt"]["slots"][0]["state"] == "empty"
    assert g[3]["ust"]["slots"][0]["state"] == "color" and g[3]["ust"]["slots"][0]["color"] == "YEŞİL"   # üst kat ayrı sayfadan
    st = m["stats"]
    assert st["slots"] == sum(len(x["slots"]) for c in m["canisters"] for gg in c["goblets"]
                              for x in (gg["alt"], gg["ust"]) if x)
    assert st["MAVİ"] >= 1 and st["free"] >= 1
    assert "SOYAD" not in json.dumps(m, ensure_ascii=False) and "UYELIK" not in json.dumps(m, ensure_ascii=False)  # adlar yok


def test_map_slot_and_find(tmp_path):
    fake, svc = make_viz_service(tmp_path)
    sid = next(s["id"] for c in svc.map_view(1)["canisters"] for gg in c["goblets"]
               for x in (gg["alt"], gg["ust"]) if x for s in x["slots"] if s["state"] == "color" and s["color"] == "MAVİ")
    d = svc.map_slot(sid)
    assert d["ok"] and d["soyad"] == "SOYADA" or d["soyad"].startswith("SOYAD")
    assert not svc.map_slot("bozuk")["ok"] and not svc.map_slot("1:1:YOKSAYFA")["ok"]
    hits = svc.map_find("uyelik", 1)
    assert hits["ok"] and len(hits["hits"]) == 1 and "UYELIK" not in json.dumps(hits, ensure_ascii=False)
    assert svc.map_find("uyelik", 5)["hits"] == [] and not svc.map_find("u")["ok"]
    assert svc.map_view(9)["ok"] is False


def test_map_endpoints_require_token(tmp_path):
    fake, svc = make_viz_service(tmp_path)
    srv, token = make_server(svc, tmp_path / "log.jsonl"); serve_in_thread(srv)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert _call(base + "/api/map?tank=1")[0] == 403
        assert _call(base + "/api/map/find", body={"q": "ab"})[0] == 403
        assert json.loads(_call(base + "/api/map?tank=1", token=token)[1])["ok"]
    finally:
        srv.shutdown()


def test_page_sends_selected_rows_per_page_to_server():
    """'Tümü' seçimi sunucuya gerçekten iletilmeli (sabit 50 kalmamalı)."""
    from tank_haritasi.webui import PAGE
    assert "rows=50" not in PAGE and 'rows=${$("per").value}' in PAGE
    for v in ("50", "100", "250", "5000"):
        assert f'<option value="{v}">' in PAGE


def test_sheet_view_serves_requested_row_counts(tmp_path):
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active; ws.title = "BUYUK"
    for r in range(1, 596):
        for c in range(1, 60):
            if (r + c) % 3:
                ws.cell(r, c, f"r{r}c{c}")
    b = io.BytesIO(); wb.save(b)
    fake = FakeOneDrive({PATH: b.getvalue()}, excel_api=True)
    cl = GraphClient(lambda: "tok", session=fake, sleep=lambda s: None)
    svc = EditService(ExcelApiBackend(cl, "ID1"), Backuper(cl, "Yedekler", PATH, lambda: b.getvalue()), logger(tmp_path), PATH)
    assert len(svc.sheet_view("BUYUK", 1, 50)["rows"]) == 50
    assert len(svc.sheet_view("BUYUK", 1, 250)["rows"]) == 250
    whole = svc.sheet_view("BUYUK", 1, 5000)
    assert len(whole["rows"]) == 595 and whole["max_row"] == 595 and whole["max_col"] == 59
    assert len(svc.sheet_view("BUYUK", 551, 100)["rows"]) == 45        # son sayfa


# ---- kapatma ucu, sabit port, başlatma dosyaları
def test_shutdown_endpoint_stops_server_and_requires_token(tmp_path):
    fake, svc = make_viz_service(tmp_path)
    srv, token = make_server(svc, tmp_path / "log.jsonl")
    t = serve_in_thread(srv)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    assert _call(base + "/api/shutdown", body={})[0] == 403 and t.is_alive()
    assert json.loads(_call(base + "/api/shutdown", token=token, body={})[1])["ok"]
    t.join(timeout=5)
    assert not t.is_alive()
    srv.server_close()


def test_preferred_port_falls_back_when_busy(tmp_path):
    fake, svc = make_viz_service(tmp_path)
    first, _ = make_server(svc, tmp_path / "log.jsonl")
    busy = first.server_address[1]
    second, _ = make_server(svc, tmp_path / "log.jsonl", port=busy)      # tercih edilen port dolu
    assert second.server_address[1] != busy
    first.server_close(); second.server_close()


def test_launchers_exist_and_are_executable_where_needed():
    import os, stat
    cmd = Path("Tank Haritasi.command")
    assert cmd.exists() and os.access(cmd, os.X_OK) and cmd.read_text(encoding="utf-8").startswith("#!/bin/bash")
    assert "tank_haritasi gui" in cmd.read_text(encoding="utf-8") and "--only-binary=:all:" in cmd.read_text(encoding="utf-8")
    assert "tank_haritasi gui" in Path("Tank Haritasi.bat").read_text(encoding="utf-8")


def test_page_has_no_innerhtml_and_is_mobile_ready():
    from tank_haritasi.page import PAGE
    assert "innerHTML" not in PAGE and "outerHTML" not in PAGE and "document.write" not in PAGE
    assert 'name="viewport"' in PAGE and "@media(max-width:700px)" in PAGE and "env(safe-area-inset-bottom)" in PAGE


def test_client_id_tolerates_pasted_brackets_and_quotes(monkeypatch, tmp_path):
    from tank_haritasi.config import ConfigError, load_config
    gid = "cbd065f9-97f9-4e0d-a508-0fd18fafcfd1"
    empty = tmp_path / "bos.env"; empty.write_text("", encoding="utf-8")
    for raw in (gid, f"<{gid}>", f'"{gid}"', f"  <{gid}> "):
        monkeypatch.setenv("AZURE_CLIENT_ID", raw)
        assert load_config(empty).client_id == gid
    monkeypatch.setenv("AZURE_CLIENT_ID", "00000000-bozuk")
    with pytest.raises(ConfigError):
        load_config(empty)


# ---- standart olmayan düzenler (etiketsiz satırlar, tek satırlık gobletler, boş canister) görünür kalmalı
def make_odd_cells():
    cells = make_map_cells()
    cells[(50, 1)], cells[(52, 1)], cells[(52, 9)] = "TANK 2", "CANISTER 1", "CANISTER 2"
    for k, r in enumerate((54, 55, 56)):             # Tank 2 / canister 1: NO etiketi olmayan dolu satırlar
        cells[(r, 2)], cells[(r, 3)] = "ETIKETSIZ" + "ABC"[k], "Ad"
        cells[(r, 6)], cells[(r, 7)] = "D5", "1 CRYOTOPMAVİ"
    for n, r in enumerate((54, 55, 56), 1):          # Tank 2 / canister 2: goblet başına TEK satır
        cells[(r, 9)], cells[(r, 10)], cells[(r, 11)] = str(n), "TEKSOYAD" + "ABC"[n - 1], "Ad"
        cells[(r, 14)], cells[(r, 15)] = "D5", "1 RAPIDI 1"
    cells[(70, 1)], cells[(72, 1)], cells[(72, 9)] = "TANK 3", "CANISTER 1", "CANISTER 2"   # içi boş canister'lar
    return cells


def make_odd_service(tmp_path):
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active; ws.title = "TANK 1+2+3"
    for (r, c), v in make_odd_cells().items():
        ws.cell(r, c, v)
    b = io.BytesIO(); wb.save(b)
    fake = FakeOneDrive({PATH: b.getvalue()}, excel_api=True)
    cl = GraphClient(lambda: "tok", session=fake, sleep=lambda s: None)
    bk = Backuper(cl, "Yedekler", PATH, lambda: onedrive.download(cl, "ID1"))
    return fake, EditService(ExcelApiBackend(cl, "ID1"), bk, logger(tmp_path), PATH)


def test_scan_keeps_unlabelled_and_single_row_records():
    from tank_haritasi.harita import scan_sheet_full
    ps, marks = scan_sheet_full("S", make_odd_cells())
    loose = [p for p in ps if p.loose]
    assert len(loose) == 1 and (loose[0].tank, loose[0].canister) == (2, 1) and len(loose[0].rows) == 3
    assert not loose[0].standard and loose[0].rows[0].color == "MAVİ"
    singles = [p for p in ps if (p.tank, p.canister) == (2, 2)]
    assert len(singles) == 3 and all(len(p.rows) == 1 and not p.standard for p in singles)
    assert {(1, 1), (1, 2), (2, 1), (2, 2), (3, 1), (3, 2)} <= marks
    assert all(p.standard for p in ps if p.tank == 1)                    # tank 1 etkilenmedi


def test_map_view_shows_every_canister_with_patients(tmp_path):
    fake, svc = make_odd_service(tmp_path)
    m = svc.map_view(2)
    c = {x["canister"]: x for x in m["canisters"]}
    assert set(c) == {1, 2}
    assert c[1]["goblets"] == [] and len(c[1]["loose"]) == 1 and len(c[1]["loose"][0]["slots"]) == 3
    assert [g["n"] for g in c[2]["goblets"]] == [1, 2, 3] and all(g["alt"]["odd"] for g in c[2]["goblets"])
    assert m["stats"]["odd"] == 6 and m["stats"]["MAVİ"] == 3
    m3 = svc.map_view(3)
    assert {x["canister"] for x in m3["canisters"]} == {1, 2} and all(x["note"] for x in m3["canisters"])
    assert svc.map_view(1)["ok"] and [t["id"] for t in svc.reg_options()["tanks"]] == [1]            # öneri yalnızca standart konumları kullanır
    blob = json.dumps(m, ensure_ascii=False)
    assert "ETIKETSIZ" not in blob and "TEKSOYAD" not in blob                      # adlar harita verisinde yok


def test_unlabelled_patients_are_searchable_and_removable(tmp_path):
    fake, svc = make_odd_service(tmp_path)
    hits = svc.rem_search("etiketsizb")["hits"]
    assert len(hits) == 1 and hits[0]["tank"] == 2 and hits[0]["canister"] == 1
    prev = svc.rem_preview([{"sheet": hits[0]["sheet"], "row": hits[0]["row"], "col": hits[0]["col"]}])
    assert prev["ok"] and svc.rem_apply(prev["id"])["ok"]
    assert svc.rem_search("etiketsizb")["hits"] == [] and len(svc.rem_search("etiketsiza")["hits"]) == 1
    slot = svc.map_view(2)["canisters"][0]["loose"][0]["slots"][0]
    assert svc.map_slot(slot["id"])["ok"]


def test_map_tank_list_includes_tanks_without_standard_positions(tmp_path):
    fake, svc = make_odd_service(tmp_path)
    o = svc.reg_options()
    assert [t["id"] for t in o["tanks"]] == [1]                      # yer önerisi yalnızca standart konumu olan tanklar
    assert [t["id"] for t in o["map_tanks"]] == [1, 2, 3]            # harita: konumu veya canister işareti olan her tank


# ---- mevcut kullanılan araçla (artifact) aynı kurallar: planlayıcı
from datetime import date as _date

from tank_haritasi.harita import (DEVICES, find_small_tank_col, parse_date, scan_extra, scan_layout, tank_label)
from tank_haritasi.planner import plan_embryo, plan_sperm

PAT = {"soyad": "TESTSOYAD", "ad": "TESTAD", "esi": "", "tarih": _date(2026, 10, 9)}


def straws(*devices):
    return [{"device": d, "hucre": "D5"} for d in devices]


def test_colors_follow_slot_position_and_vial_has_slot_number():
    ps = scan_sheet("TANK 5", make_map_cells())
    empty = [p for p in ps if p.canister == 2 and p.number <= 4]            # canister 2'nin boş gobletleri
    plan = plan_embryo(ps, empty, PAT, straws("CRYOLOCK", "VİTRİFİT", "CRYOLOCK", "CRYOLOCK"))[0]
    assert len(plan.placements) == 1
    assert [(i.pos, i.color) for i in plan.placements[0].items] == [(1, "MAVİ"), (2, "SARI"), (3, "TURUNCU"), (4, "YEŞİL")]
    assert [i.vial for i in plan.placements[0].items] == [
        "1 CRYOLOCKMAVİ 1", "1 VİTRİFİTSARI 2", "1 CRYOLOCKTURUNCU 3", "1 CRYOLOCKYEŞİL 4"]


def test_used_position_colour_falls_back_to_next_free_colour():
    ps = scan_sheet("TANK 5", make_map_cells())
    g4a = [p for p in ps if p.canister == 1 and p.label == "4A"]               # 4A: SARI ve MAVİ kullanımda, boş satırlar 3-4
    plan = plan_embryo(ps, g4a, PAT, straws("CRYOLOCK", "CRYOLOCK"))[0]
    assert [(i.pos, i.color) for i in plan.placements[0].items] == [(3, "TURUNCU"), (4, "YEŞİL")]


def test_rapid_and_coloured_straws_never_share_a_goblet():
    ps = scan_sheet("TANK 5", make_map_cells())
    cands = [p for p in ps if p.canister == 1]
    for plan in plan_embryo(ps, cands, PAT, straws("CRYOLOCK", "CRYOLOCK"), 10):
        assert all(pl.position.group_type != "rapid" for pl in plan.placements)       # renkli straw rapidi olan bölüme girmez
    for plan in plan_embryo(ps, cands, PAT, straws("RAPIDI", "RAPIDI"), 10):
        for pl in plan.placements:
            assert pl.position.group_type in ("rapid", "empty")                       # rapidi renkli bölüme girmez
            assert all(i.color is None and i.vial.startswith("1 RAPIDI ") for i in pl.items)
    mixed = plan_embryo(ps, cands, PAT, straws("RAPIDI", "CRYOLOCK"))[0]               # renkliler önce, rapidi sonra
    assert [i.device for pl in mixed.placements for i in pl.items] == ["CRYOLOCK", "RAPIDI"]


def test_partial_group_preferred_over_opening_a_new_one():
    ps = scan_sheet("TANK 5", make_map_cells())
    cands = [p for p in ps if p.canister == 1 and p.group_type != "rapid"]
    plan = plan_embryo(ps, cands, PAT, straws("CRYOLOCK", "CRYOLOCK"))[0]
    pl = plan.placements[0]
    assert pl.position.label == "4A" and any("yeni grup açılmaz" in w for w in pl.why) and any("tam doldurur" in w for w in pl.why)


def _with_patient(cells, row, soyad, ad, vial):
    cells = dict(cells)
    cells[(row, 2)], cells[(row, 3)], cells[(row, 7)] = soyad, ad, vial
    return cells


def test_same_patient_group_is_preferred():
    cells = _with_patient(make_map_cells(), 29, "ASDF", "QWER", "1 CRYOLOCKMAVİ 1")      # 7A'nın 1. satırı
    ps = scan_sheet("TANK 5", cells)
    cands = [p for p in ps if p.canister == 1 and p.group_type != "rapid"]
    plan = plan_embryo(ps, cands, {**PAT, "soyad": "asdf", "ad": "qwer"}, straws("CRYOLOCK"))[0]   # harf/büyüklük duyarsız
    pl = plan.placements[0]
    assert pl.position.label == "7A" and any("Aynı hastanın 1 straw" in w for w in pl.why)
    assert pl.items[0].pos == 2 and pl.items[0].color == "SARI"


def test_sibling_half_of_same_goblet_is_preferred():
    cells = make_map_cells()
    for r in range(29, 33):                                                           # alt katta 7A tamamen bu hastanın
        cells = _with_patient(cells, r, "ASDF", "QWER", f"1 CRYOLOCK{['MAVİ','SARI','TURUNCU','YEŞİL'][r - 29]} {r - 28}")
    alt = scan_sheet("TANK 5", cells)
    ust = scan_sheet("TANK 5 ÜST", make_map_cells())
    allp = alt + ust
    cands = [p for p in allp if p.canister == 1 and p.label in ("7A", "8A") and p.capacity > 0]   # alt 7A dolu; üst 7A kardeş
    plan = plan_embryo(allp, cands, {**PAT, "soyad": "ASDF", "ad": "QWER"}, straws("CRYOLOCK"))[0]
    pl = plan.placements[0]
    assert (pl.position.kat, pl.position.label) == ("üst", "7A") and any("alt bölümünde bu hasta var" in w for w in pl.why)


def test_split_across_groups_is_penalised_and_warned():
    ps = scan_sheet("TANK 5", make_map_cells())
    cands = [p for p in ps if p.canister == 2 and p.number <= 4]                       # 4 boş goblet
    single = plan_embryo(ps, cands, PAT, straws(*["CRYOLOCK"] * 4))[0]
    six = plan_embryo(ps, cands, PAT, straws(*["CRYOLOCK"] * 6))
    assert len(single.placements) == 1 and not single.warnings
    assert len(six[0].placements) == 2 and any("farklı gruba bölünüyor" in w for w in six[0].warnings)
    sigs = ["+".join(sorted(pl.position.pid for pl in p.placements)) for p in six]
    assert len(sigs) == len(set(sigs)) and len(six) <= 3


def test_no_place_gives_unplaced_warning():
    ps = scan_sheet("TANK 5", make_map_cells())
    plans = plan_embryo(ps, [p for p in ps if p.canister == 1 and p.label == "4A"], PAT, straws(*["CRYOLOCK"] * 3))
    assert plans and plans[0].unplaced == 1 and any("uygun yer bulunamadı" in w for w in plans[0].warnings)


# ---- özel düzenler: Tank 4 (harf+Ü/A), sperm sayfaları (harf satırları / pozisyonlar), küçük tank
HDR = ["NO", "SOYAD", "AD", "EŞİ", "TARİH", "HÜCRE", "VİAL"]


def block_cells(blocks, col=2, start=1):
    """blocks: [(canister_no, [etiketler])]; her blok için başlık satırı + etiket satırları."""
    cells, row = {}, start
    for cn, labs in blocks:
        cells[(row, col - 1)] = cn
        for i, h in enumerate(HDR):
            cells[(row, col + i)] = h
        for k, lab in enumerate(labs):
            cells[(row + 1 + k, col)] = lab
        row += len(labs) + 2
    return cells


def test_scan_extra_goblets_with_upper_and_lower_parts_like_tank4():
    labs = ["KU"] * 4 + ["KA"] * 4 + ["LU"] * 4 + ["LA"] * 4
    cells = block_cells([(1, labs)])
    cells[(2, 3)], cells[(2, 4)], cells[(2, 8)] = "ASIL", "KISI", "1 CRYOLOCKMAVİ 1"       # K üst katın 1. satırı dolu
    ps, marks = scan_layout("TANK 4", cells)
    assert {(p.tank, p.canister, p.label, p.kat, p.kind) for p in ps} == {
        (4, 1, "K", "üst", "goblet"), (4, 1, "K", "alt", "goblet"), (4, 1, "L", "üst", "goblet"), (4, 1, "L", "alt", "goblet")}
    ku = next(p for p in ps if p.label == "K" and p.kat == "üst")
    ka = next(p for p in ps if p.label == "K" and p.kat == "alt")
    assert ku.goblet_key == ka.goblet_key and ku.standard and ku.occupied_count == 1 and ku.capacity == 3
    assert tank_label(4) == "Tank 4" and (4, 1) in marks


def test_scan_extra_list_and_pos_kinds_for_sperm_sheets():
    lst = block_cells([(1, list("ABCDEF")), (2, list("ABC"))])
    ps, _ = scan_layout("YENİ SPERM", lst)
    assert {p.kind for p in ps} == {"list"} and {p.tank for p in ps} == {101} and {p.canister for p in ps} == {1, 2}
    assert len(ps) == 9 and all(p.max_fill == 1 and p.capacity == 1 for p in ps)
    pos = block_cells([(1, ["A1", "A2", "A3", "A4", "B1", "B2", "B3", "B4"])])
    ps2, _ = scan_layout("Sayfa1", pos)
    assert {(p.kind, p.label, len(p.rows)) for p in ps2} == {("pos", "A", 4), ("pos", "B", 4)} and {p.tank for p in ps2} == {102}


def test_small_tank_block_next_to_main_layout_is_found():
    cells = make_map_cells()
    cells[(2, 52)] = "KÜÇÜK TANK"                                  # AZ2 gibi etiketler
    cells[(3, 52)] = "CANİSTER 1"
    cells[(4, 52)], cells[(4, 53)] = "HARF", "SOYAD"
    for k, lab in enumerate("ABCD"):
        cells[(5 + k, 52)] = lab
    cells[(9, 52)] = "CANİSTER 2"
    for k, lab in enumerate("ABC"):
        cells[(10 + k, 52)] = lab
    assert find_small_tank_col({k: str(v) for k, v in cells.items()}) == 52
    ps, marks = scan_layout("TANK 1+2+3", cells)
    small = [p for p in ps if p.tank == 103]
    assert {p.canister for p in small} == {1, 2} and all(p.kind == "list" for p in small) and (103, 1) in marks
    assert len([p for p in ps if p.tank == 1 and not p.loose]) == 16               # ana düzen etkilenmedi


def test_sperm_plan_list_rows_hold_all_vials_in_one_line():
    lst = block_cells([(1, list("ABCDEF"))])
    lst[(2, 3)], lst[(2, 4)] = "DOLU", "KISI"                    # A satırı dolu
    ps, _ = scan_layout("YENİ SPERM", lst)
    plan = plan_sperm(ps, [p for p in ps if p.standard], PAT, {"hucre": "EJAKÜLAT-CA", "vials": 3, "note": "(100 MİLYON)"})[0]
    pl = plan.placements[0]
    assert len(plan.placements) == 1 and pl.position.kind == "list" and pl.position.label != "A"
    assert pl.items[0].vial == "3 (100 MİLYON)" and pl.items[0].hucre == "EJAKÜLAT-CA" and pl.items[0].color is None


def test_sperm_plan_pos_kind_uses_one_row_per_vial():
    pos = block_cells([(1, ["A1", "A2", "A3", "A4", "B1", "B2", "B3", "B4"])])
    ps, _ = scan_layout("Sayfa1", pos)
    plan = plan_sperm(ps, ps, PAT, {"hucre": "TESE", "vials": 3, "note": ""})[0]
    assert len(plan.placements) == 1 and [i.vial for i in plan.placements[0].items] == ["1", "1", "1"]


def test_parse_date_text_formats():
    assert parse_date("07.02.2022") == _date(2022, 2, 7) and parse_date("2022-02-07 00:00:00") == _date(2022, 2, 7)
    assert parse_date("7/2/2022") is None or parse_date("07/02/2022") == _date(2022, 2, 7)
    assert parse_date("anlamsız") is None and parse_date("") is None


# ---- hizmet katmanı: sperm kaydı ve hasta aramada kelime/tarih eşleşmesi
def make_sperm_service(tmp_path):
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active; ws.title = "YENİ SPERM"
    cells = block_cells([(1, list("ABCDEF"))])
    cells[(2, 3)], cells[(2, 4)], cells[(2, 8)] = "DOLUSOYAD", "DOLUAD", "5"
    for (r, c), v in cells.items():
        ws.cell(r, c, v)
    b = io.BytesIO(); wb.save(b)
    fake = FakeOneDrive({PATH: b.getvalue()}, excel_api=True)
    cl = GraphClient(lambda: "tok", session=fake, sleep=lambda s: None)
    bk = Backuper(cl, "Yedekler", PATH, lambda: onedrive.download(cl, "ID1"))
    return fake, EditService(ExcelApiBackend(cl, "ID1"), bk, logger(tmp_path), PATH)


def test_service_sperm_registration_writes_one_line_with_vial_count(tmp_path):
    fake, svc = make_sperm_service(tmp_path)
    o = svc.reg_options()
    assert o["tanks"] == [{"id": 101, "label": "Yeni sperm", "free": 5}]
    sug = svc.reg_suggest({"sample": "sperm", "tanks": [101], "patient": PATIENT,
                           "sperm": {"hucre": "EJAKÜLAT-CA", "vials": 2, "note": "(ÇOK AZ)"}})
    assert sug["ok"]
    plan = sug["plans"][0]
    it = plan["placements"][0]["items"][0]
    prev = svc.reg_preview(plan["id"], [{"color": None, "hucre": "EJAKÜLAT-CA"}])
    assert prev["ok"] and svc.reg_apply(prev["id"])["ok"]
    ws = load_workbook(io.BytesIO(fake.items["ID1"]["data"]))["YENİ SPERM"]
    assert [ws.cell(it["row"], c).value for c in (3, 4, 7, 8)] == ["YILMAZ", "AYŞE", "EJAKÜLAT-CA", "2 (ÇOK AZ)"]
    assert svc.reg_options()["tanks"][0]["free"] == 4                                  # bir satır doldu


def test_patient_search_uses_all_words_and_optional_date(tmp_path):
    fake, svc = make_reg_service(tmp_path)
    register_patient(svc)
    assert len(svc.rem_search("yilmaz ayse")["hits"]) == 2                              # kelimeler sırasız, hepsi gerekli
    assert svc.rem_search("yilmaz mehmet")["hits"] == []
    assert len(svc.rem_search("yil", "2026-10-09")["hits"]) == 2
    assert svc.rem_search("yilmaz", "2025-01-01")["hits"] == []
    assert len(svc.rem_search("", "2026-10-09")["hits"]) == 2                           # yalnızca tarihle de aranır
    assert not svc.rem_search("")["ok"] and not svc.rem_search("y")["ok"]
    assert len(svc.map_find("ayşe yılmaz", 1, "2026-10-09")["hits"]) == 2


# ---- telefondan (Wi-Fi) erişim
def _req(port, path, *, method="GET", body=None, host=None, token=None, cookie=None, origin=None):
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    hdr = {"Host": host or f"127.0.0.1:{port}", "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)"}
    data = None
    if body is not None:
        data = json.dumps(body).encode(); hdr["Content-Type"] = "application/json"
    if token: hdr["X-Session-Token"] = token
    if cookie: hdr["Cookie"] = cookie
    if origin: hdr["Origin"] = origin
    c.request(method if body is None else "POST", path, body=data, headers=hdr)
    r = c.getresponse()
    out = (r.status, r.read().decode("utf-8", "replace"), dict(r.getheaders()))
    c.close()
    return out


@pytest.fixture
def phone_server(tmp_path, monkeypatch):
    from tank_haritasi import telefon, webui
    from tank_haritasi.telefon import PhoneAccess
    monkeypatch.setattr(telefon, "lan_addresses", lambda: ["192.168.1.50"])
    remote = {"on": False}
    monkeypatch.setattr(webui, "is_local_peer", lambda ip: not remote["on"])
    fake, svc = make_viz_service(tmp_path)
    phone = PhoneAccess(tmp_path / "cihazlar.json")
    srv, token = make_server(svc, tmp_path / "log.jsonl", phone=phone)
    serve_in_thread(srv)
    port = srv.server_address[1]
    lan = f"192.168.1.50:{port}"
    yield srv, token, port, lan, remote, phone, tmp_path
    srv.shutdown(); srv.server_close()


def test_default_server_stays_local_only(tmp_path):
    fake, svc = make_viz_service(tmp_path)
    srv, token = make_server(svc, tmp_path / "log.jsonl")
    serve_in_thread(srv)
    try:
        assert srv.server_address[0] == "127.0.0.1"
        port = srv.server_address[1]
        st = json.loads(_req(port, "/api/telefon", token=token)[1])
        assert st["enabled"] is False
        assert "Telefon erişimi kapalı" in _req(port, "/api/telefon/yeni", body={}, token=token)[1]
        assert _req(port, "/eslestir?k=x")[0] == 404
    finally:
        srv.shutdown(); srv.server_close()


def test_unpaired_phone_sees_no_data_or_token(phone_server):
    srv, token, port, lan, remote, phone, _ = phone_server
    assert srv.server_address[0] == "0.0.0.0"
    remote["on"] = True
    code, page, _ = _req(port, "/", host=lan)
    assert code == 200 and token not in page and "henüz bağlı değil" in page
    assert _req(port, "/api/state", host=lan, token=token)[0] == 403          # anahtarı bilse bile çerez yok
    assert _req(port, "/api/state", host="evil.example", token=token)[0] == 403
    assert _req(port, "/api/shutdown", host=lan, token=token, body={})[0] == 403
    # simge ve manifest herkese açık, veri içermez
    s, body, h = _req(port, "/manifest.webmanifest", host=lan)
    assert s == 200 and json.loads(body)["display"] == "standalone"
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", port); c.request("GET", "/icon-180.png", headers={"Host": lan})
    r = c.getresponse(); png = r.read(); c.close()
    assert r.status == 200 and png.startswith(b"\x89PNG") and r.getheader("Content-Type") == "image/png"


def test_pair_with_code_then_use_app_from_phone(phone_server):
    srv, token, port, lan, remote, phone, tmp_path = phone_server
    pr = json.loads(_req(port, "/api/telefon/yeni", body={}, token=token)[1])        # bilgisayardan
    assert pr["ok"] and len(pr["code"]) == 6 and pr["url"] == f"http://{lan}/" and pr["qr"].startswith("data:image/svg")
    remote["on"] = True
    assert _req(port, "/api/telefon/yeni", host=lan, body={}, token=token)[0] == 403   # telefondan yeni kod üretilemez
    s, body, h = _req(port, "/api/eslestir", host=lan, origin=f"http://{lan}", body={"code": pr["code"]})
    assert json.loads(body)["ok"] and "HttpOnly" in h["Set-Cookie"]
    cookie = h["Set-Cookie"].split(";")[0]
    devtoken = cookie.split("=", 1)[1]
    code, page, _ = _req(port, "/", host=lan, cookie=cookie)
    assert code == 200 and token in page and '"remote": true' in page
    assert _req(port, "/api/state", host=lan, cookie=cookie, token=token)[0] == 200
    assert _req(port, "/api/state", host=lan, cookie=cookie)[0] == 403                # oturum anahtarı yine gerekli
    assert _req(port, "/api/shutdown", host=lan, cookie=cookie, token=token, body={})[0] == 403
    assert _req(port, "/api/telefon/kaldir", host=lan, cookie=cookie, token=token, body={})[0] == 403
    assert _req(port, "/api/telefon", host=lan, cookie=cookie, token=token)[0] == 403
    # kod tek kullanımlık
    assert not json.loads(_req(port, "/api/eslestir", host=lan, body={"code": pr["code"]})[1])["ok"]
    # diskte anahtarın kendisi değil yalnızca özeti
    stored = (tmp_path / "cihazlar.json").read_text(encoding="utf-8")
    assert devtoken not in stored and "iPhone" in stored
    # program yeniden açılınca da eşleşme geçerli
    from tank_haritasi.telefon import PhoneAccess
    assert PhoneAccess(tmp_path / "cihazlar.json").check(devtoken)
    # bilgisayardan tümünü kaldır
    remote["on"] = False
    lst = json.loads(_req(port, "/api/telefon", token=token)[1])
    assert len(lst["devices"]) == 1 and lst["devices"][0]["label"] == "iPhone"
    assert json.loads(_req(port, "/api/telefon/kaldir", body={}, token=token)[1])["removed"] == 1
    remote["on"] = True
    assert _req(port, "/api/state", host=lan, cookie=cookie, token=token)[0] == 403


def test_qr_link_pairs_once_and_redirects(phone_server):
    srv, token, port, lan, remote, phone, _ = phone_server
    key = phone.new_pairing()["key"]
    remote["on"] = True
    s, _, h = _req(port, f"/eslestir?k={key}", host=lan)
    assert s == 303 and h["Location"] == "/" and h["Set-Cookie"].startswith("th_cihaz=")
    s, page, h2 = _req(port, f"/eslestir?k={key}", host=lan)
    assert s == 200 and "Set-Cookie" not in h2 and "süresi dolmuş" in page
    assert _req(port, "/eslestir?k=yanlis", host=lan)[0] == 200


def test_pairing_code_attempt_limit_and_expiry(tmp_path):
    from tank_haritasi.telefon import MAX_ATTEMPTS, PAIR_TTL, PhoneAccess
    now = [1000.0]
    pa = PhoneAccess(tmp_path / "c.json", clock=lambda: now[0])
    code = pa.new_pairing()["code"]
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(MAX_ATTEMPTS):
        assert pa.pair(code=wrong) is None
    assert pa.pair(code=code) is None                       # çok fazla deneme: kod iptal
    code = pa.new_pairing()["code"]
    now[0] += PAIR_TTL + 1
    assert pa.pair(code=code) is None                       # süresi doldu
    code = pa.new_pairing()["code"]
    assert pa.pair(code=code) and not pa.check("uydurma") and not pa.check(None)


def test_phone_launchers_pass_flag():
    assert "--telefon" in Path("Tank Haritasi Telefon.command").read_text(encoding="utf-8")
    assert "--telefon" in Path("Tank Haritasi Telefon.bat").read_text(encoding="utf-8")
    import os
    assert os.access("Tank Haritasi Telefon.command", os.X_OK)
    assert '"$@"' in Path("Tank Haritasi.command").read_text(encoding="utf-8")
    assert "gui %*" in Path("Tank Haritasi.bat").read_text(encoding="utf-8")


# ---- kendi başına çalışan uygulama (docs/)
def test_standalone_app_is_built_from_source_and_needs_no_internet():
    import subprocess, sys
    before = {p: p.read_bytes() for p in Path("docs").rglob("*") if p.is_file()}
    subprocess.run([sys.executable, "yapit/uygulama_olustur.py"], check=True, capture_output=True)
    after = {p: p.read_bytes() for p in Path("docs").rglob("*") if p.is_file()}
    assert before == after, "docs/ güncel değil: python yapit/uygulama_olustur.py çalıştırın"
    html = Path("docs/index.html").read_text(encoding="utf-8")
    assert "cdnjs" not in html and "https://" not in html.split("<script>")[0]       # dış kütüphane yok
    assert 'vendor/xlsx.full.min.js' in html and 'apple-mobile-web-app-capable' in html
    assert json.loads(Path("docs/manifest.webmanifest").read_text(encoding="utf-8"))["display"] == "standalone"
    sw = Path("docs/sw.js").read_text(encoding="utf-8")
    assert "vendor/jszip.min.js" in sw and ".xlsx" not in sw.split("const FILES")[1].split("\n")[0]


def test_pc_package_has_launchers_icons_and_app():
    import subprocess, sys, zipfile
    subprocess.run([sys.executable, "yapit/uygulama_olustur.py", "--paket"], check=True, capture_output=True)
    z = zipfile.ZipFile("dist/Tank-Haritasi-bilgisayar.zip")
    names = set(z.namelist())
    root = "Tank Haritası/"
    for need in ("uygulama/index.html", "uygulama/vendor/xlsx.full.min.js", "uygulama/windows/kurulum.ps1",
                 "uygulama/windows/tank-haritasi.ico", "Windows kurulum.cmd", "BENİ OKU.txt",
                 "Tank Haritası.app/Contents/Info.plist", "Tank Haritası.app/Contents/MacOS/TankHaritasi",
                 "Tank Haritası.app/Contents/Resources/AppIcon.icns"):
        assert root + need in names, need
    exe = z.getinfo(root + "Tank Haritası.app/Contents/MacOS/TankHaritasi")
    assert (exe.external_attr >> 16) & 0o111                                   # Mac'te çalıştırılabilir
    assert z.read(root + "uygulama/windows/tank-haritasi.ico")[:4] == b"\x00\x00\x01\x00"
    assert z.read(root + "Tank Haritası.app/Contents/Resources/AppIcon.icns")[:4] == b"icns"
    assert not any(n.endswith((".xlsx", ".jsonl", ".env")) or "AZURE" in n for n in names)   # veri/gizli bilgi yok
