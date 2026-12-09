# FROZEN ORACLE: verbatim copy of casynth/route/astar.py at the start of the router-speed project. Never edit.
# It uses the live casynth Lattice, so changes to Lattice.edge_ok move the oracle too.
"""A* Steiner routing of one net on the lattice.

CA electrical model: a wire pixel with wire on all four sides is a crossing, so a node offers two resources,
"h" (straight horizontal pass) and "v" (straight vertical pass). A turn, a branch (T) or a terminal at a node
uses both ("hv"). A net therefore never has degree 4 at one of its own nodes: that would cross itself.
"""

import heapq
import math
from collections.abc import Callable, Iterable
from itertools import count

from casynth.common.layout import Edge, Node
from casynth.route.lattice import Lattice

Direction = tuple[int, int]
DIRECTIONS: tuple[Direction, ...] = ((1, 0), (-1, 0), (0, 1), (0, -1))
State = tuple[Node, Direction | None]  # (node, direction the path entered it in; None at the source)
FALLBACK_PUSH_CAP = 200_000  # partial paths the fallback search may push in one step


def _edge(u: Node, v: Node) -> Edge:
    return (u, v) if u < v else (v, u)


def _pass_resource(d_in: Direction, d_out: Direction) -> str:
    if d_in != d_out:
        return "hv"
    return "h" if d_in[0] else "v"


def resources_used(edges: Iterable[Edge], terminals: Iterable[Node]) -> dict[Node, str]:
    """Resource each node of a finished tree occupies: "h"/"v" for a straight pass, "hv" for anything else.

    Every terminal is "hv", whether or not an edge reaches it.
    """
    nbrs: dict[Node, list[Node]] = {}
    for u, v in edges:
        nbrs.setdefault(u, []).append(v)
        nbrs.setdefault(v, []).append(u)
    used = {t: "hv" for t in terminals}
    for n, nb in nbrs.items():
        if n in used:
            continue
        if len(nb) == 2 and nb[0][1] == nb[1][1] == n[1]:
            used[n] = "h"
        elif len(nb) == 2 and nb[0][0] == nb[1][0] == n[0]:
            used[n] = "v"
        else:
            used[n] = "hv"
    return used


def route_net(lat: Lattice, net: int, cost: Callable[[Node, str], float],
              bbox: tuple[int, int, int, int], bend_cost: float) -> set[Edge] | None:
    """Route `net` as a tree grown from its first terminal; None if a terminal is unreachable.

    `cost(node, resource)` prices using "h", "v" or "hv" at a node (math.inf = forbidden).
    `bbox` = (i0, j0, i1, j1), inclusive: the search never leaves it.
    Each step joins the nearest remaining terminal with a multi-source A* from every tree node of degree < 3.
    The new branch never enters a node of the tree or of itself, so no node ever reaches degree 4
    (see _search for the fallback that keeps this rule from hiding legal routes).
    """
    terminals = list(dict.fromkeys(lat.terminals.get(net, ())))
    if len(terminals) < 2:
        return set()
    degree = {terminals[0]: 0}
    edges: set[Edge] = set()
    remaining = set(terminals[1:])
    while remaining:
        path = _search(lat, net, cost, bbox, bend_cost, degree, remaining)
        if path is None:
            return None
        for u, v in zip(path, path[1:]):
            edges.add(_edge(u, v))
            degree[u] = degree.get(u, 0) + 1
            degree[v] = degree.get(v, 0) + 1
        remaining.discard(path[-1])
    return edges


def _search(lat: Lattice, net: int, cost: Callable[[Node, str], float], bbox: tuple[int, int, int, int],
            bend_cost: float, tree: dict[Node, int], goals: set[Node]) -> list[Node] | None:
    """Path from a tree node of degree < 3 to any goal, avoiding all other tree nodes and its own nodes.

    First pass: A* over states (node, incoming direction) with a Manhattan heuristic, keeping only the
    cheapest path per state. If it never had to refuse a step into a node already on the path, the
    no-revisit rule played no part and its result is that of plain A*: the cheapest path whenever every
    node charge is at least 1 (Manhattan is then admissible), not guaranteed otherwise.
    If it refused any step, per-state pruning may have lost a route or a cheaper one, so a fallback
    branch-and-bound A* over simple paths, without per-state pruning, re-runs the step: guided by the exact
    remaining cost of the relaxed problem (no self-avoidance, admissible) and bounded by the first-pass
    cost. It returns the cheapest simple path, unless it hits FALLBACK_PUSH_CAP pushes, in which case the
    first-pass result (possibly None) stands.
    """
    ss = _StepSearch(lat, net, cost, bbox, bend_cost, tree, goals)
    goal_list = sorted(goals)

    def manhattan(n: Node, _d: Direction | None) -> float:
        return min(abs(n[0] - g[0]) + abs(n[1] - g[1]) for g in goal_list)

    path, found, refused = ss.forward(manhattan, math.inf, dominance=True)
    if refused:
        rest, floor = ss.remaining_cost(found)
        # only strictly cheaper routes are of interest; the margin keeps float ties out of the search
        bound = found - 1e-9 * max(1.0, found) if found < math.inf else math.inf
        alt, _cost, _ = ss.forward(lambda n, d: rest.get((n, d), floor), bound, dominance=False)
        if alt is not None:
            path = alt
    return path


