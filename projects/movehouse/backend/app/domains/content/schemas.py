"""기존 공간 모델 옆에 추가하는 매물 자료 저장 계약. 접근성 판정은 생성하지 않는다."""

from datetime import datetime
import math
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, HttpUrl, StringConstraints, model_validator
from app.core.schemas import ApiModel
from app.schemas import DataKind, Floorplan, Layout, Provenance
from app.schemas import _geometry as geo
from app.schemas.common import iter_provenance
from .nearby import GeographicPoint, NearbyLocation, same_point

Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]


class AccessEvidence(ApiModel):
    segment: Literal["subway", "outdoor", "building", "common_area", "entrance"] = (
        Field(
            description="자료가 속한 지하철·외부 이동로·건물 진입·공용부·세대 현관 구간"
        )
    )  # 구간
    item: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")] = Field(
        description="검토 항목 키. 판정 담당자와 합의한 키를 사용하며 항목명만으로 충족 처리하지 않음"
    )  # 항목 키
    value: float | bool | Annotated[str, StringConstraints(max_length=1000)] | None = (
        Field(
            default=None,
            description="확보한 사실 값; 미확인은 null. 치수는 cm, 다른 수치는 unit에 단위를 명시",
        )
    )  # 확보한 사실
    unit: Annotated[str, StringConstraints(max_length=30)] | None = Field(
        default=None,
        description="값의 단위; 치수 cm, 기울기는 percent 또는 degree 등 원 단위를 명시",
    )  # 원 단위
    provenance: Provenance = Field(
        description="값의 실측·계산·추정·미확인·가상 구분. 등록자 확인만으로 measured가 되지 않음"
    )  # 수치 근거
    source_type: Literal["official", "registrant", "onsite", "synthetic"] = Field(
        description="공식자료·등록자 진술·현장확인·가상 자료의 출처 유형; 수치 근거와 별개"
    )  # 자료 출처 유형
    source_name: Text = Field(
        description="자료 제공처 또는 확인 방법"
    )  # 출처·확인 방법
    source_url: HttpUrl | None = Field(
        default=None, description="자료 원문 HTTP/S 주소; 없으면 null"
    )  # 원문 URL
    checked_at: AwareDatetime | None = Field(
        default=None,
        description="자료 확인 시각; 미확인은 null. 단순 업로드 시각으로 대체하지 않음",
    )  # 실제 확인 시각
    connection_from: Text | None = Field(
        default=None,
        description="이 자료가 설명하는 연결 구간의 출발 시설·출입구 식별 정보; 미확인은 null",
    )  # 출발 지점
    connection_to: Text | None = Field(
        default=None,
        description="연결 구간의 도착 시설·출입구 식별 정보; 미확인은 null",
    )  # 도착 지점
    unknown_reason: Annotated[str, StringConstraints(max_length=1000)] | None = Field(
        default=None, description="값·연결·운영 상태를 확인하지 못한 사유"
    )  # 미확인 사유

    @model_validator(mode="after")
    def consistent_value(self):
        if (self.value is None) != (self.provenance == Provenance.unknown):
            raise ValueError("unknown provenance and null value must agree")
        if self.provenance == Provenance.measured and self.source_type == "registrant":
            raise ValueError("registrant statement alone is not a measurement")
        if isinstance(self.value, float) and not math.isfinite(self.value):
            raise ValueError("value must be finite")
        if self.value is not None and (self.provenance == Provenance.synthetic) != (
            self.source_type == "synthetic"
        ):
            raise ValueError("synthetic source and provenance must agree")
        return self


from .registration import RegistrationDetails


class HousingContentData(ApiModel):
    registration: RegistrationDetails | None = Field(
        default=None,
        description="등록 화면의 접근성 사실과 이전 자료 이관 스냅샷; 미확인·시연 구분 유지",
    )  # 서버 등록 상세
    detail_address: Annotated[str, StringConstraints(max_length=500)] | None = Field(
        default=None, description="세부 동·호수 등 상세주소; 공개 조회에서는 항상 숨김"
    )  # 소유자 전용 상세주소
    additional_information: (
        Annotated[str, StringConstraints(max_length=5000)] | None
    ) = Field(
        default=None,
        description="등록자 추가 설명 원문; 실측·검증 결과로 자동 해석하지 않음",
    )  # 추가 설명
    building_elevator_presence: bool | None = Field(
        default=None,
        description="등록자가 입력한 건물 승강기 존재 여부; 미확인은 null, 접근성 충족 판정 아님",
    )  # 승강기 존재
    location: GeographicPoint | None = Field(
        default=None, description="매물 위치의 WGS84 좌표; 실내 공간 좌표와 구분"
    )  # 지리 좌표
    nearby_location: NearbyLocation | None = Field(
        default=None,
        description="주소·선택 역·도보·주변 조회의 사실 스냅샷; 등록자 전송 자료이며 자동 재조회·접근성 인증 아님",
    )  # 주변 조회 스냅샷
    photo_ids: list[UUID] = Field(
        default_factory=list,
        max_length=20,
        description="이 매물에 업로드한 사진 파일 ID를 표시 순서대로 지정; 첫 파일은 대표 사진",
    )  # 순서 있는 사진 참조
    floorplan_file_id: UUID | None = Field(
        default=None,
        description="이 매물에 업로드한 평면도 이미지 또는 PDF 파일 ID; 구조화 도면과 별개",
    )  # 평면도 파일 참조
    access_evidence: list[AccessEvidence] = Field(
        default_factory=list,
        max_length=200,
        description="구간별 확보 자료 목록. 저장만으로 개인별 충족·미충족 판정을 생성하지 않음",
    )  # 외부·공용부 근거

    @model_validator(mode="after")
    def unique_photos(self):
        if len(set(self.photo_ids)) != len(self.photo_ids):
            raise ValueError("duplicate photo ids")
        if (
            self.location
            and self.nearby_location
            and not same_point(self.location, self.nearby_location.coordinates)
        ):
            raise ValueError("location must match nearby address coordinates")
        return self


