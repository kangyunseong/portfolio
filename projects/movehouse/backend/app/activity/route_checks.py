"""Existing route sweep validation and statistics, unchanged."""

import math


def check_path_sweeps(planner, poses, kinds):
    """Reconstruct every motion from returned poses and check the full sweep."""
    for index, kind in enumerate(kinds):
        x, y, heading = poses[index]
        nx, ny, nh = poses[index + 1]
        k = round(heading / 360 * planner.config.headings) % planner.config.headings
        state = (
            x - planner.body.pivot_offset_cm * math.cos(math.radians(heading)),
            y - planner.body.pivot_offset_cm * math.sin(math.radians(heading)),
            k,
        )
        matches = []
        for successor, primitive in planner.successors(state):
            sx, sy, sh = planner.center(successor)
            if (
                primitive.kind == kind
                and math.dist((sx, sy), (nx, ny)) < 1e-4
                and abs((sh - nh + 180) % 360 - 180) < 1e-4
            ):
                matches.append(successor)
        if not matches:
            raise AssertionError(
                "Returned route has a discontinuous or colliding motion"
            )


def motion_stats(outcome):
    return {
        "distance_cm": round(
            sum(
                math.dist(a[:2], b[:2])
                for a, b in zip(outcome.poses, outcome.poses[1:])
            ),
            1,
        ),
        "heading_change_deg": round(
            sum(
                abs((b[2] - a[2] + 180) % 360 - 180)
                for a, b in zip(outcome.poses, outcome.poses[1:])
            ),
            1,
        ),
        "motions": {k.value: v for k, v in outcome.motions.items()},
    }
