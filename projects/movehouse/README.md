[← 전체 포트폴리오](../../README.md)

# MoveHouse · 공유 매물 자료와 도면 분석의 서버 통합

휠체어 이용자가 방문 전에 도면·매물 자료로 실내 이동과 가구 배치 가능성을 검토하는 팀 프로젝트이다. 지역과 가격만으로 판단하기 어려운 주거 공간의 적합성을, 개인의 이동 조건과 공간 정보로 확인하려는 목적으로 개발한다.

이 저장소는 **매물 통합 저장, 수정 충돌 처리, 저장된 도면 분석의 재사용**을 설명하는 채용용 사본이다. 원본 전체 서비스와 동일한 배포본은 아니다.

| 항목 | 내용 |
|---|---|
| 원본 개발 | 2026.10~2026.11 · 5인 팀 · 청년취업사관학교 해커톤 |
| 담당 | 강윤성 · 팀장, 서비스 기획, 백엔드 전체 구현, 서비스 통합 및 검증 |
| 주요 기술 | Python, FastAPI, SQLAlchemy, PostgreSQL, Alembic, Shapely, OpenCV, pytest |
| 원본 화면 | React·TypeScript. 핵심 API 연결 코드는 [reference](reference/README.md)에 보관한다. |
| 사용·운영 | 팀 프로젝트 시연·개발 검증. 실제 사용자 수나 상용 운영 성과는 기재하지 않는다. |
| AI 개발 보조 | 제공된 개발 기록에 Claude·ChatGPT 활용이 있다. 정확한 제품명과 PR별 생성 범위는 미확정이며, 커밋만으로 직접 작성 비율을 주장하지 않는다. |
| 원본 분석 기준 | `bdfbae148c151d57c5474c936d56e7fe5fb3bade` · 2026.11.05 |
| 공개 사본 작성 | 2026.12.08. 합성 시연 화면·자료·추가 검증은 이번 공개 준비 과정에서 만든다. |

## 먼저 볼 자료

1. [아키텍처와 처리 흐름](docs/architecture.md): 어떤 문제를 어떤 저장 구조로 해결하는가.
2. [담당 범위와 코드 근거](docs/contributions.md): 백엔드 구현 전반의 담당 범위와 공개 코드의 제출 이력을 확인한다.
3. [통합 저장 API](backend/app/domains/content/registration_router.py) → [저장 서비스](backend/app/domains/content/service.py) → [회귀 테스트](backend/tests/test_unified_housing.py).
4. [분석 결과 저장·재사용](backend/app/domains/content/activity.py)과 [검증 결과](docs/validation.md).

![원본 구조와 채용용 실행 범위](docs/images/architecture.svg)

## 핵심 문제와 구현

### 다른 기기에서도 같은 매물 자료를 확인한다

기본 매물은 서버에 있지만 사진·접근성·일부 분석 자료는 브라우저 또는 별도 로컬 저장소에 남는 구조에서는, 같은 매물을 다른 기기에서 열어도 같은 자료를 보기 어렵다. 매물 ID를 기준으로 기본정보·부가정보·첨부·현재 분석을 함께 조회하는 API를 연결한다.

기본정보와 부가정보는 같은 DB 트랜잭션으로 저장한다. 저장 계층의 소유권·revision·첨부 참조 검사를 통합 저장에서도 적용하여 타인 수정과 오래된 버전의 덮어쓰기를 거부한다. 첨부 업로드는 통합 저장에 앞선 별도 단계이다.

### 도면 해석과 가구 재계산을 분리한다

분석 상태·공간·원본 파일 ID와 SHA-256을 PostgreSQL에 보관한다. 조회와 가구 변경에서는 저장된 공간을 재사용하고, 원본이 바뀌면 과거 분석으로 계산하지 않도록 거부한다. 외부 AI가 필요한 해석과 결정적인 공간 계산의 책임을 분리한다.

원본 회귀 테스트는 제공자 대역으로 분석을 1회 수행한 뒤 가구를 **0·90·180·270도**로 재계산해도 추가 호출이 없는지 확인한다. 이 수치를 실제 비용 절감률이나 운영 처리량으로 환산하지 않는다.

## 실행

이 포트폴리오 저장소를 복제한 뒤 MoveHouse 디렉터리로 이동한다.

```sh
git clone https://github.com/kangyunseong/portfolio.git
cd portfolio/projects/movehouse
```

Docker Compose를 사용할 수 있다면 저장소 루트에서 다음을 실행한다.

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

아래 화면과 평면도는 공개 사본을 위해 새로 만든 합성 예제이다. 실제 사용자 자료나 당시 서비스 화면이 아니다. 합성 분석 레코드의 호출 수는 0이며, 원본 제공자 대역 테스트의 최초 호출 1회와 구분한다.

![합성 자료로 조회·재계산·수정 충돌을 확인하는 화면](docs/images/synthetic-demo-desktop.png)

## 검증과 한계

- 검증 결과·환경·원본/신규 테스트 구분: [validation.md](docs/validation.md).
- 프로세스 내부 작업 큐를 사용한다. 작업 중 재시작에 대한 영속 큐 복구나 외부 AI의 exactly-once 실행을 보장하지 않는다.
- 파일 업로드와 DB 변경은 하나의 분산 트랜잭션이 아니다.
- 계산이 끝나지 않은 상태를 이동 불가능으로 단정하지 않는다. 합성 예제는 실제 접근성 인증이 아니다.
- [공개 사본 변경](docs/adaptations.md)과 [공개 전 확인 사항](docs/publication.md)을 따로 기록한다. 원본 팀 코드의 공개 범위 확인이 완료되었다고 간주하지 않는다.
