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
from casynth.route.lattice import Lattice, LatticeFlags

Direction = tuple[int, int]
# This order makes d ^ 1 the reverse of direction index d, and d < 2 the horizontal ones ("h" passes).
DIRECTIONS: tuple[Direction, ...] = ((1, 0), (-1, 0), (0, 1), (0, -1))
NONE = 4  # direction index of a source state (no incoming direction)
# The search runs on node indices k = i * nj + j (see LatticeFlags) and states k * 5 + direction index.
FALLBACK_PUSH_CAP = 200_000  # partial paths the fallback search may push in one step


def _edge(u: Node, v: Node) -> Edge:
    return (u, v) if u < v else (v, u)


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
    """Route `net` as a tree grown from its first terminal group; None if a group is unreachable.

    Each terminal t of `lat.terminals[net]` is a group: t plus its copies `lat.copies[t]` (a pin's access points,
    connected inside the tile). All nodes of the first group start as tree nodes; reaching any node of a group
    satisfies it, and all its nodes join the tree as sources for later branches (a net may pass through a tile
    by its pin copies). With no copies every group is a single node.

    `cost(node, resource)` prices using "h", "v" or "hv" at a node (math.inf = forbidden). It must be pure for
    the duration of the call (the same value for the same arguments): each (node, resource) is asked at most once
    and the answer reused (_CostMemo), across every Steiner step and both passes of a step.
    `bbox` = (i0, j0, i1, j1), inclusive: the search never leaves it.
    Each step joins the nearest remaining group with a multi-source A* from every tree node of degree < 3.
    The new branch never enters a node of the tree or of itself, so no node ever reaches degree 4
    (see _search for the fallback that keeps this rule from hiding legal routes).
    """
    terminals = list(dict.fromkeys(lat.terminals.get(net, ())))
    if len(terminals) < 2:
        return set()
    if not all(lat.in_bounds(t) for t in terminals):
        return None  # no edge leaves or enters a node outside the lattice, so that terminal never joins the tree
    flags = lat.flags()
    nj, node = flags.nj, flags.node
    copies = lat.copies
    groups = [(t,) + copies.get(t, ()) for t in terminals]
    groups = [tuple(i * nj + j for i, j in g) for g in groups]
    memo = _CostMemo(cost, flags)
    degree = dict.fromkeys(groups[0], 0)
    edges: set[Edge] = set()
    remaining = {k for g in groups[1:] for k in g}
    group_of = {k: g for g in groups[1:] if len(g) > 1 for k in g}  # only groups with copies
    while remaining:
        path = _search(flags, net, memo, bbox, bend_cost, degree, remaining)
        if path is None:
            return None
        for a, b in zip(path, path[1:]):
            edges.add(_edge(node[a], node[b]))
            degree[a] = degree.get(a, 0) + 1
            degree[b] = degree.get(b, 0) + 1
        end = path[-1]
        for k in group_of.get(end, (end,)):
            remaining.discard(k)
            degree.setdefault(k, 0)
    return edges


class _CostMemo:
    """`cost` asked lazily, at most once per (node index k, resource): one list per resource, None = not asked yet.

    The hot loops read the lists h, v, hv directly; get(k, r) is the plain lookup.
    """

    def __init__(self, cost: Callable[[Node, str], float], flags: LatticeFlags):
        self.cost, self.node = cost, flags.node
        n = len(flags.node)
        self.h: list = [None] * n
        self.v: list = [None] * n
        self.hv: list = [None] * n
        self.lists = {"h": self.h, "v": self.v, "hv": self.hv}

    def get(self, k: int, resource: str) -> float:
        memo = self.lists[resource]
        c = memo[k]
        if c is None:
            c = memo[k] = self.cost(self.node[k], resource)
        return c


def _neighbours(flags: LatticeFlags, k: int) -> list[tuple[int, int]]:
    """(direction index, neighbour index) of every in-bounds neighbour of node k, in DIRECTIONS order.

    Used by tests only; forward inlines it.
    """
    nj = flags.nj
    i, j = divmod(k, nj)
    out = []
    if i + 1 < flags.ni:
        out.append((0, k + nj))
    if i > 0:
        out.append((1, k - nj))
    if j + 1 < nj:
        out.append((2, k + 1))
    if j > 0:
        out.append((3, k - 1))
    return out


def _step_allowed(flags: LatticeFlags, ku: int, kv: int, net: int) -> bool:
    """Lattice.edge_ok(u, v, net) for neighbouring in-bounds nodes ku, kv.

    The edge rule lives in three places: Lattice.edge_ok, this function and the inline checks in
    _StepSearch.forward; change all three together.
    """
    if flags.blocked[ku] or flags.blocked[kv]:
        return False
    tu, tv = flags.tile[ku], flags.tile[kv]
    ru, rv = flags.reserved[ku], flags.reserved[kv]
    if tu and (tv or ru != net):
        return False  # leave a tile only from a pin node, outward, for its own net
    if tv and (tu or rv != net):
        return False
    return (ru == -1 or ru == net) and (rv == -1 or rv == net)


