"""Accessibility checks.

- basic-v0: door clear width, door threshold, start position.
- path-v0: basic-v0 plus whole-footprint path search from the entry point to each destination.

No numeric default is applied: a missing user condition or an estimated dimension yields
needs_verification. Turning space and building access are not implemented and are reported as
needs_verification checks, so the overall status cannot be pass yet.
"""

import math
from dataclasses import dataclass
from functools import partial

from shapely import LineString, unary_union

from app.schemas import (
    AnalysisRequest,
    AnalysisResult,
    CheckResult,
    CheckStatus,
    CheckType,
    Destination,
    Door,
    EntryPoint,
    Evidence,
    PathResult,
    Pose,
    Provenance,
    Room,
    VerificationItem,
    aggregate_status,
)

from .clearance import passage_width, path_side_clearance
from .motion import (
    TURNING_KINDS,
    Body,
    Capabilities,
    MotionConfig,
    MotionKind,
    MotionPlanner,
    SearchStatus,
    blocking_reason,
    pivot_offset,
)
from .shapes import room_polygon, to_location
from .spatial_validation import IssueCode, SpatialValidationReport, validate_spatial
from .wheelchair import Obstacles, wheelchair_footprint

RULESET_VERSION = "basic-v0"
PATH_RULESET_VERSION = "path-v0"
MOTION_ASSUMPTIONS = [
    "motion model: straight forward/reverse steps, in-place turns about the pivot and forward arcs; no sideways motion",
    "confirmed search: forward moves, plus turns only with a usable confirmed turning diameter; never reverse",
    "door leaves are not modelled; door openings are treated as clear",
    "destination reached when the whole wheelchair footprint is inside the room",
]

# Synthetic values are the given inputs of a test scenario, so they count as confirmed within it.
CONFIRMED = {Provenance.measured, Provenance.derived, Provenance.synthetic}
SYNTHETIC_NOTE = "synthetic values: scenario result, not a real-world measurement"
UNVERIFIED_GEOMETRY = {IssueCode.geometry_unverified, IssueCode.dimension_estimated}
VERIFICATION_FIELDS = {
    IssueCode.door_clear_width_unverified: "clear_width_cm",
    IssueCode.door_threshold_unverified: "threshold_height_cm",
    IssueCode.door_operation_unknown: "operation",
}
WHEELCHAIR_TARGET = "wheelchair"


class SpatialDataError(ValueError):
    """The spatial data is invalid; this is a data problem, not an accessibility failure."""

    def __init__(self, report: SpatialValidationReport):
        self.report = report
        codes = sorted({issue.code.value for issue in report.errors})
        super().__init__(f"spatial data is invalid: {codes}")


def _source(item, name: str) -> Provenance:
    return item.provenance.get(name, Provenance.unknown)


def _evidence(name: str, value, source: Provenance | None) -> Evidence:
    return Evidence(
        name=name,
        value=value,
        unit="cm" if isinstance(value, (int, float)) else None,
        provenance=source,
    )


def _notes(evidence: list[Evidence]) -> list[str]:
    return (
        [SYNTHETIC_NOTE]
        if any(e.provenance == Provenance.synthetic for e in evidence)
        else []
    )


def _check(
    check_id,
    check_type,
    target_ids,
    status,
    message,
    *,
    evidence=(),
    assumptions=(),
    location=None,
    timed_out=False,
):
    evidence = list(evidence)
    return CheckResult(
        id=check_id,
        check_type=check_type,
        status=status,
        target_ids=target_ids,
        message=message,
        evidence=evidence,
        assumptions=[*assumptions, *_notes(evidence)],
        location=location,
        timed_out=timed_out,
    )


