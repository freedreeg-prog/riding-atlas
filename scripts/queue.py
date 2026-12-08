#!/usr/bin/env python3
"""링크 대기열(GitHub Issue) 처리 도구 — 밤 작업에서 Claude가 사용한다.

  python3 scripts/queue.py list                       대기 중인 링크 목록(JSON)
  python3 scripts/queue.py add <장소.json> [--issue N] [--force]
                                                      조사한 장소를 검증해 data/places.geojson 에 추가
  python3 scripts/queue.py close <N> <코멘트>          Issue 에 결과를 남기고 닫기
  python3 scripts/queue.py comment <N> <코멘트>        닫지 않고 코멘트만 (장소를 특정하지 못했을 때)
  python3 scripts/queue.py check                      places.geojson 형식 점검

GitHub 토큰: 환경변수 GITHUB_TOKEN 또는 ~/.config/riding-atlas/github.token (저장소에 넣지 않음)
저장소: git remote origin 에서 자동으로 읽는다.
"""
import datetime
import json
import math
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLACES = os.path.join(APP, "data", "places.geojson")
TOKEN_FILE = os.path.expanduser("~/.config/riding-atlas/github.token")
LABEL = "add-place"

REQUIRED = ["name", "country", "region_1", "category", "main_attraction", "best_season", "cycling_use", "source_url"]
LISTS = ["category", "best_season", "route_checks_required", "aliases", "source_urls", "official_source_urls"]


# ---------- GitHub ----------
def repo_name():
    url = subprocess.run(["git", "-C", APP, "remote", "get-url", "origin"], capture_output=True, text=True).stdout.strip()
    m = re.search(r"github\.com[:/]([^/]+/[^/.]+)", url)
    if not m:
        sys.exit("git remote origin 이 GitHub 저장소가 아닙니다.")
    return m.group(1)


def token():
    t = os.environ.get("GITHUB_TOKEN") or (open(TOKEN_FILE).read().strip() if os.path.exists(TOKEN_FILE) else "")
    return t


def gh(path, method="GET", body=None):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "riding-atlas", "X-GitHub-Api-Version": "2022-11-28"}
    if token():
        headers["Authorization"] = f"Bearer {token()}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"https://api.github.com/repos/{repo_name()}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r) if r.status != 204 else None
    except urllib.error.HTTPError as e:
        sys.exit(f"GitHub 오류 {e.code}: {e.read()[:200].decode('utf-8', 'ignore')}")


def parse_body(body):
    body = body or ""
    url = (re.search(r"^url:\s*(\S+)", body, re.M) or [None, ""])[1]
    memo = (re.search(r"^memo:\s*([\s\S]*?)(?:\n<!--|\Z)", body, re.M) or [None, ""])[1].strip()
    return url, memo


def cmd_list():
    issues = gh(f"/issues?state=open&labels={LABEL}&per_page=50")
    out = []
    for it in issues:
        url, memo = parse_body(it.get("body"))
        item = {"issue": it["number"], "url": url, "memo": memo, "created_at": it["created_at"], "title": it["title"]}
        if it.get("comments"):
            # 밤 작업이 남긴 질문에 사용자가 단 답(장소명·지역 등)도 함께 본다
            item["comments"] = [{"at": c["created_at"], "body": c["body"]} for c in gh(f"/issues/{it['number']}/comments?per_page=100")]
        out.append(item)
    print(json.dumps(out, ensure_ascii=False, indent=1))


def cmd_comment(num, comment):
    if not token():
        sys.exit(f"토큰이 없습니다: {TOKEN_FILE}")
    gh(f"/issues/{num}/comments", "POST", {"body": comment})
    print(f"#{num} 코멘트 남김")


def cmd_close(num, comment):
    if not token():
        sys.exit(f"토큰이 없습니다: {TOKEN_FILE}")
    gh(f"/issues/{num}/comments", "POST", {"body": comment})
    gh(f"/issues/{num}", "PATCH", {"state": "closed", "state_reason": "completed"})
    print(f"#{num} 닫음")


# ---------- 장소 추가 ----------
def load():
    return json.load(open(PLACES, encoding="utf-8"))


def save(data):
    tmp = PLACES + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, PLACES)


