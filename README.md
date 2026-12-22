# 강윤성 · 백엔드 개발과 영상 AI

[**개발 포트폴리오 PDF 보기 · 13쪽**](downloads/KangYunseong_Backend_Portfolio.pdf)　 [PDF 다운로드](https://raw.githubusercontent.com/kangyunseong/portfolio/main/downloads/KangYunseong_Backend_Portfolio.pdf)　 [공개 코드 실행 방법](projects/code-demos/README.md)

웹 서비스의 백엔드를 개발하고 농장 CCTV의 차량 인식 시스템을 개선했다. 차량 추적 속도를 높인 뒤에는 같은 영상을 다시 돌려 출입 기록이 달라지지 않았는지 살폈다. 매물 관리 서비스를 만들 때도 두 화면에서 같은 매물을 수정해 보고, DB에 어느 쪽의 정보가 남는지 확인했다.

**경력**　㈜인포벨리코리아 세종연구소 연구원 · 2026.09 ~ 재직 중<br>
**학력·자격**　고려대학교 세종캠퍼스 컴퓨터소프트웨어학과 졸업 · SQL 개발자(SQLD)<br>
**주요 기술**　Python · FastAPI · SQLAlchemy · PostgreSQL · MySQL · PyTorch · OpenCV · Docker · Linux · Git

## 프로젝트

| PDF | 프로젝트와 맡은 일 | 코드와 결과 |
|:--:|---|---|
| 02–03 | [스마트팜 방역](projects/06-work-experience.md#차량-인식과-탑승자-하차-감지) · 차량 추적 최적화, 번호판 모델 교체와 하차 기록 검증 | [지연 시간 비교](assets/figures/vehicle-latency.png) · [하차 장면 재구성](assets/figures/vehicle-tracks.png) |
| 04 | [산란계 행동과 음향](projects/06-work-experience.md#산란계-행동과-음향-분석) · 영상과 녹음 대조, 관찰 기준 설계 | [녹음 시차 보정](assets/figures/audio-alignment.png) |
| 05–06 | [MoveHouse](projects/movehouse/README.md) · 청년취업사관학교 해커톤<br>휠체어 이용자 주거 탐색 서비스 기획, 팀장, 백엔드 전체 구현과 통합<br>2026.11.09 | [저장 API](projects/movehouse/backend/app/domains/content/registration_router.py) · [실행 화면](projects/movehouse/docs/images/synthetic-demo-desktop.png) · [테스트](projects/movehouse/docs/validation.md) |
| 07 | [상담 축어록 기반 sLLM 챗봇](projects/01-capstone.md) · 기업연계형 캡스톤디자인 팀장, 모델 개발과 백엔드 전체 구현<br>2025.03 – 2025.12 | [응답 코드](projects/code-demos/capstone/src/chat_service.py) · [대화 분리 테스트](projects/code-demos/capstone/README.md) |
| 08 | [세모](projects/02-semo.md) · 세종 DX 해커톤, 축제·여행 코스 데이터 수집과 API 개발<br>2025.08.02 | [저장 함수](projects/code-demos/semo/src/course_storage_excerpt.py) · [재수집 결과](projects/code-demos/semo/README.md) |
| 09 | [다중 객체 추적(MOT) 연구](projects/03-mot.md) · 주요 프레임 선별, ID 연결과 정답 검수<br>2025.10 – 2026.09 | [추적 코드](projects/code-demos/mot/src/associate_ids_stable.py) · [실행 영상](projects/code-demos/mot/association-demo.gif) |
| 10 | [부정행위 방지 좌석 배치 서비스](projects/04-seat-database.md) · 데이터베이스 수업 개인 프로젝트<br>2025.09.01 – 2025.11.26 | [중복 배정 방지와 인접 좌석 조회](projects/04-seat-database.md#배정과-조회) |
| 11 | [PetPass](projects/08-petpass.md) · 블록체인 AI 해커톤, 반려동물 디지털 증명 서비스 제안<br>2026.05.01 – 2026.05.31 | [증명서 발급과 제출 절차](projects/08-petpass.md#보호자가-제출할-항목을-고르는-과정) |
| 12 | [서비스 기획](projects/07-hackathons.md) · 은둔 청년의 활동 지원과 호출형 쓰레기 수거 | [클라우드 해커톤](projects/07-hackathons.md#dsc-공유대학-aws-기업체-연계-클라우드-해커톤-프로그램) · [미래모빌리티 공모전](projects/07-hackathons.md#미래모빌리티-허브-아이디어-공모전) |
| 13 | [멀티에이전트 서비스](projects/10-multiagent.md) · 에이전트별 작업 분담과 결과 확인<br>2026.11 – 진행 중 | [개발 중인 기능과 기록 방식](projects/10-multiagent.md#작업별로-남기는-기록) |
| 13 | [SK하이닉스 AI 해커톤](projects/07-hackathons.md#sk하이닉스-ai-해커톤) · [언더독 레볼루션](projects/09-underdog.md) | AI 에이전트 개발 · 웹 서비스 팀 활동 |

## 농장 CCTV의 차량 검출·추적 시간 단축

농장 CCTV 영상을 여러 채널에서 동시에 처리하면 출입 기록이 늦어졌다. 새 프레임이 도착할 때까지 반복해서 확인하던 부분을 고치고 중복 복사를 줄였다. 최적화 후에는 번호판 인식 요청 횟수가 달라진 원인까지 추적해 앞선 결과를 반영한 뒤 다음 요청을 보내도록 조정했다.

![동일 FHD 영상 3채널, 채널당 6fps에서 입력부터 차량 검출·추적까지 평균 지연이 754.87ms에서 118.39ms로 감소](assets/figures/vehicle-latency.png)

실시간 처리 기준을 충족한 채널은 1개에서 최대 5개로 늘었다. 프레임 복사만 줄인 별도 시험에서는 영상 100개 모두 추적 결과와 이벤트 기록이 변경 전과 일치했다. [실험 조건과 하차 기록 검증 과정](projects/06-work-experience.md)

## 공개 코드로 확인할 수 있는 결과

### MoveHouse · 가구 배치에 따른 휠체어 이동 경로

가상 원룸에서 책상을 왼쪽으로 1m 옮기자 현관에서 주방까지 계산한 경로가 4.75m에서 4.30m로 바뀌었다. 벽과 출입구가 그대로인 만큼 저장한 도면 분석을 다시 사용하고 가구 위치에 따라 경로만 계산하도록 만들었다.

![가상 원룸에서 같은 휠체어와 두 가지 책상 배치로 계산한 경로](assets/figures/wheelchair-paths.png)

[도면 분석 재사용 코드](projects/movehouse/backend/app/domains/content/activity.py) · [매물 수정 충돌 테스트](projects/movehouse/backend/tests/test_unified_housing.py) · [실행 방법](projects/movehouse/README.md)

### 심리상담 챗봇 · 대화별 진행 단계 관리

같은 수면 고민을 두 대화에 입력하고 한쪽에서만 대화를 이어 갔다. 대화마다 진행 단계를 따로 관리해 A에서 다음 질문을 받아도 B는 첫 안내부터 시작한다. 아래 그림은 공개 코드에 가상 입력을 넣어 시나리오 분기를 검증한 결과다.

![두 대화의 시작·진행·초기화를 검증한 기록](assets/figures/session-flow.png)

[계정별 기록 관리](projects/01-capstone.md) · [응답 서비스](projects/code-demos/capstone/src/chat_service.py) · [검증 결과 5건](projects/code-demos/capstone/README.md)

### 세모 · 축제 검색과 여행 코스

축제 정보를 다시 수집할 때 기존 장소 설명을 보존하고 코스에 같은 장소가 중복 등록되지 않도록 저장 과정을 수정했다. 아래는 팀에서 발표한 화면이다. 데이터 수집, 저장과 조회 API, 연동 오류 수정을 맡았다.

<p>
  <img src="assets/semo/festival-map.png" width="210" alt="축제 지도">
  <img src="assets/semo/festival-list.png" width="210" alt="축제 목록">
  <img src="assets/semo/course-places.png" width="210" alt="여행 코스에 연결된 장소">
</p>

[수정한 코드와 커밋](projects/02-semo.md) · [같은 코스를 두 번 수집한 결과](projects/code-demos/semo/README.md)

### 다중 객체 추적 · 두 펜이 겹치는 순간

두 펜을 하나의 그룹으로 추적하다가 다시 떨어지면 분리 직후의 경로를 비교해 번호를 연결했다. 아래 영상은 가상 입력 12프레임에 공개 코드를 실행한 결과다.

![두 펜이 겹쳤다가 분리되는 추적 예제](projects/code-demos/mot/association-demo.gif)

[실제 연구 영상 269프레임 평가](projects/03-mot.md) · [예제 실행과 프레임별 출력](projects/code-demos/mot/README.md)

## 수상

| 시기 | 대회 | 수상 |
|---|---|---|
| 2025.08.02 | [세종 DX 해커톤](projects/02-semo.md) | 대상 · 세종특별자치시장상 |
| 2024.09.24 | [미래모빌리티 허브 아이디어 공모전](projects/07-hackathons.md#미래모빌리티-허브-아이디어-공모전) | 장려상 |
| 2024.08.14 – 2024.08.17 | [DSC 공유대학 AWS 기업체 연계 클라우드 해커톤 프로그램](projects/07-hackathons.md#dsc-공유대학-aws-기업체-연계-클라우드-해커톤-프로그램) | 최우수상(2등) |

실무 사례에는 측정 결과와 재구성한 그림을 사용했다. 공개 예제의 가상 입력과 프로젝트 당시의 실험 결과는 각 문서에서 구분했다. [예제 코드 출처](projects/code-demos/source-manifest.json)