def check_door_width(door: Door, request: AnalysisRequest) -> CheckResult:
    spec = request.user_profile.wheelchair
    clear, clear_src = door.clear_width_cm, _source(door, "clear_width_cm")
    width_src = _source(spec, "width_cm")
    side, side_src = spec.side_clearance_cm, _source(spec, "side_clearance_cm")
    evidence = [
        _evidence("clear_width_cm", clear, clear_src),
        _evidence("wheelchair_width_cm", spec.width_cm, width_src),
        _evidence("side_clearance_cm_per_side", side, side_src),
    ]
    if side is not None:
        evidence.append(
            _evidence("required_width_cm", spec.width_cm + 2 * side, Provenance.derived)
        )
    result = partial(
        _check,
        f"door_width_{door.id}",
        CheckType.door_clear_width,
        [door.id],
        evidence=evidence,
        location=to_location(
            LineString([(door.start.x, door.start.y), (door.end.x, door.end.y)])
        ),
    )

    if clear is None:
        return result(
            CheckStatus.needs_verification, f"clear width of {door.id} is unknown"
        )
    if clear_src not in CONFIRMED or width_src not in CONFIRMED:
        return result(
            CheckStatus.needs_verification,
            f"{door.id}: clear width {clear} cm vs wheelchair {spec.width_cm} cm uses estimated values",
        )
    if clear < spec.width_cm:
        return result(
            CheckStatus.failed,
            f"{door.id} clear width {clear} cm is narrower than the wheelchair {spec.width_cm} cm",
        )
    if side is None:
        return result(
            CheckStatus.needs_verification,
            f"wheelchair {spec.width_cm} cm fits {door.id} ({clear} cm) but the required side clearance is unknown",
            assumptions=["side clearance not provided; no default applied"],
        )
    if side_src not in CONFIRMED:
        return result(
            CheckStatus.needs_verification, "side clearance is only estimated"
        )
    required = spec.width_cm + 2 * side
    if clear >= required:
        return result(
            CheckStatus.passed,
            f"{door.id} clear width {clear} cm >= required {required} cm",
        )
    return result(
        CheckStatus.failed, f"{door.id} clear width {clear} cm < required {required} cm"
    )


def check_door_threshold(door: Door, request: AnalysisRequest) -> CheckResult:
    spec = request.user_profile.wheelchair
    height, height_src = door.threshold_height_cm, _source(door, "threshold_height_cm")
    limit, limit_src = (
        spec.max_threshold_height_cm,
        _source(spec, "max_threshold_height_cm"),
    )
    evidence = [
        _evidence("threshold_height_cm", height, height_src),
        _evidence("max_threshold_height_cm", limit, limit_src),
    ]
    result = partial(
        _check,
        f"door_threshold_{door.id}",
        CheckType.door_threshold,
        [door.id],
        evidence=evidence,
    )

    if height is None or height_src not in CONFIRMED:
        return result(
            CheckStatus.needs_verification, f"threshold of {door.id} is not confirmed"
        )
    if height == 0:
        return result(
            CheckStatus.passed,
            f"{door.id} has no threshold",
            assumptions=[
                "a 0 cm threshold meets any allowed height, because allowed heights are >= 0"
            ],
        )
    if limit is None or limit_src not in CONFIRMED:
        return result(
            CheckStatus.needs_verification,
            f"{door.id} threshold is {height} cm but the user's allowed height is not confirmed",
        )
    if height <= limit:
        return result(
            CheckStatus.passed, f"{door.id} threshold {height} cm <= allowed {limit} cm"
        )
    return result(
        CheckStatus.failed, f"{door.id} threshold {height} cm > allowed {limit} cm"
    )


def entry_heading(
    entry: EntryPoint, request: AnalysisRequest
) -> tuple[float, list[str]]:
    """Given heading, or the direction from the entrance door to the entry point as a recorded assumption."""
    if entry.heading_deg is not None:
        return entry.heading_deg, []
    door = next(d for d in request.floorplan.doors if d.id == entry.door_id)
    dx, dy = entry.position.x - door.center.x, entry.position.y - door.center.y
    heading = math.degrees(math.atan2(dy, dx)) % 360
    return heading, [
        f"heading not given; facing away from door {door.id} ({heading:.1f} deg) assumed"
    ]


