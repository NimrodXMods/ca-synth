"""PathFinder negotiated-congestion routing of every net on the lattice, with crossings.

Each node offers two resources, "h" and "v", capacity 1 each (see astar). Two nets holding "h" and "v" of one
node form a legal crossing; any other sharing is overuse. Nets may overuse while they negotiate: the present
factor (growing every iteration) and the history cost (growing on resources that stay overused) push them
apart until nothing is overused. When negotiation stalls, a clean-up pass (_Negotiation._cleanup) tries to
reach a legal routing directly, and keeps it only if it does.
"""

import math
import time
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
    # max 6; npu1 attempt 1 max 16 and fails; so no patience below 41 is safe (measured without the clean-up pass).
    # The clean-up pass below counts stalls the same way.
    patience: int | None = None
    # Clean-up pass (spec 2026-12-08-routing-robustness, section 1): tried when the stall (rounds since the last new
    # best score, as for patience) reaches cleanup_after and each further multiple of it, and once on the last state
    # before RoutingFailed. None = never (the router before the clean-up, bit for bit).
    cleanup_after: int | None = 8
    cleanup_orders: int = 4  # Step B orderings, each with another failed net first
    cleanup_neighbours: int = 4  # Step C: nets added from around the overused nodes
    cleanup_budget: int = 200  # route_net calls per clean-up attempt (every reroute and blocker probe, failed ones too)


class RoutingFailed(Exception):
    def __init__(self, overused: list[Node]):
        self.overused = sorted(set(overused))
        super().__init__(f"routing did not converge; {len(self.overused)} overused node(s): {self.overused[:10]}")


def route_all(lat: Lattice, params: RouteParams,
              on_round: Callable[[int, int], None] | None = None,
              on_cleanup: Callable[[int, bool, int, float], None] | None = None) -> dict[int, RoutedNet]:
    """Route every net of `lat.terminals`.

    `on_round(round_index, score)` is called after every round; score = overused (node, resource) keys + unrouted nets.
    `on_cleanup(round_index, succeeded, reroutes, seconds)` is called after every clean-up attempt (see
    _Negotiation._cleanup); reroutes = route_net calls it made. A successful clean-up ends the routing.

    Raises RoutingFailed if, after params.max_iters iterations, a resource is still overused or a net still has no
    route, or earlier if params.patience rounds pass without the score reaching a new best (its terminals are then
    reported as overused nodes).
    """
    return _Negotiation(lat, params, on_round, on_cleanup).run()


