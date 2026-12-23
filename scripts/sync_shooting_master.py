#!/usr/bin/env python3
"""
글로벌 전국 촬영후보지 마스터(.shooting_locations_master.json) ↔ 라이딩 아틀라스(data/places.geojson) 동기화 도구

명령어:
  python3 scripts/sync_shooting_master.py sync-meta
      이미 places.geojson에 존재하는 촬영 후보지들에 포맷·일정·글로벌 훅·영문 제목·유튜브/관광공사 링크 보강
  python3 scripts/sync_shooting_master.py sync-new
      마스터에는 있으나 places.geojson에 없는 신규 항목을 TourAPI/Nominatim 좌표·주소 조회 후 일괄 추가 (review_state=unverified)
  python3 scripts/sync_shooting_master.py fill-photos [--missing | ID ...] [--candidates-only]
      대상 장소(또는 사진 누락 전체)에 TourAPI(공공누리)·위키미디어(CC) 자유 라이선스 사진을 우선 수집·적용하고,
      적합한 사진이 없는 숨은 명소에 한해 대표 유튜브 썸네일 URL을 외부 참조로 폴백 적용
  python3 scripts/sync_shooting_master.py deploy "<커밋 메시지>"
      queue.py check 검증 → git pull --rebase → 변경분 commit & push (GitHub Pages 즉시 반영)
"""

import argparse
import datetime
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MASTER_JSON = unicodedata.normalize(
    "NFC", "/Users/sukwoo/Desktop/Media Resource/01 Media/.shooting_locations_master.json"
)
YT_RESEARCH = "/Users/sukwoo/.gemini/config/skills/yunfilm-video-editing/scripts/youtube_research.py"
PLACES_PATH = os.path.join(APP, "data", "places.geojson")
PICKS_PATH = os.path.join(APP, "data", "photo_picks.json")
CANDS_PATH = os.path.join(APP, "data", "photo_candidates.json")

# 기존 queue.py, photos.py 재사용
def _load_mod(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(APP, "scripts", filename))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


Q = _load_mod("atlas_queue", "queue.py")
P = _load_mod("atlas_photos", "photos.py")

REGION_CODE = {
    "서울특별시": "SE", "부산광역시": "BS", "대구광역시": "DG", "인천광역시": "IC",
    "광주광역시": "GJ", "대전광역시": "DJ", "울산광역시": "US", "세종특별자치시": "SJ",
    "경기도": "GG", "강원특별자치도": "GW", "충청북도": "CB", "충청남도": "CN",
    "전북특별자치도": "JB", "전라남도": "JN", "경상북도": "GB", "경상남도": "GN",
    "제주특별자치도": "JJ",
}

UA = {"User-Agent": "RidingAtlas/1.0 (personal travel map; python-urllib)"}


def norm(s: str) -> str:
    s = unicodedata.normalize("NFC", s or "")
    s = re.sub(r"\([^)]*\)", "", s)
    return re.sub(r"[\s·,/&+\-–—]", "", s).lower()


def norm_format(raw: str) -> str:
    s = (raw or "").upper()
    if ("ON" in s and "OFF" in s) or "겸용" in s:
        return "ON·OFF 겸용"
    if "OFF" in s:
        return "OFF BIKE"
    return "ON BIKE"


def split_hooks(raw: str) -> list:
    if isinstance(raw, list):
        return [x.strip() for x in raw if x and x.strip()]
    return [x.strip() for x in re.split(r"\s*[·,/]\s*", raw or "") if x.strip()]


def extract_yt_id(url: str) -> str:
    if not url:
        return ""
    m = re.search(r"(?:v=|youtu\.be/|shorts/)([A-Za-z0-9_-]{11})", url)
    return m.group(1) if m else ""


def primary_spot_name(full_name: str) -> tuple:
    """'대구 수성못(수변 데크 야경) · 사문진 주막촌 · 금호꽃섬' -> ('대구 수성못', '수성못', ['사문진 주막촌', '금호꽃섬'])"""
    # 괄호 안의 중점(·)으로 잘못 분리되지 않도록 먼저 괄호 구문을 제거한다
    cleaned = re.sub(r"\s*\([^)]*\)", "", full_name or "").strip()
    parts = [p.strip() for p in re.split(r"\s*·\s*", cleaned) if p.strip()]
    first_clean = parts[0] if parts else cleaned
    others = [p for p in parts[1:] if p]
    # 시/군 접두어 제거한 short_name
    tokens = first_clean.split()
    short = " ".join(tokens[1:]) if len(tokens) >= 2 and len(tokens[0]) <= 3 else first_clean
    return first_clean, short, others


