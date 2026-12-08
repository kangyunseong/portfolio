"""Shapely geometry and checks. See docs/기술설계/공통_데이터_규격.md for the spatial conventions."""

from .accessibility import (
    PATH_RULESET_VERSION,
    RULESET_VERSION,
    SpatialDataError,
    analyze_accessibility,
    analyze_basic_accessibility,
)
from .motion import MotionConfig
from .spatial_validation import (
    IssueCategory,
    IssueCode,
    SpatialIssue,
    SpatialValidationReport,
    validate_spatial,
)
