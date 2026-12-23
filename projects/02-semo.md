[전체 프로젝트](../README.md) · [포트폴리오 12쪽](../downloads/KangYunseong_Backend_Portfolio.pdf#page=12)

# 세모 · 세종에서 모하지

**세종 DX 해커톤 · 2025.08.02 · 대상(세종특별자치시장상) · 5인 팀**<br>
데이터 수집과 백엔드 개발을 맡았다. Python, FastAPI, SQLAlchemy로 축제와 장소, 여행 코스 정보를 연결했다.

세종의 축제 공지가 여러 사이트에 흩어져 있어 시민도 가까운 행사를 놓치기 쉽고, 외지 방문객은 행사장을 찾은 뒤 주변에 들를 곳을 다시 검색해야 했다. 방문할 날짜와 지역을 정하면 축제 일정부터 주변 여행 코스까지 한 지도에서 볼 수 있게 했다.

<p>
  <img src="../assets/semo/festival-map.png" width="210" alt="세모 지도에서 축제 선택">
  <img src="../assets/semo/festival-list.png" width="210" alt="세모 축제 목록">
  <img src="../assets/semo/course-places.png" width="210" alt="여행 코스와 주변 장소">
</p>

## DB에는 남아 있던 축제 설명

팀 서비스에 API를 연결했을 때 축제 설명이 비어 있었다. 원문에서 추출한 문장을 따라 DB의 열 이름과 응답 형식을 비교해 보니 같은 항목을 한쪽에서는 `descript`, 다른 쪽에서는 `description`으로 읽고 있었다. ORM 모델과 응답 스키마를 `description`으로 통일하고 저장 경로까지 대조했다.

[직접 수정한 부분](https://github.com/finislesennuis/kuku/commit/f9cae06e3d4a3ed9eda2378b2c5a3ed5b3d86e32) · [팀 데이터 모델](code-demos/semo/src/models.py)

## 코스를 갱신해도 장소 설명을 유지하는 방법

여행 코스도 점검하다가 코스에 장소를 더하는 과정에서 별도로 수집한 장소 설명까지 덮어쓸 수 있다는 점을 발견했다. 코스 수집 함수에서 장소 원본을 갱신하는 처리를 빼고 코스와 장소의 연결만 저장했다. 코스 번호와 장소 이름이 모두 같으면 이미 등록한 것으로 보고 건너뛰었다.

가상 페이지에 공원을 두 번 넣고 같은 코스를 두 차례 수집했다.

| 수집 회차 | 입력 순서 | 코스 수 | 연결된 장소 | 기존 장소 설명 |
|---|---|---:|---:|---|
| 1회 | 공원, 공원, 박물관 | 1 | 2 | 원문 유지 |
| 2회 | 공원, 공원, 박물관 | 1 | 2 | 원문 유지 |

공개 예제는 메모리 DB에서 같은 코스를 순서대로 다시 수집하는 조건으로 실행했다. 동시 요청의 중복 방지는 별도로 검증해야 한다.

[수정 커밋](https://github.com/finislesennuis/kuku/commit/392ac702996cb97938dc37618c268f0c47f755c0) · [코스 저장 함수](code-demos/semo/src/course_storage_excerpt.py) · [실행 코드](code-demos/semo/demo.py) · [실행 결과](code-demos/semo/README.md) · [팀 저장소](https://github.com/finislesennuis/kuku)