def infer_categories(name: str, features: str, hooks: list) -> list:
    txt = f"{name} {features} {' '.join(hooks)}"
    cats = []
    rules = [
        ("꽃 명소", r"꽃|유채|작약|수국|배롱|꽃무릇|철쭉|벚꽃|국화|청보리|메밀|동백"),
        ("단풍·억새", r"단풍|은행나무|억새|갈대"),
        ("일출·야경", r"야경|일출|일몰|노을|낙조|운해|물안개|반딧불|낙화"),
        ("해안·물가", r"바다|해안|포구|항구|섬|등대|호수|저수지|강변|낙동강|금강|섬진강|계곡|폭포|습지|늪"),
        ("전망·절벽", r"전망|조망|절벽|오름|봉$|산성|스카이워크|파노라마"),
        ("숲길·자연", r"숲|자작나무|대나무|맹종죽|소나무|해송|수목원|편백|비자림|오름"),
        ("역사·전통", r"사찰|고찰|암자|서원|한옥|마을|고택|정자|돌담|산성|왕릉|고분|유적|성당|장독대|옹기|폐역|근대"),
    ]
    for label, pat in rules:
        if re.search(pat, txt):
            cats.append(label)
    return cats[:4] if cats else ["풍경 명소", "촬영지"]


def parse_best_season(raw: str) -> list:
    s = raw or ""
    # 구체적 월 범위/단일 월이 있고 사계절이 아니면 월 추출
    if "사계절" in s or "연중" in s:
        return ["사계절"]
    found = []
    for m in re.finditer(r"(\d{1,2}월(?:\s*(?:초|중순|하순|말))?(?:\s*[~～]\s*(?:\d{1,2}월)?\s*(?:초|중순|하순|말)?)?)", s):
        tok = m.group(1).strip()
        if tok not in found:
            found.append(tok)
    if found:
        return found
    for kw in ["봄", "여름", "가을", "겨울"]:
        if kw in s:
            found.append(kw)
    return found or ["사계절"]


def load_master_items() -> list:
    with open(MASTER_JSON, "r", encoding="utf-8") as f:
        d = json.load(f)
    return d.get("items", []) if isinstance(d, dict) else d


def match_master_to_feature(item: dict, features: list):
    """마스터 항목과 일치하는 places.geojson Feature를 찾는다."""
    # 1) atlas_id가 직접 있으면 우선 매칭
    aid = item.get("atlas_id")
    if aid:
        for f in features:
            if f["id"] == aid:
                return f
    # 2) master_no가 이미 매핑된 경우
    mno = item.get("no")
    for f in features:
        if f["properties"].get("master_no") == mno:
            return f
    # 3) 이름 / 별칭 정규화 비교
    mn = norm(item.get("name", ""))
    primary, short, _ = primary_spot_name(item.get("name", ""))
    cand_norms = {mn, norm(primary), norm(short)} | {norm(a) for a in (item.get("aliases") or []) if a}
    cand_norms.discard("")

    for f in features:
        p = f["properties"]
        if p.get("country") != "대한민국":
            continue
        f_norms = {norm(x) for x in [p.get("name"), p.get("short_name"), *(p.get("aliases") or [])] if x}
        f_norms.discard("")
        for cn in cand_norms:
            for fn in f_norms:
                if cn == fn or (min(len(cn), len(fn)) >= 4 and (cn in fn or fn in cn)):
                    return f
    return None


