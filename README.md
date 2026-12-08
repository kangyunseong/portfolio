# 강윤성 | 백엔드 개발 포트폴리오

**서비스의 데이터 흐름을 연결하고, 실패한 요청 이후의 저장 상태까지 검증한다.**

Python·FastAPI·SQLAlchemy를 중심으로 서비스 통합, 데이터 저장, 인증·세션, AI 응답 연동을 구현한다. 프로젝트별로 본인 담당 범위와 팀 기반, 구현 당시 작업과 제출 준비 중 검증을 구분한다.

## 제출 자료와 읽는 순서

- **[5쪽 포트폴리오 PDF](downloads/KangYunseong_Backend_Portfolio.pdf)** — 1쪽 프로젝트 목록, 2~3쪽 MoveHouse, 4쪽 상담 챗봇, 5쪽 세모.
- **[MoveHouse 상세 설명과 실행 코드](projects/movehouse/)** — 대표 백엔드 사례. 비공개 원본 접근 없이 핵심 코드와 테스트를 확인할 수 있다.
- **[상담 챗봇 상세 설명](projects/01-capstone.md)** / **[세모 상세 설명](projects/02-semo.md)** — 보완 프로젝트의 구현과 검증.

## 01. MoveHouse — 주거 접근성 분석 서비스

**2026.10~2026.11 / 5인 팀 / 팀장, 접근성·배치 API 및 서버 통합**

휠체어 이용자가 방문 전에 도면과 접근성 자료를 검토하고, 가구 배치를 바꾸며 주거 후보를 비교하도록 한다. 로컬 통합 시연·본선 발표 단계이며 상용 운영 성과를 주장하지 않는다.

| 해결한 문제 | 구현과 판단 | 확인할 자료 |
|---|---|---|
| 기기마다 다른 매물 자료 | 같은 매물 ID의 통합 저장·조회, 기존 소유권과 버전 검사 재사용 | [통합 저장 API](projects/movehouse/backend/app/domains/content/registration_router.py), [기여 범위](projects/movehouse/docs/contributions.md) |
| 오래된 요청의 덮어쓰기와 부분 저장 | 행 잠금·revision 비교·DB 트랜잭션의 역할을 구분 | [저장 서비스](projects/movehouse/backend/app/domains/content/service.py), [추가 검증](projects/movehouse/backend/tests/test_showcase.py) |
| 가구 변경 때 반복되는 도면 해석 | 분석 결과를 DB에 보관하고 저장 공간으로 재계산 | [분석 처리](projects/movehouse/backend/app/domains/content/activity.py), [회귀 테스트](projects/movehouse/backend/tests/test_unified_housing.py) |

**검증 요약:** Python·PostgreSQL 환경에서 9개 테스트 통과. 동시 수정은 성공 200과 충돌 409 각 1건, 4방향 재계산 후 제공자 대역 호출은 최초 1회로 유지된다. 공개 준비 중 재현한 결과이며 실제 AI 비용·정확도 측정값은 아니다.

[전체 아키텍처](projects/movehouse/docs/architecture.md) · [코드와 실행 방법](projects/movehouse/README.md) · [검증 조건·한계](projects/movehouse/docs/validation.md)

![합성 자료를 사용하는 MoveHouse 검증 화면](projects/movehouse/docs/images/synthetic-demo-desktop.png)

*코드 확인을 위해 새로 구성한 합성 시연 화면이다. 원본 팀 UI·실매물·외부 AI 응답 화면이 아니다.*

## 02. 상담 축어록 기반 sLLM 챗봇

**2025.03~2025.12 / 3인 팀 / 팀장·챗봇 및 백엔드 통합**

상담 자료의 전처리와 모델 연결에 참여하고, **인증 → 세션 소유권 확인 → 응답 생성 → 대화 저장**을 연결한다. JWT 인증과 대화 접근 권한을 구분하고, 시나리오·모델·fallback 응답을 서비스 계층에서 다룬다. 로컬 프로토타입이며 실제 상담 효과나 모델 품질을 성과로 기재하지 않는다.

`Python` `FastAPI` `SQLAlchemy` `JWT` `Transformers` `PEFT/LoRA`

[구조도·구현 이유·검증·담당 범위](projects/01-capstone.md) · [공개 응답 서비스 코드](https://github.com/kangyunseong/capdesign)

**공개 범위:** 상담 저장소에는 응답 서비스 파일 1개가 공개돼 있다. 상세 문서의 인증·DB·학습 흐름 설명과 공개 코드의 범위를 구분하며, 전체 서비스 실행본으로 안내하지 않는다.

## 03. 세모 — 세종 축제·관광 지도 서비스

**2025.07~2025.08 / 5인 팀 / 백엔드·데이터 수집 / 세종 DX 해커톤 대상(팀 수상)**

여러 출처의 축제·장소·여행 코스를 수집하고 API·DB에 연결한다. 수집 결과의 의미와 저장·조회 경로를 나눠 확인하며, 코스 수집이 기존 장소 원본을 덮어쓰는 경로와 중복 관계 저장을 수정한다. ChatGPT의 수집·파싱·병합 초안은 필드 의미와 실제 저장 결과를 기준으로 검토한다.

`Python` `FastAPI` `SQLAlchemy` `Selenium` `BeautifulSoup`

[서비스 화면·문제 해결·기여 근거](projects/02-semo.md) · [팀 코드 저장소](https://github.com/finislesennuis/kuku)

## 추가 연구 경험

[MOT 객체 추적 연구](projects/03-mot.md)는 검출과 ID 연결의 실패를 구분하고 GT를 검수한 경험이다. 백엔드 제출 PDF의 3개 프로젝트와는 별도로 제공한다.

## 공개 범위

MoveHouse는 필요한 코드만 추출한 채용용 사본이며 원본 서비스 전체 배포본이 아니다. 실제 키·DB·업로드 원문·회사 내부 자료를 포함하지 않는다. 팀 기반과 본인 변경은 프로젝트의 기여 문서에서 구분한다. 저장소를 공개했다고 서비스가 인터넷에 배포되는 것은 아니며, 실행 가능 범위와 미검증 항목은 각 프로젝트 문서에 명시한다.
