# 공개 사본에서 변경한 내용

원본 `bdfbae1`에서 필요한 코드를 추출한다. 원본 저장소를 변경하거나 오래된 커밋을 현재 저장소의 이력으로 재작성하지 않는다.

| 변경 | 목적과 한계 |
|---|---|
| app/main.py | 핵심 API와 새 합성 시연 화면을 제공하는 진입점. 원본 React/Node UI 전체가 아니다. |
| domains/router.py | 개인 workspace API 등 이번 사례와 무관한 경로는 연결하지 않는다. 기존 마이그레이션을 위해 workspace 모델은 유지한다. |
| live_analysis._provider | 외부 요청 전에 disabled_in_showcase로 차단한다. 원본 제공자 흐름은 코드 검토용으로 남긴다. 테스트는 이 함수를 대역으로 바꾼다. |
| content/recommendations | allow_ai=False로 규칙 비교만 사용한다. |
| demo_data.py / demo/ | 직접 만든 합성 도면·매물·분석 레코드와 신규 시연 화면. 실제 AI 추출 또는 실매물 자료가 아니다. |
| tests/support | 원본 fixture를 별도 모듈로 옮긴다. 폴더 이동에 따라 Alembic 경로를 변경한다. |
| test_unified_housing.py | 원본 검증 의미를 유지하고 fixture import 경로와 포맷을 정리한다. |
| test_showcase.py | 요청별 세션 rollback, 동시 수정, 외부 호출 차단, 합성 자료, 노출 경로 검증을 새로 추가한다. |
| Python 포맷 | Ruff 0.17.6으로 복잡한 한 줄 표현을 읽기 좋게 정리한다. 변경 분류는 source-manifest.json에 남긴다. |
| 실행 설정 | 공개 사본 전용 DB·업로드 볼륨·테스트 실행 설정을 사용한다. 기존 클라우드 배포·접속 정보는 포함하지 않는다. |

일부 activity 모듈의 과거 고정 도면·SQLite 경로는 기존 의존성 때문에 코드 안에 남아 있지만 이 사본의 main에 별도 앱으로 마운트하지 않는다. LH 원본과 과거 SQLite DB를 배포하지 않으며, 그 경로의 완전한 재현을 주장하지 않는다. 지원 실행 명령은 README의 `app.main:app`이다.
