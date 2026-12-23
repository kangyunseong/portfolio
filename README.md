# 강윤성 · 백엔드 개발과 데이터 분석

[**포트폴리오 PDF 보기 · 17쪽**](downloads/KangYunseong_Backend_Portfolio.pdf)　 [PDF 다운로드](https://raw.githubusercontent.com/kangyunseong/portfolio/main/downloads/KangYunseong_Backend_Portfolio.pdf)　 [코드 실행 방법](projects/code-demos/README.md)

사용자가 결정을 내릴 때 어떤 정보가 필요한지부터 생각한다. 휠체어 이용자를 위한 주거 탐색 서비스를 만들면서는 짧은 길과 방향을 적게 바꾸는 길이 같은지 직접 비교했다. 농장 출입 시스템에서는 번호판의 글자를 찾는 점수가 올라도 차량 번호 전체를 맞힌 건수는 얼마나 달라지는지 확인했다.

**경력**　㈜인포벨리코리아 세종연구소 연구원 · 2026.09 ~ 재직 중<br>
**학력·자격**　고려대학교 세종캠퍼스 컴퓨터소프트웨어학과 졸업 · SQL 개발자(SQLD)<br>
**기술**　Python · SQL · FastAPI · PostgreSQL · MySQL · PyTorch · OpenCV · Docker

## 프로젝트

| PDF | 프로젝트 및 담당 역할 | 코드와 결과 |
|:--:|---|---|
| 02–04 | [산란계 행동과 음향 분석](projects/06-work-experience.md#산란계-행동과-음향-분석) · 영상과 녹음 대조, 검토 도구 개발, 사육실 비교 | [검토 화면](assets/figures/audio-review.png) · [비교 표본 선정](assets/figures/audio-sampling.png) |
| 05–06 | [스마트팜 방역](projects/06-work-experience.md#차량-인식과-탑승자-하차-감지) · 차량 검출·추적 지연 단축, 번호판 인식과 하차 기록 검증 | [지연 시간](assets/figures/vehicle-latency.png) · [하차 장면](assets/figures/vehicle-tracks.png) |
| 07–08 | [수중 영상 분석](projects/06-work-experience.md#수중-영상-분석) · 넙치 자세 추정, 송어 위치 표시 검수와 모델 평가 | [학습 사진 선별](assets/figures/fish-labels.png) · [자세 추정](assets/figures/fish-pose.png) |
| 09–11 | [MoveHouse](projects/movehouse/README.md) · 휠체어 이용 청년의 주거 탐색<br>팀장, 서비스 기획, 백엔드 전체 개발 및 화면 연동 | [저장 API](projects/movehouse/backend/app/domains/content/registration_router.py) · [실행 화면](projects/movehouse/docs/images/synthetic-demo-desktop.png) · [경로 비교](projects/movehouse/analysis/README.md) |
| 12 | [세모](projects/02-semo.md) · 축제와 여행 코스 데이터 수집, 검색 및 저장 API 개발 | [화면](assets/semo/festival-map.png) · [코스 저장 코드](projects/code-demos/semo/src/course_storage_excerpt.py) |
| 13 | [상담 축어록 기반 심리상담 챗봇](projects/01-capstone.md) · 팀장, 상담 자료 정리, 모델 학습, 백엔드 전체 구현 | [응답 코드](projects/code-demos/capstone/src/chat_service.py) · [대화 분리 검증](projects/code-demos/capstone/README.md) |
| 14 | [시험 좌석 자동 배정](projects/04-seat-database.md) · 데이터베이스 수업 개인 과제, MySQL 설계와 감독자용 조회 기능 개발 | [좌석표](assets/figures/seat-checks.png) · [조회 예제](projects/code-demos/seats/check_seats.sql) |
| 15 | [다중 객체 추적 연구](projects/03-mot.md) · 가림 전후 식별 번호 연결, 정답 검수와 오류 분석 | [추적 코드](projects/code-demos/mot/src/associate_ids_stable.py) · [실행 영상](projects/code-demos/mot/association-demo.gif) |
| 16 | [멀티에이전트 서비스](projects/10-multiagent.md) · 개발 중<br>[PetPass](projects/08-petpass.md) · 반려동물 디지털 증명 서비스 제안 | [작업 확인 방식](projects/10-multiagent.md#작업별로-남기는-기록) · [증명서 제출 절차](projects/08-petpass.md#보호자가-제출할-항목을-고르는-과정) |
| 17 | [서비스 기획과 해커톤](projects/07-hackathons.md) · 호출형 쓰레기 수거, 은둔 청년 활동 지원 | [SK하이닉스 AI 해커톤](projects/07-hackathons.md#sk하이닉스-ai-해커톤) · [언더독 레볼루션](projects/09-underdog.md) |

## 프로젝트에서 확인한 세 가지 질문

### 소리만 듣고 닭이 쪼인 순간을 구별할 수 있을까?

울음만 들으면 쪼이기 전부터 울던 경우와 쪼인 뒤에 울기 시작한 경우를 구분하기 어렵다. 같은 시각의 영상과 녹음을 함께 확인해 비슷한 소리 7건을 더 찾았다. 행동과 소리를 다시 대조할 수 있도록 선택한 구간을 유지한 채 다른 카메라로 전환하는 검토 도구를 만들었다.

![같은 시점의 소리와 행동을 연결하는 검토 방식 재구성](assets/figures/audio-review.png)

[소리 후보를 고른 기준과 두 사육실의 비교 결과](projects/06-work-experience.md#산란계-행동과-음향-분석)

### 처리 속도가 빨라져도 같은 차량이 같은 기록으로 남을까?

여러 영상을 동시에 처리할 때 어디에서 기다리는지 측정해 차량 검출·추적까지의 평균 지연을 **84.3%** 줄였다. 화면 복사 방식만 바꾼 별도 시험에서는 동일한 영상 100개의 차량 추적 결과와 이벤트 기록이 변경 전후에 일치했다.

![대기열 진입부터 검출과 추적을 마치기까지의 평균 지연이 754.9ms에서 118.4ms로 감소](assets/figures/vehicle-latency.png)

[번호판 인식과 탑승자 하차 기록을 검증한 방법](projects/06-work-experience.md#차량-인식과-탑승자-하차-감지)

### 휠체어로 가는 길이 짧아지면 회전도 줄어들까?

MoveHouse의 경로 계산 기능으로 가상 원룸에서 같은 위치의 책상만 돌려 봤다. 두 배치 모두 경로를 찾은 25곳 중 한 곳에서는 **거리가 44.9cm 줄었지만 누적 회전각은 135° 늘었다.** 이동 거리를 줄이는 편이 좋은지, 방향을 덜 바꾸는 편이 좋은지 이용자가 선택할 수 있도록 두 값을 함께 보여 주는 방식을 제안했다.

![같은 위치에서 책상의 방향만 바꿨을 때의 두 이동 경로](assets/figures/wheelchair-paths.png)

[가상 배치 56개와 비교 결과](projects/movehouse/analysis/README.md) · [SQL](projects/movehouse/analysis/compare.sql) · [백엔드 검증](projects/movehouse/docs/validation.md)

## 수상

| 시기 | 대회 | 수상 |
|---|---|---|
| 2025.08.02 | [세종 DX 해커톤](projects/02-semo.md) | 대상 · 세종특별자치시장상 |
| 2024.09.24 | [미래모빌리티 허브 아이디어 공모전](projects/07-hackathons.md#미래모빌리티-허브-아이디어-공모전) | 장려상 |
| 2024.08.14 – 08.17 | [DSC 공유대학 AWS 기업체 연계 클라우드 해커톤 프로그램](projects/07-hackathons.md#dsc-공유대학-aws-기업체-연계-클라우드-해커톤-프로그램) | 최우수상(2등) |

실무 사례는 요약 결과와 재구성한 그림으로 설명했다. 회사 원본 영상·녹음·소스 코드는 포함하지 않았다. 팀 프로젝트는 담당 범위와 [공개 예제의 출처](projects/code-demos/source-manifest.json)를 구분해 표기했다.
