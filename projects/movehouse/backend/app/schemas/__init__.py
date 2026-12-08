"""Shared Pydantic contract. See docs/기술설계/공통_데이터_규격.md."""

from .analysis import (
    AnalysisRequest,
    AnalysisResult,
    CheckResult,
    CheckType,
    Destination,
    Evidence,
    Location,
    PathResult,
    Pose,
    VerificationItem,
    aggregate_status,
)
from .case import SpatialCase, SpatialInput
from .common import EXTERIOR, CheckStatus, DataKind, Point, Provenance
from .floorplan import (
    Door,
    DoorKind,
    DoorOperation,
    EntryPoint,
    Fixture,
    FixtureType,
    Floorplan,
    Room,
    RoomType,
    Wall,
)
from .layout import Furniture, FurnitureType, Layout
from .optimization import (
    ErrorInfo,
    FurnitureMove,
    LayoutCandidate,
    OptimizationRequest,
    OptimizationResult,
    OptimizationStatus,
    SearchStats,
)
from .profile import UserProfile, WheelchairSpec, WheelchairType
