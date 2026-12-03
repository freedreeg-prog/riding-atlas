#!/usr/bin/env python3
"""GPX 코스 폴더를 앱용 경량 GeoJSON으로 변환한다.

사용: python3 scripts/sync_gpx.py [GPX 루트 폴더 ...]
     python3 scripts/sync_gpx.py --uploads-only   (GitHub Action용: 업로드 폴더만 변환, 맥 폴더 코스는 유지)
기본 루트: ../국내코스파일, ../해외코스파일 (앱 폴더 기준)
출력: data/courses/<id>.geojson, data/courses/index.json
앱에서 업로드한 코스(data/courses/uploads/*.gpx)도 함께 변환한다.
"""
import hashlib
import json
import math
import os
import sys
import unicodedata
import xml.etree.ElementTree as ET

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(APP_DIR, "data", "courses")
UPLOAD_DIR = os.path.join(OUT_DIR, "uploads")
DEFAULT_ROOTS = [
    os.path.join(os.path.dirname(APP_DIR), "국내코스파일"),
    os.path.join(os.path.dirname(APP_DIR), "해외코스파일"),
]
TOLERANCE_M = 12  # 경로 단순화 허용 오차(미터)


def nfc(s):
    return unicodedata.normalize("NFC", s)


def haversine(a, b):
    R = 6371000.0
    la1, lo1, la2, lo2 = map(math.radians, (a[1], a[0], b[1], b[0]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def simplify(points, tol):
    """Douglas-Peucker (평면 근사, 미터 단위)."""
    if len(points) < 3:
        return points
    lat0 = math.radians(points[0][1])
    kx, ky = 111320 * math.cos(lat0), 110540
    xy = [(p[0] * kx, p[1] * ky) for p in points]
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        s, e = stack.pop()
        (x1, y1), (x2, y2) = xy[s], xy[e]
        dx, dy = x2 - x1, y2 - y1
        L = dx * dx + dy * dy
        best, idx = 0.0, -1
        for i in range(s + 1, e):
            x, y = xy[i]
            if L == 0:
                d = math.hypot(x - x1, y - y1)
            else:
                t = max(0, min(1, ((x - x1) * dx + (y - y1) * dy) / L))
                d = math.hypot(x - (x1 + t * dx), y - (y1 + t * dy))
            if d > best:
                best, idx = d, i
        if best > tol and idx > 0:
            keep[idx] = True
            stack += [(s, idx), (idx, e)]
    return [p for p, k in zip(points, keep) if k]


def parse_gpx(path):
    tree = ET.parse(path)
    root = tree.getroot()
    ns = root.tag.split("}")[0] + "}" if root.tag.startswith("{") else ""
    name = None
    for tag in (f"{ns}metadata/{ns}name", f"{ns}trk/{ns}name", f"{ns}rte/{ns}name"):
        el = root.find(tag)
        if el is not None and el.text:
            name = el.text.strip()
            break
    pts = []
    for tag in (f".//{ns}trkpt", f".//{ns}rtept"):
        for p in root.iter(tag.replace(".//", "")):
            lat, lon = float(p.get("lat")), float(p.get("lon"))
            ele_el = p.find(f"{ns}ele")
            ele = float(ele_el.text) if ele_el is not None and ele_el.text else None
            pts.append((lon, lat, ele))
        if pts:
            break
    link = root.find(f"{ns}metadata/{ns}link")
    return name, pts, (link.get("href") if link is not None else None)


def elevation_gain(pts):
    eles = [p[2] for p in pts if p[2] is not None]
    if len(eles) < 2:
        return None
    gain, ref = 0.0, eles[0]
    for e in eles[1:]:  # 3m 히스테리시스로 노이즈 제거
        if e - ref > 3:
            gain += e - ref
            ref = e
        elif ref - e > 3:
            ref = e
    return round(gain)


def convert(path, group, rel):
    name, pts, link = parse_gpx(path)
    if len(pts) < 2:
        return None
    name = nfc(name or os.path.splitext(os.path.basename(path))[0])
    dist = sum(haversine(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
    simp = simplify([(p[0], p[1]) for p in pts], TOLERANCE_M)
    cid = "c_" + hashlib.sha1(nfc(rel).encode()).hexdigest()[:10]
    lons, lats = [p[0] for p in simp], [p[1] for p in simp]
    meta = {
        "id": cid,
        "name": name,
        "group": group,
        "file": nfc(rel),
        "distance_km": round(dist / 1000, 1),
        "elevation_gain_m": elevation_gain(pts),
        "bbox": [round(min(lons), 5), round(min(lats), 5), round(max(lons), 5), round(max(lats), 5)],
        "link": link,
        "points": len(simp),
    }
    geo = {
        "type": "Feature",
        "properties": {k: meta[k] for k in ("id", "name", "distance_km", "elevation_gain_m")},
        "geometry": {"type": "LineString", "coordinates": [[round(x, 5), round(y, 5)] for x, y in simp]},
    }
    with open(os.path.join(OUT_DIR, cid + ".geojson"), "w", encoding="utf-8") as f:
        json.dump(geo, f, ensure_ascii=False, separators=(",", ":"))
    return meta


def main():
    uploads_only = "--uploads-only" in sys.argv
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    roots = [] if uploads_only else ([os.path.abspath(r) for r in args] or DEFAULT_ROOTS)
    index_path = os.path.join(OUT_DIR, "index.json")
    old_index = json.load(open(index_path, encoding="utf-8"))["courses"] if os.path.exists(index_path) else []
    os.makedirs(OUT_DIR, exist_ok=True)
    jobs = []
    for root in roots:
        if not os.path.isdir(root):
            print(f"[건너뜀] 폴더 없음: {root}")
            continue
        base = os.path.dirname(root)
        for dp, _, files in os.walk(root):
            for fn in sorted(files):
                if fn.lower().endswith(".gpx") and not fn.startswith("."):
                    full = os.path.join(dp, fn)
                    rel = os.path.relpath(full, base)
                    group = nfc(os.path.relpath(dp, base)).replace(os.sep, " / ")
                    jobs.append((full, group, rel))
    if os.path.isdir(UPLOAD_DIR):
        for fn in sorted(os.listdir(UPLOAD_DIR)):
            if fn.lower().endswith(".gpx"):
                jobs.append((os.path.join(UPLOAD_DIR, fn), "앱 업로드", "uploads/" + fn))

    index, seen = [], set()
    if uploads_only:  # 맥 폴더에서 온 코스는 그대로 둔다
        for m in old_index:
            if m["group"] != "앱 업로드":
                index.append(m)
                seen.add(m["id"] + ".geojson")
    for full, group, rel in jobs:
        try:
            meta = convert(full, group, rel)
        except ET.ParseError as e:
            print(f"[오류] {rel}: {e}")
            continue
        if meta:
            index.append(meta)
            seen.add(meta["id"] + ".geojson")
            print(f"[OK] {meta['name']} · {meta['distance_km']}km · {meta['points']}pt")
    # 원본이 사라진 코스 파일 정리
    for fn in os.listdir(OUT_DIR):
        if fn.endswith(".geojson") and fn not in seen:
            os.remove(os.path.join(OUT_DIR, fn))
    index.sort(key=lambda m: (m["group"], m["name"]))
    with open(index_path, "w", encoding="utf-8") as f:
        json.dump({"courses": index}, f, ensure_ascii=False, indent=1)
    print(f"총 {len(index)}개 코스")


if __name__ == "__main__":
    main()
