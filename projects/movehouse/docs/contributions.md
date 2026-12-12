# 담당 범위와 코드 근거

## 프로젝트에서 맡은 역할

**강윤성: 팀장, 서비스 기획, 백엔드 전체 구현, 서비스 통합 및 검증.**

휠체어 이용자가 매물을 탐색하고 도면과 개인 조건으로 공간을 검토하는 흐름을 구체화했다. 인증·사용자·매물 관리부터 자료 저장·조회, 분석 결과 보관·재계산까지 백엔드 구현 전반을 맡았다. 화면의 업로드·저장 API 연결과 관련 회귀 검증도 담당했다.

| 영역 | 공개 코드에서 확인할 내용 | 코드·기록 |
|---|---|---|
| 매물 자료 통합 | 기본정보·부가정보를 같은 트랜잭션으로 저장 | [registration_router.py](../backend/app/domains/content/registration_router.py) |
| 저장 정책 | 소유권·revision·행 잠금·첨부 검사 | [service.py](../backend/app/domains/content/service.py) |
| 분석 결과 | 영속화·조회·가구 변경 시 재계산 | [activity.py](../backend/app/domains/content/activity.py), [activity_models.py](../backend/app/domains/content/activity_models.py) |
| 통합 검증 | 저장·분석 흐름의 회귀 테스트 | [test_unified_housing.py](../backend/tests/test_unified_housing.py) |
| 화면 연동 | 첨부 업로드·저장 연결, 적용 조건과 편집 중 조건 구분 | [housingContent.ts](../reference/frontend/src/shared/api/housingContent.ts), [appliedSearch.ts](../reference/frontend/src/features/conditions/model/appliedSearch.ts) |

공간 모델·기하 계산·도면 처리에는 공동 코드가 포함돼 있다. 백엔드 구현을 담당한 범위와, 팀 전체 서비스의 모든 코드를 단독 작성했다는 주장은 구분한다.

## 원본 코드의 제출 이력

원본 기준 커밋은 `bdfbae148c151d57c5474c936d56e7fe5fb3bade`이다. Git의 작성자 표시는 변경 제출 이력이며, 위 프로젝트 담당 범위를 특정 계정의 커밋만으로 한정하지 않는다.

- `kangyunseong` 명의 `bdfbae1`: 통합 API·분석 모델·회귀 테스트와 화면 연결 변경.
- `kangyunseong` 명의 `d6789e5`: 적용 조건과 편집 중 조건 구분.
- `2kixiv` 명의 `dc1cf61`, `0cbe3db` 등: 인증·기본 매물 API와 저장 계층 관련 제출 이력.

[원본 PR24 핵심 변경 diff](contributions/PR24-selected.patch)는 통합 API·분석 모델·테스트의 변경을 보여준다. 파일별 Git blob과 SHA-256은 [source-manifest.json](source-manifest.json)에 보존했다. 원본 PR에 접근하지 않아도 공개 사본의 코드와 실행 방법을 확인할 수 있다.

## 공개 준비 과정에서 추가한 자료

2026.12.08에 AI 개발 도구의 도움으로 공개 사본 추출, 문서·도식 정리, 합성 시연 화면·데이터, 추가 테스트와 검증 절차를 작성했다. 합성 시연과 추가 검증은 공개 준비 시점의 자료이며, 해커톤 당시 운영 성과로 소급하지 않는다.
