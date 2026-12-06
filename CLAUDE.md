# 라이딩 아틀라스

자전거로(또는 그냥) 가고 싶은 한국·일본 여행지를 모은 개인 PWA. 빌드 없는 순수 HTML/JS, GitHub Pages로 배포.

## 구조
- `index.html` `style.css` `app.js` — 지도(MapLibre + OpenFreeMap), 필터, 목록, 상세 카드, GPX 코스
- `admin.js` — GitHub 연동: 링크 대기열(Issue), 미검증 장소 검증·삭제, GPX 업로드. 토큰은 기기 localStorage에만.
- `data/places.geojson` — **마스터 데이터**. 엑셀·옛 HTML(`../자전거_여행지도/.atlas/manage_atlas.py`)도 이 파일을 읽는다.
- `data/courses/` — GPX를 줄인 코스 데이터(`scripts/sync_gpx.py`가 생성). `uploads/`는 앱에서 올린 원본 GPX.
- `photos/<장소ID>/` — 사진(1200px)과 썸네일(`_t`, 240px). `scripts/photos.py`가 관리.
- `.github/workflows/gpx.yml` — 앱에서 GPX를 올리면 자동 변환.

## 원칙
- 저장소는 **공개**다. 토큰·키는 절대 커밋하지 않는다 (`~/.config/riding-atlas/`에 둔다).
- 사진은 자유 라이선스만: 위키미디어 공용(CC), 한국관광공사 TourAPI(공공누리). 출처를 `credit`·`source`에 남긴다. 블로그·인스타 사진을 내려받아 넣지 않는다.
- 사용자에게 보이는 글은 한국어.

## 밤 작업 절차 (링크 대기열 처리)

매일 밤 예약 작업이 이 절차를 실행한다. 대기열과 엑셀에 새 장소가 없으면 GPX 동기화만 하고 끝낸다.

1. **최신화**: `git pull --rebase`
2. **GPX 동기화**: `python3 scripts/sync_gpx.py` (맥 코스 폴더 + 앱 업로드 모두 반영)
3. **대기열 확인**: `python3 scripts/queue.py list` → 각 항목(issue, url, memo)에 대해:
   1. **링크 읽기**: 인스타그램 릴스·게시물은 Claude in Chrome(로그인된 크롬)으로 열어 캡션·위치 태그·화면 속 지명을 읽는다. 구글맵 공유 링크(maps.app.goo.gl)는 열어서 장소명·좌표를 확인한다. 블로그·기사는 본문을 읽는다. memo에 사용자의 의도가 있으면 우선한다.
   2. **조사**: 웹 검색으로 정확한 장소명, 주소, 좌표(공식 주소 기준), 개화·단풍 시기, 운영시간·입장료·예약, 자전거 진입·보관 가능 여부, 주변 연계 장소를 확인한다. 공식 사이트(지자체·관광공사·시설)를 우선한다.
   3. **장소 JSON 작성**: 아래 '장소 형식'대로 `/tmp/place_<issue>.json`을 만든다. 같은 장소가 이미 있으면 새로 추가하지 말고 기존 항목의 `additional_source_urls`·정보를 보강한다.
   4. **추가**: `python3 scripts/queue.py add /tmp/place_<issue>.json --issue <N>` → 새 ID가 출력된다. 중복 의심 메시지가 나오면 기존 항목 보강으로 처리한다.
   5. **사진**: `python3 scripts/photos.py candidates <ID>`, 한국이면 `python3 scripts/photos.py tourapi <ID>`도 실행 → `data/photo_candidates.json`의 후보를 **실제로 보고**(썸네일을 열어 확인) 그 장소가 맞는 사진만 최대 3장 골라 `data/photo_picks.json`에 넣고 `python3 scripts/photos.py apply`. 맞는 사진이 없으면 비워 둔다(앱은 카테고리 아이콘을 보여준다).
   6. **닫기**: `python3 scripts/queue.py close <N> "추가했습니다: <장소명> (<ID>) — 확인할 점: …"`. 장소를 특정하지 못했으면 닫지 말고 `python3 scripts/queue.py comment <N> "…"`로 무엇이 부족한지(장소명·지역 등)만 남긴다. 사용자가 Issue에 답을 달면 다음 밤에 다시 처리한다.
