"""주소 조회의 사실 스냅샷. 공식 역/출입구 ID나 휠체어 판정으로 변환하지 않는다."""

from typing import Annotated, Literal
from pydantic import AwareDatetime, Field, HttpUrl, StringConstraints, model_validator
from app.core.schemas import ApiModel

ShortText = Annotated[str, StringConstraints(max_length=500)]


class GeographicPoint(ApiModel):
    latitude: float = Field(
        ge=-90,
        le=90,
        allow_inf_nan=False,
        description="위도(WGS84 도); 실내 cm 좌표와 별개",
    )  # 위도
    longitude: float = Field(
        ge=-180,
        le=180,
        allow_inf_nan=False,
        description="경도(WGS84 도); 실내 cm 좌표와 별개",
    )  # 경도


class ElevatorFacility(ApiModel):
    location: ShortText = Field(description="공식 자료의 설비 위치 설명")  # 설비 위치
    operation: ShortText = Field(
        description="공식 자료가 제공한 가동 상태 설명"
    )  # 가동 설명


class OfficialElevator(ApiModel):
    status: Literal[
        "matched", "no_data", "ambiguous", "not_configured", "unavailable"
    ] = Field(
        description="공식 자료 대조 상태; 자료 없음·실패는 미설치와 구분"
    )  # 대조 상태
    presence: bool | None = Field(
        description="자료상 설치 유무; 미확인은 null"
    )  # 설치 유무
    count: int | None = Field(
        ge=0, description="자료상 설치 대수; 미확인은 null"
    )  # 설치 대수
    operating_count: int | None = Field(
        ge=0, description="자료상 사용 가능한 대수; 설치 자료만 있으면 null"
    )  # 가동 대수
    facilities: list[ElevatorFacility] = Field(
        max_length=100, description="개별 설비의 공식 위치·가동 설명"
    )  # 개별 설비
    provider: ShortText = Field(description="공식 자료 제공기관")  # 제공기관
    source_url: HttpUrl = Field(
        description="인증키를 포함하지 않는 공식 원문 HTTP/S 주소"
    )  # 원문 출처
    data_date: ShortText | None = Field(
        description="자료 기준일·연월; 제공되지 않으면 null"
    )  # 기준일
    checked_at: AwareDatetime = Field(
        description="서버가 해당 자료와 대조한 시각"
    )  # 대조 시각


class NearbyWalkingSummary(ApiModel):
    status: Literal[
        "ok",
        "not_configured",
        "not_requested",
        "unavailable",
        "no_route",
        "auth_failed",
        "quota_exceeded",
    ] = Field(
        description="TMAP 보행 경로 조회 상태; 성공과 미조회·실패를 구분"
    )  # 조회 상태
    distance_m: float | None = Field(
        ge=0,
        le=100000,
        allow_inf_nan=False,
        description="제공자가 계산한 도보 경로 거리(m); 성공 이외에는 null",
    )  # 경로 거리
    duration_seconds: float | None = Field(
        ge=0,
        le=604800,
        allow_inf_nan=False,
        description="제공자가 계산한 도보 예상 시간(초); 휠체어 이동 시간 아님",
    )  # 예상 시간
    source: Literal["tmap_pedestrian"] = Field(
        description="보행 경로 제공처 tmap_pedestrian"
    )  # 제공처
    checked_at: AwareDatetime | None = Field(
        description="경로 응답 확인 시각; 미조회는 null"
    )  # 확인 시각

    @model_validator(mode="after")
    def consistent_result(self):
        if self.status == "ok" and (
            self.distance_m is None
            or self.duration_seconds is None
            or self.checked_at is None
        ):
            raise ValueError("successful route needs distance, duration and checked_at")
        if self.status != "ok" and (
            self.distance_m is not None or self.duration_seconds is not None
        ):
            raise ValueError("unsuccessful route must not invent distance/time")
        return self