def enrich_feature_with_master(feat: dict, item: dict) -> bool:
    """기존 Feature에 마스터 JSON의 촬영 기획 메타데이터를 보강한다. 변경 시 True 반환."""
    p = feat["properties"]
    before = json.dumps(p, ensure_ascii=False, sort_keys=True)

    p["master_no"] = item.get("no")
    p["shooting_format"] = norm_format(item.get("format", ""))
    if item.get("trip_type"):
        p["trip_type"] = item["trip_type"]
    hooks = split_hooks(item.get("global_hook_type", ""))
    if hooks:
        p["global_hook_type"] = hooks
    if item.get("eng_title_hook"):
        p["eng_title_hook"] = item["eng_title_hook"]
    if item.get("features") and not p.get("visual_value"):
        p["visual_value"] = item["features"]
    if item.get("features"):
        p["shooting_features"] = item["features"]

    # 대표 공식(관광공사) / 유튜브 링크 정리
    l1_url = (item.get("link1_url") or "").strip()
    l1_lbl = (item.get("link1_label") or "").strip()
    l2_url = (item.get("link2_url") or "").strip()
    l2_lbl = (item.get("link2_label") or "").strip()

    if l1_url.startswith("http"):
        p["visitkorea_url"] = l1_url
        if l1_lbl:
            p["visitkorea_label"] = l1_lbl
        offs = list(p.get("official_source_urls") or [])
        if l1_url not in offs:
            offs.insert(0, l1_url)
            p["official_source_urls"] = offs

    if l2_url.startswith("http"):
        if "youtube.com" in l2_url or "youtu.be" in l2_url:
            p["youtube_url"] = l2_url
            if l2_lbl:
                p["youtube_label"] = l2_lbl
        adds = list(p.get("additional_source_urls") or [])
        if l2_url not in adds and l2_url != p.get("source_url"):
            adds.append(l2_url)
            p["additional_source_urls"] = adds

    after = json.dumps(p, ensure_ascii=False, sort_keys=True)
    return before != after


def geocode_via_tourapi(item: dict) -> dict:
    """한국관광공사 TourAPI searchKeyword2로 공식 좌표·주소·contentid·대표이미지 조회."""
    primary, short, others = primary_spot_name(item["name"])
    r1 = item.get("region_1", "")
    r2_first = re.split(r"[·,/]", item.get("region_2", ""))[0].strip()

    # 검색 후보 키워드 순차 시도
    keywords = []
    for k in [primary, short, *(item.get("aliases") or [])[:3], f"{r2_first} {short}"]:
        k = re.sub(r"\([^)]*\)", "", k or "").strip()
        if k and k not in keywords:
            keywords.append(k)

    r1_prefix = r1[:2]  # 예: '대구', '울산', '충청' -> 충남/충북 주의
    r1_aliases = {
        "충청남도": ("충청남", "충남"), "충청북도": ("충청북", "충북"),
        "경상남도": ("경상남", "경남"), "경상북도": ("경상북", "경북"),
        "전라남도": ("전라남", "전남"), "전북특별자치도": ("전북", "전라북"),
        "강원특별자치도": ("강원",), "제주특별자치도": ("제주",),
    }
    region_checks = r1_aliases.get(r1, (r1_prefix,))

    for kw in keywords:
        try:
            rows = P.tour_get("KorService2/searchKeyword2", {"keyword": kw})
        except Exception as e:
            print(f"  [TourAPI 경고] {kw}: {e}", file=sys.stderr)
            continue
        for row in rows:
            addr = (row.get("addr1") or "").strip()
            try:
                lng = float(row.get("mapx") or 0)
                lat = float(row.get("mapy") or 0)
            except ValueError:
                continue
            if not (124.0 < lng < 132.0 and 33.0 < lat < 39.0):
                continue
            # 시·도가 일치하는 결과 우선 채택
            if addr and not any(rc in addr for rc in region_checks):
                continue
            return {
                "lng": round(lng, 6),
                "lat": round(lat, 6),
                "address": addr,
                "title": row.get("title", ""),
                "contentid": row.get("contentid", ""),
                "firstimage": row.get("firstimage", ""),
                "source": "한국관광공사 TourAPI 좌표 — 입구·주차장 위치 재확인 필요",
            }
    return {}