class _StepSearch:
    """One Steiner step: moves, charges and searches from the current tree to the remaining terminals.

    A node is charged when the path leaves it (both directions known): the source "hv" up front (it becomes
    a terminal end or a T), an intermediate node "h"/"v" straight or "hv" + bend_cost on a turn, and the goal
    "hv" on arrival. A path never enters a tree node and stops at the first goal it reaches.
    """

    def __init__(self, lat: Lattice, net: int, cost: Callable[[Node, str], float],
                 bbox: tuple[int, int, int, int], bend_cost: float, tree: dict[Node, int], goals: set[Node]):
        self.lat, self.net, self.cost, self.bbox = lat, net, cost, bbox
        self.bend_cost, self.tree, self.goals = bend_cost, tree, goals

    def _can_enter(self, u: Node, v: Node) -> bool:
        i0, j0, i1, j1 = self.bbox
        return (i0 <= v[0] <= i1 and j0 <= v[1] <= j1 and v not in self.tree
                and self.lat.edge_ok(u, v, self.net))

    def _step(self, u: Node, d_in: Direction | None, d: Direction, v: Node) -> float:
        c = 0.0
        if d_in is not None:
            c = self.cost(u, _pass_resource(d_in, d)) + (self.bend_cost if d != d_in else 0.0)
        if v in self.goals:
            c += self.cost(v, "hv")
        return c

    def forward(self, heur: Callable[[Node, Direction | None], float], bound: float,
                dominance: bool) -> tuple[list[Node] | None, float, bool]:
        """Best-first search; returns (path or None, its cost, whether a step into its own path was refused).

        Heap entries carry an immutable parent chain (node, direction, parent), so a path is checked
        against exactly the nodes it has visited. Paths whose g + heur reaches `bound` are dropped.
        With `dominance`, only the cheapest path per state is kept. Without it, every simple path is kept
        (a branch-and-bound tree search), up to FALLBACK_PUSH_CAP pushes; past that it returns None.
        """
        seq = count()
        heap: list = []
        best: dict[State, float] = {}
        refused = False
        reached: set[Node] = set()  # nodes some pushed path has entered
        pushes = 0
        for s in sorted(self.tree):
            if self.tree[s] >= 3:
                continue
            g = self.cost(s, "hv")
            f = g + heur(s, None)
            if f >= bound:
                continue
            best[(s, None)] = g
            heapq.heappush(heap, (f, f - g, next(seq), g, (s, None, None)))

        while heap:
            _f, _h, _seq, g, rec = heapq.heappop(heap)
            node, d_in, _parent = rec
            if dominance and best.get((node, d_in), math.inf) < g:
                continue
            if node in self.goals:
                path = []
                while rec is not None:
                    path.append(rec[0])
                    rec = rec[2]
                return path[::-1], g, refused
            for d in DIRECTIONS:
                if d_in is not None and d == (-d_in[0], -d_in[1]):
                    continue
                nxt = (node[0] + d[0], node[1] + d[1])
                if not self._can_enter(node, nxt):
                    continue
                ng = g + self._step(node, d_in, d, nxt)
                if ng == math.inf:
                    continue
                if nxt in reached and _on_chain(rec, nxt):
                    refused = True
                    continue
                hn = heur(nxt, d)
                if ng + hn >= bound:
                    continue
                if dominance:
                    if ng >= best.get((nxt, d), math.inf):
                        continue
                    best[(nxt, d)] = ng
                else:
                    pushes += 1
                    if pushes > FALLBACK_PUSH_CAP:
                        return None, math.inf, refused
                reached.add(nxt)
                heapq.heappush(heap, (ng + hn, hn, next(seq), ng, (nxt, d, rec)))
        return None, math.inf, refused

    def remaining_cost(self, limit: float) -> tuple[dict[State, float], float]:
        """Cheapest cost from states (sources as (node, None)) to a goal, ignoring the no-revisit rule.

        Backward Dijkstra over states, stopped once costs reach `limit`. Returns (exact costs of the states
        settled, floor): every other state costs at least floor (inf if it cannot reach a goal at all).
        Both are lower bounds on any real continuation, so together they form an admissible heuristic.
        """
        dist: dict[State, float] = {}
        rest: dict[State, float] = {}
        heap: list = []
        seq = count()
        for t in sorted(self.goals):
            for d in DIRECTIONS:
                dist[(t, d)] = 0.0
                heapq.heappush(heap, (0.0, next(seq), (t, d)))
        while heap:
            r, _seq, (v, d) = heapq.heappop(heap)
            if (v, d) in rest:
                continue
            if r >= limit:
                return rest, r
            rest[(v, d)] = r
            if d is None:
                continue  # a source: nothing leads into it
            u = (v[0] - d[0], v[1] - d[1])
            if u in self.goals or not self._can_enter(u, v):
                continue  # a path stops at the first goal, so it never leaves one
            if u in self.tree:
                nr = r + self._step(u, None, d, v)
                if self.tree[u] < 3 and nr < dist.get((u, None), math.inf):  # a source, never entered
                    dist[(u, None)] = nr
                    heapq.heappush(heap, (nr, next(seq), (u, None)))
                continue
            i0, j0, i1, j1 = self.bbox
            if not (i0 <= u[0] <= i1 and j0 <= u[1] <= j1):
                continue
            for d_in in DIRECTIONS:
                if d_in == (-d[0], -d[1]):
                    continue
                nr = r + self._step(u, d_in, d, v)
                if nr < dist.get((u, d_in), math.inf):
                    dist[(u, d_in)] = nr
                    heapq.heappush(heap, (nr, next(seq), (u, d_in)))
        return rest, math.inf


def _on_chain(rec, n: Node) -> bool:
    while rec is not None:
        if rec[0] == n:
            return True
        rec = rec[2]
    return False