class ContentWrite(ApiModel):
    expected_revision: int = Field(
        ge=0,
        description="현재 저장 버전; 최초 생성은 0. 불일치하면 409로 동시 수정 충돌 처리",
    )  # 수정 전 버전
    data: HousingContentData = Field(
        description="전체 교체할 매물 부가자료; 생략한 선택값은 초기화"
    )  # 저장할 전체 자료


class ContentRead(ApiModel):
    housing_id: UUID = Field(description="자료가 연결된 매물 ID")  # 매물 ID
    revision: int = Field(description="서버가 부여한 자료 버전")  # 자료 버전
    data: HousingContentData = Field(
        description="저장된 자료; 비소유자 조회에서는 상세주소를 null로 숨김"
    )  # 조회 자료
    updated_at: datetime = Field(description="마지막 저장 시각")  # 저장 시각


class SpatialData(ApiModel):
    data_kind: DataKind = Field(
        description="실제(real) 또는 가상(synthetic) 도면 구분"
    )  # 실제/가상 구분
    floorplan: Floorplan = Field(
        description="기존 cm 좌표·출처·revision 규칙의 고정 도면"
    )  # 기존 고정 도면
    layout: Layout = Field(
        description="이 도면의 초기 가구 배치; 개인 저장 배치와 별개"
    )  # 초기 가구 배치

    @model_validator(mode="after")
    def consistent(self):
        if self.layout.floorplan_id != self.floorplan.id:
            raise ValueError("layout must reference this floorplan")
        if (set(self.floorplan.object_ids()) | {"exterior"}) & {
            item.id for item in self.layout.furniture
        }:
            raise ValueError("floorplan and furniture ids must be distinct")
        for item in self.layout.furniture:
            if any(
                not geo.in_bounds(p, self.floorplan.width_cm, self.floorplan.height_cm)
                for p in item.corners()
            ):
                raise ValueError("furniture extends outside floorplan")
        sources = set(iter_provenance(self))
        if self.data_kind == DataKind.real and Provenance.synthetic in sources:
            raise ValueError("real data cannot contain synthetic provenance")
        if self.data_kind == DataKind.synthetic and Provenance.measured in sources:
            raise ValueError("synthetic data cannot contain measured provenance")
        return self


class SpatialWrite(ApiModel):
    expected_revision: int = Field(
        ge=0, description="현재 도면 문서 저장 버전; 최초 저장은 0, 불일치는 409"
    )  # 수정 전 문서 버전
    data: SpatialData = Field(
        description="전체 교체할 도면·초기 배치와 출처; 공유 공간 스키마는 그대로 사용"
    )  # 저장할 도면


class SpatialRead(ApiModel):
    housing_id: UUID = Field(description="도면이 연결된 매물 ID")  # 매물 ID
    revision: int = Field(
        description="서버의 도면 문서 저장 버전; 객체 내부 revision과 함께 확인"
    )  # 문서 버전
    data: SpatialData = Field(
        description="저장한 도면과 초기 배치; 사용자 개인정보는 포함하지 않음"
    )  # 저장 도면
    updated_at: datetime = Field(description="마지막 저장 시각")  # 저장 시각


class AttachmentRead(ApiModel):
    id: UUID = Field(description="첨부 파일 ID")  # 파일 ID
    housing_id: UUID = Field(description="첨부가 속한 매물 ID")  # 매물 ID
    kind: Literal["photo", "floorplan"] = Field(
        description="실내 사진 또는 평면도 파일 분류"
    )  # 분류
    filename: str = Field(
        description="다운로드 표시용 원래 파일명; 서버 경로로 사용하지 않음"
    )  # 표시 이름
    content_type: str = Field(description="검증한 MIME 형식")  # MIME
    size_bytes: int = Field(description="실제 파일 크기(byte)")  # 파일 크기
    sha256: str = Field(description="파일 내용 SHA-256 해시")  # 내용 해시
    created_at: datetime = Field(
        description="업로드 시각; 현장 자료 확인 시각과 별개"
    )  # 업로드 시각
