# MOT — 가림 전후 ID 연결 코드와 시각화

**다중 객체 추적 연구 / 2025.10 – 2026.09**

[ID 연결 코드](src/associate_ids_stable.py) · [입력 처리 코드](src/associate_ids.py) · [재현 스크립트](demo.py) · [프레임별 결과 JSON](result.json) · [연구·평가 설명](../../03-mot.md)

## 실행 결과부터 보기

![기존 ID 연결 코드를 합성 프레임과 마스크로 실행한 결과](association-demo.gif)

**포트폴리오용 합성 예제의 실제 코드 출력이다.** 두 직사각형의 접근·겹침·분리를 만들고, 기존 공개 ID 연결 코드가 그린 박스와 상태를 GIF로 묶었다. 원본 연구 영상이나 SAM3 추론 화면은 아니다.

![일반 추적, 접근, 그룹 추적, 재분리 상태의 결과](association-result.png)

## 어떤 코드가 결과를 만드는가

| 처리 | 주요 함수 | 확인할 내용 |
|---|---|---|
| 마스크·메타데이터 읽기 | `associate_ids.py`의 `_parse_masks`, `_load_det`, `_load_sam_keyframes_from_meta` | 프레임 순서·박스·중심·특징을 입력 관측으로 구성 |
| 합쳐진 관측 판단 | `associate_ids_stable.py`의 `_strict_group_condition` | 마스크 수·형상·겹침을 확인해 그룹 처리 여부 판단 |
| ID 연결·복구 | `run_association_stable`, `_window_path_cost` | 개별 ID 갱신, 그룹 추적, 복구 구간 비용 비교 |
| 결과 저장·시각화 | `_draw_associated`, `run_association_stable` | 상태와 박스를 그려 저장하고 프레임별 판단을 기록 |

## 이번 재현에서 확인한 값

| 출력 | 결과 |
|---|---:|
| 입력 프레임 / 결과 이미지 | 12 / 12 |
| 그룹 추적 | 2프레임 |
| 접근 시 ID 갱신 잠금 | 3프레임 |
| 복구 구간 갱신 | 5프레임 |
| 화면 밖 박스 | 0프레임 |

마스크와 상태 라벨은 예제에서 생성한다. 위 값은 실행 경로 확인이며 정확도·성능 개선율이 아니다. 실제 연구의 269프레임 평가는 [별도 평가 설명](../../03-mot.md)에 구분했다.

```sh
# 저장소 루트에서 실행
python -m pip install -r projects/code-demos/requirements.txt
python projects/code-demos/mot/demo.py
```

원본의 두 Python 파일은 변경하지 않았다. 예제는 영상 내보내기를 끄고 원본이 생성한 PNG를 GIF로 묶는다. 입력·중간 산출물은 임시 폴더를 사용하고, 공개 JSON에는 로컬 절대경로를 넣지 않는다. 원본 전체의 키프레임 추출 코드는 [MOT-project](https://github.com/kangyunseong/MOT-project)에서 확인할 수 있다.
