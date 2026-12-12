# 강윤성 | IT 서비스 기획·개발 포트폴리오

**사용 흐름을 구체화하고, 구현과 검증으로 연결한다.**

사용자의 필요를 서비스 흐름으로 구체화한 기획 경험, 백엔드 전체 구현과 서비스 통합, 데이터·AI 실무의 개선·검증 경험을 정리했다.

[IT 서비스 기획·개발 포트폴리오 PDF · 13쪽](downloads/KangYunseong_Backend_Portfolio.pdf) · [공개 코드 재현 방법](projects/code-demos/README.md)

## 먼저 볼 경험

| 관점 | 경험과 역할 | 자료 |
|---|---|---|
| 문제를 서비스로 구체화 | 미래모빌리티: 현장 문제·기술 조사, 호출·이동·수거 흐름 정리, 제안서·발표 | [기획 과정](projects/07-hackathons.md), [PDF 2쪽](downloads/KangYunseong_Backend_Portfolio.pdf#page=2) |
| 기획을 구현과 통합으로 연결 | MoveHouse: 팀장·서비스 기획·백엔드 전체 구현, 같은 매물의 자료와 분석 결과 연결 | [프로젝트 구조](projects/movehouse/README.md), [PDF 3~4쪽](downloads/KangYunseong_Backend_Portfolio.pdf#page=3) |
| 개선 효과를 근거로 확인 | 영상 처리 실무: 병목 분리, 변경 전후 비교, 출력·저장 결과 검증 | [공개 가능한 실무 설명](projects/06-work-experience.md), [PDF 8쪽](downloads/KangYunseong_Backend_Portfolio.pdf#page=8) |

## 핵심 코드와 결과 바로 보기

| 프로젝트·역할 | 직접 볼 코드 | 결과·검증 |
|---|---|---|
| **MoveHouse** · 팀장, 백엔드 전체 구현·서비스 통합 | [통합 저장 API](projects/movehouse/backend/app/domains/content/registration_router.py), [분석 저장·재계산](projects/movehouse/backend/app/domains/content/activity.py) | [실행 화면](projects/movehouse/docs/images/synthetic-demo-desktop.png), [9개 테스트와 실행 방법](projects/movehouse/docs/validation.md) |
| **세모** · 백엔드·데이터 수집 | [코스 저장 함수](projects/code-demos/semo/src/course_storage_excerpt.py), [팀 ORM 모델](projects/code-demos/semo/src/models.py), [본인 수정 diff](https://github.com/finislesennuis/kuku/commit/392ac702996cb97938dc37618c268f0c47f755c0) | [팀 서비스 화면](projects/02-semo.md), [중복 처리·원본 보존 실행 결과](projects/code-demos/semo/README.md) |
| **sLLM 상담 챗봇** · 팀장, 모델 개발·백엔드 통합 | [공개 응답 서비스](projects/code-demos/capstone/src/chat_service.py) | [세션 분리·초기화·fallback 5개 확인](projects/code-demos/capstone/README.md) |
| **MOT 연구** · 키프레임·ID 연결·평가 | [ID 연결·복구](projects/code-demos/mot/src/associate_ids_stable.py), [마스크 입력 처리](projects/code-demos/mot/src/associate_ids.py) | [추적 결과 GIF](projects/code-demos/mot/association-demo.gif), [프레임별 결과와 실행 방법](projects/code-demos/mot/README.md) |

코드는 기존 공개 구현을 기준으로 한다. 별도로 추가한 합성 예제와 실행 결과는 **포트폴리오용 재현 자료**이며, 당시 운영 성과·모델 정확도와 구분한다. 출처와 변경 여부는 [파일별 기록](projects/code-demos/source-manifest.json)에서 확인할 수 있다.

## MoveHouse — 저장과 분석을 하나의 흐름으로

**팀 프로젝트·청년취업사관학교 해커톤 / 2026.10~2026.11 / 팀장·백엔드 전체 구현**

같은 매물의 기본정보·사진·도면·분석 결과를 서버 기준으로 연결했다. 오래된 수정은 충돌로 거부하고, 저장된 공간 분석은 가구 재계산에 재사용한다.

![공개 사본의 합성 매물로 조회·재계산·충돌을 확인하는 실행 화면](projects/movehouse/docs/images/synthetic-demo-desktop.png)

공개 준비 과정에서 만든 합성 시연 화면이다. [통합 저장 API](projects/movehouse/backend/app/domains/content/registration_router.py) → [저장 서비스](projects/movehouse/backend/app/domains/content/service.py) → [회귀 테스트](projects/movehouse/backend/tests/test_unified_housing.py) 순서로 읽으면 처리 흐름을 확인할 수 있다.

[전체 구조·실행 방법](projects/movehouse/README.md) · [담당 범위와 코드 근거](projects/movehouse/docs/contributions.md)

## 세모(세종에서 모하지) — 수집부터 DB 조회까지

**세종DX 해커톤 대상 / 2025.07~2025.08 / 5인 팀**

축제·장소·여행 코스를 수집해 API와 DB에 연결했다. 장소 원본과 코스 연결의 저장 책임을 나누고, 모델·스키마의 필드명을 맞춰 통합 오류를 수정했다.

<p>
  <img src="assets/semo/festival-map.png" width="230" alt="세모 팀 서비스 축제 지도">
  <img src="assets/semo/festival-list.png" width="230" alt="세모 팀 서비스 축제 목록">
  <img src="assets/semo/course-places.png" width="230" alt="세모 팀 서비스 코스·장소 탐색">
</p>

당시 발표자료의 팀 서비스 화면이다. 담당 범위는 수집·API·DB와 통합 디버깅이다. 공개 저장 함수를 가상 코스로 실행해 **중복 입력 3건에서 관계 2건 저장, 재실행 후 관계 2건 유지, 기존 장소 설명 보존**을 확인했다.

[담당 코드·재현 결과](projects/code-demos/semo/README.md) · [당시 문제 해결과 기여 근거](projects/02-semo.md) · [팀 원본 저장소](https://github.com/finislesennuis/kuku)

## sLLM 상담 챗봇 — 모델 응답을 대화 서비스로 연결

**기업연계형 캡스톤디자인 프로젝트 / 2025.03~2025.12 / 3인 팀 팀장**

상담 데이터 준비·LoRA 학습 및 추론 코드와 서비스 백엔드를 연결했다. 공개된 응답 서비스에서는 **세션별 시나리오 → 모델 호출 → fallback**의 분기를 확인할 수 있다.

| 이번 공개 코드 재현 | 결과 |
|---|---|
| 서로 다른 세션의 시나리오 진행 | 각 세션이 독립적으로 시작·진행 |
| 시나리오 초기화 | 첫 응답으로 복귀 |
| 모델 파일이 없는 환경 | 원본 fallback 경로로 응답 |

[응답 서비스 코드](projects/code-demos/capstone/src/chat_service.py) · [5개 확인의 입력·출력과 재현 방법](projects/code-demos/capstone/README.md) · [전체 담당 범위·구조](projects/01-capstone.md)

공개 코드는 응답 서비스 범위이다. 위 예제는 전체 인증·DB·모델 학습 실행이나 상담 품질 검증을 대신하지 않는다.

## MOT — 가림 이후의 ID 연결

**컴퓨터비전 학부연구 / 키프레임 선택·ID 연결·정답 검수와 평가**

객체가 겹친 동안은 그룹으로 다루고, 분리된 뒤에는 여러 관측의 경로를 비교하는 ID 연결을 연구했다.

![기존 MOT 공개 코드가 합성 입력 12프레임에서 출력한 추적 상태](projects/code-demos/mot/association-demo.gif)

기존 ID 연결 코드에 합성 프레임·마스크를 넣어 생성한 실제 출력이다. 원본 연구 영상이나 SAM3 추론 결과가 아니다. **12프레임 처리, 그룹 추적 2프레임, 복구 구간 갱신 5프레임**의 상태를 코드·이미지·JSON으로 확인할 수 있다.

[ID 연결 코드](projects/code-demos/mot/src/associate_ids_stable.py) · [실행 방법·상태별 이미지·JSON](projects/code-demos/mot/README.md) · [실제 연구 평가와 해석](projects/03-mot.md) · [원본 저장소](https://github.com/kangyunseong/MOT-project)

## 전체 경험과 PDF 위치

| PDF | 프로젝트·업무 | 활동 구분 | 상세 자료 |
|---|---|---|---|
| 1 | 소개·경력·수상·핵심 기술 | 지원자 소개 | 이 페이지 |
| 2 | 미래모빌리티·AWS·SK하이닉스 | 공모전·해커톤 | [문제 정의·기획·개발 참여](projects/07-hackathons.md) |
| 3~4 | MoveHouse | 팀 프로젝트·청년취업사관학교 해커톤 | [기획·구조·공개 코드·검증](projects/movehouse/) |
| 5 | 세모(세종에서 모하지) | 세종DX 해커톤 | [데이터 수집·정합성](projects/02-semo.md) |
| 6 | PetPass | 블록체인 AI 해커톤 | [디지털 증명 기획·설계](projects/08-petpass.md) |
| 7 | 상담 축어록 기반 sLLM 챗봇 | 기업연계형 캡스톤디자인 프로젝트 | [모델·백엔드 통합](projects/01-capstone.md) |
| 8~10 | 영상 처리·이미지 모델·음향 분석 | 영상 AI 개발 실무 | [개선 과정·측정 조건](projects/06-work-experience.md) |
| 11 | 시험 좌석배치 DB | 데이터베이스 수업 개인 프로젝트 | [스키마·배정·관계 조회](projects/04-seat-database.md) |
| 12 | MOT 다중 객체 추적 | 컴퓨터비전 학부연구 | [ID 연결·정답 검수·평가](projects/03-mot.md) |
| 13 | 언더독 레볼루션 | 멋쟁이사자처럼 연합 동아리의 교내 활동 | [학습·팀 개발·멘토링](projects/09-underdog.md) |


좌석배치 DB와 PetPass는 현재 공개 저장소에서 원본 코드를 확인할 수 없어 [DB 설계 설명](projects/04-seat-database.md)과 [PetPass 기획·설계](projects/08-petpass.md)로 안내한다. 실무 경험은 공개 가능한 업무·성과 설명으로 구성했다.

## 공개 자료 범위

실제 키·DB·상담 원문·회사 내부 자료·SK하이닉스 현장 과제 데이터는 포함하지 않는다. 프로젝트 담당 범위와 공개 코드의 출처를 함께 기록하고, 재현 예제의 합성 입력과 실제 프로젝트 산출물을 각각 표시했다.
