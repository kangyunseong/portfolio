# 공개 코드와 재현 결과

[전체 프로젝트](../../README.md) · [MoveHouse 시연 영상과 백엔드](../movehouse/README.md)

## 가상 데이터로 확인하는 두 가지 예제

저장소 루트에서 Python 표준 라이브러리만으로 실행할 수 있다. 두 예제 모두 원본 서비스의 검증 질문을 재현하며 실제 이용자 정보는 포함하지 않는다.

| 확인할 내용 | 실행 명령 | 결과 |
|---|---|---|
| [MoveHouse 거리와 회전각](../movehouse/analysis/README.md) | `python projects/movehouse/analysis/verify.py` | 배치 56개 중 비교 가능한 위치 25곳 |
| [시험 좌석 조회](../04-seat-database.md) | `python projects/code-demos/seats/verify.py` | 확인할 좌석 두 쌍, 중복 배정 두 유형 거부 |

## 공개 소스에서 추린 동작 예제

기존 GitHub에 공개된 코드 중 핵심 처리 경로를 모았다. `src/`는 원본 코드 또는 명시한 함수 발췌이고, `demo.py`와 합성 입력·결과는 **2026.12.09 포트폴리오 정리 과정에서 추가한 검증 자료**이다. 당시 개발 성과나 실제 운영 결과와 구분한다.

| 프로젝트 | 먼저 볼 코드 | 실행 결과 |
|---|---|---|
| 상담 챗봇<br>2025.03 – 2025.12 | [시나리오·모델·fallback 응답 분기](capstone/src/chat_service.py) | [세션 분리·초기화·fallback 5개 확인](capstone/README.md) |
| 세모<br>2025.08.02 | [코스 저장 함수](semo/src/course_storage_excerpt.py), [팀 ORM 모델](semo/src/models.py) | [중복 관계 처리·장소 원본 유지](semo/README.md) |
| MOT<br>2025.10 – 2026.09 | [ID 연결 상태 처리](mot/src/associate_ids_stable.py), [마스크·메타데이터 입력](mot/src/associate_ids.py) | [추적 이미지·GIF와 프레임별 출력](mot/README.md) |

## 재현 방법

Python 3.12에서 저장소 루트를 기준으로 실행한다. 챗봇 예제는 표준 라이브러리만 사용한다. 세모는 SQLAlchemy, MOT는 NumPy·OpenCV·Pillow가 필요하다.

```sh
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
python -m pip install -r projects/code-demos/requirements.txt
python projects/code-demos/capstone/demo.py
python projects/code-demos/semo/demo.py
python projects/code-demos/mot/demo.py
```

각 예제 폴더의 `result.json`을 다시 생성한다. MOT는 결과 PNG와 GIF도 생성한다. 실행 중 실제 웹 수집·AI API 호출·모델 다운로드는 하지 않으며, 임시 DB와 합성 입력을 사용한다.

검증 환경: Windows, Python 3.12.14. 설치 버전은 [requirements.txt](requirements.txt)에 고정했다.

## 출처

| 예제 파일 | 원본 | 바꾼 것 |
|---|---|---|
| `capstone/src/chat_service.py` | [capdesign](https://github.com/kangyunseong/capdesign/blob/eb13c0e653237312c19b2666ca014b267d38919b/backend/app/services/chat_service.py) | 없음 |
| `mot/src/associate_ids.py` | [MOT-project](https://github.com/kangyunseong/MOT-project/blob/06833c4a4a65d295521724e146c0f209f3a07c87/utils/associate_ids.py) | 없음 |
| `mot/src/associate_ids_stable.py` | [MOT-project](https://github.com/kangyunseong/MOT-project/blob/06833c4a4a65d295521724e146c0f209f3a07c87/utils/associate_ids_stable.py) | 없음 |
| `semo/src/models.py` | [팀 저장소 kuku](https://github.com/finislesennuis/kuku/blob/e3d8e7a1eeab4784a9897afd0be729b83e703201/backend/models.py) | 없음 |
| `semo/src/course_storage_excerpt.py` | [팀 저장소 kuku](https://github.com/finislesennuis/kuku/blob/e3d8e7a1eeab4784a9897afd0be729b83e703201/backend/course_crawler.py#L73-L157) | 함수 본문만 발췌 |

세모의 ORM은 팀 공동 코드이며, 코스 저장 함수의 본인 변경은 [원본 커밋](https://github.com/finislesennuis/kuku/commit/392ac702996cb97938dc37618c268f0c47f755c0)에서 확인할 수 있다. 새 검증 스크립트는 채용 자료의 재현성을 위해 추가한 보조 코드다.

[전체 포트폴리오](../../README.md)
