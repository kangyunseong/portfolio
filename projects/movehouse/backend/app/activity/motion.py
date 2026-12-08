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

Speed-up without changing results: a `ClearanceField` gives a lower bound of each pivot's distance to the
outside of free space; a motion whose whole swept area lies within that distance of the pivot is accepted
without the polygon test (the test could only accept it too).

`flood` expands the same motions breadth-first from the start to every reachable cell and heading: the
set of poses reachable on this lattice (a lower bound of what the chair can reach, never a proof that an
unreached pose is impossible).
"""

import contextvars
import heapq
import itertools
import math
import time
from dataclasses import dataclass, field
from enum import Enum

import numpy as np
import shapely
from shapely import LineString, Polygon, STRtree, affinity
from shapely import Point as ShapelyPoint
from shapely.geometry.base import BaseGeometry

from app.schemas import Point
from app.schemas._geometry import rectangle_corners

from app.geometry.shapes import LENGTH_TOLERANCE_CM

# Searches stopped by the wall clock (time limit or deadline) rather than by their deterministic budget
# (expansions, states) during the current analysis: such results depend on machine load. `time_limited_scope`
# collects them; the analysis reports it and the service does not cache such a result.
_TIME_STOPS: contextvars.ContextVar[list | None] = contextvars.ContextVar(
    "time_stops", default=None
)


def _note_time_stop(kind: str) -> None:
    stops = _TIME_STOPS.get()
    if stops is not None:
        stops.append(kind)


class time_limited_scope:
    """`with time_limited_scope() as stops:` -> list of searches stopped by the clock inside the block."""

    def __enter__(self) -> list:
        self.stops = []
        self.token = _TIME_STOPS.set(self.stops)
        return self.stops

    def __exit__(self, *exc) -> None:
        _TIME_STOPS.reset(self.token)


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
    # The deterministic budgets (max_expansions, max_flood_states) normally end a search; the time limit only
    # guards against stalls. 60k expansions is about 3x the most any scenario needed (18.5k, apartment_84).
    time_limit_s: float = 20.0
    max_expansions: int = 60_000  # A* search (`search`): node expansions
    max_flood_states: int = (
        500_000  # whole-home breadth-first search (`flood`): kept states
    )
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
    kinds: list[MotionKind] = field(
        default_factory=list
    )  # kinds[i]: the motion from poses[i] to poses[i + 1]


@dataclass
class Reach:
    """Poses reached by `MotionPlanner.flood`: one exact pose per (cell, heading), with the motion chain."""

    states: np.ndarray  # (n, 3) pivot x, y and heading index
    centers: np.ndarray  # (n, 2) footprint centers
    parents: np.ndarray  # (n,) index of the pose it was reached from; -1 for the start
    primitives: np.ndarray  # (n,) primitive index of that motion; -1 for the start
    status: SearchStatus  # exhausted: every pose reachable on the lattice was found
    elapsed_s: float
    grid_cm: float
    headings: int

    def __len__(self) -> int:
        return len(self.states)


class ClearanceField:
    """Lower bound of the distance from a point to the outside of `area`.

    Exact distances are computed on a grid; distance is 1-Lipschitz, so for the nearest grid point q,
    d(p) >= d(q) - |p - q|. Points outside the grid or the area get -inf."""

    def __init__(self, area: BaseGeometry, cell_cm: float = 5.0):
        self.cell = cell_cm
        x0, y0, x1, y1 = area.bounds
        self.x0, self.y0 = x0, y0
        self.nx, self.ny = (
            int(math.ceil((x1 - x0) / cell_cm)) + 1,
            int(math.ceil((y1 - y0) / cell_cm)) + 1,
        )
        gx, gy = np.meshgrid(
            x0 + np.arange(self.nx) * cell_cm,
            y0 + np.arange(self.ny) * cell_cm,
            indexing="ij",
        )
        gx, gy = gx.ravel(), gy.ravel()
        values = np.full(gx.size, -np.inf)
        inside = shapely.contains_xy(area, gx, gy)
        rings = [
            ring
            for part in getattr(area, "geoms", [area])
            for ring in (part.exterior, *part.interiors)
        ]
        segments = [
            LineString(pair)
            for ring in rings
            for pair in zip(ring.coords, ring.coords[1:])
        ]
        if segments and inside.any():
            _, distances = STRtree(segments).query_nearest(
                shapely.points(gx[inside], gy[inside]),
                return_distance=True,
                all_matches=False,
            )
            values[inside] = distances
        self.values = values.reshape(self.nx, self.ny)

    def at(self, x: float, y: float) -> float:
        i, j = round((x - self.x0) / self.cell), round((y - self.y0) / self.cell)
        if not (0 <= i < self.nx and 0 <= j < self.ny):
            return -math.inf
        return float(self.values[i, j]) - math.hypot(
            x - self.x0 - i * self.cell, y - self.y0 - j * self.cell
        )

    def at_many(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        i, j = (
            np.rint((x - self.x0) / self.cell).astype(int),
            np.rint((y - self.y0) / self.cell).astype(int),
        )
        ok = (i >= 0) & (i < self.nx) & (j >= 0) & (j < self.ny)
        result = np.full(len(x), -np.inf)
        result[ok] = self.values[i[ok], j[ok]] - np.hypot(
            x[ok] - self.x0 - i[ok] * self.cell, y[ok] - self.y0 - j[ok] * self.cell
        )
        return result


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
        clearance: ClearanceField | None = None,
    ):
        """`clearance`: a `ClearanceField` of `free`, shared by planners on the same free space; built on
        first use when not given."""
        self.config = config
        self.body = body
        self.free = free.buffer(LENGTH_TOLERANCE_CM)  # touching a wall is allowed
        shapely.prepare(self.free)
        self._raw_free = free
        self._clearance = clearance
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
        # Every point of a swept area lies within this distance of the pivot (the same for every heading).
        self.radii = np.array(
            [
                max(
                    math.hypot(x, y)
                    for part in getattr(p.swept, "geoms", [p.swept])
                    for x, y in part.exterior.coords
                )
                for p in primitives
            ]
        )
        self.turns = np.array([p.turn for p in primitives])
        self.end_array = [np.array(ends) for ends in self.ends]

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
        for successor, primitive, _ in self._expand(state):
            yield successor, primitive

    @property
    def clearance(self) -> ClearanceField:
        if self._clearance is None:
            self._clearance = ClearanceField(self._raw_free)
        return self._clearance

    def _expand(self, state):
        """(successor, primitive, motion cost) for every allowed motion."""
        x, y, k = state
        allowed = (
            self.radii < self.clearance.at(x, y) - 1e-6
        )  # swept area within the pivot's clearance
        test = np.flatnonzero(~allowed)
        if len(test):
            swept = shapely.transform(
                self.swept[k][test], lambda coords: coords + (x, y)
            )
            allowed[test] = shapely.contains(self.free, swept)
        for index in np.flatnonzero(allowed):
            primitive = self.primitives[index]
            dx, dy = self.ends[k][index]
            yield (
                (x + dx, y + dy, (k + primitive.turn) % self.config.headings),
                primitive,
                primitive.cost,
            )

    def search(
        self,
        room: Polygon | None,
        target: Point | None = None,
        goal_center: Polygon | None = None,
        goal_headings: frozenset[int] | None = None,
    ) -> SearchOutcome:
        """Find motions until the whole chair (without clearance) is inside `room`, its center is within
        one cell of `target` and inside `goal_center`, and its heading index is in `goal_headings`; each
        condition applies only when given."""
        started = time.monotonic()
        if not self.fits(self.start):
            return SearchOutcome(SearchStatus.start_blocked, [], 0, 0.0)

        inside = room.buffer(LENGTH_TOLERANCE_CM) if room is not None else None
        if inside is not None:
            shapely.prepare(inside)
        if goal_center is not None:
            shapely.prepare(goal_center)
            zone = goal_center
        else:
            zone = room.buffer(-min(self.body.width_cm, self.body.length_cm) / 2)
        pivot_zone = (
            zone.buffer(self.body.pivot_offset_cm) if not zone.is_empty else zone
        )
        grid = self.config.grid_cm

        def is_goal(state) -> bool:
            if goal_headings is not None and state[2] not in goal_headings:
                return False
            cx, cy, _ = self.center(state)
            if target is not None and math.hypot(cx - target.x, cy - target.y) > grid:
                return False
            if goal_center is not None and not goal_center.covers(ShapelyPoint(cx, cy)):
                return False
            return inside is None or inside.contains(self.chair_footprint(state))

        def heuristic(
            state,
        ) -> (
            float
        ):  # lower bound of pivot travel: the pivot must end near the zone (center)
            return (
                pivot_zone.distance(ShapelyPoint(state[0], state[1]))
                if not pivot_zone.is_empty
                else 0.0
            )

        def heuristics(states) -> np.ndarray:  # the same, for many states at once
            if pivot_zone.is_empty or not states:
                return np.zeros(len(states))
            return shapely.distance(
                pivot_zone, shapely.points([(s[0], s[1]) for s in states])
            )

        def key(state):
            # Half-up, not round(): banker's rounding puts two straight steps from a start on a half-cell
            # boundary (e.g. 52.5 and 51.5) in the same cell, so the second one was discarded.
            return (
                math.floor(state[0] / grid + 0.5),
                math.floor(state[1] / grid + 0.5),
                state[2],
            )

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
            estimate, cost, _, node = heapq.heappop(queue)
            state = nodes[node][0]
            if cost > best[key(state)]:
                continue
            # A goal pose has the chair inside the room, so its centre is in `zone` and the heuristic is 0;
            # skipping the footprint test for other states changes nothing but the cost.
            if estimate - cost <= 1e-6 and is_goal(state):
                return self._outcome(node, nodes, expansions, started)
            expansions += 1
            now = time.monotonic()
            deadline = self.config.deadline
            if expansions > self.config.max_expansions:
                return SearchOutcome(
                    SearchStatus.timeout, [], expansions, now - started
                )
            if now - started > self.config.time_limit_s or (
                deadline is not None and now > deadline
            ):
                _note_time_stop("search")
                return SearchOutcome(
                    SearchStatus.timeout, [], expansions, now - started
                )
            improved = []
            for successor, primitive, step_cost in self._expand(state):
                successor_key = key(successor)
                new_cost = cost + step_cost
                if new_cost < best.get(successor_key, math.inf):
                    best[successor_key] = new_cost
                    improved.append((successor, primitive.kind, new_cost))
            for (successor, kind, new_cost), h in zip(
                improved, heuristics([s for s, _, _ in improved])
            ):
                nodes.append((successor, node, kind))
                heapq.heappush(
                    queue, (new_cost + float(h), new_cost, next(tie), len(nodes) - 1)
                )
        return SearchOutcome(
            SearchStatus.exhausted, [], expansions, time.monotonic() - started
        )

    def _outcome(
        self, goal: int, nodes, expansions: int, started: float
    ) -> SearchOutcome:
        chain, kinds, motions, current = [], [], dict.fromkeys(MotionKind, 0), goal
        while current is not None:
            state, parent, kind = nodes[current]
            chain.append(state)
            if kind is not None:
                motions[kind] += 1
                kinds.append(kind)
            current = parent
        poses = [self.center(state) for state in reversed(chain)]
        return SearchOutcome(
            SearchStatus.found,
            poses,
            expansions,
            time.monotonic() - started,
            motions,
            kinds[::-1],
        )

    def flood(self, max_states: int | None = None, seeds=()) -> Reach:
        """Every (cell, heading) reachable from the start with the planner's motions, breadth-first.

        Same motions, collision test and cell merging as `search`; each kept pose is exact and reached by
        a chain of tested motions. `seeds`: further pivot states (x, y, heading index) known to be reachable,
        e.g. the poses of a path `search` found; they start chains of their own (parent -1). Breadth-first
        merging keeps a different pose per cell than `search` does, which matters only in passages with
        almost no margin. Stops at the time limit, the deadline or `max_states` (default
        `config.max_flood_states`; status timeout). `config.max_expansions` limits `search` only."""
        started = time.monotonic()
        if max_states is None:
            max_states = self.config.max_flood_states
        config, grid, headings = self.config, self.config.grid_cm, self.config.headings
        offset = self.body.pivot_offset_cm

        def result(states, parents, primitives, status):
            states = np.asarray(states, dtype=float).reshape(-1, 3)
            angles = states[:, 2] * self.heading_step
            centers = states[:, :2] + offset * np.column_stack(
                [np.cos(angles), np.sin(angles)]
            )
            return Reach(
                states,
                centers,
                np.asarray(parents, dtype=int),
                np.asarray(primitives, dtype=int),
                status,
                time.monotonic() - started,
                grid,
                headings,
            )

        if not self.fits(self.start):
            return result([], [], [], SearchStatus.start_blocked)
        x0, y0, x1, y1 = self.free.bounds
        i0, j0 = math.floor(x0 / grid) - 1, math.floor(y0 / grid) - 1
        shape = (math.ceil(x1 / grid) + 2 - i0, math.ceil(y1 / grid) + 2 - j0, headings)
        visited = np.zeros(shape, dtype=bool)

        def keys(points: np.ndarray) -> tuple:
            return (
                np.floor(points[:, 0] / grid + 0.5).astype(int) - i0,
                np.floor(points[:, 1] / grid + 0.5).astype(int) - j0,
                points[:, 2].astype(int),
            )

        start = np.array(
            [self.start, *(s for s in seeds if self.fits(tuple(s[:2]) + (int(s[2]),)))],
            dtype=float,
        )
        ix, iy, ik = keys(start)
        inside = (ix >= 0) & (ix < shape[0]) & (iy >= 0) & (iy < shape[1])
        start, ix, iy, ik = start[inside], ix[inside], iy[inside], ik[inside]
        _, first_seen = np.unique(
            (ix * shape[1] + iy) * headings + ik, return_index=True
        )
        start = start[np.sort(first_seen)]
        visited[keys(start)] = True
        states, parents, primitives = (
            [start],
            [np.full(len(start), -1)],
            [np.full(len(start), -1)],
        )
        frontier, first, total, status = start, 0, len(start), SearchStatus.exhausted
        while len(frontier):
            now = time.monotonic()
            if total >= max_states:
                status = SearchStatus.timeout
                break
            if now - started > config.time_limit_s or (
                config.deadline is not None and now > config.deadline
            ):
                _note_time_stop("flood")
                status = SearchStatus.timeout
                break
            found, sources, used = [], [], []
            for k in np.unique(frontier[:, 2]).astype(int):
                rows = np.flatnonzero(frontier[:, 2] == k)
                points = frontier[rows, :2]
                allowed = (
                    self.radii[None, :]
                    < self.clearance.at_many(points[:, 0], points[:, 1])[:, None] - 1e-6
                )
                for j in range(len(self.primitives)):
                    test = np.flatnonzero(~allowed[:, j])
                    if len(test):
                        template = self.swept[k][j]
                        shifts = np.repeat(
                            points[test], shapely.get_num_coordinates(template), axis=0
                        )
                        swept = shapely.transform(
                            np.full(len(test), template, dtype=object),
                            lambda c: c + shifts,
                        )
                        allowed[test, j] = shapely.contains(self.free, swept)
                source, prim = np.nonzero(allowed)
                moved = points[source] + self.end_array[k][prim]
                found.append(
                    np.column_stack([moved, (k + self.turns[prim]) % headings])
                )
                sources.append(first + rows[source])
                used.append(prim)
            candidates = np.concatenate(found)
            sources, used = np.concatenate(sources), np.concatenate(used)
            ix, iy, ik = keys(candidates)
            fresh = np.flatnonzero(
                (ix >= 0) & (ix < shape[0]) & (iy >= 0) & (iy < shape[1])
            )
            fresh = fresh[~visited[ix[fresh], iy[fresh], ik[fresh]]]
            codes = (ix[fresh] * shape[1] + iy[fresh]) * headings + ik[fresh]
            _, first_seen = np.unique(codes, return_index=True)
            fresh = fresh[np.sort(first_seen)]
            visited[ix[fresh], iy[fresh], ik[fresh]] = True
            first = total
            frontier = candidates[fresh]
            states.append(frontier)
            parents.append(sources[fresh])
            primitives.append(used[fresh])
            total += len(fresh)
        return result(
            np.concatenate(states),
            np.concatenate(parents),
            np.concatenate(primitives),
            status,
        )
