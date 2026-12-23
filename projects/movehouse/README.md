[전체 프로젝트](../../README.md) · [포트폴리오 9–11쪽](../../downloads/KangYunseong_Backend_Portfolio.pdf#page=9)

# MoveHouse · 휠체어 이용 청년의 주거 탐색

**청년취업사관학교 해커톤 · 2026.11.09 · 5인 팀**<br>
**담당**　팀장, 서비스 기획, 백엔드 전체 개발, 화면 연동과 통합 검증<br>
**기술**　Python · FastAPI · PostgreSQL · SQLAlchemy · OpenCV · pytest

독립을 준비하는 휠체어 이용자는 집을 직접 보러 가는 과정 자체가 부담스러울 수 있다. 월세와 위치가 마음에 들어도 건물 입구에 계단이 있거나 방에 침대를 놓고 나면 휠체어가 지나갈 공간이 부족할 수 있다. 방문할 집을 미리 추릴 수 있도록 건물 출입 조건과 실내 이동 경로를 한 흐름으로 연결했다.

[실행 화면](docs/images/synthetic-demo-desktop.png) · [매물 등록 API](backend/app/domains/content/registration_router.py) · [검증한 항목](docs/validation.md) · [거리와 회전각 비교](analysis/README.md)

## 조건이 맞지 않는 집과 정보가 부족한 집

계단 없이 들어갈 수 있는 길이 없다면 추천에서 제외했다. 복도 폭을 모르는 집은 치수를 확인하면 후보가 될 수 있어 부족한 정보를 따로 표시했다. 필수 조건을 통과한 매물끼리만 이용자의 우선순위에 따라 순위를 정했다.

![가상 매물 네 곳에서 예산과 교통을 번갈아 우선했을 때의 추천 결과](../../assets/figures/housing-ranking.png)

해커톤 이후 가상 매물 네 곳으로 추천 결과를 확인했다. 같은 월세 상한에서 예산을 우선하면 월세가 낮은 A가, 교통을 우선하면 정류장에 가까운 B가 첫 번째였다. C와 D는 가격이 더 낮아도 어느 목록에도 들어가지 않았다.

## 같은 위치에서 책상만 돌렸을 때

방 사진과 도면을 모으면서 가구를 옮겨도 벽과 출입구는 그대로라는 점에 주목했다. 도면을 분석한 결과는 저장하고 가구를 움직일 때는 경로만 다시 찾도록 설계했다. 이후 가상 원룸에서 책상 방향을 바꿔 보니 이동 거리가 줄어도 회전각이 커지는 사례가 있었다.

![가로 배치에서 475.1cm와 90도, 세로 배치에서 430.2cm와 225도](../../assets/figures/wheelchair-paths.png)

현관에서 주방까지 **44.9cm 짧아진 경로에서 휠체어를 돌리는 각도의 합은 135° 늘었다.** 이용자가 비교할 수 있도록 두 값을 함께 표시하는 방식을 제안했다. [가상 배치 56개의 분석 과정과 결과](analysis/README.md)

## 도면을 다른 기기에서 다시 여는 과정

화면 담당자와 등록부터 조회까지 함께 확인하던 중, 등록한 기기에서만 보이는 자료를 발견했다. 매물 번호를 기준으로 첨부 파일과 분석 결과를 서버에 함께 저장해 다른 기기에서도 같은 매물을 열 수 있게 했다. 새 도면이 올라왔을 때는 이전 도면의 경로가 섞이지 않게 했다.

[저장 서비스](backend/app/domains/content/service.py) · [도면 분석 결과 재사용](backend/app/domains/content/activity.py) · [통합 테스트](backend/tests/test_unified_housing.py)

![원본 서비스와 공개 사본의 처리 구조](docs/images/architecture.svg)

## 두 기기에서 같은 매물을 수정할 때

두 사람이 같은 화면에서 출발하면 뒤에 도착한 요청이 먼저 저장한 수정을 덮어쓸 수 있다. 화면을 열 때 받은 버전과 서버의 현재 버전이 일치할 때만 변경을 저장하도록 했다.

| 가상 요청 | 저장 직전 상태 | 결과 |
|---|---|---|
| 먼저 도착한 A | 요청과 서버의 버전이 모두 0 | 200 · 저장 성공 |
| 나중에 도착한 B | 요청 버전 0, 서버 버전 1 | 409 · 수정 거부 |

DB를 다시 조회해 A가 저장한 제목이 유지되는 것을 확인했다. 공개 사본에서 기기 간 조회와 동시 수정, 도면 교체를 포함한 [백엔드 테스트 9건](docs/validation.md)이 모두 통과했다.

## 담당 범위와 공개 예제

- [담당 범위와 코드 출처](docs/contributions.md) · [아키텍처](docs/architecture.md) · [화면 연동 코드](reference/README.md)
- [공개 사본 변경 사항](docs/adaptations.md) · [시연 자료의 범위](docs/publication.md)
- 팀 프로젝트 기준 코드는 `bdfbae1`이며 공개 예제 구성과 검증은 2026.12에 진행했다. 개발 과정에서 Claude와 ChatGPT를, 추가 시뮬레이션 코드 작성에는 Codex를 활용했다.
- 아래 실행 화면은 가상 매물과 합성 도면을 쓰는 공개 사본이다. 원본 서비스와 다른 부분은 위 문서에 정리했다.

## 실행

이 포트폴리오 저장소를 복제한 뒤 MoveHouse 디렉터리로 이동한다.

```sh
git clone https://github.com/kangyunseong/portfolio.git
cd portfolio/projects/movehouse
```

Docker Compose를 쓸 경우 위에서 이동한 MoveHouse 디렉터리에서 다음을 실행한다.

```sh
docker compose up --build -d
```

- 화면: <http://localhost:8000>
- API 명세: <http://localhost:8000/docs>
- 테스트: `docker compose exec api python -m pytest -q`
- 종료: `docker compose stop`

Compose에는 로컬 시연용 계정만 포함하고 외부 AI 키는 사용하지 않는다. DB를 호스트에 공개하지 않으며 화면도 `127.0.0.1`에만 바인딩한다. **현재 PC에는 Docker가 없어 Compose 자체는 실행하지 못했다.** 아래 Python/PostgreSQL 직접 실행 경로로 API·마이그레이션·테스트·화면을 검증했다.

### Python 3.12 / PostgreSQL 17 직접 실행

1. 전용 DB `movehouse_portfolio_demo`를 준비한다. 기존 운영 DB를 사용하지 않는다.
2. `backend`에서 가상환경을 만든 뒤 `python -m pip install -r requirements-dev.txt`를 실행한다.
3. `DATABASE_URL`, `TEST_DATABASE_URL`을 해당 DB로 설정하고 `MOVEHOUSE_UPLOAD_DIR`을 로컬 시연 파일 폴더로 지정한다. 설정 형식은 [.env.example](.env.example)을 참고한다. Python은 해당 파일을 자동으로 읽지 않는다.
4. 다음 명령을 차례로 실행한다.

```sh
python -m alembic upgrade head
python demo_data.py
python -m pytest -q
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

`demo_data.py`는 DB 이름이 `movehouse_portfolio_demo`인 경우에만 초기화하며 기존 합성 매물이 있으면 수정하지 않는다. 테스트는 매 실행마다 별도 스키마를 만들고 해당 스키마만 정리한다. `TEST_DATABASE_URL`이 없으면 테스트가 건너뛰어지므로 통과로 판단하면 안 된다.

## 화면에서 확인하기

1. **서버 자료 조회**로 같은 매물의 첨부·분석 상태를 읽는다.
2. **책상 90° 회전 → 저장 공간으로 재계산**으로 외부 AI 호출 없이 계산한다.
3. **수정 충돌 확인**으로 오래된 revision의 수정이 409로 거부되고 기존 제목이 유지되는지 본다.

공개 예제는 미리 만든 공간 정보를 불러와 외부 AI를 호출하지 않는다. 별도 테스트에서는 최초 분석 한 번 이후에 책상을 네 방향으로 돌려도 추가 호출 없이 저장한 공간 정보를 다시 사용했다.

![합성 자료로 조회·재계산·수정 충돌을 확인하는 화면](docs/images/synthetic-demo-desktop.png)

## 검증과 한계

- 검증 결과·환경·원본/신규 테스트 구분: [validation.md](docs/validation.md).
- 프로세스 내부 작업 큐를 사용한다. 작업 중 재시작에 대한 영속 큐 복구나 외부 AI의 exactly-once 실행을 보장하지 않는다.
- 파일 업로드와 DB 변경은 하나의 분산 트랜잭션이 아니다.
- 계산이 끝나지 않은 상태를 이동 불가능으로 단정하지 않는다. 합성 예제는 실제 접근성 인증이 아니다.
- [공개 사본 변경](docs/adaptations.md)과 [공개 전 확인 사항](docs/publication.md)을 따로 기록한다. 원본 팀 코드의 공개 범위 확인이 완료되었다고 간주하지 않는다.