class _Negotiation:
    def __init__(self, lat: Lattice, params: RouteParams, on_round: Callable[[int, int], None] | None = None,
                 on_cleanup: Callable[[int, bool, int, float], None] | None = None):
        self.lat, self.p, self.on_round, self.on_cleanup = lat, params, on_round, on_cleanup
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
        self.cleanup_reroutes = 0  # route_net calls of the last clean-up attempt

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
            stall = rnd - best_round
            stop = self.p.patience is not None and stall > 0 and stall >= self.p.patience
            every = self.p.cleanup_after
            if every is not None and ((stall and stall % every == 0) or stop or rnd == self.p.max_iters - 1):
                t0 = time.monotonic()
                ok = self._cleanup()
                if self.on_cleanup:
                    self.on_cleanup(rnd, ok, self.cleanup_reroutes, time.monotonic() - t0)
                if ok:
                    return {net: RoutedNet(net, self.edges[net]) for net in self.nets}
            if stop:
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

    def _rip_up(self, net: int) -> None:
        for n, res in self.used.pop(net, {}).items():
            for r in res:
                self.occ[(n, r)] -= 1
                if not self.occ[(n, r)]:
                    del self.occ[(n, r)]
        self.edges.pop(net, None)

    def _reroute(self, net: int, hard: bool = False) -> bool:
        """Rip up `net` and route it against the others' current occupancy; False if it found no route.

        `hard`: another net's (node, resource) is forbidden instead of negotiated (see _cost_fn).
        """
        self._rip_up(net)
        edges = route_net(self.lat, net, self._cost_fn(net, hard), self._bbox(net), self.p.bend_cost)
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

    def _cost_fn(self, net: int, hard: bool = False):
        """Charge of using a resource set at a node, for `net` (ripped up, so occ counts only other nets).

        hist * (1 + pres_fac * over) per resource used, plus cross_cost for a straight pass over a node whose
        other resource another net holds; the whole charge is scaled by the band factor. No bend term:
        route_net adds bend_cost itself. `hard`: a resource another net holds costs math.inf (a straight pass
        over the other resource stays legal and keeps cross_cost).
        """
        occ, hist, pres_fac, cross_cost = self.occ, self.hist, self.pres_fac, self.p.cross_cost
        band_factor = _band_factor(self.lat.io_kind(net), self.p.band_bias)
        band = self.lat.band
        inf = math.inf

        def cost(node: Node, resource: str) -> float:
            c = 1.0
            for r in resource:
                o = occ.get((node, r), 0)
                if hard and o:
                    return inf
                c *= hist.get((node, r), 1.0) * (1.0 + pres_fac * o)
            if len(resource) == 1 and occ.get((node, OTHER[resource]), 0):
                c += cross_cost
            return c * band_factor.get(band(node), 1.0)

        return cost

    # --- clean-up pass (spec 2026-12-08-routing-robustness, section 1) ---

    def _unrouted(self) -> list[int]:
        return [net for net in self.nets if net not in self.edges]

    def _overused(self) -> list[tuple[Node, str]]:
        return sorted(k for k, n in self.occ.items() if n > 1)

    def _holders(self) -> dict[tuple[Node, str], list[int]]:
        """(node, resource) -> nets holding it, in net order."""
        out: dict[tuple[Node, str], list[int]] = {}
        for net in self.nets:
            for n, res in self.used.get(net, {}).items():
                for r in res:
                    out.setdefault((n, r), []).append(net)
        return out

    def _cleanup_set(self) -> list[int]:
        """Step A's nets: those holding an overused resource, and the unrouted ones, sorted."""
        over = set(self._overused())
        held = {net for net, use in self.used.items() if any((n, r) in over for n, res in use.items() for r in res)}
        return sorted(held | set(self._unrouted()))

    def _cleanup(self) -> bool:
        """Try to reach a legal routing from the current state; keep it and return True, or restore and return False.

        Transactional (spec section 1): snapshot occ, hist, used and edges; then
          A. rip up the clean-up set (_cleanup_set) and reroute it in net order with the hard cost (another net's
             resource forbidden);
          B. while nets fail: add their blockers (nets holding resources on the failed net's route under the normal
             negotiated cost, found by a probe route that is not kept), rip up the whole set and reroute it with the
             previous try's failed nets first (rotated by the try index) and the rest in net order; up to
             cleanup_orders tries;
          C. if that fails, restore the snapshot and repeat A and B once from it, on the set enlarged by the blockers
             A and B gathered and the cleanup_neighbours nets with the most routed nodes in the bounding box of the
             overused nodes (and unrouted nets' terminals), grown by bbox_margin (ties: lower net id first); skipped
             if that adds no net.
        Success = no overused resource and every net routed. At most cleanup_budget route_net calls (reroutes and
        probes, failed ones included; the count is left in self.cleanup_reroutes). pres_fac, history and margins
        are never changed; no randomness, so the result is deterministic.
        """
        self.cleanup_reroutes = 0
        snap = (dict(self.occ), dict(self.hist), dict(self.used), dict(self.edges))
        region = self._region()
        nets = self._cleanup_set()
        try:
            ok, group = self._cleanup_round(nets)
            if ok:
                return True
            self._restore(snap)  # Step C starts from the state before the clean-up, not from Step B's leftovers
            enlarged = sorted(group | set(self._neighbours(region, snap[2], group)))
            if len(enlarged) > len(nets) and self._cleanup_round(enlarged)[0]:
                return True
        except _BudgetSpent:
            pass
        self._restore(snap)
        return False

    def _restore(self, snap) -> None:
        """Put back a snapshot (fresh copies, so it can be restored again; the values are never mutated)."""
        occ, hist, used, edges = snap
        self.occ, self.hist, self.used, self.edges = dict(occ), dict(hist), dict(used), dict(edges)

    def _cleanup_round(self, nets: list[int]) -> tuple[bool, set[int]]:
        """Steps A and B on `nets`, which start from a state where every overused resource and unrouted net is in
        `nets`. Returns (legal?, the set rerouted: `nets` plus the blockers that joined)."""
        failed = self._hard_reroute(nets)
        group = set(nets)
        if self._legal():
            return True, group
        tried: set[tuple[int, ...]] = {tuple(nets)}
        for k in range(self.p.cleanup_orders):
            if not failed:
                # every net of the round's set was rerouted with the hard cost and the rest was untouched from a
                # start whose conflicts all lie in `nets`, so all routed means legal; kept as a guard
                return False, group
            for net in failed:
                group |= self._blockers(net)
            rot = k % len(failed)
            front = failed[rot:] + failed[:rot]
            order = front + sorted(group - set(front))
            if tuple(order) in tried:
                continue
            tried.add(tuple(order))
            failed = self._hard_reroute(order)
            if self._legal():
                return True, group
        return False, group

    def _hard_reroute(self, order: list[int]) -> list[int]:
        """Rip up every net of `order`, then route them in that order with the hard cost; the nets that failed."""
        for net in order:
            self._rip_up(net)
        failed = []
        for net in order:
            self._spend()
            if not self._reroute(net, hard=True):
                failed.append(net)
        return failed

    def _blockers(self, net: int) -> set[int]:
        """Nets holding a resource on `net`'s route under the normal negotiated cost (a probe, not kept)."""
        self._spend()
        edges = route_net(self.lat, net, self._cost_fn(net), self._bbox(net), self.p.bend_cost)
        if edges is None:
            return set()
        holders = self._holders()
        return {h for n, res in resources_used(edges, self.terms[net]).items() for r in res
                for h in holders.get((n, r), ()) if h != net}

    def _region(self) -> tuple[int, int, int, int] | None:
        """Bounding box of the overused nodes and unrouted nets' terminals, grown by bbox_margin; None if empty."""
        pts = [n for n, _r in self._overused()] + [t for net in self._unrouted() for t in self.terms[net]]
        if not pts:
            return None
        m = self.p.bbox_margin
        return (min(p[0] for p in pts) - m, min(p[1] for p in pts) - m,
                max(p[0] for p in pts) + m, max(p[1] for p in pts) + m)

    def _neighbours(self, region, used: dict[int, dict[Node, str]], exclude: set[int]) -> list[int]:
        """Step C: the cleanup_neighbours nets outside `exclude` with the most routed nodes (as in `used`) in
        `region`; ties by lower net id; nets with none are not taken."""
        if region is None:
            return []
        i0, j0, i1, j1 = region
        counts = []
        for net in self.nets:
            if net in exclude:
                continue
            c = sum(1 for n in used.get(net, {}) if i0 <= n[0] <= i1 and j0 <= n[1] <= j1)
            if c:
                counts.append((-c, net))
        return [net for _c, net in sorted(counts)[:self.p.cleanup_neighbours]]

    def _legal(self) -> bool:
        return len(self.edges) == len(self.nets) and not any(n > 1 for n in self.occ.values())

    def _spend(self) -> None:
        if self.cleanup_reroutes >= self.p.cleanup_budget:
            raise _BudgetSpent
        self.cleanup_reroutes += 1


class _BudgetSpent(Exception):
    """The clean-up attempt used its cleanup_budget route_net calls."""


def _band_factor(kind: str | None, bias: float) -> dict[str | None, float]:
    """Cost scale per band: circuit inputs prefer the north band, circuit outputs the south band."""
    if kind == "in":
        return {"north": 1.0 - bias, "south": 1.0 + bias}
    if kind == "out":
        return {"north": 1.0 + bias, "south": 1.0 - bias}
    return {}
