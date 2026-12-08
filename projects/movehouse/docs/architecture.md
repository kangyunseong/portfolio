# 아키텍처와 선택 이유

## 원본 서비스와 공개 사본

원본은 React 화면 → Node 정적 서버/API 프록시 → FastAPI 구조이며, 일부 위치 조회 연동은 Node에서 처리한다. 매물·첨부 메타데이터·분석 결과는 PostgreSQL, 첨부 원문은 파일 볼륨에 보관한다. 도면 해석에는 외부 AI를 사용한다.

공개 사본은 핵심 백엔드를 확인하기 위해 **FastAPI가 작은 합성 시연 화면을 직접 제공**한다. React/Node 전체 화면, 지도 API, 실제 AI 제공자, LH 원본 자료는 실행 대상에서 제외한다. 원본 TypeScript 연동 코드 2개는 설명용 reference에 남긴다.

## 통합 저장

```mermaid
sequenceDiagram
    participant UI as 등록 화면
    participant API as registration API
    participant S as 기존 ContentService
    participant DB as PostgreSQL
    UI->>API: 기본정보 + 부가정보 + expected_revision
    API->>S: 소유권 확인 및 행 잠금
    S->>DB: SELECT housing FOR UPDATE
    API->>API: 같은 세션의 기본정보 변경
    API->>S: 부가정보 저장
    S->>S: revision·첨부 소속 검증
    alt 버전 일치
        S->>DB: 기본정보·부가정보 함께 COMMIT
        S-->>UI: 저장 결과
    else 오래된 버전
        S-->>UI: 409
        API->>DB: 요청 세션 종료 시 미커밋 변경 rollback
    end
```

기존 팀 저장 계층을 재사용하여, 새 API가 권한·버전 정책을 별도로 중복 구현하지 않게 한다. 기본정보 수정과 부가정보 저장 사이의 부분 반영을 막기 위해 같은 SQLAlchemy 세션을 사용한다. 원본 시험의 공유 세션 fixture는 수동 rollback을 사용하므로, 공개 사본에서는 요청마다 세션을 생성하는 별도 검증을 추가한다.

행 잠금은 저장 순서를 직렬화하고 revision은 오래된 화면에서 보낸 요청을 거부한다. 공개 사본의 두 동시 요청 시험은 동일 revision에서 200과 409가 하나씩 발생하며 승자의 제목만 남는지 확인한다.

파일 바이트 업로드는 위 순서보다 먼저 끝난다. 이후 DB 저장이 실패하면 업로드된 파일이 남을 수 있으며, 고아 파일 정리는 별도 과제이다.

## 분석 결과의 저장과 재사용

1. 소유자와 원본 첨부를 확인하고 `(housing_id, request_id)` 및 기존 원본 분석을 조회한다.
2. 원본 서비스의 백엔드 작업자가 AI 응답을 검증하고 분석 상태·공간·모델·원본 해시를 DB에 저장한다.
3. 이후 조회는 DB를 읽으며, 가구 변경은 저장된 공간을 복사해 경로를 재계산한다.
4. 현재 파일 ID/해시 또는 요청의 분석 ID가 다르면 409로 거부한다. 과거 분석은 보존한다.

AI 해석과 가구 변경마다의 계산을 분리하면 사용자가 배치를 바꿀 때 같은 도면을 다시 해석할 필요가 없다. DB 저장은 메모리 상태 소실 이후 조회를 가능하게 하지만, 진행 중 작업의 자동 재개를 의미하지 않는다. 현재 작업자는 ThreadPoolExecutor이며 10분 이상 진행 중인 작업은 중단 안내로 표시한다.

## 핵심 데이터

| 테이블/저장소 | 역할 |
|---|---|
| housing | 소유자·기본정보·공개 상태 |
| housing_content | revision과 부가자료 JSONB, 첨부 참조 |
| housing_attachments | 파일 ID·소속·형식·크기·SHA-256 |
| housing_activity_analyses | 요청 ID·원본·분석 상태/공간 JSONB |
| 파일 볼륨 | 사진·평면도 원문 |

공간 좌표는 cm, 원점은 좌측 상단이며 x는 오른쪽, y는 아래쪽이다. 확인되지 않은 치수를 실제 측정값으로 바꾸지 않는다.
