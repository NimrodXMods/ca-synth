"""PathFinder negotiated-congestion routing of every net on the lattice, with crossings.

Each node offers two resources, "h" and "v", capacity 1 each (see astar). Two nets holding "h" and "v" of one
node form a legal crossing; any other sharing is overuse. Nets may overuse while they negotiate: the present
factor (growing every iteration) and the history cost (growing on resources that stay overused) push them
apart until nothing is overused.
"""

from collections.abc import Callable
from dataclasses import dataclass

from casynth.common.layout import Node, RoutedNet
from casynth.route.astar import resources_used, route_net
from casynth.route.lattice import Lattice

OTHER = {"h": "v", "v": "h"}


@dataclass
class RouteParams:
    max_iters: int = 60
    pres_fac0: float = 0.5  # present-congestion factor of the first iteration
    pres_mult: float = 1.5  # present factor growth per iteration
    hist_fac: float = 1.0  # history added per unit of overuse left after an iteration
    bend_cost: float = 0.5
    cross_cost: float = 8.0  # added for crossing a net that holds the other resource of a node
    bbox_margin: int = 4  # search box = terminal groups' bounding box grown by this, per net
    band_bias: float = 0.5  # north-in / south-out preference, see _band_factor
    # End an attempt after this many rounds without a new best score; None = never (opt-in; the user chose this
    # default, 2026-12-08). Measured stalls: adder4bit stalls 40 rounds at score 2 and then converges; registerfile
    # max 6; npu1 attempt 1 max 16 and fails; so no patience below 41 is safe. The stop rule is the trigger for the
    # clean-up pass planned in TODO.md ("Next plan, routing robustness").
    patience: int | None = None


class RoutingFailed(Exception):
    def __init__(self, overused: list[Node]):
        self.overused = sorted(set(overused))
        super().__init__(f"routing did not converge; {len(self.overused)} overused node(s): {self.overused[:10]}")


def route_all(lat: Lattice, params: RouteParams,
              on_round: Callable[[int, int], None] | None = None) -> dict[int, RoutedNet]:
    """Route every net of `lat.terminals`.

    `on_round(round_index, score)` is called after every round; score = overused (node, resource) keys + unrouted nets.

    Raises RoutingFailed if, after params.max_iters iterations, a resource is still overused or a net still has no
    route, or earlier if params.patience rounds pass without the score reaching a new best (its terminals are then
    reported as overused nodes).
    """
    return _Negotiation(lat, params, on_round).run()


class _Negotiation:
    def __init__(self, lat: Lattice, params: RouteParams, on_round: Callable[[int, int], None] | None = None):
        self.lat, self.p, self.on_round = lat, params, on_round
        self.nets = sorted(lat.terminals)
        self.terms = {net: list(dict.fromkeys(lat.terminals[net])) for net in self.nets}
        # every node of the net's terminal groups (primaries + their copies), for the search box
        self.group_nodes = {net: ts + [c for t in ts for c in lat.copies.get(t, ())] for net, ts in self.terms.items()}
        self.occ: dict[tuple[Node, str], int] = {}  # (node, resource) -> number of nets holding it
        self.hist: dict[tuple[Node, str], float] = {}  # (node, resource) -> history factor, default 1
        self.used: dict[int, dict[Node, str]] = {}  # net -> resources it holds per node
        self.edges: dict[int, set] = {}
        self.margin = {net: params.bbox_margin for net in self.nets}
        self.pres_fac = params.pres_fac0

    def run(self) -> dict[int, RoutedNet]:
        todo = unrouted = self.nets
        overused: list[tuple[Node, str]] = []
        best, best_round = None, 0
        for rnd in range(self.p.max_iters):
            unrouted = [net for net in todo if not self._reroute(net)]
            overused = sorted(k for k, n in self.occ.items() if n > 1)
            score = len(overused) + len(unrouted)
            if self.on_round:
                self.on_round(rnd, score)
            if not overused and not unrouted:
                return {net: RoutedNet(net, self.edges[net]) for net in self.nets}
            if best is None or score < best:
                best, best_round = score, rnd
            elif self.p.patience is not None and rnd - best_round >= self.p.patience:
                break
            over_set = set(overused)
            todo = sorted(set(unrouted) | {net for net, use in self.used.items()
                                           if any((n, r) in over_set for n, res in use.items() for r in res)})
            for key in overused:
                self.hist[key] = self.hist.get(key, 1.0) + self.p.hist_fac * (self.occ[key] - 1)
            self.pres_fac *= self.p.pres_mult
            for net in todo:
                self.margin[net] += 2
        nodes = [n for n, _r in overused] + [t for net in unrouted for t in self.terms[net]]
        raise RoutingFailed(nodes)

    def _reroute(self, net: int) -> bool:
        """Rip up `net` and route it against the others' current occupancy; False if it found no route."""
        for n, res in self.used.pop(net, {}).items():
            for r in res:
                self.occ[(n, r)] -= 1
                if not self.occ[(n, r)]:
                    del self.occ[(n, r)]
        self.edges.pop(net, None)
        edges = route_net(self.lat, net, self._cost_fn(net), self._bbox(net), self.p.bend_cost)
        if edges is None:
            return False
        self.edges[net] = edges
        # a used copy is an edge end (degree 1, or a turn at a tile corner), so it is "hv" without being listed
        self.used[net] = resources_used(edges, self.terms[net])
        for n, res in self.used[net].items():
            for r in res:
                self.occ[(n, r)] = self.occ.get((n, r), 0) + 1
        return True

    def _bbox(self, net: int) -> tuple[int, int, int, int]:
        """The bounding box of every node of the net's terminal groups, grown by the net's margin, clipped."""
        ts, m = self.group_nodes[net], self.margin[net]
        return (max(0, min(t[0] for t in ts) - m), max(0, min(t[1] for t in ts) - m),
                min(self.lat.ni - 1, max(t[0] for t in ts) + m), min(self.lat.nj - 1, max(t[1] for t in ts) + m))

    def _cost_fn(self, net: int):
        """Charge of using a resource set at a node, for `net` (ripped up, so occ counts only other nets).

        hist * (1 + pres_fac * over) per resource used, plus cross_cost for a straight pass over a node whose
        other resource another net holds; the whole charge is scaled by the band factor. No bend term:
        route_net adds bend_cost itself.
        """
        occ, hist, pres_fac, cross_cost = self.occ, self.hist, self.pres_fac, self.p.cross_cost
        band_factor = _band_factor(self.lat.io_kind(net), self.p.band_bias)
        band = self.lat.band

        def cost(node: Node, resource: str) -> float:
            c = 1.0
            for r in resource:
                c *= hist.get((node, r), 1.0) * (1.0 + pres_fac * occ.get((node, r), 0))
            if len(resource) == 1 and occ.get((node, OTHER[resource]), 0):
                c += cross_cost
            return c * band_factor.get(band(node), 1.0)

        return cost


def _band_factor(kind: str | None, bias: float) -> dict[str | None, float]:
    """Cost scale per band: circuit inputs prefer the north band, circuit outputs the south band."""
    if kind == "in":
        return {"north": 1.0 - bias, "south": 1.0 + bias}
    if kind == "out":
        return {"north": 1.0 + bias, "south": 1.0 - bias}
    return {}