def check_start_position(
    entry: EntryPoint,
    request: AnalysisRequest,
    obstacles: Obstacles,
    unverified_ids: set[str],
) -> CheckResult:
    """Place the whole wheelchair outline at the entry point, not just its center."""
    spec = request.user_profile.wheelchair
    heading, assumptions = entry_heading(entry, request)
    footprint = wheelchair_footprint(spec, entry.position, heading)
    collisions = obstacles.collisions(footprint)
    dims_src = [_source(spec, "width_cm"), _source(spec, "length_cm")]
    evidence = [
        _evidence("wheelchair_width_cm", spec.width_cm, dims_src[0]),
        _evidence("wheelchair_length_cm", spec.length_cm, dims_src[1]),
        _evidence("heading_deg", heading, _source(entry, "geometry")),
        *(
            _evidence(
                f"overlap_cm2_{c.obstacle_id}", round(c.area_cm2, 1), Provenance.derived
            )
            for c in collisions
        ),
    ]
    result = partial(
        _check,
        f"start_position_{entry.id}",
        CheckType.start_position,
        [entry.id, *(c.obstacle_id for c in collisions)],
        evidence=evidence,
        assumptions=assumptions,
        location=to_location(
            unary_union([c.geometry for c in collisions]) if collisions else footprint
        ),
    )

    dims_confirmed = all(source in CONFIRMED for source in dims_src)
    confirmed_hits = [c for c in collisions if c.obstacle_id not in unverified_ids]
    if confirmed_hits and dims_confirmed:
        parts = [
            f"{c.kind} {c.obstacle_id}{' (movable)' if c.movable else ''}"
            for c in confirmed_hits
        ]
        return result(
            CheckStatus.failed,
            f"wheelchair at {entry.id} collides with {', '.join(parts)}",
        )
    if collisions or unverified_ids or not dims_confirmed:
        return result(
            CheckStatus.needs_verification,
            f"wheelchair placement at {entry.id} depends on unconfirmed dimensions or positions",
        )
    return result(
        CheckStatus.passed,
        f"wheelchair {spec.width_cm}x{spec.length_cm} cm fits at {entry.id} without collision",
    )


def _destinations(
    request: AnalysisRequest,
) -> tuple[list[tuple[Room, Destination | None]], list[str]]:
    """Explicit destinations, or every room of a required type; also the required types with no room."""
    rooms = {room.id: room for room in request.floorplan.rooms}
    if request.destinations:
        return [(rooms[d.room_id], d) for d in request.destinations], []
    required = request.user_profile.required_rooms
    missing = sorted(
        {t.value for t in required} - {room.type.value for room in rooms.values()}
    )
    return [(room, None) for room in rooms.values() if room.type in required], missing


def _pending_checks(
    request: AnalysisRequest, ruleset: str, targets: list[str]
) -> list[CheckResult]:
    pending = CheckStatus.needs_verification
    return [
        _check(
            "turning_space",
            CheckType.turning_space,
            targets,
            pending,
            f"turning space is not checked in {ruleset}",
        ),
        _check(
            "building_access",
            CheckType.building_access,
            [request.floorplan.id],
            pending,
            "building entrance, steps, ramps and elevators are not in the spatial data",
        ),
    ]


def _not_checked_yet(request: AnalysisRequest) -> list[CheckResult]:
    destinations, missing = _destinations(request)
    targets = [room.id for room, _ in destinations]
    reach_message = f"path search is not implemented in {RULESET_VERSION}"
    if missing:
        reach_message += f"; no room of required type {missing}"
    return [
        _check(
            "room_reachability",
            CheckType.room_reachability,
            targets,
            CheckStatus.needs_verification,
            reach_message,
        ),
        *_pending_checks(request, RULESET_VERSION, targets),
    ]


def _turning_confirmed(spec) -> bool:
    return (
        spec.turning_diameter_cm is not None
        and _source(spec, "turning_diameter_cm") in CONFIRMED
    )


@dataclass
class _MotionModels:
    confirmed: tuple[Body, Capabilities]
    assumed: tuple[Body, Capabilities]
    turning_confirmed: bool
    side_confirmed: bool
    notes: list[str]