def _search(flags: LatticeFlags, net: int, memo: _CostMemo, bbox: tuple[int, int, int, int],
            bend_cost: float, tree: dict[int, int], goals: set[int]) -> list[int] | None:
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
    ss = _StepSearch(flags, net, memo, bbox, bend_cost, tree, goals)
    nj = flags.nj
    goal_list = sorted(goals)  # k = i * nj + j is monotone in (i, j): the same order as sorting the node tuples
    gi = [g // nj for g in goal_list]
    gj = [g % nj for g in goal_list]

    if len(goal_list) == 1:
        a, b = gi[0], gj[0]

        def manhattan(i: int, j: int, _state: int) -> int:
            return abs(i - a) + abs(j - b)
    else:
        pairs = list(zip(gi, gj))

        def manhattan(i: int, j: int, _state: int) -> int:
            return min([abs(i - a) + abs(j - b) for a, b in pairs])

    path, found, refused = ss.forward(manhattan, math.inf, dominance=True)
    if refused:
        rest, floor = ss.remaining_cost(found)
        # only strictly cheaper routes are of interest; the margin keeps float ties out of the search
        bound = found - 1e-9 * max(1.0, found) if found < math.inf else math.inf
        alt, _cost, _ = ss.forward(lambda i, j, s: rest.get(s, floor), bound, dominance=False)
        if alt is not None:
            path = alt
    return path


class _StepSearch:
    """One Steiner step: moves, charges and searches from the current tree to the remaining terminals.

    A node is charged when the path leaves it (both directions known): the source "hv" up front (it becomes
    a terminal end or a T), an intermediate node "h"/"v" straight or "hv" + bend_cost on a turn, and the goal
    "hv" on arrival. A path never enters a tree node and stops at the first goal it reaches.
    Nodes are indices k into `flags`; a state is k * 5 + the direction index it was entered in (NONE at a source).
    Charges come from `memo`, shared by every step of the net.
    """

    def __init__(self, flags: LatticeFlags, net: int, memo: _CostMemo,
                 bbox: tuple[int, int, int, int], bend_cost: float, tree: dict[int, int], goals: set[int]):
        self.flags, self.net, self.memo, self.bbox = flags, net, memo, bbox
        self.bend_cost, self.tree, self.goals = bend_cost, tree, goals

    def _box(self) -> tuple[int, int, int, int]:
        """The bbox clipped to the lattice: a node is in it iff it is in both."""
        i0, j0, i1, j1 = self.bbox
        return max(i0, 0), max(j0, 0), min(i1, self.flags.ni - 1), min(j1, self.flags.nj - 1)

    def forward(self, heur: Callable[[int, int, int], float], bound: float,
                dominance: bool) -> tuple[list[int] | None, float, bool]:
        """Best-first search; returns (path or None, its cost, whether a step into its own path was refused).

        `heur(i, j, state)` estimates the rest from a state at node (i, j).
        Heap entries carry an immutable parent chain (node, direction, parent), so a path is checked
        against exactly the nodes it has visited. Paths whose g + heur reaches `bound` are dropped.
        With `dominance`, only the cheapest path per state is kept. Without it, every simple path is kept
        (a branch-and-bound tree search), up to FALLBACK_PUSH_CAP pushes; past that it returns None.
        The moves inline _neighbours, _step_allowed, the charges of the class docstring and the memo lookups.
        """
        flags = self.flags
        node, blocked, tile, reserved = flags.node, flags.blocked, flags.tile, flags.reserved
        nj = flags.nj
        net, bend_cost, tree, goals = self.net, self.bend_cost, self.tree, self.goals
        memo = self.memo
        cost, mh, mv, mhv = memo.cost, memo.h, memo.v, memo.hv
        bi0, bj0, bi1, bj1 = self._box()
        steps = tuple((d, di, dj, di * nj + dj) for d, (di, dj) in enumerate(DIRECTIONS))
        push_cap = FALLBACK_PUSH_CAP
        inf = math.inf
        heappush, heappop = heapq.heappush, heapq.heappop
        seq = count()
        heap: list = []
        best: dict[int, float] = {}
        refused = False
        expanded: set[int] = set()  # nodes some popped path has expanded: every node on a chain is one
        pushes = 0
        for s in sorted(tree):  # k is monotone in (i, j): the same order as sorting the node tuples
            if tree[s] >= 3:
                continue
            g = memo.get(s, "hv")
            f = g + heur(*node[s], s * 5 + NONE)
            if f >= bound:
                continue
            best[s * 5 + NONE] = g
            heappush(heap, (f, f - g, next(seq), g, (s, NONE, None)))

        while heap:
            _f, _h, _seq, g, rec = heappop(heap)
            k, d_in, _parent = rec
            if dominance and best.get(k * 5 + d_in, inf) < g:
                continue
            if k in goals:
                path = []
                while rec is not None:
                    path.append(rec[0])
                    rec = rec[2]
                return path[::-1], g, refused
            expanded.add(k)
            # Edge rule, one of three copies (with Lattice.edge_ok and _step_allowed; change all together).
            # edge_ok refuses every step out of a blocked node, another net's node, or a tile node other than
            # this net's pin
            ru = reserved[k]
            if blocked[k] or (ru != -1 and ru != net) or (tile[k] and ru != net):
                continue
            tu = tile[k]
            u = node[k]
            ui, uj = u
            back = d_in ^ 1 if d_in != NONE else -1
            straight = "h" if d_in < 2 else "v"
            m_straight = mh if d_in < 2 else mv
            for d, di, dj, dk in steps:
                if d == back:
                    continue
                vi, vj = ui + di, uj + dj
                if not (bi0 <= vi <= bi1 and bj0 <= vj <= bj1):
                    continue
                nxt = k + dk
                if nxt in tree or blocked[nxt]:
                    continue
                rv = reserved[nxt]
                if (rv != -1 and rv != net) or (tile[nxt] and (tu or rv != net)):
                    continue
                c = 0.0
                if d_in != NONE:
                    if d == d_in:
                        c = m_straight[k]
                        if c is None:
                            c = m_straight[k] = cost(u, straight)
                        c = c + 0.0
                    else:
                        c = mhv[k]
                        if c is None:
                            c = mhv[k] = cost(u, "hv")
                        c = c + bend_cost
                if nxt in goals:
                    cg = mhv[nxt]
                    if cg is None:
                        cg = mhv[nxt] = cost(node[nxt], "hv")
                    c += cg
                ng = g + c
                if ng == inf:
                    continue
                if nxt in expanded and _on_chain(rec, nxt):
                    refused = True
                    continue
                st = nxt * 5 + d
                hn = heur(vi, vj, st)
                if ng + hn >= bound:
                    continue
                if dominance:
                    if ng >= best.get(st, inf):
                        continue
                    best[st] = ng
                else:
                    pushes += 1
                    if pushes > push_cap:
                        return None, inf, refused
                heappush(heap, (ng + hn, hn, next(seq), ng, (nxt, d, rec)))
        return None, inf, refused

    def remaining_cost(self, limit: float) -> tuple[dict[int, float], float]:
        """Cheapest cost from states (sources as k * 5 + NONE) to a goal, ignoring the no-revisit rule.

        Backward Dijkstra over states, stopped once costs reach `limit`. Returns (exact costs of the states
        settled, floor): every other state costs at least floor (inf if it cannot reach a goal at all).
        Both are lower bounds on any real continuation, so together they form an admissible heuristic.
        """
        flags = self.flags
        node = flags.node
        nj = flags.nj
        net, bend_cost, tree, goals = self.net, self.bend_cost, self.tree, self.goals
        mget = self.memo.get
        bi0, bj0, bi1, bj1 = self._box()
        inf = math.inf
        heappush, heappop = heapq.heappush, heapq.heappop
        dist: dict[int, float] = {}
        rest: dict[int, float] = {}
        heap: list = []
        seq = count()
        for t in sorted(goals):  # (i, j) order, as k is monotone in (i, j)
            for d in range(4):
                dist[t * 5 + d] = 0.0
                heappush(heap, (0.0, next(seq), t * 5 + d))
        while heap:
            r, _seq, st = heappop(heap)
            if st in rest:
                continue
            if r >= limit:
                return rest, r
            rest[st] = r
            v, d = divmod(st, 5)
            if d == NONE:
                continue  # a source: nothing leads into it
            vi, vj = node[v]
            di, dj = DIRECTIONS[d]
            ui, uj = vi - di, vj - dj
            if not (0 <= ui < flags.ni and 0 <= uj < nj):
                continue  # outside the lattice: no edge
            u = ui * nj + uj
            if u in goals:
                continue  # a path stops at the first goal, so it never leaves one
            # the step u -> v must be legal (as in forward: v in the box, not a tree node, edge_ok)
            if not (bi0 <= vi <= bi1 and bj0 <= vj <= bj1) or v in tree or not _step_allowed(flags, u, v, net):
                continue
            v_goal = v in goals
            if u in tree:
                c = 0.0
                if v_goal:
                    c += mget(v, "hv")
                nr = r + c
                if tree[u] < 3 and nr < dist.get(u * 5 + NONE, inf):  # a source, never entered
                    dist[u * 5 + NONE] = nr
                    heappush(heap, (nr, next(seq), u * 5 + NONE))
                continue
            if not (bi0 <= ui <= bi1 and bj0 <= uj <= bj1):
                continue
            for d_in in range(4):
                if d_in == d ^ 1:
                    continue
                if d == d_in:
                    c = mget(u, "h" if d_in < 2 else "v") + 0.0
                else:
                    c = mget(u, "hv") + bend_cost
                if v_goal:
                    c += mget(v, "hv")
                nr = r + c
                if nr < dist.get(u * 5 + d_in, inf):
                    dist[u * 5 + d_in] = nr
                    heappush(heap, (nr, next(seq), u * 5 + d_in))
        return rest, inf


def _on_chain(rec, k: int) -> bool:
    while rec is not None:
        if rec[0] == k:
            return True
        rec = rec[2]
    return False
