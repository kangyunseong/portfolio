"""Wheelchair motion search (hybrid A*) over continuous positions and discrete headings.

Body model
- The chair is a length x width rectangle (plus confirmed side clearance on both sides while moving).
- It turns about a pivot on its centerline (the drive-wheel axle midpoint). The pivot offset behind the
  footprint center is inferred from the user's turning diameter: a full turn about that pivot sweeps a
  circle of exactly that diameter. Without a turning diameter the pivot is assumed at the center.

Motions from a state (pivot x, pivot y, heading index)
- forward / reverse: straight by one grid step
- pivot: in-place turn by one heading step about the pivot
- arc: forward turn by one heading step while the pivot follows a circle of a configured radius

Every motion is accepted only if its swept area lies in free space. Rotational sweeps are sampled
every `sweep_step_deg`; hulls of consecutive samples are unioned and grown by the largest sagitta of
any body point between samples, so the swept area is never under-estimated.

Positions are continuous; the grid only merges states into cells for duplicate detection. Finding
no path is therefore still not a proof of impossibility; `blocking_reason` is such a proof.
"""

import heapq
import itertools
import math
import time
from dataclasses import dataclass, field
from enum import Enum

import numpy as np
import shapely
from shapely import Polygon, affinity
from shapely import Point as ShapelyPoint
from shapely.geometry.base import BaseGeometry

from app.schemas import Point
from app.schemas._geometry import rectangle_corners

from .shapes import LENGTH_TOLERANCE_CM


class MotionKind(str, Enum):
    forward = "forward"
    reverse = "reverse"
    pivot = "pivot"
    arc = "arc"


TURNING_KINDS = (MotionKind.pivot, MotionKind.arc)


@dataclass(frozen=True)
class MotionConfig:
    grid_cm: float = 10.0  # straight step length and duplicate-detection cell size
    headings: int = 16  # heading resolution: 360 / headings degrees
    arc_radii_cm: tuple[float, ...] = (30.0, 60.0)  # pivot path radii of forward arcs
    allow_reverse: bool = True  # only used by the assumption-based search
    reverse_cost_factor: float = 2.0
    turn_cost_cm_per_rad: float = 25.0
    sweep_step_deg: float = 3.0
    time_limit_s: float = 10.0
    max_expansions: int = 200_000
    deadline: float | None = (
        None  # time.monotonic() value shared by several searches; stops at whichever limit comes first
    )


@dataclass(frozen=True)
class Capabilities:
    turn: bool
    reverse: bool


def pivot_offset(
    length_cm: float, width_cm: float, turning_diameter_cm: float | None
) -> float | None:
    """Pivot distance behind the footprint center giving a full-turn circle of the turning diameter.

    0 without a turning diameter or when it is below the chair's own diagonal; None when the diameter
    needs a pivot outside the chair, which this body model cannot represent.
    """
    if turning_diameter_cm is None:
        return 0.0
    reach = math.sqrt(max((turning_diameter_cm / 2) ** 2 - (width_cm / 2) ** 2, 0.0))
    offset = max(reach - length_cm / 2, 0.0)
    return offset if offset <= length_cm / 2 else None


@dataclass(frozen=True)
class Body:
    length_cm: float
    width_cm: float
    side_clearance_cm: float = 0.0
    pivot_offset_cm: float = 0.0

    @property
    def moving_width_cm(self) -> float:
        return self.width_cm + 2 * self.side_clearance_cm

    def local_rectangle(self, width_cm: float) -> Polygon:
        """Rectangle in the pivot frame: pivot at the origin, heading along +x."""
        corners = rectangle_corners(
            Point(x=self.pivot_offset_cm, y=0), self.length_cm, width_cm, 0
        )
        return Polygon([(p.x, p.y) for p in corners])


@dataclass(frozen=True)
class Primitive:
    kind: MotionKind
    turn: int  # heading index change
    end: tuple[float, float]  # pivot displacement in the pivot frame
    cost: float
    swept: Polygon  # in the pivot frame, including start and end footprints


def _rotation_primitive(
    kind, shape: Polygon, center, angle, cost, step_rad
) -> Primitive:
    samples = max(1, math.ceil(abs(angle) / step_rad))
    poses = [
        affinity.rotate(shape, angle * i / samples, origin=center, use_radians=True)
        for i in range(samples + 1)
    ]
    hulls = [shapely.union(a, b).convex_hull for a, b in zip(poses, poses[1:])]
    radius = max(
        math.hypot(x - center[0], y - center[1]) for x, y in shape.exterior.coords
    )
    sagitta = radius * (1 - math.cos(abs(angle) / samples / 2))
    swept = shapely.union_all(hulls).buffer(sagitta, quad_segs=2)
    end = affinity.rotate(ShapelyPoint(0, 0), angle, origin=center, use_radians=True)
    return Primitive(kind, 1 if angle > 0 else -1, (end.x, end.y), cost, swept)