class RegistrantElevator(ApiModel):
    presence: bool | None = Field(
        description="등록자의 엘리베이터 존재 확인; 공식 검증과 별개"
    )  # 등록자 확인
    source_url: HttpUrl = Field(description="등록자가 참고한 원문 주소")  # 참고 주소
    checked_at: AwareDatetime = Field(description="등록자 확인 시각")  # 확인 시각
    source_type: Literal["registrant"] = Field(
        description="등록자 확인 출처; 실측 또는 공식 운영 상태로 승격하지 않음"
    )  # 출처 유형


class StationCandidate(GeographicPoint):
    station_id: Annotated[str, StringConstraints(min_length=1, max_length=100)] = Field(
        description="카카오 장소 ID; 교통기관의 공식 역·출입구 ID와 다름"
    )  # 장소 ID
    station_name: ShortText = Field(description="장소 검색으로 받은 역 이름")  # 역 이름
    distance_m: float = Field(
        ge=0,
        allow_inf_nan=False,
        description="매물에서 역 장소 지점까지 직선거리(m); 도보 경로와 구분",
    )  # 직선거리
    place_url: HttpUrl | None = Field(
        default=None, description="카카오 장소 상세 주소; 없으면 null"
    )  # 장소 주소
    transport_type: Literal["subway", "railway"] | None = Field(
        default=None, description="지하철 또는 기차역; 과거 자료는 미설정 가능"
    )  # 교통 유형
    official_elevator: OfficialElevator | None = Field(
        default=None,
        description="공식 설치·운영 자료 대조 결과; 전체 이동 연결 검증과 별개",
    )  # 공식 자료
    elevator_check: RegistrantElevator | None = Field(
        default=None, description="등록자의 별도 확인 기록"
    )  # 등록자 확인
    walking_route: NearbyWalkingSummary | None = Field(
        default=None, description="TMAP 도보 경로 거리·시간과 조회 상태"
    )  # 도보 결과


class NearbyFacility(GeographicPoint):
    place_id: ShortText = Field(description="기관의 카카오 장소 ID")  # 장소 ID
    name: ShortText = Field(description="주변 기관 이름")  # 기관 이름
    address: ShortText = Field(description="주변 기관 기본주소")  # 기관 주소
    distance_m: float = Field(
        ge=0, allow_inf_nan=False, description="매물에서 기관 장소 지점까지 직선거리(m)"
    )  # 직선거리
    place_url: HttpUrl | None = Field(
        default=None, description="장소 상세 주소; 없으면 null"
    )  # 장소 주소


class NearbyFacilities(ApiModel):
    radius_m: float = Field(
        gt=0, le=20000, description="기관 검색 반경(m)"
    )  # 검색 반경
    disability_status: Literal["ok", "partial", "unavailable"] = Field(
        description="장애인 관련 기관 조회의 성공·부분성공·실패"
    )  # 기관 조회 상태
    community_status: Literal["ok", "partial", "unavailable"] = Field(
        description="주민센터 조회의 성공·부분성공·실패"
    )  # 주민센터 조회 상태
    disability: list[NearbyFacility] = Field(
        max_length=20,
        description="장애인 관련 기관 후보; 이용 자격·출입 가능성 보증 아님",
    )  # 관련 기관
    community: list[NearbyFacility] = Field(
        max_length=20, description="주민센터·행정복지센터 후보"
    )  # 주민센터


class NearbyTransit(GeographicPoint):
    input_address: ShortText = Field(
        description="조회에 사용한 매물 기본주소; 상세 동·호수 제외"
    )  # 입력 주소
    resolved_address: ShortText = Field(
        description="지도 제공자가 해석한 주소"
    )  # 해석 주소
    checked_at: AwareDatetime = Field(
        description="주변 자료 응답 확인 시각"
    )  # 확인 시각
    distance_basis: Literal["straight_line"] = Field(
        description="역 후보 distance_m의 기준은 직선거리"
    )  # 거리 기준
    radius_m: float = Field(gt=0, le=20000, description="역 검색 반경(m)")  # 검색 반경
    source: Literal["kakao_local"] = Field(
        description="카카오 로컬 장소 조회 출처"
    )  # 제공처
    stations: list[StationCandidate] = Field(
        max_length=20, description="주변 지하철역 후보"
    )  # 지하철 후보
    railway_stations: list[StationCandidate] = Field(
        default_factory=list, max_length=20, description="주변 기차역 후보"
    )  # 기차역 후보
    railway_status: Literal["ok", "unavailable"] | None = Field(
        default=None, description="기차역 조회 상태; 미확인은 null"
    )  # 기차역 조회 상태
    facilities: NearbyFacilities | None = Field(
        default=None, description="주변 기관 조회 결과; 접근성 판정과 별개"
    )  # 주변 기관