def _motion_models(spec, config: MotionConfig) -> _MotionModels:
    """Body and abilities for the confirmed-only search and for the assumption-based search."""
    turning, side = spec.turning_diameter_cm, spec.side_clearance_cm
    offset = pivot_offset(spec.length_cm, spec.width_cm, turning)
    notes = []
    if turning is None:
        notes.append(
            "turning diameter unknown: turns assume a pivot at the footprint center (smallest sweep)"
        )
    elif offset is None:
        notes.append(
            f"turning diameter {turning:g} cm needs a pivot outside the chair; turns assume a pivot at the "
            "footprint center and stay unconfirmed"
        )
    else:
        notes.append(
            f"pivot {offset:.1f} cm behind the footprint center, inferred from the turning diameter "
            "(drive-wheel axle assumed on the centerline)"
        )
    turning_confirmed = _turning_confirmed(spec) and offset is not None
    side_confirmed = (
        side is not None and _source(spec, "side_clearance_cm") in CONFIRMED
    )
    if side_confirmed:
        notes.append(
            f"side clearance {side:g} cm per side applied to every pose and swept area"
        )
    elif side is not None:
        notes.append(
            f"side clearance {side:g} cm is only estimated; applied in the assumption-based search"
        )
    else:
        notes.append(
            "side clearance unknown: only the chair body is checked while moving"
        )

    def body(clearance, pivot):
        return Body(spec.length_cm, spec.width_cm, clearance, pivot)

    return _MotionModels(
        confirmed=(
            body(side if side_confirmed else 0.0, offset if turning_confirmed else 0.0),
            Capabilities(turn=turning_confirmed, reverse=False),
        ),
        assumed=(
            body(side or 0.0, offset or 0.0),
            Capabilities(turn=True, reverse=config.allow_reverse),
        ),
        turning_confirmed=turning_confirmed,
        side_confirmed=side_confirmed,
        notes=notes,
    )


def _unconfirmed_reasons(
    motions: dict[MotionKind, int], models: _MotionModels, inputs_confirmed: bool
) -> list[str]:
    reasons = []
    if not inputs_confirmed:
        reasons.append("wheelchair size or plan positions are not confirmed")
    if sum(motions.values()) and not models.side_confirmed:
        reasons.append("side clearance is not confirmed")
    if any(motions[kind] for kind in TURNING_KINDS) and not models.turning_confirmed:
        reasons.append("turning space is not confirmed by a usable turning diameter")
    if motions[MotionKind.reverse]:
        reasons.append("reversing ability is not recorded in the profile")
    return reasons


