# 강윤성 | 개발 프로젝트·실무 포트폴리오

**서비스의 데이터 흐름을 연결하고, 실패한 요청 이후의 저장 상태까지 검증한다.**

Python·FastAPI·SQLAlchemy 기반 서비스 개발과 데이터 저장·검증, AI 에이전트 도구, 영상·이미지·음향 분석 경험을 정리했다. 프로젝트마다 목적, 담당 범위, 구현 방식과 검증 결과를 설명한다.

## 최신 포트폴리오

**[개발 종합 포트폴리오 PDF · 13쪽](downloads/KangYunseong_Backend_Portfolio.pdf)**

PDF와 아래 문서는 같은 프로젝트 구성을 따른다. 기존 PDF 링크를 계속 사용할 수 있도록 파일 경로를 유지하고 최신본으로 교체했다.

| PDF | 프로젝트·업무 | 활동 구분 | 상세 자료 |
|---|---|---|---|
| 1 | 경험·기술 개요 | 개발·실무·연구·협업 | 이 페이지 |
| 2~3 | MoveHouse | 청년취업사관학교 해커톤 | [구조·공개 코드·검증](projects/movehouse/) |
| 4 | 세모(세종에서 모하지) | 세종DX 해커톤 | [데이터 수집·정합성](projects/02-semo.md) |
| 5 | 상담 축어록 기반 sLLM 챗봇 | 기업연계형 캡스톤디자인 프로젝트 | [모델·백엔드 통합](projects/01-capstone.md) |
| 6 | 시험 좌석배치 DB | 데이터베이스 수업 프로젝트 | [스키마·배정·관계 조회](projects/04-seat-database.md) |
| 7 | AgentLab | 개인 개발 | [역할별 위임·실행 관찰·검증](projects/05-agentlab.md) |
| 8~10 | 영상 처리·이미지 모델·음향 분석 | 영상 AI 개발 실무 | [개선 과정·측정 조건](projects/06-work-experience.md) |
| 11 | MOT 다중 객체 추적 | 컴퓨터비전 학부연구 | [ID 연결·정답 검수·평가](projects/03-mot.md) |
| 12 | SK하이닉스·AWS·미래모빌리티 | 해커톤·공모전 | [문제 정의·기획·개발 참여](projects/07-hackathons.md) |
| 13 | PetPass | 블록체인 AI 해커톤 | [디지털 증명 기획·설계](projects/08-petpass.md) |
| 13 | 언더독 레볼루션 | 멋쟁이사자처럼 연합 동아리의 교내 활동 | [학습·팀 개발·멘토링](projects/09-underdog.md) |

## 01. MoveHouse — 주거 접근성 분석 서비스

**2026.10~2026.11 / 청년취업사관학교 해커톤 / 5인 팀 / 팀장, 접근성·배치 API 및 서버 통합**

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

**2025.03~2025.12 / 기업연계형 캡스톤디자인 프로젝트 / 3인 팀 / 팀장·모델 개발·백엔드 통합**

상담 축어록을 학습 가능한 화자·발화 쌍으로 정리하고 Qwen2.5 기반 LoRA 학습·추론 코드와 서비스 백엔드를 연결했다. **인증 → 세션 소유권 확인 → 응답 생성 → 대화 저장**을 구성하고, 시나리오·모델·fallback 응답을 서비스 계층에서 다뤘다. 로컬 프로토타입의 서비스 연결 경험이다.

`Python` `FastAPI` `SQLAlchemy` `JWT` `Transformers` `PEFT/LoRA`

[구조도·구현 이유·검증·담당 범위](projects/01-capstone.md) · [공개 응답 서비스 코드](https://github.com/kangyunseong/capdesign)

**공개 범위:** 상담 저장소에는 응답 서비스 파일 1개가 공개돼 있다. 상세 문서의 인증·DB·학습 흐름 설명과 공개 코드의 범위를 구분하며, 전체 서비스 실행본으로 안내하지 않는다.

## 03. 세모(세종에서 모하지) — 축제·관광 정보 서비스

**2025.07~2025.08 / 5인 팀 / 백엔드·데이터 수집 / 세종 DX 해커톤 대상(팀 수상)**

여러 출처의 축제·장소·여행 코스를 수집하고 API·DB에 연결한다. 수집 결과의 의미와 저장·조회 경로를 나눠 확인하며, 코스 수집이 기존 장소 원본을 덮어쓰는 경로와 중복 관계 저장을 수정한다. ChatGPT의 수집·파싱·병합 초안은 필드 의미와 실제 저장 결과를 기준으로 검토한다.

`Python` `FastAPI` `SQLAlchemy` `Selenium` `BeautifulSoup`

[서비스 화면·문제 해결·기여 근거](projects/02-semo.md) · [팀 코드 저장소](https://github.com/finislesennuis/kuku)

## 개발 도구·데이터베이스·연구

- **[AgentLab](projects/05-agentlab.md)**: 메인 에이전트의 역할별 순차 위임, 파일·버전 처리와 브라우저 검사, 모델·도구 실행 기록을 연결했다.
- **[시험 좌석배치 DB](projects/04-seat-database.md)**: 수업 프로젝트에서 배정 제약과 감독자의 인접 관계 점검을 데이터 구조로 표현했다.
- **[MOT 다중 객체 추적](projects/03-mot.md)**: 가림 이후 ID 연결을 연구하고, 269프레임의 정답을 검수해 검출과 ID 연결 지표를 나눠 평가했다.

## 실무·서비스 기획·협업

- **[영상·이미지·음향 분석 실무](projects/06-work-experience.md)**: 영상 처리 병목 개선, 이미지 모델 학습·평가 환경 구성, 음향 특징과 영상 행동의 대조 분석을 수행했다.
- **[해커톤·공모전](projects/07-hackathons.md)**: SK하이닉스 AI 해커톤, AWS Glocal Living-Lab Hackathon, 미래모빌리티 공모전의 참여 경험을 정리했다.
- **[PetPass](projects/08-petpass.md)**: 블록체인 AI 해커톤에서 반려동물 디지털 증명의 발급·제시·검증과 정보 보관 구조를 기획·설계했다.
- **[언더독 레볼루션](projects/09-underdog.md)**: 멋쟁이사자처럼 연합 동아리의 교내 활동명이다. 동료 학습, 서비스 기획·개발 회의와 멘토링을 통해 협업했다.

## 공개 범위

MoveHouse는 필요한 코드만 추출한 채용용 사본이다. 상담 챗봇·세모·MOT는 상세 설명과 기존 공개 코드 링크를 제공한다. 추가 프로젝트는 설계·담당 업무·검증 내용을 설명하는 문서로 정리했다. 실제 키·DB·원본 상담 자료·회사 내부 데이터와 SK하이닉스 현장 과제 데이터는 포함하지 않는다. 팀 기반과 본인 변경은 각 문서의 담당 범위에서 구분한다.