class NearbyStation(GeographicPoint):
    place_id: Annotated[str, StringConstraints(min_length=1, max_length=100)] = Field(
        description="선택한 역의 카카오 장소 ID; 공식 역 ID 아님"
    )  # 장소 ID
    name: ShortText = Field(description="선택한 역 이름")  # 선택 역
    address: ShortText = Field(description="선택한 역의 장소 주소")  # 역 주소
    distance_m: float = Field(
        ge=0, allow_inf_nan=False, description="선택 역까지 직선거리(m)"
    )  # 직선거리
    place_url: HttpUrl = Field(description="선택 역의 장소 상세 주소")  # 장소 주소


class NearbyLegacyWalk(ApiModel):
    origin: GeographicPoint = Field(
        description="도보 경로의 매물 출발 좌표(WGS84 도)"
    )  # 출발 좌표
    destination: GeographicPoint = Field(
        description="도보 경로의 선택 역 도착 좌표(WGS84 도)"
    )  # 도착 좌표
    distance_m: int = Field(
        ge=0, le=100000, description="카카오 도보 경로 거리(m)"
    )  # 경로 거리
    duration_s: int = Field(
        ge=0, le=604800, description="제공자 도보 예상 시간(초)"
    )  # 예상 시간
    path: list[GeographicPoint] = Field(
        min_length=2,
        max_length=20000,
        description="순서 있는 WGS84 도보 경로 좌표; 휠체어 인증 경로 아님",
    )  # 경로 좌표
    route_mode: Literal["BROAD_FIRST"] = Field(
        description="기존 카카오 도보 어댑터의 탐색 방식"
    )  # 탐색 방식
    source: Literal["kakao_walk"] = Field(description="카카오 도보 경로 출처")  # 제공처
    queried_at: AwareDatetime = Field(description="경로 응답 조회 시각")  # 조회 시각


def same_point(a, b):
    return abs(a.latitude - b.latitude) < 1e-8 and abs(a.longitude - b.longitude) < 1e-8


class NearbyLocation(ApiModel):
    address: ShortText = Field(
        description="조회·선택한 매물 기본주소; 현재 매물 주소와 일치해야 함"
    )  # 조회 기본주소
    coordinates: GeographicPoint = Field(
        description="선택한 주소의 WGS84 좌표"
    )  # 주소 좌표
    station: NearbyStation | None = Field(
        description="선택한 역 장소; 선택하지 않았으면 null"
    )  # 선택 역
    source: Literal["kakao_maps"] = Field(
        description="기존 등록 화면의 지도 조회 출처"
    )  # 지도 출처
    queried_at: AwareDatetime = Field(description="지도 조회 시각")  # 조회 시각
    confirmed_at: AwareDatetime = Field(
        description="사용자가 위치 선택을 확인한 시각; 접근성 검증 완료 아님"
    )  # 선택 확인 시각
    walking_route: NearbyLegacyWalk | None = Field(
        default=None,
        description="기존 도보 어댑터의 경로 스냅샷; 선택 역·주소 좌표와 일치해야 함",
    )  # 도보 스냅샷
    transit: NearbyTransit | None = Field(
        default=None, description="주변 역·TMAP·공식 엘리베이터·기관 자료 스냅샷"
    )  # 조회 자료

    @model_validator(mode="after")
    def matches_selection(self):
        if self.walking_route and (
            self.station is None
            or not same_point(self.walking_route.origin, self.coordinates)
            or not same_point(self.walking_route.destination, self.station)
        ):
            raise ValueError("walking route must match current address and station")
        if self.transit and (
            self.transit.input_address.strip() != self.address.strip()
            or not same_point(self.transit, self.coordinates)
        ):
            raise ValueError("transit must match current address and coordinates")
        return self