def build_primitives(
    body: Body, config: MotionConfig, capabilities: Capabilities
) -> list[Primitive]:
    shape = body.local_rectangle(body.moving_width_cm)
    step = config.grid_cm
    primitives = [
        Primitive(
            MotionKind.forward,
            0,
            (step, 0.0),
            step,
            shapely.union(shape, affinity.translate(shape, step)).convex_hull,
        ),
    ]
    if capabilities.reverse:
        primitives.append(
            Primitive(
                MotionKind.reverse,
                0,
                (-step, 0.0),
                step * config.reverse_cost_factor,
                shapely.union(shape, affinity.translate(shape, -step)).convex_hull,
            )
        )
    if capabilities.turn:
        heading_step = 2 * math.pi / config.headings
        sample = math.radians(config.sweep_step_deg)
        turn_cost = config.turn_cost_cm_per_rad * heading_step
        for sign in (1, -1):
            primitives.append(
                _rotation_primitive(
                    MotionKind.pivot,
                    shape,
                    (0, 0),
                    sign * heading_step,
                    turn_cost,
                    sample,
                )
            )
            for radius in config.arc_radii_cm:
                primitives.append(
                    _rotation_primitive(
                        MotionKind.arc,
                        shape,
                        (0, sign * radius),
                        sign * heading_step,
                        radius * heading_step + turn_cost,
                        sample,
                    )
                )
    return primitives


class SearchStatus(str, Enum):
    found = "found"
    exhausted = (
        "exhausted"  # every reachable cell was expanded without reaching the goal
    )
    timeout = "timeout"
    start_blocked = "start_blocked"


@dataclass
class SearchOutcome:
    status: SearchStatus
    poses: list[
        tuple[float, float, float]
    ]  # footprint center x, y and heading in degrees
    expansions: int
    elapsed_s: float
    motions: dict[MotionKind, int] = field(default_factory=dict)


def blocking_reason(
    free: BaseGeometry,
    width_cm: float,
    length_cm: float,
    start: Point,
    goal_area: Polygon,
) -> str | None:
    """Lattice-free proof of impossibility, or None if the necessary condition holds.

    The footprint always contains a disk of radius min(width, length) / 2 around its center, so the
    center can only travel inside free space shrunk by that radius, and must end inside the goal
    area shrunk by it.
    """
    radius = min(width_cm, length_cm) / 2 - LENGTH_TOLERANCE_CM
    goal_zone = goal_area.buffer(-radius)
    if goal_zone.is_empty:
        return "the wheelchair cannot fit inside the destination at all"
    core = free.buffer(-radius)
    center = ShapelyPoint(start.x, start.y)
    parts = getattr(core, "geoms", [core])
    reachable = next((part for part in parts if part.covers(center)), None)
    if reachable is None:
        return "the start position has no room for the wheelchair"
    if not reachable.intersects(goal_zone):
        return f"no passage at least {2 * (radius + LENGTH_TOLERANCE_CM):g} cm wide connects the start to the destination"
    return None