def geocode_via_nominatim(item: dict) -> dict:
    """TourAPI 미매칭 시 OpenStreetMap Nominatim 폴백 좌표 조회."""
    primary, short, _ = primary_spot_name(item["name"])
    r1 = item.get("region_1", "")
    r2_first = re.split(r"[·,/]", item.get("region_2", ""))[0].strip()
    for q in [f"{primary}, {r1}, South Korea", f"{short}, {r2_first}, {r1}, South Korea", f"{r2_first}, {r1}, South Korea"]:
        url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
            {"q": q, "format": "json", "limit": "1", "countrycodes": "kr"}
        )
        try:
            time.sleep(1.1)
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=15) as r:
                res = json.load(r)
            if res:
                lng = float(res[0]["lon"])
                lat = float(res[0]["lat"])
                if 124.0 < lng < 132.0 and 33.0 < lat < 39.0:
                    return {
                        "lng": round(lng, 6),
                        "lat": round(lat, 6),
                        "address": res[0].get("display_name", f"{r1} {r2_first}"),
                        "source": "Nominatim 지명 기준 좌표 — 정확한 입구 위치 재확인 필요",
                    }
        except Exception:
            continue
    return {}


def make_id_prefix(region_1: str, name: str, master_no: int) -> str:
    rc = REGION_CODE.get(region_1, "KR")
    # 안정적인 ASCII 슬러그 (영문/숫자 또는 해시)
    ascii_part = re.sub(r"[^A-Za-z0-9]", "", name)[:12]
    if not ascii_part:
        ascii_part = f"Spot{master_no:03d}"
    return f"KR-{rc}-{ascii_part}"


def cmd_sync_meta(_args) -> None:
    data = Q.load()
    feats = data["features"]
    master_items = load_master_items()

    matched_cnt, updated_cnt, missing_items = 0, 0, []
    for item in master_items:
        feat = match_master_to_feature(item, feats)
        if feat:
            matched_cnt += 1
            if enrich_feature_with_master(feat, item):
                updated_cnt += 1
        else:
            missing_items.append(item)

    # 기존 마스터 외 장소(일본 9곳 등)도 유튜브 링크가 있으면 youtube_url 필드에 깔끔히 노출
    for feat in feats:
        p = feat["properties"]
        if not p.get("youtube_url"):
            for u in [p.get("source_url"), *(p.get("additional_source_urls") or [])]:
                if u and ("youtube.com" in u or "youtu.be" in u):
                    p["youtube_url"] = u
                    break

    Q.save(data)
    print(json.dumps({
        "master_total": len(master_items),
        "matched_in_geojson": matched_cnt,
        "updated_meta": updated_cnt,
        "missing_from_geojson": len(missing_items),
        "missing_nos": [x["no"] for x in missing_items],
    }, ensure_ascii=False, indent=2))