def dist_m(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[1], a[0], b[1], b[0]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


def next_seq(data):
    nums = [int(m.group(1)) for f in data["features"] if (m := re.search(r"-(\d{3})$", f["id"]))]
    return max(nums, default=0) + 1


def validate(feat):
    errs = []
    p = feat.get("properties", {})
    g = feat.get("geometry", {})
    c = g.get("coordinates") or []
    if g.get("type") != "Point" or len(c) != 2:
        errs.append("geometry 는 Point [경도, 위도] 여야 합니다")
    else:
        lng, lat = c
        if not (122 < lng < 150 and 24 < lat < 46):
            errs.append(f"좌표가 한국·일본 범위를 벗어났습니다: {c} (경도, 위도 순서 확인)")
    for k in REQUIRED:
        if k == "source_url" and p.get("origin") == "엑셀 목록":
            continue  # 엑셀에서 온 장소는 링크 없이 들어올 수 있다
        if not p.get(k):
            errs.append(f"필수 항목 없음: {k}")
    for k in LISTS:
        if k in p and not isinstance(p[k], list):
            errs.append(f"{k} 는 목록이어야 합니다")
    if p.get("country") not in ("대한민국", "일본"):
        errs.append("country 는 '대한민국' 또는 '일본'")
    if not re.match(r"^(KR|JP)-[A-Za-z0-9-]+$", feat.get("id_prefix", "") or feat.get("id", "X")):
        errs.append("id_prefix 예: KR-GN-Namhae-Dumo (국가-지역-시군-장소, 영문)")
    return errs


def cmd_add(path, issue=None, force=False):
    feat = json.load(open(path, encoding="utf-8"))
    feat.setdefault("type", "Feature")
    errs = validate(feat)
    if errs:
        sys.exit("형식 오류:\n- " + "\n- ".join(errs))
    data = load()
    p = feat["properties"]
    # 중복 확인: 같은 출처 링크 또는 300m 안의 비슷한 이름
    if not force:
        for f in data["features"]:
            q = f["properties"]
            same_src = bool(p.get("source_url")) and p["source_url"] in [q.get("source_url"), *(q.get("source_urls") or []), *(q.get("additional_source_urls") or [])]
            near = dist_m(f["geometry"]["coordinates"], feat["geometry"]["coordinates"]) < 300
            if same_src or (near and (p["name"][:3] in q["name"] or q["name"][:3] in p["name"])):
                sys.exit(f"중복 의심: {f['id']} {q['name']} — 기존 장소를 보강하거나 --force 로 추가하세요.")
    prefix = feat.pop("id_prefix", None) or re.sub(r"-\d{3}$", "", feat.get("id", ""))
    feat["id"] = f"{prefix}-{next_seq(data):03d}"
    today = datetime.date.today().isoformat()
    p.setdefault("added_on", today)
    p["review_state"] = "unverified"
    p.setdefault("verification_status", "Claude 자동 조사 — 사용자 검증 전")
    if issue:
        p["queue_issue"] = int(issue)
    data["features"].append({"type": "Feature", "id": feat["id"], "geometry": feat["geometry"], "properties": p})
    save(data)
    print(feat["id"])


def cmd_check():
    data = load()
    ids, bad = set(), 0
    for f in data["features"]:
        if f["id"] in ids:
            print(f"[중복 ID] {f['id']}")
            bad += 1
        ids.add(f["id"])
        errs = [e for e in validate({**f, "id_prefix": f["id"]}) if "id_prefix" not in e]
        for e in errs:
            print(f"[{f['id']}] {e}")
            bad += 1
    print(f"{len(data['features'])}곳 점검, 문제 {bad}건")


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        sys.exit(1)
    if a[0] == "list":
        cmd_list()
    elif a[0] == "add" and len(a) >= 2:
        issue = a[a.index("--issue") + 1] if "--issue" in a else None
        cmd_add(a[1], issue, "--force" in a)
    elif a[0] == "close" and len(a) >= 3:
        cmd_close(a[1], " ".join(a[2:]))
    elif a[0] == "comment" and len(a) >= 3:
        cmd_comment(a[1], " ".join(a[2:]))
    elif a[0] == "check":
        cmd_check()
    else:
        print(__doc__)
        sys.exit(1)