class MotionPlanner:
    def __init__(
        self,
        free: BaseGeometry,
        body: Body,
        start_center: Point,
        start_heading_deg: float,
        capabilities: Capabilities,
        config: MotionConfig = MotionConfig(),
    ):
        self.config = config
        self.body = body
        self.free = free.buffer(LENGTH_TOLERANCE_CM)  # touching a wall is allowed
        shapely.prepare(self.free)
        self.heading_step = 2 * math.pi / config.headings
        primitives = build_primitives(body, config, capabilities)

        self.swept, self.ends, self.moving, self.chair = [], [], [], []
        for k in range(config.headings):
            angle = k * self.heading_step
            self.swept.append(
                np.array(
                    [
                        affinity.rotate(p.swept, angle, origin=(0, 0), use_radians=True)
                        for p in primitives
                    ]
                )
            )
            cos, sin = math.cos(angle), math.sin(angle)
            self.ends.append(
                [
                    (p.end[0] * cos - p.end[1] * sin, p.end[0] * sin + p.end[1] * cos)
                    for p in primitives
                ]
            )
            for shapes, width in (
                (self.moving, body.moving_width_cm),
                (self.chair, body.width_cm),
            ):
                shapes.append(
                    affinity.rotate(
                        body.local_rectangle(width),
                        angle,
                        origin=(0, 0),
                        use_radians=True,
                    )
                )
        self.primitives = primitives

        k0 = (
            round(math.radians(start_heading_deg) / self.heading_step) % config.headings
        )
        angle = k0 * self.heading_step
        self.start = (
            start_center.x - body.pivot_offset_cm * math.cos(angle),
            start_center.y - body.pivot_offset_cm * math.sin(angle),
            k0,
        )

    def center(self, state) -> tuple[float, float, float]:
        x, y, k = state
        angle = k * self.heading_step
        offset = self.body.pivot_offset_cm
        return (
            x + offset * math.cos(angle),
            y + offset * math.sin(angle),
            math.degrees(angle),
        )

    def fits_start(self) -> bool:
        return self.fits(self.start)

    def fits(self, state) -> bool:
        x, y, k = state
        return self.free.contains(affinity.translate(self.moving[k], x, y))

    def chair_footprint(self, state) -> Polygon:
        x, y, k = state
        return affinity.translate(self.chair[k], x, y)

    def successors(self, state):
        x, y, k = state
        swept = shapely.transform(self.swept[k], lambda coords: coords + (x, y))
        allowed = shapely.contains(self.free, swept)
        for index in np.flatnonzero(allowed):
            primitive = self.primitives[index]
            dx, dy = self.ends[k][index]
            yield (
                (x + dx, y + dy, (k + primitive.turn) % self.config.headings),
                primitive,
            )

    def search(self, room: Polygon, target: Point | None = None) -> SearchOutcome:
        """Find motions until the whole chair (without clearance) is inside `room`."""
        started = time.monotonic()
        if not self.fits(self.start):
            return SearchOutcome(SearchStatus.start_blocked, [], 0, 0.0)

        inside = room.buffer(LENGTH_TOLERANCE_CM)
        shapely.prepare(inside)
        zone = room.buffer(-min(self.body.width_cm, self.body.length_cm) / 2)
        pivot_zone = (
            zone.buffer(self.body.pivot_offset_cm) if not zone.is_empty else zone
        )
        grid = self.config.grid_cm

        def is_goal(state) -> bool:
            if target is not None:
                cx, cy, _ = self.center(state)
                if math.hypot(cx - target.x, cy - target.y) > grid:
                    return False
            return inside.contains(self.chair_footprint(state))

        def heuristic(
            state,
        ) -> float:  # lower bound of pivot travel: the pivot must end near the zone
            return (
                pivot_zone.distance(ShapelyPoint(state[0], state[1]))
                if not pivot_zone.is_empty
                else 0.0
            )

        def key(state):
            return (round(state[0] / grid), round(state[1] / grid), state[2])

        # Nodes keep their exact state and parent, so a returned path is always a chain of real motions;
        # cells only decide which nodes are worth expanding.
        nodes: list[tuple[tuple, int | None, MotionKind | None]] = [
            (self.start, None, None)
        ]
        best = {key(self.start): 0.0}
        tie = itertools.count()
        queue = [(heuristic(self.start), 0.0, next(tie), 0)]
        expansions = 0
        while queue:
            _, cost, _, node = heapq.heappop(queue)
            state = nodes[node][0]
            if cost > best[key(state)]:
                continue
            if is_goal(state):
                return self._outcome(node, nodes, expansions, started)
            expansions += 1
            now = time.monotonic()
            deadline = self.config.deadline
            if (
                expansions > self.config.max_expansions
                or now - started > self.config.time_limit_s
                or (deadline is not None and now > deadline)
            ):
                return SearchOutcome(
                    SearchStatus.timeout, [], expansions, now - started
                )
            for successor, primitive in self.successors(state):
                successor_key = key(successor)
                new_cost = cost + primitive.cost
                if new_cost < best.get(successor_key, math.inf):
                    best[successor_key] = new_cost
                    nodes.append((successor, node, primitive.kind))
                    heapq.heappush(
                        queue,
                        (
                            new_cost + heuristic(successor),
                            new_cost,
                            next(tie),
                            len(nodes) - 1,
                        ),
                    )
        return SearchOutcome(
            SearchStatus.exhausted, [], expansions, time.monotonic() - started
        )

    def _outcome(
        self, goal: int, nodes, expansions: int, started: float
    ) -> SearchOutcome:
        chain, motions, current = [], dict.fromkeys(MotionKind, 0), goal
        while current is not None:
            state, parent, kind = nodes[current]
            chain.append(state)
            if kind is not None:
                motions[kind] += 1
            current = parent
        poses = [self.center(state) for state in reversed(chain)]
        return SearchOutcome(
            SearchStatus.found, poses, expansions, time.monotonic() - started, motions
        )