def cmd_sync_new(_args) -> None:
    data = Q.load()
    feats = data["features"]
    master_items = load_master_items()

    added = []
    failed = []
    for item in master_items:
        if match_master_to_feature(item, feats):
            continue
        primary, short, others = primary_spot_name(item["name"])
        geo = geocode_via_tourapi(item) or geocode_via_nominatim(item)
        if not geo:
            failed.append({"no": item["no"], "name": item["name"], "reason": "좌표 조회 실패"})
            continue

        seq = Q.next_seq(data)
        prefix = make_id_prefix(item["region_1"], primary, item["no"])
        fid = f"{prefix}-{seq:03d}"

        fmt = norm_format(item.get("format", ""))
        hooks = split_hooks(item.get("global_hook_type", ""))
        cats = infer_categories(item["name"], item.get("features", ""), hooks)
        seasons = parse_best_season(item.get("best_season", ""))

        if fmt == "OFF BIKE":
            cyc_use = "도보·전망 위주(OFF BIKE) 촬영 코스. 차량·대중교통 접근 후 도보 이동 권장, 자전거 진입·보관 가능 여부는 현장 확인 필요"
        elif fmt == "ON·OFF 겸용":
            cyc_use = "자전거 라이딩(ON BIKE)과 도보 탐방(OFF BIKE) 모두 활용 가능한 코스. 세부 노면·보관 위치는 출발 전 확인 필요"
        else:
            cyc_use = "자전거 라이딩(ON BIKE) 중심 촬영 코스. 누적 상승고도·차량 통행·보급 지점은 출발 전 확인 필요"

        r2_first = re.split(r"[·,/]", item.get("region_2", ""))[0].strip()
        aliases = list(dict.fromkeys([item["name"], primary, short, *(item.get("aliases") or [])]))
        props = {
            "name": primary,
            "short_name": short,
            "aliases": [a for a in aliases if a and a != primary],
            "country": "대한민국",
            "region_1": item["region_1"],
            "region_2": r2_first,
            "address": geo.get("address") or f"{item['region_1']} {item['region_2']}",
            "coordinate_status": geo["source"],
            "category": cats,
            "main_attraction": item.get("features", ""),
            "best_season": seasons,
            "season_detail": f"목록 기재: {item.get('best_season', '')}",
            "nearby_relationship": f"같은 코스로 묶인 곳: {', '.join(others)}" if others else "",
            "cycling_use": cyc_use,
            "visual_value": item.get("features", ""),
            "route_checks_required": ["주차·접근 동선", "자전거 진입·보관", "운영시간·휴무일", "계절·날씨 변수"],
            "origin": "전국 촬영후보지 마스터",
            "source_url": (item.get("link1_url") or item.get("link2_url") or "").strip(),
            "source_summary": f"전국 촬영후보지 마스터 #{item['no']} ({item.get('added_date', '')} 등록)",
            "added_on": item.get("added_date") or datetime.date.today().isoformat(),
            "review_state": "unverified",
            "verification_status": "전국 촬영후보지 마스터에서 자동 반영 — 사용자 검증 전",
        }
        feat = {
            "type": "Feature",
            "id": fid,
            "geometry": {"type": "Point", "coordinates": [geo["lng"], geo["lat"]]},
            "properties": props,
        }
        enrich_feature_with_master(feat, item)
        errs = Q.validate(feat)
        if errs:
            failed.append({"no": item["no"], "name": item["name"], "reason": "; ".join(errs)})
            continue

        feats.append(feat)
        added.append({"id": fid, "no": item["no"], "name": primary, "coords": [geo["lng"], geo["lat"]]})
        print(f"[ADD] {fid} | {primary} ({geo['lat']}, {geo['lng']})", file=sys.stderr)

    if added:
        Q.save(data)
    print(json.dumps({"added_count": len(added), "added": added, "failed": failed}, ensure_ascii=False, indent=2))


def pick_best_free_photos(fid: str, feat: dict, cands: dict, max_photos: int = 3) -> list:
    """후보(TourAPI 공공누리 우선 → 위키미디어 공용) 중 관련도가 높은 사진 최대 3장의 title을 선택한다."""
    items = cands.get(fid, {}).get("items", [])
    if not items:
        return []
    p = feat["properties"]
    name_tokens = [
        t for t in re.split(r"[\s·,()\-]+", f"{p.get('name','')} {p.get('short_name','')}")
        if len(t) >= 2 and t not in {"공원", "마을", "해변", "전망대", "수목원", "둘레길", "자전거길", "카페"}
    ]
    bad_kw = re.compile(r"(주차장|화장실|안내판|표지판|매표소|입구간판|공사|음식|메뉴|식당|로고|지도|약도|현수막|축제포스터|poster|map|sign)", re.I)

    scored = []
    for it in items:
        title = it.get("title", "")
        desc = it.get("desc", "")
        how = it.get("how", "")
        if bad_kw.search(f"{title} {desc}"):
            continue
        score = 0
        # 이름으로 직접 찾은 후보 가점 (주변 2~3km보다 우선)
        if "주변" not in how:
            score += 40
        # 한국관광공사 TourAPI 공공누리 가점 (한국 명소 정확도 높음)
        if it.get("src") == "tourapi":
            score += 30
            if how.startswith("관광정보:"):
                score += 15
        else:
            # 위키미디어 가로형 고해상도 선호
            w, h = it.get("w") or 0, it.get("h") or 0
            if w >= 1000 and w >= h:
                score += 15
        # 장소 핵심 키워드가 제목/설명에 직접 등장하면 큰 가점
        combined = f"{title} {desc}"
        hits = sum(1 for tok in name_tokens if tok in combined)
        score += hits * 25
        # 주변 2~3km 검색인데 이름 키워드가 전혀 안 맞으면 제외 (엉뚱한 인근 사진 방지)
        if "주변" in how and hits == 0:
            continue
        scored.append((score, title, it))

    scored.sort(key=lambda x: -x[0])
    chosen = []
    seen_desc = set()
    for sc, title, it in scored:
        if sc < 40:
            continue
        chosen.append(title)
        if len(chosen) >= max_photos:
            break
    return chosen