def check_reachability(
    room: Room,
    destination: Destination | None,
    entry: EntryPoint,
    request: AnalysisRequest,
    free,
    inputs_confirmed: bool,
    config: MotionConfig,
) -> tuple[CheckResult, PathResult]:
    """Search for a whole-footprint motion from the entry point until the wheelchair is fully inside `room`.

    A search restricted to confirmed abilities runs first; if it finds nothing, a search with assumed
    abilities (unconfirmed turning, reversing) runs, and any path it finds is only needs_verification.
    """
    spec = request.user_profile.wheelchair
    heading, heading_notes = entry_heading(entry, request)
    area = room_polygon(room)
    target = destination.position if destination is not None else None
    models = _motion_models(spec, config)
    assumptions = [
        *MOTION_ASSUMPTIONS,
        f"search: {config.grid_cm:g} cm steps and cells, {360 / config.headings:g} degree headings, "
        f"arc radii {list(config.arc_radii_cm)} cm",
        *heading_notes,
        *models.notes,
    ]
    evidence = [
        _evidence("wheelchair_width_cm", spec.width_cm, _source(spec, "width_cm")),
        _evidence("wheelchair_length_cm", spec.length_cm, _source(spec, "length_cm")),
        _evidence(
            "turning_diameter_cm",
            spec.turning_diameter_cm,
            _source(spec, "turning_diameter_cm"),
        ),
        _evidence(
            "side_clearance_cm_per_side",
            spec.side_clearance_cm,
            _source(spec, "side_clearance_cm"),
        ),
        _evidence(
            "pivot_offset_cm",
            round(models.assumed[0].pivot_offset_cm, 1),
            Provenance.derived,
        ),
    ]

    phases = [("confirmed", models.confirmed)] if inputs_confirmed else []
    phases.append(("assumed", models.assumed))
    outcome, phase, timed_out = None, None, False
    proof_width = spec.width_cm + 2 * (
        spec.side_clearance_cm if models.side_confirmed else 0
    )
    if not MotionPlanner(
        free, models.assumed[0], entry.position, heading, models.assumed[1], config
    ).fits_start():
        status, message = (
            CheckStatus.needs_verification,
            f"not evaluated: the wheelchair does not fit at {entry.id}",
        )
    elif reason := blocking_reason(
        free, proof_width, spec.length_cm, entry.position, area
    ):
        status = (
            CheckStatus.failed if inputs_confirmed else CheckStatus.needs_verification
        )
        message = f"{room.id} cannot be reached: {reason}"
    else:
        for phase, (body, capabilities) in phases:
            outcome = MotionPlanner(
                free, body, entry.position, heading, capabilities, config
            ).search(area, target)
            evidence += [
                _evidence(
                    f"expanded_states_{phase}", outcome.expansions, Provenance.derived
                ),
                _evidence(
                    f"search_seconds_{phase}",
                    round(outcome.elapsed_s, 3),
                    Provenance.derived,
                ),
            ]
            if outcome.status == SearchStatus.found:
                break
        if outcome.status == SearchStatus.found:
            evidence += [
                _evidence(f"motions_{kind.value}", n, Provenance.derived)
                for kind, n in outcome.motions.items()
            ]
            if (
                len(outcome.poses) > 1
            ):  # clearance of the motion; evidence only, no threshold
                side, side_capped = path_side_clearance(
                    free, spec.length_cm, spec.width_cm, outcome.poses
                )
                width, width_capped = passage_width(free, entry.position, area)
                evidence += [
                    _evidence("path_side_clearance_cm", side, Provenance.derived),
                    _evidence("passage_width_cm", width, Provenance.derived),
                ]
                assumptions.append(
                    "path_side_clearance_cm: side clearance per side this path keeps (not maximised by the search); "
                    "passage_width_cm: widest disk passage to the destination on any path; neither is a threshold"
                )
                for name, value, capped in (
                    ("path side clearance", side, side_capped),
                    ("passage width", width, width_capped),
                ):
                    if capped:
                        assumptions.append(
                            f"{name} is at least {value:g} cm (measurement capped there)"
                        )
            unconfirmed = _unconfirmed_reasons(
                outcome.motions, models, inputs_confirmed
            )
            status = (
                CheckStatus.needs_verification if unconfirmed else CheckStatus.passed
            )
            counts = ", ".join(
                f"{kind.value} {n}" for kind, n in outcome.motions.items()
            )
            message = f"path to {room.id} found by the {phase} search ({counts})"
            if unconfirmed:
                message += "; relies on: " + "; ".join(unconfirmed)
        elif outcome.status == SearchStatus.timeout:
            status, timed_out = CheckStatus.needs_verification, True
            message = f"search for {room.id} stopped at the time or expansion limit; not proven impossible"
        else:
            status = CheckStatus.needs_verification
            message = f"no path to {room.id} found by the search; this does not prove the motion is impossible"

    check = _check(
        f"room_reachability_{room.id}",
        CheckType.room_reachability,
        [room.id, entry.id],
        status,
        message,
        evidence=evidence,
        assumptions=assumptions,
        timed_out=timed_out,
    )
    poses = (
        [Pose(x=x, y=y, heading_deg=h) for x, y, h in outcome.poses] if outcome else []
    )
    return check, PathResult(
        from_id=entry.id, to_room_id=room.id, status=status, poses=poses
    )


