[전체 프로젝트](../../README.md)

# MoveHouse

**휠체어로 드나들고 생활할 수 있는 집인지, 보러 가기 전에 알려 주는 서비스**

![휠체어가 현관에서 침대까지 가는 길을 계산하고, 침대를 주방 쪽으로 옮기면 갈 수 없다고 알려 주는 화면](docs/demo/movehouse-demo.gif)

위 화면은 핵심 장면이다. [**매물 등록부터 보고서까지 전체 시연 보기 (1분 27초)**](#전체-시연)

**대회**　청년취업사관학교 해커톤 · 2026.11.09 · 5인 팀<br>
**담당**　팀장, 서비스 기획, 백엔드 전체 개발, 화면 연동과 통합 검증<br>
**기술**　Python · FastAPI · PostgreSQL · SQLAlchemy · OpenCV · pytest<br>
**AI 활용**　코드 작성과 반복 시험은 Claude와 Codex에 맡기고, 작업 보고서는 ChatGPT로 다시 검토했다. 무엇을 보여 주고 어디까지 답할지는 직접 정했다.

## 어떤 문제를 풀었나

휠체어 이용자는 월세와 위치가 마음에 들어도 건물 입구에 계단이 있거나, 침대를 놓고 나면 지나갈 공간이 부족해 발길을 돌릴 수 있다. 집을 직접 보러 가는 일부터 부담이다. 방문할 집을 미리 추릴 수 있도록 건물 출입 조건과 집 안의 이동 경로를 한 흐름으로 이었다.

## 전체 시연

해커톤 발표에 쓴 시연 영상이다.

![매물 등록, 조건 입력, 추천, 매물 상세, 가구 배치와 이동 경로, 종합 보고서까지 이어지는 1분 27초 시연](docs/demo/movehouse-full.gif)

[선명한 영상 내려받기 (mp4, 1분 27초, 8MB)](https://github.com/kangyunseong/portfolio/raw/main/projects/movehouse/docs/demo/movehouse-demo.mp4)

| 시각 | 화면 |
|---|---|
| 0:00 | 집을 내놓는 사람이 사진, 평면도, 출입 정보를 등록한다. 복도 폭처럼 모르는 값은 모른다고 남긴다 |
| 0:18 | 출입 정보를 빠짐없이 적은 매물에는 기록 배지를 준다 |
| 0:25 | 집을 찾는 사람이 예산과 휠체어의 폭·길이를 넣는다 |
| 0:29 | 조건에 맞는 집을 점수 순서로 추천하고, 나머지 집에는 확인할 점을 적는다 |
| 0:40 | 도면과 출입 정보, 가까운 역과 정류장까지 걸리는 시간을 본다 |
| 0:55 | 현관에서 침대까지 가는 길을 계산한다. 침대를 주방 쪽으로 옮기면 침대와 책상까지 갈 수 없다고 알려 준다 |
| 1:03 | 침대를 되돌리면 다시 갈 수 있다. 소파를 더 놓고 휠체어가 가는 길을 재생한다 |
| 1:20 | 좋은 점과 주의할 점을 종합 보고서로 정리한다 |

실제 중개 매물이 아니라 시연용 매물이다. LH 매물의 도면과 입체도는 LH 공급 자료에서 가져와 미리 분석해 두었고, 자료에 없는 건물 치수와 생활 조건은 가정해 넣었다. 처음에 등록하는 원룸은 사진과 평면도까지 가상이다. 지도는 카카오맵이고, 역과 정류장까지의 시간은 일반 보행 기준이다.

## 직접 정한 것

### 조건이 맞지 않는 집과 정보가 부족한 집을 구분한다

계단 없이 들어갈 길이 없는 집은 추천에서 뺐다. 복도 폭을 모르는 집은 치수를 확인하면 후보가 될 수 있어, 빼는 대신 부족한 정보를 표시했다. 필수 조건을 통과한 집끼리만 이용자의 우선순위로 순위를 정했다.

![가상 매물 네 곳에서 예산과 교통을 번갈아 우선했을 때의 추천 결과](../../assets/figures/housing-ranking.png)

### 가구를 옮기면 경로만 다시 계산한다

가구를 옮겨도 벽과 출입구는 그대로다. 그래서 도면을 분석한 결과는 저장해 두고, 가구를 움직일 때는 경로만 다시 찾게 했다. 해커톤 뒤 가상 원룸에서 책상 방향만 바꿔 보니 **길은 44.9cm 짧아졌지만 휠체어를 돌리는 각도의 합은 135° 늘어난** 경우가 있었다. 이용자가 비교할 수 있도록 두 값을 함께 보여 주는 방식을 제안했다. [배치 56개를 비교한 과정](analysis/README.md)

![가로 배치에서 475.1cm와 90도, 세로 배치에서 430.2cm와 225도](../../assets/figures/wheelchair-paths.png)

### 어느 기기에서 열어도 같은 자료가 보이게 한다

등록부터 조회까지 화면 담당자와 함께 확인하다가, 등록한 기기에서만 보이는 자료를 발견했다. 첨부 파일과 분석 결과를 매물 번호로 묶어 서버에 저장하도록 바꿨다. 두 사람이 같은 매물을 고칠 때는 먼저 저장한 내용이 지워지지 않도록, 오래된 화면에서 보낸 수정은 거부한다.

![원본 서비스와 공개 코드의 처리 구조](docs/images/architecture.svg)

## 코드

이 폴더에는 팀 저장소에서 고른 핵심 백엔드 코드가 있다. 영상에 나오는 전체 화면 코드는 팀이 함께 만든 것이라 연결 부분 두 파일만 넣었다.

| 볼 것 | 위치 |
|---|---|
| 매물 등록과 저장 | [registration_router.py](backend/app/domains/content/registration_router.py) · [service.py](backend/app/domains/content/service.py) |
| 도면 분석 결과 저장과 재계산 | [activity.py](backend/app/domains/content/activity.py) |
| 이동 경로 계산(팀 공동 코드 포함) | [calculator.py](backend/app/activity/calculator.py) |
| 테스트 | [test_unified_housing.py](backend/tests/test_unified_housing.py) · [test_showcase.py](backend/tests/test_showcase.py) |
| 화면 연동 | [reference](reference/README.md) |

[담당 범위](docs/contributions.md) · [구조와 선택 이유](docs/architecture.md) · [검증 결과와 한계](docs/validation.md) · [출처와 공개 범위](NOTICE.md)

<details>
<summary><b>직접 실행하기</b> (Python 3.12, PostgreSQL 17)</summary>

영상의 전체 서비스가 아니라, 공개한 백엔드와 작은 확인용 화면이 실행된다.

1. 저장소를 받아 `projects/movehouse/backend`로 이동한다.
2. 가상환경을 만들고 `python -m pip install -r requirements-dev.txt`를 실행한다.
3. 전용 DB `movehouse_portfolio_demo`를 만들고 `DATABASE_URL`, `TEST_DATABASE_URL`, `MOVEHOUSE_UPLOAD_DIR`을 설정한다. 형식은 [.env.example](.env.example)에 있으며 자동으로 읽지 않는다.
4. 다음을 차례로 실행하고 <http://localhost:8000>을 연다.

```sh
python -m alembic upgrade head
python demo_data.py
python -m pytest -q
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

`TEST_DATABASE_URL`이 없으면 테스트를 건너뛰므로 통과로 보면 안 된다. Docker Compose 설정(`docker compose up --build -d`)도 있지만 아직 실행해 확인하지 못했다.

</details>

이 서비스의 계산은 실제 접근성을 인증하는 결과가 아니다. 계산이 끝나지 않은 상태를 갈 수 없다고 단정하지 않는다.