def find_youtube_fallback(feat: dict) -> dict:
    """자유 라이선스 사진이 없을 때 대표 유튜브 영상의 공개 썸네일 URL을 반환한다."""
    p = feat["properties"]
    yt_url = p.get("youtube_url", "")
    if not yt_url:
        for u in [p.get("source_url"), *(p.get("additional_source_urls") or [])]:
            if u and ("youtube.com" in u or "youtu.be" in u):
                yt_url = u
                break
    vid = extract_yt_id(yt_url)

    # 유튜브 링크가 아직 없는 기존 장소라면 youtube_research.py로 검색
    if not vid and os.path.exists(YT_RESEARCH):
        r2 = p.get("region_2") or p.get("region_1") or ""
        query = f"{r2} {p.get('short_name') or p.get('name')}".strip()
        try:
            out = subprocess.check_output(
                [sys.executable, YT_RESEARCH, "search", query, "--sort", "views", "--limit", "2"],
                text=True, timeout=25,
            )
            arr = json.loads(out)
            if arr:
                vid = arr[0].get("video_id", "")
                yt_url = arr[0].get("url", f"https://www.youtube.com/watch?v={vid}")
        except Exception as e:
            print(f"  [유튜브 검색 실패] {p.get('name')}: {e}", file=sys.stderr)

    if not vid:
        return {}
    # hqdefault.jpg(480x360)는 모든 유튜브 영상에 100% 존재; maxresdefault 확인 후 폴백
    thumb_url = f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
    hero_url = thumb_url
    try:
        req = urllib.request.Request(f"https://i.ytimg.com/vi/{vid}/sddefault.jpg", method="HEAD", headers=UA)
        with urllib.request.urlopen(req, timeout=8) as r:
            if r.status == 200:
                hero_url = f"https://i.ytimg.com/vi/{vid}/sddefault.jpg"
    except Exception:
        pass

    return {
        "src": hero_url,
        "thumb": thumb_url,
        "credit": "YouTube 대표 영상 썸네일",
        "source": yt_url or f"https://www.youtube.com/watch?v={vid}",
        "external": True,
    }


def cmd_fill_photos(args) -> None:
    data = Q.load()
    feats = data["features"]
    target_ids = set(args.ids or [])
    if args.missing or not target_ids:
        target_ids = {f["id"] for f in feats if not f["properties"].get("photos")}

    if not target_ids:
        print(json.dumps({"message": "사진이 비어있는 장소가 없습니다.", "processed": 0}, ensure_ascii=False))
        return

    print(f"[INFO] 사진 수집 대상: {len(target_ids)}곳", file=sys.stderr)
    # 1) 한국관광공사 TourAPI 후보 우선 수집
    P.cmd_tourapi(target_ids)

    cands = json.load(open(CANDS_PATH, encoding="utf-8")) if os.path.exists(CANDS_PATH) else {}
    # TourAPI에서 충분히(2장 이상) 선별되지 않은 장소만 위키미디어 공용 추가 검색 (일일 실행 속도 최적화)
    need_wiki = set()
    for f in feats:
        fid = f["id"]
        if fid not in target_ids:
            continue
        if len(pick_best_free_photos(fid, f, cands, max_photos=3)) < 2:
            need_wiki.add(fid)
    if need_wiki:
        print(f"[INFO] 위키미디어 공용 추가 조회: {len(need_wiki)}곳", file=sys.stderr)
        P.cmd_candidates(need_wiki)

    if args.candidates_only:
        print(json.dumps({"candidates_collected": sorted(target_ids)}, ensure_ascii=False, indent=2))
        return

    cands = json.load(open(CANDS_PATH, encoding="utf-8")) if os.path.exists(CANDS_PATH) else {}
    picks = json.load(open(PICKS_PATH, encoding="utf-8")) if os.path.exists(PICKS_PATH) else {}

    free_picked = []
    need_yt_fallback = []
    for f in feats:
        fid = f["id"]
        if fid not in target_ids:
            continue
        chosen = pick_best_free_photos(fid, f, cands, max_photos=3)
        if chosen:
            picks[fid] = chosen
            free_picked.append({"id": fid, "name": f["properties"]["name"], "count": len(chosen)})
        else:
            need_yt_fallback.append(fid)

    if free_picked:
        with open(PICKS_PATH, "w", encoding="utf-8") as fp:
            json.dump(picks, fp, ensure_ascii=False, indent=1)
        P.cmd_apply()

    # 2) apply 이후에도 여전히 사진이 없는 장소는 유튜브 썸네일 외부 참조 폴백
    data = Q.load()
    yt_applied = []
    still_empty = []
    for f in data["features"]:
        fid = f["id"]
        if fid not in target_ids:
            continue
        if f["properties"].get("photos"):
            continue
        fb = find_youtube_fallback(f)
        if fb:
            f["properties"]["photos"] = [fb]
            if not f["properties"].get("youtube_url"):
                f["properties"]["youtube_url"] = fb["source"]
            yt_applied.append({"id": fid, "name": f["properties"]["name"], "thumb": fb["src"]})
            print(f"[YT-FALLBACK] {f['properties']['name']} -> {fb['src']}", file=sys.stderr)
        else:
            still_empty.append({"id": fid, "name": f["properties"]["name"]})

    if yt_applied:
        Q.save(data)

    print(json.dumps({
        "target_count": len(target_ids),
        "free_license_applied": len(free_picked),
        "youtube_fallback_applied": len(yt_applied),
        "still_empty": still_empty,
    }, ensure_ascii=False, indent=2))