def _verification_items(
    request: AnalysisRequest, report: SpatialValidationReport
) -> list[VerificationItem]:
    items = [
        VerificationItem(
            target_id=issue.target_ids[0],
            field=VERIFICATION_FIELDS.get(issue.code),
            reason=issue.message,
        )
        for issue in report.verification_items
    ]
    spec = request.user_profile.wheelchair
    target = request.user_profile.id or WHEELCHAIR_TARGET
    for name in spec.TRACKED_FIELDS:
        if getattr(spec, name) is None:
            items.append(
                VerificationItem(
                    target_id=target,
                    field=name,
                    reason=f"wheelchair {name} not provided",
                )
            )
        elif spec.provenance.get(name) == Provenance.estimated:
            items.append(
                VerificationItem(
                    target_id=target,
                    field=name,
                    reason=f"wheelchair {name} is only estimated",
                )
            )
    return items


@dataclass
class _BasicPass:
    report: SpatialValidationReport
    checks: list[CheckResult]
    obstacles: Obstacles
    unverified_ids: set[str]
    entries: list[EntryPoint]


def _basic_pass(request: AnalysisRequest) -> _BasicPass:
    report = validate_spatial(request)
    if not report.is_valid:
        raise SpatialDataError(report)

    floorplan = request.floorplan
    checks = []
    for door in floorplan.doors:
        checks.append(check_door_width(door, request))
        checks.append(check_door_threshold(door, request))

    obstacles = Obstacles(request)
    unverified_ids = {
        target
        for issue in report.verification_items
        if issue.code in UNVERIFIED_GEOMETRY
        for target in issue.target_ids
    }
    entries = [
        e for e in floorplan.entry_points if request.entry_point_id in (None, e.id)
    ]
    for entry in entries:
        checks.append(check_start_position(entry, request, obstacles, unverified_ids))
    if not entries:
        checks.append(
            _check(
                "start_position",
                CheckType.start_position,
                [floorplan.id],
                CheckStatus.needs_verification,
                "no entry point inside the entrance is defined",
            )
        )
    return _BasicPass(report, checks, obstacles, unverified_ids, entries)


def _result(
    request: AnalysisRequest, ruleset: str, basic: _BasicPass, checks, paths=()
) -> AnalysisResult:
    floorplan = request.floorplan
    return AnalysisResult(
        floorplan_id=floorplan.id,
        floorplan_revision=floorplan.revision,
        layout_id=request.layout.id,
        layout_revision=request.layout.revision,
        ruleset_version=ruleset,
        overall_status=aggregate_status([check.status for check in checks]),
        checks=checks,
        paths=list(paths),
        verification_items=_verification_items(request, basic.report),
    )


def analyze_basic_accessibility(request: AnalysisRequest) -> AnalysisResult:
    basic = _basic_pass(request)
    return _result(
        request, RULESET_VERSION, basic, basic.checks + _not_checked_yet(request)
    )


def analyze_accessibility(
    request: AnalysisRequest, config: MotionConfig = MotionConfig()
) -> AnalysisResult:
    """basic-v0 checks plus whole-footprint path search to each destination (ruleset path-v0).

    Turning space and building access remain unchecked, so the overall status cannot be pass.
    """
    basic = _basic_pass(request)
    spec = request.user_profile.wheelchair
    inputs_confirmed = not basic.unverified_ids and all(
        _source(spec, name) in CONFIRMED for name in ("width_cm", "length_cm")
    )
    free = basic.obstacles.free_space()
    destinations, missing = _destinations(request)

    checks, paths = list(basic.checks), []
    for entry in basic.entries:
        for room, destination in destinations:
            check, path = check_reachability(
                room, destination, entry, request, free, inputs_confirmed, config
            )
            checks.append(check)
            paths.append(path)
    for room_type in missing:
        checks.append(
            _check(
                f"room_reachability_{room_type}",
                CheckType.room_reachability,
                [request.floorplan.id],
                CheckStatus.needs_verification,
                f"no room of required type {room_type} in the floorplan",
            )
        )
    checks += _pending_checks(
        request, PATH_RULESET_VERSION, [room.id for room, _ in destinations]
    )
    return _result(request, PATH_RULESET_VERSION, basic, checks, paths)
