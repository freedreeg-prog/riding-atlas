#!/usr/bin/env python3
"""엑셀 여행지 목록(../자전거_여행지도/자전거_여행지_정리.xlsx)에서 앱에 없는 장소를 찾아 추가한다.

  python3 scripts/import_xlsx.py list      앱에 없는 새 줄과 중복으로 판단한 줄을 보여 준다 (아무것도 바꾸지 않음)
  python3 scripts/import_xlsx.py apply     새 줄 중 좌표·분류·추천 시기가 다 있는 줄을 바로 추가한다
                                           (나머지는 'needs_research' 로 남는다 → 밤 작업에서 조사 후 queue.py add)
  python3 scripts/import_xlsx.py sync      새 줄이 하나도 남지 않았을 때만 엑셀을 앱 데이터로 다시 쓴다
  옵션: --xlsx <경로>  다른 엑셀 파일을 읽는다 (시험용)

중복 판단: 같은 장소 ID · 띄어쓰기를 뺀 이름이 같거나 한쪽이 다른 쪽을 포함 · 좌표가 300m 안이고 이름 앞 3글자가 겹침.
엑셀이 열려 있으면(~$ 잠금 파일) 읽기만 하고 sync 는 하지 않는다.
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ATLAS_DIR = os.path.join(os.path.dirname(APP), "자전거_여행지도")
MANAGE = os.path.join(ATLAS_DIR, ".atlas", "manage_atlas.py")
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

# queue.py 의 검증·저장 함수를 그대로 쓴다 (표준 라이브러리 queue 와 이름이 겹쳐 경로로 불러온다)
_spec = importlib.util.spec_from_file_location("atlas_queue", os.path.join(APP, "scripts", "queue.py"))
Q = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(Q)

# 엑셀 머리글 → 장소 속성 (manage_atlas.py 의 열 구성과 같다. 열 순서가 바뀌어도 머리글로 찾는다)
COLS = {
    "장소": "name", "국가": "country", "광역 지역": "region_1", "시·군 / 권역": "region_2",
    "추천 시기": "best_season", "분류": "category", "핵심 볼거리": "main_attraction",
    "라이딩 활용": "cycling_use", "추천 시기 상세": "season_detail", "촬영 포인트": "visual_value",
    "주변 연결": "nearby_relationship", "지형·노면": "terrain_context", "출발 전 확인": "route_checks_required",
    "주소": "address", "위도": "lat", "경도": "lng", "장소 ID": "id",
}
LIST_FIELDS = {"best_season", "category", "route_checks_required"}
COUNTRY = {"한국": "대한민국", "대한민국": "대한민국", "korea": "대한민국", "일본": "일본", "japan": "일본"}


def find_xlsx():
    """원본 엑셀을 찾는다. 구글드라이브 충돌 사본('… (1).xlsx' 등)이 생겨도 원본 이름을 먼저 고른다."""
    import unicodedata
    files = [f for f in os.listdir(ATLAS_DIR) if f.endswith(".xlsx") and not f.startswith((".", "~$"))]
    main = [f for f in files if unicodedata.normalize("NFC", f) == "자전거_여행지_정리.xlsx"]
    if len(files) > 1:
        print(f"[주의] 엑셀이 {len(files)}개 있습니다(드라이브 충돌 사본일 수 있음): {', '.join(files)}", file=sys.stderr)
    if main or files:
        return os.path.join(ATLAS_DIR, (main or sorted(files, key=len))[0])
    sys.exit(f"{ATLAS_DIR} 에서 엑셀 파일을 찾지 못했습니다.")


def is_open_in_excel(path):
    d, b = os.path.split(path)
    return any(f.startswith("~$") and f[2:] in b for f in os.listdir(d))


def read_sheets(path):
    """openpyxl 없이 xlsx 를 읽어 {시트이름: [{열문자: 값}]} 으로 돌려준다."""
    z = zipfile.ZipFile(path)
    names = z.namelist()
    ss = []
    if "xl/sharedStrings.xml" in names:
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(NS + "si"):
            ss.append("".join(t.text or "" for t in si.iter(NS + "t")))
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    target = {r.get("Id"): r.get("Target") for r in rels}
    out = {}
    for s in wb.iter(NS + "sheet"):
        rid = s.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
        p = target[rid].lstrip("/")
        p = p if p.startswith("xl/") else "xl/" + p
        rows = []
        for r in ET.fromstring(z.read(p)).iter(NS + "row"):
            row = {}
            for c in r.iter(NS + "c"):
                col = re.match(r"[A-Z]+", c.get("r")).group()
                v, t = c.find(NS + "v"), c.get("t")
                if t == "s" and v is not None:
                    val = ss[int(v.text)]
                elif t == "inlineStr":
                    val = "".join(x.text or "" for x in c.iter(NS + "t"))
                else:
                    val = v.text if v is not None else None
                if val is not None and str(val).strip():
                    row[col] = str(val).strip()
            rows.append(row)
        out[s.get("name")] = rows
    return out


def table(rows, first_header):
    """머리글 행(첫 칸이 first_header)을 찾아 그 아래 줄들을 {머리글: 값} 으로."""
    for i, r in enumerate(rows):
        if r.get("A") == first_header:
            head = r
            return [{head[k]: v for k, v in row.items() if k in head} for row in rows[i + 1:] if row]
    return []


def split_list(s):
    return [x.strip() for x in re.split(r"\s*[·,、/\n]\s*", s) if x.strip()]


def to_place(row, details):
    p, lat, lng, fid = {}, None, None, None
    for h, v in row.items():
        k = COLS.get(h)
        if not k:
            continue
        if k == "lat":
            lat = float(v)
        elif k == "lng":
            lng = float(v)
        elif k == "id":
            fid = v
        elif k in LIST_FIELDS:
            p[k] = split_list(v)
        else:
            p[k] = v
    if p.get("country"):
        p["country"] = COUNTRY.get(p["country"].lower(), p["country"])
    urls = [d["출처 URL"] for d in details if d.get("출처 URL", "").startswith("http")]
    if urls:
        p["source_url"] = urls[0]
        if len(urls) > 1:
            p["source_urls"] = urls[1:]
    notes = [f"{d['항목']}: {d['내용']}" for d in details if d.get("항목") and d.get("내용")]
    if notes:
        p["xlsx_notes"] = notes
    p["origin"] = "엑셀 목록"
    return fid, lat, lng, p


def norm(s):
    return re.sub(r"[\s·()\-]", "", s or "").lower()


def find_dup(fid, lat, lng, p, feats):
    n = norm(p.get("name"))
    for f in feats:
        q = f["properties"]
        names = [q.get("name"), q.get("short_name"), *(q.get("aliases") or [])]
        if fid and f["id"] == fid:
            return f, "같은 ID"
        for m in map(norm, filter(None, names)):
            if n and (n == m or (min(len(n), len(m)) >= 4 and (n in m or m in n))):
                return f, "같은 이름"
        if lat is not None and lng is not None:
            d = Q.dist_m(f["geometry"]["coordinates"], [lng, lat])
            if d < 300 and (p["name"][:3] in q["name"] or q["name"][:3] in p["name"]):
                return f, f"{int(d)}m 거리·비슷한 이름"
    return None, None


def scan(path):
    sheets = read_sheets(path)
    rows = table(next(iter(sheets.values())), "장소")
    details = table(sheets[list(sheets)[1]], "장소") if len(sheets) > 1 else []
    feats = Q.load()["features"]
    new, dups = [], []
    for row in rows:
        if not row.get("장소"):
            continue
        det = [d for d in details if d.get("장소") == row["장소"] or (row.get("장소 ID") and d.get("장소 ID") == row["장소 ID"])]
        try:
            fid, lat, lng, p = to_place(row, det)
        except ValueError as e:
            new.append({"name": row["장소"], "problem": f"위도·경도 숫자 오류: {e}", "row": row})
            continue
        f, why = find_dup(fid, lat, lng, p, feats)
        if f:
            dups.append({"name": p["name"], "existing": f["id"], "why": why})
            continue
        feat = {"geometry": {"type": "Point", "coordinates": [lng, lat]} if lat is not None and lng is not None else None,
                "properties": p, "xlsx_id": fid}
        missing = [k for k in ("country", "region_1", "category", "best_season", "main_attraction", "cycling_use") if not p.get(k)]
        if feat["geometry"] is None:
            missing.insert(0, "좌표")
        new.append({"name": p["name"], "missing": missing, "feature": feat})
    return new, dups


def id_prefix(p, fid):
    if fid and re.match(r"^(KR|JP)-[A-Za-z0-9-]+$", fid):
        return re.sub(r"-\d{3}$", "", fid)
    return ("KR" if p.get("country") == "대한민국" else "JP") + "-XLSX"


def cmd_apply(path):
    new, dups = scan(path)
    added, research = [], []
    for item in new:
        if item.get("problem") or item["missing"]:
            research.append(item)
            continue
        feat = item["feature"]
        p = feat["properties"]
        feat["id_prefix"] = id_prefix(p, feat.pop("xlsx_id"))
        errs = [e for e in Q.validate(feat) if "source_url" not in e]
        if errs:
            item["missing"] = errs
            research.append(item)
            continue
        data = Q.load()
        prefix = feat.pop("id_prefix")
        fid = f"{prefix}-{Q.next_seq(data):03d}"
        p.setdefault("added_on", Q.datetime.date.today().isoformat())
        p["review_state"] = "unverified"
        p.setdefault("verification_status", "엑셀 목록에서 가져옴 — 사용자 검증 전")
        data["features"].append({"type": "Feature", "id": fid, "geometry": feat["geometry"], "properties": p})
        Q.save(data)
        added.append({"id": fid, "name": p["name"]})
    print(json.dumps({"added": added, "needs_research": research, "duplicates": len(dups)}, ensure_ascii=False, indent=1))


def cmd_sync(path):
    if is_open_in_excel(path):
        sys.exit("엑셀이 열려 있어 다시 쓰지 않습니다. 엑셀을 닫은 뒤 실행하세요.")
    new, _ = scan(path)
    if new:
        sys.exit(f"앱에 아직 없는 줄이 {len(new)}개 있어 엑셀을 다시 쓰지 않습니다 (덮어쓰면 사라짐): " + ", ".join(x["name"] for x in new))
    subprocess.run([sys.executable, MANAGE, "sync-xlsx"], check=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    path = a[a.index("--xlsx") + 1] if "--xlsx" in a else find_xlsx()
    cmd = a[0] if a else "list"
    if cmd == "list":
        new, dups = scan(path)
        print(json.dumps({"xlsx": os.path.basename(path), "new": new, "duplicates": dups}, ensure_ascii=False, indent=1))
    elif cmd == "apply":
        cmd_apply(path)
    elif cmd == "sync":
        cmd_sync(path)
    else:
        print(__doc__)
        sys.exit(1)