4. **엑셀 목록 확인** (사용자가 `../자전거_여행지도/자전거_여행지_정리.xlsx`에 계속 장소를 적는다):
   1. `python3 scripts/import_xlsx.py apply` → 앱에 없는 줄 중 좌표·분류·추천 시기 등이 다 있는 줄은 바로 추가된다(`added`). 이미 있는 장소(같은 ID·이름·300m 안 비슷한 이름)는 건너뛴다.
   2. `needs_research`의 줄은 3-2~3-5처럼 조사해 장소 JSON을 만든다. 엑셀에 적힌 값(이름·메모·출처 URL)을 출발점으로 하고, `properties.origin`은 `"엑셀 목록"`으로 둔다(이러면 `source_url` 없이도 된다). `python3 scripts/queue.py add /tmp/place_xlsx_<n>.json`, 사진도 3-5대로.
   3. 새로 추가한 장소에 사진 단계(3-5)를 한다.
   4. `python3 scripts/import_xlsx.py sync` → 새 줄이 모두 앱에 들어갔을 때만 엑셀을 앱 데이터 기준으로 다시 쓴다(밤 작업·앱에서 추가된 장소도 엑셀에 반영). 엑셀이 열려 있거나 못 넣은 줄이 남으면 쓰지 않는다 — 그대로 두고 보고에 적는다. 엑셀은 저장소 밖 파일이라 커밋하지 않는다.
5. **점검**: `python3 scripts/queue.py check`
6. **커밋·푸시**: 변경이 있으면 `git add -A && git commit -m "밤 작업: 장소 N곳 추가" && git push`. 충돌하면 `git pull --rebase` 후 다시 푸시.
7. **보고**: 추가한 장소(링크·엑셀 구분), 사진 여부, 확인이 필요한 점을 짧게 정리한다.

## 장소 형식 (`queue.py add` 입력)

```json
{
  "id_prefix": "KR-GN-Namhae-Dumo",
  "geometry": { "type": "Point", "coordinates": [127.9, 34.8] },
  "properties": {
    "name": "남해 두모마을 유채밭",
    "short_name": "두모마을",
    "aliases": ["두모마을 다랭이논"],
    "country": "대한민국",
    "region_1": "경상남도", "region_2": "남해군", "locality": "상주면",
    "address": "경상남도 남해군 상주면 양아리 …",
    "coordinate_status": "공식 주소 기준 좌표 — 진입로 재확인 필요",
    "category": ["유채꽃 명소", "해안 마을", "전망"],
    "main_attraction": "한 문장으로 핵심 볼거리",
    "best_season": ["4월 초", "4월 중순"],
    "season_detail": "시기 근거와 변동 가능성",
    "other_seasons": "다른 계절의 풍경",
    "terrain_context": "지형·고도·도로 특성",
    "nearby_relationship": "주변 연계 장소",
    "cycling_use": "자전거 코스에서의 활용(목적지/정차점, 보관·진입 조건)",
    "visual_value": "높음—이유", "story_value": "높음—이유",
    "route_checks_required": ["실제 도로망", "누적 상승고도", "보급", "화장실", "개화 상황"],
    "source_url": "사용자가 넣은 링크",
    "source_summary": "링크 내용 한 줄 요약",
    "official_source_urls": ["공식 출처"],
    "user_note": "memo가 있으면 그대로"
  }
}
```

- `id_prefix`: `KR|JP-지역코드-시군-장소`(영문). 순번(-046 등)은 queue.py가 붙인다.
- 좌표는 **[경도, 위도]** 순서.
- `category`의 단어가 앱의 테마 아이콘(꽃·단풍·업힐·뷰포인트·일몰·물가·역사문화)을 정한다. 전망대는 '전망대', 업힐은 '업힐' 같은 단어를 넣는다.
- `best_season`은 '5월 중순', '9월 하순~10월 중순'처럼 월을 숫자로 쓴다(앱의 월별 필터가 읽는다).
- 확인하지 못한 정보는 추측하지 말고 `route_checks_required`나 `verification_status`에 '미확인'으로 남긴다.
- `review_state`는 queue.py가 `unverified`로 넣는다. 사용자가 앱에서 '검증 완료'를 누르면 `verified`가 된다.

## 개발
- 미리보기: `python3 -m http.server 8765` (로컬에서는 서비스워커가 꺼진다)
- 앱 셸 파일을 바꾸면 `sw.js`의 `VERSION`을 올린다.
