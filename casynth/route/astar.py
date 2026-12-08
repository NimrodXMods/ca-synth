"""A* Steiner routing of one net on the lattice.

CA electrical model: a wire pixel with wire on all four sides is a crossing, so a node offers two resources,
"h" (straight horizontal pass) and "v" (straight vertical pass). A turn, a branch (T) or a terminal at a node
uses both ("hv"). A net therefore never has degree 4 at one of its own nodes: that would cross itself.
"""

import heapq
from collections.abc import Callable, Iterable
from itertools import count

from casynth.common.layout import Edge, Node
from casynth.route.lattice import Lattice

Direction = tuple[int, int]
DIRECTIONS: tuple[Direction, ...] = ((1, 0), (-1, 0), (0, 1), (0, -1))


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
    The new branch never enters a node of the tree or of itself, so no node ever reaches degree 4.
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
    """Cheapest-first path from a tree node of degree < 3 to any goal, avoiding all other tree nodes.

    State (node, incoming direction). A node is charged when the path leaves it (both directions known):
    the source is charged "hv" (it becomes a terminal end or a T), the goal "hv" on arrival.
    Heap entries carry an immutable parent chain (node, direction, parent) so a path is checked
    against exactly the nodes it has visited.
    """
    i0, j0, i1, j1 = bbox
    goal_list = sorted(goals)

    def h(n: Node) -> int:
        return min(abs(n[0] - g[0]) + abs(n[1] - g[1]) for g in goal_list)

    seq = count()
    heap: list = []
    best: dict[tuple[Node, Direction | None], float] = {}
    for s in sorted(tree):
        if tree[s] >= 3:
            continue
        g = cost(s, "hv")
        if g == float("inf"):
            continue
        best[(s, None)] = g
        hs = h(s)
        heapq.heappush(heap, (g + hs, hs, next(seq), g, (s, None, None)))
    reached: set[Node] = set()  # nodes some pushed path has entered

    while heap:
        _f, _h, _seq, g, rec = heapq.heappop(heap)
        node, d_in, _parent = rec
        if best.get((node, d_in), float("inf")) < g:
            continue
        if node in goals:
            path = []
            while rec is not None:
                path.append(rec[0])
                rec = rec[2]
            return path[::-1]
        for d in DIRECTIONS:
            if d_in is not None and d == (-d_in[0], -d_in[1]):
                continue
            nxt = (node[0] + d[0], node[1] + d[1])
            if not (i0 <= nxt[0] <= i1 and j0 <= nxt[1] <= j1):
                continue
            if nxt in tree or not lat.edge_ok(node, nxt, net):
                continue
            if nxt in reached and _on_chain(rec, nxt):
                continue
            step = 0.0 if d_in is None else cost(node, _pass_resource(d_in, d)) + (bend_cost if d != d_in else 0.0)
            if nxt in goals:
                step += cost(nxt, "hv")
            ng = g + step
            if ng == float("inf") or ng >= best.get((nxt, d), float("inf")):
                continue
            best[(nxt, d)] = ng
            reached.add(nxt)
            hn = h(nxt)
            heapq.heappush(heap, (ng + hn, hn, next(seq), ng, (nxt, d, rec)))
    return None


def _on_chain(rec, n: Node) -> bool:
    while rec is not None:
        if rec[0] == n:
            return True
        rec = rec[2]
    return False