def cmd_deploy(args) -> None:
    # 1) 형식 점검
    subprocess.run([sys.executable, os.path.join(APP, "scripts", "queue.py"), "check"], check=True)

    # 2) 변경사항 확인
    st = subprocess.run(["git", "-C", APP, "status", "--porcelain"], capture_output=True, text=True, check=True).stdout.strip()
    if not st:
        print("[SKIP] 라이딩 아틀라스 저장소에 커밋할 변경사항이 없습니다.")
        return

    # 3) git add → commit → pull --rebase → push
    subprocess.run(["git", "-C", APP, "add", "-A"], check=True)
    msg = args.message or f"일일 촬영후보지 동기화 ({datetime.date.today().isoformat()})"
    subprocess.run(["git", "-C", APP, "commit", "-m", msg], check=True)
    subprocess.run(["git", "-C", APP, "pull", "--rebase", "origin", "main"], check=True)
    res = subprocess.run(["git", "-C", APP, "push", "origin", "main"], capture_output=True, text=True)
    if res.returncode != 0:
        # 충돌 시 1회 재시도
        subprocess.run(["git", "-C", APP, "pull", "--rebase", "origin", "main"], check=True)
        subprocess.run(["git", "-C", APP, "push", "origin", "main"], check=True)
    print(f"[OK] GitHub Pages 배포 푸시 완료: {msg}")


def main():
    parser = argparse.ArgumentParser(description="촬영후보지 마스터 ↔ 라이딩 아틀라스 동기화 도구")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("sync-meta", help="기존 장소에 촬영 기획 메타데이터 보강")
    sub.add_parser("sync-new", help="미반영 신규 촬영 후보지 좌표 조회 및 places.geojson 추가")

    p_ph = sub.add_parser("fill-photos", help="자유 라이선스 우선 사진 수집 + 미보유 시 유튜브 썸네일 폴백")
    p_ph.add_argument("ids", nargs="*")
    p_ph.add_argument("--missing", action="store_true")
    p_ph.add_argument("--candidates-only", action="store_true")

    p_dep = sub.add_parser("deploy", help="places.geojson 검증 후 GitHub Pages 푸시 배포")
    p_dep.add_argument("message", nargs="?", default="")

    args = parser.parse_args()
    if args.cmd == "sync-meta":
        cmd_sync_meta(args)
    elif args.cmd == "sync-new":
        cmd_sync_new(args)
    elif args.cmd == "fill-photos":
        cmd_fill_photos(args)
    elif args.cmd == "deploy":
        cmd_deploy(args)


if __name__ == "__main__":
    main()
