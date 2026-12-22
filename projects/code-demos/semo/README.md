# 세모 — 코스 저장과 장소 원본 보존

**세종 DX 해커톤 / 2025.08.02 / 백엔드·데이터 수집 / 5인 팀**

[저장 함수](src/course_storage_excerpt.py) · [ORM 모델](src/models.py) · [재현 스크립트](demo.py) · [실행 결과 JSON](result.json) · [팀 서비스 화면](../../02-semo.md)

## 코드에서 확인할 부분

`crawl_travel_course`는 코스 정보를 만들고 `course_id + place_name`으로 연결 여부를 조회한 뒤 `CoursePlace`에 추가한다. 코스에 장소를 연결하는 과정에서 독립된 `Place` 원본은 갱신하지 않는다.

| 본인 변경 | 코드 근거 |
|---|---|
| 장소 원본의 생성·갱신을 코스 수집 경로에서 제거하고 중복 관계 확인 추가 | [원본 수정 diff](https://github.com/finislesennuis/kuku/commit/392ac702996cb97938dc37618c268f0c47f755c0) |
| 축제 설명 필드를 모델·스키마의 `description`으로 통일 | [원본 수정 diff](https://github.com/finislesennuis/kuku/commit/f9cae06e3d4a3ed9eda2378b2c5a3ed5b3d86e32) |

ORM은 팀 공동 기반이며 전체 백엔드를 단독 개발한 것으로 표시하지 않는다.

## 저장 함수를 실행해 확인한 결과

가상 장소 `Park`의 설명을 먼저 저장한 다음, 코스 입력 `Park → Park → Museum`을 처리했다. 같은 코스를 두 번 수집하는 경우도 실행했다.

| 확인 항목 | 첫 실행 | 재실행 |
|---|---:|---:|
| 코스 수 | 1 | 1 |
| 코스–장소 연결 수 | 2 | 2 |
| 독립 장소 원본 수 | 1 | 1 |
| 기존 장소 설명 | 유지 | 유지 |

`Festival.description` 컬럼 존재도 확인했다. [결과 원문](result.json)에는 입력과 각 실행의 DB 조회 값을 기록했다.

## 재현 범위

기존 저장 함수 본문을 그대로 발췌하고 팀 ORM 모델을 함께 사용한다. Selenium 요소·좌표 응답은 합성 대역으로, DB는 메모리 SQLite로 대체했다. 실제 사이트 수집·동시성·운영 DB 검증과 구분한다. 원본 모듈의 API 키와 네트워크 설정은 포함하지 않았다.

```sh
# 저장소 루트에서 실행
python -m pip install -r projects/code-demos/requirements.txt
python projects/code-demos/semo/demo.py
```

[실제 팀 서비스 화면과 처리 흐름](../../02-semo.md) · [원본 저장 함수](https://github.com/finislesennuis/kuku/blob/e3d8e7a1eeab4784a9897afd0be729b83e703201/backend/course_crawler.py#L73-L157)
