#!/usr/bin/env python3
"""장소 사진 관리 (위키미디어 공용 = 자유 라이선스 사진).

  python3 scripts/photos.py candidates [장소ID ...]   위키미디어 후보 수집 → data/photo_candidates.json
  python3 scripts/photos.py tourapi [장소ID ...]      한국관광공사 TourAPI 후보 추가 (기본: 사진 없는 한국 장소)
  python3 scripts/photos.py apply                     data/photo_picks.json 의 선택을 내려받아
                                                      photos/<장소ID>/ 에 저장하고 places.geojson 갱신

photo_picks.json 형식: { "장소ID": ["File:....jpg" 또는 "TourAPI:...", ...] }  (앞의 것이 대표 사진)
TourAPI 키 (저장소에 넣지 않음):
  관광정보  ~/.config/riding-atlas/tourapi.key       또는 TOURAPI_KEY
  관광사진  ~/.config/riding-atlas/tourapi_photo.key 또는 TOURAPI_PHOTO_KEY
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.error
import urllib.request

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLACES = os.path.join(APP, "data", "places.geojson")
CANDS = os.path.join(APP, "data", "photo_candidates.json")
PICKS = os.path.join(APP, "data", "photo_picks.json")
QUERIES = os.path.join(APP, "data", "photo_queries.json")
PHOTO_DIR = os.path.join(APP, "photos")
API = "https://commons.wikimedia.org/w/api.php"
UA = {"User-Agent": "RidingAtlas/0.1 (personal travel map; python-urllib)"}
SKIP = re.compile(r"(map|logo|locator|location|sign|signboard|안내|지도|표지|\.svg|\.tif|\.pdf|diagram|plan\b)", re.I)


def get(params):
    params = {**params, "format": "json", "formatversion": "2"}
    url = API + "?" + urllib.parse.urlencode(params)
    for attempt in range(6):
        try:
            time.sleep(1.2)  # 위키미디어 요청 간격 준수
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 5:
                raise
            time.sleep(int(e.headers.get("Retry-After") or 0) or 15 * (attempt + 1))
        except Exception:
            if attempt == 5:
                raise
            time.sleep(3)


def strip_html(s):
    return re.sub(r"<[^>]+>", "", s or "").strip()


def info_of(page):
    ii = (page.get("imageinfo") or [{}])[0]
    meta = ii.get("extmetadata", {})
    return {
        "title": page["title"],
        "thumb": ii.get("thumburl"),
        "url": ii.get("url"),
        "page": ii.get("descriptionurl"),
        "w": ii.get("width"),
        "h": ii.get("height"),
        "mime": ii.get("mime"),
        "artist": strip_html(meta.get("Artist", {}).get("value"))[:80],
        "license": strip_html(meta.get("LicenseShortName", {}).get("value")),
        "desc": strip_html(meta.get("ImageDescription", {}).get("value"))[:160],
    }


IIPROP = {"prop": "imageinfo|coordinates", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": "320",
          "iiextmetadatafilter": "Artist|LicenseShortName|ImageDescription"}


def candidates_for(f):
    p = f["properties"]
    lng, lat = f["geometry"]["coordinates"]
    out, seen = [], set()

    def add(pages, how):
        for pg in pages:
            if pg["title"] in seen or SKIP.search(pg["title"]):
                continue
            inf = info_of(pg)
            if inf["mime"] not in ("image/jpeg", "image/png", "image/webp") or (inf["w"] or 0) < 640:
                continue
            seen.add(pg["title"])
            inf["how"] = how
            out.append(inf)

    # 1) 이름 검색 (한국어 이름·별칭)
    names = [p.get("name"), p.get("short_name"), *(p.get("aliases") or [])]
    extra = json.load(open(QUERIES, encoding="utf-8")) if os.path.exists(QUERIES) else {}
    for key, qs in extra.items():
        if not key.startswith("_") and key in p.get("name", ""):
            names += qs
    for q in dict.fromkeys(n for n in names if n):
        r = get({"action": "query", "generator": "search", "gsrnamespace": "6", "gsrsearch": q, "gsrlimit": "12", **IIPROP})
        add(r.get("query", {}).get("pages", []), f"검색:{q}")
    # 2) 좌표 주변 (2km)
    r = get({"action": "query", "generator": "geosearch", "ggsnamespace": "6", "ggscoord": f"{lat}|{lng}",
             "ggsradius": "2000", "ggslimit": "24", **IIPROP})
    add(r.get("query", {}).get("pages", []), "주변 2km")
    return out[:30]


def cmd_candidates(ids):
    data = json.load(open(PLACES, encoding="utf-8"))
    cands = json.load(open(CANDS, encoding="utf-8")) if os.path.exists(CANDS) else {}
    for f in data["features"]:
        if ids and f["id"] not in ids:
            continue
        try:
            cands[f["id"]] = {"name": f["properties"]["name"], "items": candidates_for(f)}
        except Exception as e:
            print(f"[오류] {f['properties']['name']}: {e}")
            continue
        print(f"{len(cands[f['id']]['items']):2d}  {f['properties']['name']}")
        time.sleep(0.3)
    json.dump(cands, open(CANDS, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


# ---------- 한국관광공사 TourAPI (공공누리) ----------
TOUR_BASE = "https://apis.data.go.kr/B551011"
KEY_FILE = os.path.expanduser("~/.config/riding-atlas/tourapi.key")          # 국문 관광정보 서비스
PHOTO_KEY_FILE = os.path.expanduser("~/.config/riding-atlas/tourapi_photo.key")  # 관광사진 정보 (별도 키)


def tour_key(photo=False):
    env, path = ("TOURAPI_PHOTO_KEY", PHOTO_KEY_FILE) if photo else ("TOURAPI_KEY", KEY_FILE)
    k = os.environ.get(env) or (open(path).read().strip() if os.path.exists(path) else "")
    if not k:
        if photo:
            raise urllib.error.HTTPError("", 0, "관광사진 키 없음", {}, None)
        sys.exit(f"TourAPI 키가 없습니다. {path} 에 키를 저장하거나 {env} 환경변수를 설정하세요.")
    return k


def tour_get(path, params):
    key = tour_key(photo=path.startswith("PhotoGallery"))
    # 인코딩된 키(% 포함)는 그대로, 디코딩 키는 인코딩해서 붙인다
    key_q = key if "%" in key else urllib.parse.quote(key, safe="")
    q = urllib.parse.urlencode({"MobileOS": "ETC", "MobileApp": "RidingAtlas", "_type": "json", "numOfRows": "20", "pageNo": "1", **params})
    url = f"{TOUR_BASE}/{path}?serviceKey={key_q}&{q}"
    time.sleep(0.4)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        raw = r.read().decode("utf-8")
    try:
        body = json.loads(raw)["response"]["body"]
    except (ValueError, KeyError):
        raise RuntimeError(f"TourAPI 응답 오류: {raw[:200]}")
    items = (body.get("items") or {}) if isinstance(body.get("items"), dict) else {}
    it = items.get("item") or []
    return it if isinstance(it, list) else [it]


KOGL = {"Type1": "공공누리 제1유형(출처표시)", "Type3": "공공누리 제3유형(출처표시·변경금지)"}


def tour_candidates_for(f):
    p = f["properties"]
    lng, lat = f["geometry"]["coordinates"]
    out, seen = [], set()

    def add(url, credit, how, desc, license_):
        if not url or url in seen:
            return
        seen.add(url)
        out.append({"title": "TourAPI:" + hashlib.sha1(url.encode()).hexdigest()[:12], "thumb": url, "url": url,
                    "page": None, "artist": credit, "license": license_, "desc": desc[:160], "how": how, "src": "tourapi"})

    # 관광지 검색: 키워드 + 좌표 주변 3km
    spots = []
    for kw in dict.fromkeys(x for x in (p.get("short_name"), p.get("name"), *(p.get("aliases") or [])) if x):
        spots += [(s, f"관광정보:{kw}") for s in tour_get("KorService2/searchKeyword2", {"keyword": kw})]
    spots += [(s, "관광정보:주변 3km") for s in tour_get("KorService2/locationBasedList2",
                                                     {"mapX": str(lng), "mapY": str(lat), "radius": "3000", "arrange": "E"})]
    done = set()
    for s, how in spots:
        cid = s.get("contentid")
        if not cid or cid in done:
            continue
        done.add(cid)
        title = s.get("title", "")
        for im in tour_get("KorService2/detailImage2", {"contentId": cid, "imageYN": "Y"}):
            lic = im.get("cpyrhtDivCd") or ""
            if lic not in KOGL:
                continue
            add(im.get("originimgurl"), "한국관광공사", how, title, KOGL[lic])
        if len(done) >= 8:
            break
    # 관광사진 갤러리
    for kw in dict.fromkeys(x for x in (p.get("short_name"), p.get("name")) if x):
        try:
            gal = tour_get("PhotoGalleryService1/gallerySearchList1", {"keyword": kw})
        except urllib.error.HTTPError as e:  # 갤러리 미신청·미승인이면 건너뜀
            print(f"   (관광사진 갤러리 사용 불가: HTTP {e.code})")
            break
        for g in gal:
            add(g.get("galWebImageUrl"), f"한국관광공사 · {g.get('galPhotographer') or ''}".strip(" ·"),
                f"관광사진:{kw}", g.get("galTitle", ""), KOGL["Type1"])
    # 이름으로 찾은 관광정보·관광사진을 앞에, 주변 3km 결과를 뒤에 두고 자른다
    out.sort(key=lambda it: it["how"].endswith("주변 3km"))
    return out[:40]


def cmd_tourapi(ids):
    data = json.load(open(PLACES, encoding="utf-8"))
    cands = json.load(open(CANDS, encoding="utf-8")) if os.path.exists(CANDS) else {}
    for f in data["features"]:
        p = f["properties"]
        if ids:
            if f["id"] not in ids:
                continue
        elif p.get("country") != "대한민국" or p.get("photos"):
            continue
        try:
            items = tour_candidates_for(f)
        except Exception as e:
            print(f"[오류] {p['name']}: {e}")
            continue
        entry = cands.setdefault(f["id"], {"name": p["name"], "items": []})
        entry["items"] = [x for x in entry["items"] if x.get("src") != "tourapi"] + items
        print(f"{len(items):2d}  {p['name']}")
    json.dump(cands, open(CANDS, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def download(url, path):
    req = urllib.request.Request(url, headers=UA)
    for attempt in range(6):
        try:
            time.sleep(1.5)
            with urllib.request.urlopen(req, timeout=60) as r, open(path, "wb") as f:
                f.write(r.read())
            return
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 5:
                raise
            time.sleep(int(e.headers.get("Retry-After") or 0) or 20 * (attempt + 1))


def resize(src, dst, size, quality):
    subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", str(quality), "-Z", str(size), src, "--out", dst],
                   check=True, capture_output=True)


def file_key(title):
    return hashlib.sha1(title.encode()).hexdigest()[:10]


def cmd_apply():
    data = json.load(open(PLACES, encoding="utf-8"))
    picks = json.load(open(PICKS, encoding="utf-8"))
    cands = json.load(open(CANDS, encoding="utf-8")) if os.path.exists(CANDS) else {}
    for f in data["features"]:
        titles = picks.get(f["id"])
        if not titles:
            continue
        commons = [t for t in titles if t.startswith("File:")]
        pages = {}
        if commons:
            r = get({"action": "query", "titles": "|".join(commons), "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata",
                     "iiurlwidth": "1280", "iiextmetadatafilter": "Artist|LicenseShortName|ImageDescription"})
            pages = {pg["title"]: pg for pg in r["query"]["pages"]}
        local = {it["title"]: it for it in cands.get(f["id"], {}).get("items", [])}
        folder = os.path.join(PHOTO_DIR, f["id"])
        os.makedirs(folder, exist_ok=True)
        photos, keep = [], set()
        for t in titles:
            if t.startswith("File:"):
                pg = pages.get(t) or pages.get(t.replace("_", " "))
                if not pg or "imageinfo" not in pg:
                    print(f"[없음] {t}")
                    continue
                inf, ii = info_of(pg), pg["imageinfo"][0]
                url = ii.get("thumburl") or ii["url"]
                credit = " · ".join(x for x in (inf["artist"], inf["license"]) if x) or "Wikimedia Commons"
                source = inf["page"]
            else:
                it = local.get(t)
                if not it:
                    print(f"[없음] {t}")
                    continue
                url = it["url"]
                credit = " · ".join(x for x in (it["artist"], it["license"]) if x)
                source = it.get("page") or "https://api.visitkorea.or.kr"
            k = file_key(t)
            big, small = os.path.join(folder, f"{k}.jpg"), os.path.join(folder, f"{k}_t.jpg")
            keep |= {f"{k}.jpg", f"{k}_t.jpg"}
            if not (os.path.exists(big) and os.path.exists(small)):  # 이미 받은 사진은 건너뜀
                tmp = os.path.join(folder, f".tmp-{k}")
                download(url, tmp)
                resize(tmp, big, 1200, 72)
                resize(tmp, small, 240, 70)
                os.remove(tmp)
            rel = f"photos/{f['id']}/{k}"
            photos.append({"src": rel + ".jpg", "thumb": rel + "_t.jpg", "credit": credit, "source": source})
        for fn in os.listdir(folder):  # 선택에서 빠진 사진 정리
            if fn not in keep:
                os.remove(os.path.join(folder, fn))
        f["properties"]["photos"] = photos
        print(f"[OK] {f['properties']['name']} · {len(photos)}장")
    tmp = PLACES + ".tmp"
    json.dump(data, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, PLACES)


def migrate_numbered():
    """예전 번호 파일명(1.jpg)을 사진별 고유 파일명으로 바꾼다 (재다운로드 방지)."""
    picks = json.load(open(PICKS, encoding="utf-8"))
    for pid, titles in picks.items():
        folder = os.path.join(PHOTO_DIR, pid)
        for i, t in enumerate(titles, 1):
            for suf in ("", "_t"):
                old = os.path.join(folder, f"{i}{suf}.jpg")
                if os.path.exists(old):
                    os.replace(old, os.path.join(folder, f"{file_key(t)}{suf}.jpg"))


if __name__ == "__main__":
    cmds = {"candidates": lambda: cmd_candidates(set(sys.argv[2:])),
            "tourapi": lambda: cmd_tourapi(set(sys.argv[2:])),
            "apply": cmd_apply,
            "migrate": migrate_numbered}
    if len(sys.argv) < 2 or sys.argv[1] not in cmds:
        print(__doc__)
        sys.exit(1)
    cmds[sys.argv[1]]()
