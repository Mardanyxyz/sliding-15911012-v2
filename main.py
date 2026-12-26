"""Exact 15-puzzle solver: two readings of additive 5-5-5 pattern tables.

The bound is the maximum of two additive (disjoint) pattern-database
readings of the same three precomputed tables: one on the board as given,
one on its transpose (the mirror partition, served by the same tables).
Each table stores, for a group of five tiles plus the blank, half the
excess of the group's exact abstract distance over its Manhattan sum,
capped at 3, packed two bits per base-16 index.  The search is exact
iterative deepening on that bound with a transposition table, expanding
two moves at a time; it only stops when the bound proves no shorter
solution exists.  Files whose boards are all near the goal are solved
with a plain Manhattan iterative-deepening search and never unpack the
tables.
"""
import base64
import lzma
import os
import sys

sys.setrecursionlimit(10000)

GROUPS = ((1, 2, 3, 5, 6), (4, 7, 8, 11, 12), (9, 10, 13, 14, 15))
MANH = [[abs(p // 4 - (t - 1) // 4) + abs(p % 4 - (t - 1) % 4) if t else 0
         for p in range(16)] for t in range(16)]
TRANS = [(p % 4) * 4 + p // 4 for p in range(16)]
NEIGHBORS = []
for _p in range(16):
    _r, _c = divmod(_p, 4)
    _ns = []
    if _r > 0:
        _ns.append(_p - 4)
    if _r < 3:
        _ns.append(_p + 4)
    if _c > 0:
        _ns.append(_p - 1)
    if _c < 3:
        _ns.append(_p + 1)
    NEIGHBORS.append(tuple(_ns))
# MOVES[blank][prev + 1]: moves of the blank that do not go straight back.
# Each move is (tile cell, packed lookup helpers for both readings).
MOVES = []
for _blank in range(16):
    _per = []
    for _prev in range(-1, 16):
        _per.append(tuple(
            (a, a * 16 + _blank, a >> 2, (a & 3) * 2,
             TRANS[a] >> 2, (TRANS[a] & 3) * 2, 4 * a, 4 * _blank)
            for a in NEIGHBORS[_blank] if a != _prev))
    MOVES.append(_per)


class Found(Exception):
    """Raised with the proven optimal length once the goal is reached."""


class TooHard(Exception):
    """Raised when the table-free search passes its node budget."""


def solve_manhattan(board, budget):
    """Exact iterative deepening on the Manhattan bound alone."""
    pos = [0] * 16
    for p, t in enumerate(board):
        pos[t] = p
    blank = pos[0]
    h0 = sum(MANH[t][pos[t]] for t in range(1, 16))
    bound = h0
    if bound == 0:
        return 0
    state = 0
    for p, t in enumerate(board):
        state |= t << (4 * p)
    nodes = [0]
    manh = MANH
    neighbors = NEIGHBORS
    while True:
        next_bound = [999]
        seen = {}
        seen_get = seen.get

        def dfs(blank, prev, g, h, state):
            nodes[0] += 1
            if nodes[0] > budget:
                raise TooHard
            if h == 0:
                raise Found(g)
            old = seen_get(state)
            if old is not None and old <= g:
                return
            seen[state] = g
            for a in neighbors[blank]:
                if a == prev:
                    continue
                t = (state >> (4 * a)) & 15
                nh = h + manh[t][blank] - manh[t][a]
                f = g + 1 + nh
                if f <= bound:
                    dfs(a, blank, g + 1, nh,
                        state - (t << (4 * a)) + (t << (4 * blank)))
                elif f < next_bound[0]:
                    next_bound[0] = f

        try:
            dfs(blank, -1, 0, h0, state)
        except Found as done:
            return done.args[0]
        bound = next_bound[0]


class Solver:
    """Two-reading pattern-table bound with two-ply iterative deepening."""

    def __init__(self, tables):
        # Slot s = reading * 3 + group.  For each reading and tile:
        # (slot, packed table, delta-table offset).
        self.data = []
        self.deltas = []
        cells = ([p for p in range(16)], TRANS)
        for reading in range(2):
            cell = cells[reading]
            tilemap = [0] * 16
            for t in range(1, 16):
                tilemap[t] = cell[t - 1] + 1
            per_tile = [None] * 16
            slot_of = [0] * 16
            shift_of = [0] * 16
            for gi, group in enumerate(GROUPS):
                for j, t2 in enumerate(group):
                    t = tilemap.index(t2)
                    slot_of[t] = reading * 3 + gi
                    shift_of[t] = 4 * (5 - j)
                    per_tile[t] = (reading * 3 + gi, tables[gi], t << 8)
            deltas = [None] * 4096
            for t in range(1, 16):
                t2 = tilemap[t]
                for b in range(16):
                    for a in NEIGHBORS[b]:
                        # Tile t slides a -> b; in this reading its image
                        # slides cell[a] -> cell[b].  The pair is the
                        # change to the group's packed index and to the
                        # group's Manhattan sum.
                        deltas[(t << 8) + a * 16 + b] = (
                            ((cell[b] - cell[a]) << shift_of[t]) >> 2,
                            MANH[t2][cell[b]] - MANH[t2][cell[a]])
            self.data.append(per_tile)
            self.deltas.append(deltas)

    def solve(self, board):
        pos = [0] * 16
        for p, t in enumerate(board):
            pos[t] = p
        blank = pos[0]
        state = 0
        for p, t in enumerate(board):
            state |= t << (4 * p)
        idx = [0] * 6
        gm = [0] * 6
        gv = [0] * 6
        totals = [0, 0]
        tables = [self.data[0][t][1] for t in (1, 4, 9)]
        for reading in range(2):
            cell = TRANS if reading else list(range(16))
            pos2 = [0] * 16
            for t in range(1, 16):
                pos2[cell[t - 1] + 1] = cell[pos[t]]
            blank2 = cell[blank]
            for gi, group in enumerate(GROUPS):
                i = 0
                m = 0
                for j, t2 in enumerate(group):
                    i |= pos2[t2] << (4 * (5 - j))
                    m += MANH[t2][pos2[t2]]
                full = i | blank2
                v = m + 2 * ((tables[gi][full >> 2] >>
                              ((full & 3) * 2)) & 3)
                s = reading * 3 + gi
                idx[s] = i >> 2
                gm[s] = m
                gv[s] = v
                totals[reading] += v
        bound = totals[0] if totals[0] > totals[1] else totals[1]
        if bound == 0:
            return 0
        data0, data1 = self.data
        dp0, dp1 = self.deltas
        moves = MOVES
        while True:
            next_bound = 999
            seen = {}
            seen_get = seen.get

            def dfs(blank, prev, g, h, state, tot0, tot1):
                nonlocal next_bound
                if h == 0:
                    raise Found(g)
                old = seen_get(state)
                if old is not None and old <= g:
                    return
                seen[state] = g
                ng = g + 1
                for a, ab, a4, ash, ta4, tash, sa, sb in \
                        moves[blank][prev + 1]:
                    t = (state >> sa) & 15
                    s0, tab0, to0 = data0[t]
                    oi0 = idx[s0]
                    og0 = gm[s0]
                    ov0 = gv[s0]
                    d0, m0 = dp0[to0 + ab]
                    ni0 = oi0 + d0
                    ngm0 = og0 + m0
                    ngv0 = ngm0 + 2 * ((tab0[ni0 | a4] >> ash) & 3)
                    ntot0 = tot0 - ov0 + ngv0
                    s1, tab1, to1 = data1[t]
                    oi1 = idx[s1]
                    og1 = gm[s1]
                    ov1 = gv[s1]
                    d1, m1 = dp1[to1 + ab]
                    ni1 = oi1 + d1
                    ngm1 = og1 + m1
                    ngv1 = ngm1 + 2 * ((tab1[ni1 | ta4] >> tash) & 3)
                    ntot1 = tot1 - ov1 + ngv1
                    nh = ntot0 if ntot0 > ntot1 else ntot1
                    f = ng + nh
                    if f > bound:
                        if f < next_bound:
                            next_bound = f
                        continue
                    if nh == 0:
                        raise Found(ng)
                    nstate = state - (t << sa) + (t << sb)
                    old = seen_get(nstate)
                    if old is not None and old <= ng:
                        continue
                    seen[nstate] = ng
                    idx[s0] = ni0
                    gm[s0] = ngm0
                    gv[s0] = ngv0
                    idx[s1] = ni1
                    gm[s1] = ngm1
                    gv[s1] = ngv1
                    ng2 = ng + 1
                    for a2, ab2, a42, ash2, ta42, tash2, sa2, sb2 in \
                            moves[a][blank + 1]:
                        t2 = (nstate >> sa2) & 15
                        u0, tab0b, to0b = data0[t2]
                        pi0 = idx[u0]
                        pg0 = gm[u0]
                        pv0 = gv[u0]
                        d0, m0 = dp0[to0b + ab2]
                        mi0 = pi0 + d0
                        mgm0 = pg0 + m0
                        mgv0 = mgm0 + 2 * ((tab0b[mi0 | a42] >> ash2) & 3)
                        mtot0 = ntot0 - pv0 + mgv0
                        u1, tab1b, to1b = data1[t2]
                        pi1 = idx[u1]
                        pg1 = gm[u1]
                        pv1 = gv[u1]
                        d1, m1 = dp1[to1b + ab2]
                        mi1 = pi1 + d1
                        mgm1 = pg1 + m1
                        mgv1 = mgm1 + 2 * ((tab1b[mi1 | ta42] >> tash2) & 3)
                        mtot1 = ntot1 - pv1 + mgv1
                        mh = mtot0 if mtot0 > mtot1 else mtot1
                        f2 = ng2 + mh
                        if f2 <= bound:
                            idx[u0] = mi0
                            gm[u0] = mgm0
                            gv[u0] = mgv0
                            idx[u1] = mi1
                            gm[u1] = mgm1
                            gv[u1] = mgv1
                            dfs(a2, a, ng2, mh,
                                nstate - (t2 << sa2) + (t2 << sb2),
                                mtot0, mtot1)
                            idx[u0] = pi0
                            gm[u0] = pg0
                            gv[u0] = pv0
                            idx[u1] = pi1
                            gm[u1] = pg1
                            gv[u1] = pv1
                        elif f2 < next_bound:
                            next_bound = f2
                    idx[s0] = oi0
                    gm[s0] = og0
                    gv[s0] = ov0
                    idx[s1] = oi1
                    gm[s1] = og1
                    gv[s1] = ov1

            try:
                dfs(blank, -1, 0, totals[0] if totals[0] > totals[1]
                    else totals[1], state, totals[0], totals[1])
            except Found as done:
                return done.args[0]
            bound = next_bound


def load_tables():
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "table.txt"), "rb") as fh:
        raw = lzma.decompress(base64.b64decode(fh.read()))
    size = len(raw) // 3
    return [raw[i * size:(i + 1) * size] for i in range(3)]


def solve_boards(boards):
    manhattan = [sum(MANH[t][p] for p, t in enumerate(board))
                 for board in boards]
    if max(manhattan) <= 22:
        try:
            return [solve_manhattan(board, 300000) for board in boards]
        except TooHard:
            pass
    solver = Solver(load_tables())
    return [solver.solve(board) for board in boards]


def main():
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    names = []
    if os.path.isdir(in_dir):
        names = [n for n in sorted(os.listdir(in_dir))
                 if n.endswith(".in")]
    if names:
        with open(os.path.join(in_dir, names[0])) as fh:
            numbers = list(map(int, fh.read().split()))
    else:
        numbers = list(map(int, sys.stdin.read().split()))
    boards = [numbers[i:i + 16] for i in range(0, len(numbers), 16)]
    answers = solve_boards(boards)
    text = "".join("%d\n" % answer for answer in answers)
    if names:
        os.makedirs(out_dir, exist_ok=True)
        out_name = names[0][:-3] + ".out"
        with open(os.path.join(out_dir, out_name), "w") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
