# 본인 기여와 팀 기반

원본 기준 커밋은 `bdfbae148c151d57c5474c936d56e7fe5fb3bade`이다. 로컬 Git에서 작성자 `kangyunseong`, 작성일 2026.11.05를 확인한다. 제공된 조사 자료에서는 PR #24와 연결된다. 원본 PR이 비공개이면 이 저장소의 코드·선택 diff를 먼저 확인한다.

| 구분 | 내용 | 근거 |
|---|---|---|
| 본인 변경 | 기본정보·부가정보 통합 저장 API | [registration_router.py](../backend/app/domains/content/registration_router.py), `bdfbae1` |
| 본인 변경 | 분석 결과 영속화·조회·재계산·통합 조회 | [activity.py](../backend/app/domains/content/activity.py), [activity_models.py](../backend/app/domains/content/activity_models.py), `bdfbae1` |
| 본인 변경 | 서버 통합 흐름 회귀 테스트 | [test_unified_housing.py](../backend/tests/test_unified_housing.py), `bdfbae1` |
| 본인 변경 | 화면의 첨부 업로드·통합 저장 연결 | [housingContent.ts](../reference/frontend/src/shared/api/housingContent.ts), `bdfbae1` |
| 본인 변경·보조 사례 | 적용 조건과 편집 중 조건 구분 | [appliedSearch.ts](../reference/frontend/src/features/conditions/model/appliedSearch.ts), `d6789e5` |
| 팀 기반 | 인증·사용자·기본 매물 API | `2kixiv` 명의 `dc1cf61` 등 |
| 팀 기반 | ContentService/Repository의 권한·revision·행 잠금·첨부 검사 | `2kixiv` 명의 `0cbe3db` 등 |
| 공동 작업/통합 의존성 | 공간 모델·기하 계산·도면 처리 | 원본 팀 코드가 여러 커밋으로 통합된다. 이 사본에 포함됐다는 이유만으로 단독 작성으로 기재하지 않는다. |

[원본 PR24 핵심 변경 diff](contributions/PR24-selected.patch)에는 통합 API·분석 모델·테스트의 변경을 담는다. 원본 파일의 Git blob과 SHA-256은 [source-manifest.json](source-manifest.json)에 기록한다. 로컬에서 만든 공개 사본은 원본 PR을 제3자가 직접 검증한 것과 동일한 증거 수준은 아니다.

## 이번 공개 준비 과정의 작업

2026.12.08에 AI 개발 도구의 도움으로 공개 사본 추출, 포맷 정리, README·도식, 합성 시연 화면과 데이터, 추가 테스트와 검증 절차를 작성한다. 이를 10~11월 해커톤 당시 직접 구현한 기능이나 당시 운영 성과로 소급하지 않는다.

커밋 작성자와 diff는 변경을 제출한 이력을 보여준다. 수동 작성 비율, 사용한 AI 도구의 정확한 제품명, AI가 제안한 코드 중 채택/수정한 범위까지 증명하지는 않는다. 채용 공고의 AI 활용 항목은 실제 개발 기록과 본인 판단 사례로 보완한다.
