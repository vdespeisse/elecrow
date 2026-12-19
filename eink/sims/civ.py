"""A tiny autonomous civilisation for the 400x300 e-paper, told only with pixels.

Tribes gather food and wood, farm, build houses, grow hamlets into walled towns, found new
villages, trade along roads that their own footsteps wear into the land, and go to war when
their borders rub. Settlements can be captured or razed; big far-away towns may secede.

    w = World(seed=1)
    for _ in range(100):
        w.step()
    img = w.render()        # 400x300 mode '1'
"""
import math
import random
import heapq
from collections import deque

from PIL import Image, ImageDraw

TILE = 6
GW, GH = 66, 50
OX, OY = (400 - GW * TILE) // 2, (300 - GH * TILE) // 2
N = GW * GH
WATER, PLAIN, FOREST, MOUNT = 0, 1, 2, 3
NONE, FARM, HOUSE = 0, 1, 2
MAX_FACTIONS = 4
FIELD_RADIUS = 60
ROAD = 9.0  # footfall needed before a tile shows as road


# ---------------------------------------------------------------- terrain generation

def _value_noise(rng, scale):
    cw, ch = GW // scale + 2, GH // scale + 2
    g = [[rng.random() for _ in range(cw)] for _ in range(ch)]
    out = [0.0] * N
    for y in range(GH):
        fy = y / scale
        y0 = int(fy)
        ty = fy - y0
        ty = ty * ty * (3 - 2 * ty)
        for x in range(GW):
            fx = x / scale
            x0 = int(fx)
            tx = fx - x0
            tx = tx * tx * (3 - 2 * tx)
            a = g[y0][x0] + (g[y0][x0 + 1] - g[y0][x0]) * tx
            b = g[y0 + 1][x0] + (g[y0 + 1][x0 + 1] - g[y0 + 1][x0]) * tx
            out[y * GW + x] = a + (b - a) * ty
    return out


def _fbm(rng, scales=(22, 11, 5, 3), weights=(1, .5, .25, .12)):
    layers = [_value_noise(rng, s) for s in scales]
    tot = sum(weights)
    return [sum(w * l[i] for w, l in zip(weights, layers)) / tot for i in range(N)]


def _neighbors():
    nb4, nb8 = [], []
    for t in range(N):
        x, y = t % GW, t // GW
        n4 = [(x + dx) + (y + dy) * GW for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
              if 0 <= x + dx < GW and 0 <= y + dy < GH]
        n8 = [(x + dx) + (y + dy) * GW for dx in (-1, 0, 1) for dy in (-1, 0, 1)
              if (dx or dy) and 0 <= x + dx < GW and 0 <= y + dy < GH]
        nb4.append(n4)
        nb8.append(n8)
    return nb4, nb8


NB4, NB8 = _neighbors()


def _xy(t):
    return t % GW, t // GW


def _tdist(a, b):
    ax, ay = a % GW, a // GW
    bx, by = b % GW, b // GW
    return math.hypot(ax - bx, ay - by)


# ---------------------------------------------------------------- glyphs

def _glyph(rows):
    """Rows of '#' (black) / '.' (white) -> list of (dx, dy) black pixels."""
    return [(x, y) for y, r in enumerate(rows) for x, c in enumerate(r) if c == "#"]


TREE = _glyph(["..#...", ".###..", "#####.", ".###..", "..#...", "......"])
FIR = _glyph(["..#...", ".###..", "#####.", "..#...", "..#...", "......"])
BUSH = _glyph(["......", ".##...", "####..", ".##...", "......", "......"])
SAPLING = _glyph(["......", "......", "..#...", ".#.#..", "......", "......"])
PEAK = _glyph(["..#...", ".#.#..", "#.#.#.", "......", "......", "......"])
PEAK_S = _glyph(["......", "......", "...#..", "..#.#.", "......", "......"])
FARM_V = _glyph(["#.#.#.", "#.#.#.", "#.#.#.", "#.#.#.", "#.#.#.", "......"])
FARM_H = _glyph(["#####.", "......", "#####.", "......", "#####.", "......"])
WAVE = _glyph(["......", ".##...", "#..##.", "......", "......", "......"])
HOUSES = [  # one style per faction, 5x5
    _glyph(["..#..", ".###.", "#####", "#####", "#####"]),
    _glyph(["..#..", ".#.#.", "#...#", "#...#", "#####"]),
    _glyph(["#####", "#####", "#####", "##.##", "##.##"]),
    _glyph(["#.#.#", ".#.#.", "#.#.#", ".#.#.", "#.#.#"]),
]
_CASTLE = ["#.#.#.#.#", "#########", "#.......#", "#.......#", "#.......#",
           "#.......#", "#.......#", "#.......#", "#########"]
KEEPS = [_glyph(_CASTLE) + [(dx + 2, dy + 2) for dx, dy in h] for h in HOUSES]  # castle, 9x9
RUIN = _glyph(["#...#", "..#..", ".....", "#..#.", "....#"])
PERSON = _glyph(["##", "##"])
CART = _glyph(["####", "####", ".#.#"])
WARRIOR = _glyph(["#.#", ".#.", "#.#"])
SPARK = _glyph(["#...#", "..#..", ".###.", "..#..", "#...#"])
FLAG = _glyph(["####", "###.", "##..", "#...", "#...", "#..."])


# ---------------------------------------------------------------- actors

class Settlement:
    def __init__(self, sid, tile, faction, pop):
        self.id, self.tile, self.faction, self.pop = sid, tile, faction, pop
        self.food, self.wood = 14.0, 8.0
        self.houses = []
        self.farms = set()
        self.dist = None
        self.parent = None
        self.order = None
        self.alive = True
        self.cool = 30
        self.capital = False
        self.under_siege = 0

    @property
    def level(self):
        return 1 if self.pop < 8 else 2 if self.pop < 20 else 3

    @property
    def capacity(self):
        return 3 + 3 * len(self.houses)


class Agent:
    __slots__ = ("kind", "home", "faction", "path", "pi", "state", "timer", "cargo", "target",
                 "goal", "jx", "jy", "delay", "alive", "group")

    def __init__(self, kind, home, faction, path, rng, delay=0):
        self.kind, self.home, self.faction, self.path = kind, home, faction, path
        self.pi = 0
        self.state = "out"
        self.timer = 0
        self.cargo = None
        self.target = path[-1] if path else home.tile
        self.goal = None
        self.jx, self.jy = rng.randint(-1, 1), rng.randint(-1, 1)
        self.delay = delay
        self.alive = True
        self.group = None

    @property
    def tile(self):
        return self.path[min(self.pi, len(self.path) - 1)]


# ---------------------------------------------------------------- world

class World:
    def __init__(self, seed=None, factions=4):
        self.seed = seed if seed is not None else random.randrange(1 << 30)
        self.rng = random.Random(self.seed)
        self.tick = 0
        self._gen_terrain()
        self.use = [NONE] * N
        self.use_by = [-1] * N
        self.foot = [0.0] * N
        self.efoot = {}             # (a, b) tile pair -> footfall: drawn as roads
        self.owner = [-1] * N       # settlement id owning the tile
        self.owner_f = [-1] * N     # faction owning the tile
        self.settlements = []
        self.agents = []
        self.ruins = []             # (tiles, faction, expiry tick)
        self.sparks = []            # (x, y, expiry tick)
        self.rel = {}
        self.war = set()
        self.weariness = {}
        self.aggression = [self.rng.uniform(0.6, 1.6) for _ in range(MAX_FACTIONS)]
        self._place_factions(factions)
        self._territory()

    # ---- map
    def _gen_terrain(self):
        rng = self.rng
        for _ in range(20):
            elev = _fbm(rng)
            veg = _fbm(rng, scales=(8, 4, 2), weights=(1, .5, .3))
            # continent: push edges under water
            for t in range(N):
                x, y = _xy(t)
                dx, dy = (x - GW / 2) / (GW / 2), (y - GH / 2) / (GH / 2)
                elev[t] = elev[t] - 0.35 * (dx * dx + dy * dy) ** 1.5
            se = sorted(elev)
            sea, peak = se[int(N * rng.uniform(0.36, 0.48))], se[int(N * 0.975)]
            sv = sorted(veg)
            woods = sv[int(N * rng.uniform(0.6, 0.72))]
            terr = [WATER] * N
            for t in range(N):
                e = elev[t]
                if e < sea:
                    terr[t] = WATER
                elif e > peak:
                    terr[t] = MOUNT
                elif veg[t] > woods:
                    terr[t] = FOREST
                else:
                    terr[t] = PLAIN
            land = sum(1 for v in terr if v in (PLAIN, FOREST))
            if land > N * 0.35:
                break
        self.terr = terr
        self.wood = [4 if v == FOREST else 0 for v in terr]
        self.var = [rng.random() for _ in range(N)]  # per-tile look variation
        self.wild = [v == FOREST for v in terr]  # old-growth land: forest returns here
        # keep the main landmass: tiles reachable from the biggest passable component
        seen = [False] * N
        best = []
        for t in range(N):
            if seen[t] or not self.passable(t):
                continue
            comp, q = [], deque([t])
            seen[t] = True
            while q:
                u = q.popleft()
                comp.append(u)
                for v in NB4[u]:
                    if not seen[v] and self.passable(v):
                        seen[v] = True
                        q.append(v)
            if len(comp) > len(best):
                best = comp
        self.mainland = set(best)

    def passable(self, t):
        return self.terr[t] in (PLAIN, FOREST)

    def _field(self, src):
        """Dijkstra from src over land: forests are slow, worn roads fast, a little noise for
        winding paths. Returns (cost, parent, tiles in cost order)."""
        dist = [-1.0] * N
        parent = [-1] * N
        dist[src] = 0.0
        order = []
        heap = [(0.0, src)]
        terr, var, foot = self.terr, self.var, self.foot
        done = [False] * N
        while heap:
            d, u = heapq.heappop(heap)
            if done[u]:
                continue
            done[u] = True
            order.append(u)
            if d > FIELD_RADIUS:
                continue
            ux, uy = u % GW, u // GW
            for v in NB8[u]:
                tv = terr[v]
                if done[v] or tv == WATER or tv == MOUNT:
                    continue
                vx, vy = v % GW, v // GW
                step = 1.0
                if vx != ux and vy != uy:  # diagonal: no corner cutting
                    if terr[ux + vy * GW] in (WATER, MOUNT) or terr[vx + uy * GW] in (WATER, MOUNT):
                        continue
                    step = 1.42
                c = (1.0 if tv != FOREST else 1.8) + 0.7 * var[v]
                if foot[v] >= ROAD:
                    c *= 0.55
                nd = d + step * c
                if dist[v] < 0 or nd < dist[v]:
                    dist[v] = nd
                    parent[v] = u
                    heapq.heappush(heap, (nd, v))
        for t in range(N):
            if not done[t]:
                dist[t] = -1.0
        return dist, parent, order

    def _site_score(self, t, r=3):
        x, y = _xy(t)
        sc = 0.0
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                xx, yy = x + dx, y + dy
                if 0 <= xx < GW and 0 <= yy < GH:
                    v = self.terr[xx + yy * GW]
                    sc += {PLAIN: 1.0, FOREST: 0.8, WATER: 0.3, MOUNT: 0.1}[v]
        return sc

    def _place_factions(self, k):
        rng = self.rng
        cands = [t for t in self.mainland if self.terr[t] == PLAIN and self._site_score(t) > 36]
        if len(cands) < k:
            cands = [t for t in self.mainland if self.terr[t] == PLAIN]
        chosen = [rng.choice(cands)]
        while len(chosen) < k:
            chosen.append(max(rng.sample(cands, min(400, len(cands))),
                              key=lambda t: min(_tdist(t, c) for c in chosen)))
        for f, t in enumerate(chosen):
            s = self._found(t, f, 6)
            s.capital = True

    def _found(self, tile, faction, pop):
        s = Settlement(len(self.settlements), tile, faction, pop)
        s.dist, s.parent, s.order = self._field(tile)
        self.settlements.append(s)
        self._claim_house(s, tile)
        return s

    def _claim_house(self, s, t):
        if self.use[t] == FARM and self.use_by[t] >= 0:
            self.settlements[self.use_by[t]].farms.discard(t)
        self.use[t] = HOUSE
        self.use_by[t] = s.id
        if self.terr[t] == FOREST:
            self.terr[t] = PLAIN
            self.wood[t] = 0
        s.houses.append(t)

    # ---- helpers
    def factions_alive(self):
        return sorted({s.faction for s in self.settlements if s.alive})

    def relation(self, a, b):
        return self.rel.get((min(a, b), max(a, b)), 0.0)

    def _adj_rel(self, a, b, d):
        k = (min(a, b), max(a, b))
        self.rel[k] = max(-100.0, min(100.0, self.rel.get(k, 0.0) + d))

    def at_war(self, a, b):
        return (min(a, b), max(a, b)) in self.war

    def path_home(self, s, frm):
        """Tiles from `frm` back to s along s's cheapest-path tree (shared paths become roads)."""
        if s.dist[frm] < 0:
            return None
        par = s.parent
        path = [frm]
        u = frm
        while u != s.tile:
            u = par[u]
            path.append(u)
        return path

    # ---- simulation
    def step(self):
        self.tick += 1
        rng = self.rng
        self._fcount = {}
        for s in self.settlements:
            if s.alive:
                self._fcount[s.faction] = self._fcount.get(s.faction, 0) + 1
        for s in list(self.settlements):
            if s.alive:
                self._update_settlement(s)
        self._move_agents()
        self._combat()
        if self.tick % 10 == 0:
            self._territory()
            self._diplomacy()
        if self.tick % 20 == 0:
            self.foot = [f * 0.93 for f in self.foot]
            self.efoot = {k: v * 0.93 for k, v in self.efoot.items() if v > 0.5}
        if self.tick % 25 == 0:
            self._regrow()
        if self.tick % 100 == 0:
            self._rebellion()
        self.ruins = [r for r in self.ruins if r[2] > self.tick]
        self.sparks = [s for s in self.sparks if s[2] > self.tick]
        self.agents = [a for a in self.agents if a.alive]
        if not self.factions_alive():
            self.__init__(seed=rng.randrange(1 << 30))

    def _update_settlement(self, s):
        rng = self.rng
        s.food -= 0.03 * s.pop * (1 + 0.02 * (self._fcount.get(s.faction, 1) - 1))  # overstretch
        if s.cool > 0:
            s.cool -= 1
        if s.under_siege > 0:
            s.under_siege -= 1
        # starvation / growth
        if self.tick % 18 == s.id % 18:
            if s.food < 0:
                s.food = 0
                s.pop -= 1
                if s.pop <= 0:
                    self._abandon(s)
                    return
            elif s.food > 4 * s.pop + 6 and s.pop < s.capacity and s.pop < 28:
                s.pop += 1
                s.food -= 5
        # build houses
        if s.pop >= s.capacity - 1 and s.wood >= 5 and len(s.houses) < 9:
            t = self._house_spot(s)
            if t is not None:
                s.wood -= 5
                self._claim_house(s, t)
        # farms
        want = max(2, s.pop // 4 + 2)
        if len(s.farms) < want and self.tick % 5 == 0:
            t = self._farm_spot(s)
            if t is not None:
                s.farms.add(t)
                self.use[t] = FARM
                self.use_by[t] = s.id
        # workers
        workers = sum(1 for a in self.agents if a.home is s and a.kind == "g")
        if workers < max(1, int(s.pop * 0.45)) and rng.random() < 0.6:
            self._send_gatherer(s)
        if s.cool == 0:
            self._ambitions(s)

    def _house_spot(self, s):
        for t in s.order[:80]:
            if s.dist[t] > 4.5:
                break
            if self.use[t] != HOUSE and self.terr[t] in (PLAIN, FOREST) and \
                    (self.use[t] == NONE or self.use_by[t] == s.id) and self.owner_f[t] in (-1, s.faction):
                return t
        return None

    def _farm_spot(self, s):
        cands = []
        for t in s.order:
            d = s.dist[t]
            if d > 9:
                break
            if d >= 2.5 and self.terr[t] == PLAIN and self.use[t] == NONE and \
                    self.foot[t] < ROAD and self.owner_f[t] in (-1, s.faction):
                cands.append(t)
                if len(cands) > 6:
                    break
        if not cands:
            return None
        # prefer tiles touching existing farms -> tidy patchwork
        cands.sort(key=lambda t: -sum(1 for v in NB4[t] if self.use[v] == FARM) + self.rng.random() * 0.5)
        return cands[0]

    def _send_gatherer(self, s):
        rng = self.rng
        need_wood = s.wood < 8 or (s.wood < 14 and s.pop >= s.capacity - 2)
        kind = "wood" if need_wood and rng.random() < 0.5 else "food"
        target = None
        if kind == "food" and s.farms:
            target = rng.choice(list(s.farms))
        elif kind == "wood":
            busy = {a.target for a in self.agents if a.kind == "g" and a.cargo == "wood"}
            for t in s.order:
                if s.dist[t] > 14:
                    break
                if self.terr[t] == FOREST and self.wood[t] > 0 and t not in busy and \
                        self.owner_f[t] in (-1, s.faction):
                    target = t
                    break
        if target is None:
            return
        back = self.path_home(s, target)
        if not back:
            return
        a = Agent("g", s, s.faction, back[::-1], rng)
        a.cargo = kind
        self.agents.append(a)

    def _ambitions(self, s):
        rng = self.rng
        s.cool = 20 + rng.randint(0, 20)
        # expansion
        if s.pop >= 14 and s.food > 20 and s.wood > 8 and rng.random() < 0.35:
            site = self._find_site(s)
            if site is not None:
                path = self.path_home(s, site)[::-1]
                s.pop -= 3
                s.food -= 6
                s.wood -= 4
                grp = object()
                for i in range(3):
                    a = Agent("s", s, s.faction, path, rng, delay=i * 2)
                    a.group = grp
                    self.agents.append(a)
                return
        # war
        enemies = [o for o in self.settlements if o.alive and o.faction != s.faction and
                   self.at_war(s.faction, o.faction) and 0 <= o.dist[s.tile] <= 30]
        if enemies and s.pop >= 10 and rng.random() < 0.6:
            tgt = min(enemies, key=lambda o: o.dist[s.tile] + o.pop * 0.5)
            k = min(s.pop // 3 + 1, 9)
            path = self.path_home(tgt, s.tile)
            if path:
                s.pop -= k
                grp = object()
                for i in range(k):
                    a = Agent("w", s, s.faction, path, rng, delay=i)
                    a.goal = tgt
                    a.group = grp
                    a.jx, a.jy = 0, 0
                    self.agents.append(a)
                return
        # trade
        if s.pop >= 6 and rng.random() < 0.5:
            partners = [o for o in self.settlements if o.alive and o is not s and
                        0 <= o.dist[s.tile] <= 28 and not self.at_war(s.faction, o.faction) and
                        (o.faction == s.faction or self.relation(s.faction, o.faction) > -30)]
            if partners:
                o = rng.choice(partners)
                path = self.path_home(o, s.tile)
                if path:
                    a = Agent("t", s, s.faction, path, rng)
                    a.goal = o
                    self.agents.append(a)

    def _find_site(self, s):
        rng = self.rng
        others = [o.tile for o in self.settlements if o.alive]
        others += [a.target for a in self.agents if a.kind == "s"]
        best, bv = None, -1
        for t in rng.sample(s.order, min(250, len(s.order))):
            d = s.dist[t]
            if not 7 <= d <= 20 or self.terr[t] != PLAIN or self.use[t] != NONE:
                continue
            if self.owner_f[t] not in (-1, s.faction):
                continue
            if any(_tdist(t, o) < 7 for o in others):
                continue
            v = self._site_score(t) - d * 0.3 + rng.random() * 3
            if v > bv:
                best, bv = t, v
        return best if bv > 22 else None

    def _abandon(self, s, razed=False):
        s.alive = False
        self.ruins.append((list(s.houses), s.faction, self.tick + (500 if razed else 300)))
        for t in s.houses + list(s.farms):
            if self.use_by[t] == s.id:
                self.use[t] = NONE
                self.use_by[t] = -1
        s.houses, s.farms = [], set()
        for a in self.agents:
            if a.home is s and a.kind in ("g", "t"):
                a.alive = False

    def _capture(self, s, faction, survivors):
        old = s.faction
        s.faction = faction
        s.pop = max(2, s.pop // 2 + survivors)
        s.capital = False
        s.cool = 40
        # remove houses beyond capacity (fire)
        while len(s.houses) > 1 and len(s.houses) * 3 > s.pop + 6:
            t = s.houses.pop()
            self.use[t] = NONE
            self.use_by[t] = -1
        for a in self.agents:
            if a.home is s and a.kind in ("g", "t"):
                a.alive = False
        if not any(o.alive and o.faction == old for o in self.settlements):
            self._extinct(old)
        elif not any(o.alive and o.faction == old and o.capital for o in self.settlements):
            max((o for o in self.settlements if o.alive and o.faction == old), key=lambda o: o.pop).capital = True

    def _extinct(self, f):
        for k in [k for k in self.war if f in k]:
            self.war.discard(k)
        for k in [k for k in self.rel if f in k]:
            del self.rel[k]

    def _move_agents(self):
        rng = self.rng
        foot = self.foot
        efoot = self.efoot
        for a in self.agents:
            if not a.alive:
                continue
            if a.delay > 0:
                a.delay -= 1
                continue
            if a.state == "work":
                a.timer -= 1
                if a.timer <= 0:
                    t = a.tile
                    if a.cargo == "wood":
                        if self.terr[t] == FOREST and self.wood[t] > 0:
                            self.wood[t] -= 1
                            if self.wood[t] == 0:
                                self.terr[t] = PLAIN
                            a.timer = 3
                        else:
                            a.timer = 0
                    back = self.path_home(a.home, t) if a.home.alive else None
                    if not back:
                        a.alive = False
                        continue
                    a.path, a.pi, a.state = back, 0, "back"
                continue
            if a.pi < len(a.path) - 1:
                u = a.path[a.pi]
                a.pi += 1
                v = a.path[a.pi]
                w = 1 if a.kind != "w" else 0.4
                foot[v] += w
                k = (u, v) if u < v else (v, u)
                efoot[k] = efoot.get(k, 0) + w
                continue
            # arrived
            if a.kind == "g":
                if a.state == "out":
                    a.state = "work"
                    a.timer = 6 if a.cargo == "food" else 8
                else:
                    if a.cargo == "food":
                        a.home.food += 3.0 if a.timer == 0 else 0
                    else:
                        a.home.wood += 1.5 if a.timer == 3 else 0
                    a.alive = False
            elif a.kind == "t":
                if a.state == "out":
                    o = a.goal
                    if o.alive:
                        o.food += 4
                        o.wood += 2
                        a.home.food += 4
                        a.home.wood += 2
                        if o.faction != a.faction:
                            self._adj_rel(o.faction, a.faction, 1.2)
                    back = self.path_home(a.home, a.tile) if a.home.alive else None
                    if not back:
                        a.alive = False
                        continue
                    a.path, a.pi, a.state = back, 0, "back"
                else:
                    a.alive = False
            elif a.kind == "s":
                a.alive = False
                if a.group is not None:
                    self._settler_arrives(a)
            elif a.kind == "w":
                self._warrior_arrives(a)

    def _settler_arrives(self, a):
        grp = a.group
        mates = [b for b in self.agents if b.group is grp]
        for b in mates:
            b.alive = False
            b.group = None
        t = a.tile
        ok = self.use[t] == NONE and self.owner_f[t] in (-1, a.faction) and \
            not any(o.alive and _tdist(o.tile, t) < 4 for o in self.settlements)
        if ok:
            self._found(t, a.faction, len(mates))
            self._territory()
        elif a.home.alive:
            a.home.pop += len(mates)

    def _warrior_arrives(self, a):
        grp = a.group
        army = [b for b in self.agents if b.group is grp and b.alive]
        if any(b.pi < len(b.path) - 1 or b.delay > 0 for b in army if b is not a):
            return  # wait at the gates for the rest of the column
        tgt = a.goal
        for b in army:
            b.alive = False
        n = len(army)
        if not tgt.alive or tgt.faction == a.faction or not self.at_war(a.faction, tgt.faction):
            if tgt.alive and tgt.faction == a.faction:
                tgt.pop += n
            elif a.home.alive:
                a.home.pop += n
            return
        rng = self.rng
        x, y = _xy(tgt.tile)
        self.sparks.append((x * TILE + TILE // 2, y * TILE + TILE // 2, self.tick + 6))
        attack = n * rng.uniform(0.8, 1.4)
        defense = tgt.pop * 0.45 + (4 if tgt.level == 3 else 0) + rng.uniform(0, 2)
        k = (min(a.faction, tgt.faction), max(a.faction, tgt.faction))
        if attack > defense:
            lost = int(n * defense / max(attack, 1) * 0.7)
            self.weariness[k] = self.weariness.get(k, 0) + lost + tgt.pop * 0.3
            if rng.random() < 0.25 and not tgt.capital:
                self._abandon(tgt, razed=True)
                if a.home.alive:
                    a.home.pop += n - lost
                old = tgt.faction
                if not any(o.alive and o.faction == old for o in self.settlements):
                    self._extinct(old)
            else:
                self._capture(tgt, a.faction, n - lost)
        else:
            tgt.pop = max(1, tgt.pop - int(attack * 0.4))
            self.weariness[k] = self.weariness.get(k, 0) + n
        tgt.under_siege = 8

    def _combat(self):
        warriors = [a for a in self.agents if a.alive and a.kind == "w" and a.delay == 0]
        if not warriors:
            return
        by_tile = {}
        for a in self.agents:
            if a.alive and a.delay == 0:
                by_tile.setdefault(a.tile, []).append(a)
        rng = self.rng
        for w in warriors:
            if not w.alive:
                continue
            for t in [w.tile] + NB8[w.tile]:
                foes = [b for b in by_tile.get(t, ()) if b.alive and b.faction != w.faction and
                        self.at_war(w.faction, b.faction)]
                if foes:
                    f = rng.choice(foes)
                    loser = f if (f.kind != "w" or rng.random() < 0.5) else w
                    loser.alive = False
                    x, y = _xy(t)
                    self.sparks.append((x * TILE + TILE // 2, y * TILE + TILE // 2, self.tick + 4))
                    k = (min(w.faction, f.faction), max(w.faction, f.faction))
                    self.weariness[k] = self.weariness.get(k, 0) + 1
                    break

    def _territory(self):
        best = [1e9] * N
        owner = [-1] * N
        for s in self.settlements:
            if not s.alive:
                continue
            r = 2.5 + math.sqrt(s.pop) * 1.8
            dist = s.dist
            for t in s.order:
                d = dist[t]
                if d > r:
                    break
                if d < best[t]:
                    best[t] = d
                    owner[t] = s.id
        self.owner = owner
        self.owner_f = [self.settlements[o].faction if o >= 0 else -1 for o in owner]

    def _diplomacy(self):
        rng = self.rng
        alive = self.factions_alive()
        contact = {}
        of = self.owner_f
        for t in range(N):
            f = of[t]
            if f < 0:
                continue
            for v in NB4[t]:
                g = of[v]
                if g >= 0 and g > f:
                    contact[(f, g)] = contact.get((f, g), 0) + 1
        for i, a in enumerate(alive):
            for b in alive[i + 1:]:
                k = (a, b)
                c = contact.get(k, 0)
                d = -0.12 * min(c, 40) * (self.aggression[a] + self.aggression[b]) / 2
                d += (0 - self.relation(a, b)) * 0.02 + rng.uniform(-1, 1)
                self._adj_rel(a, b, d)
                if k in self.war:
                    self.weariness[k] = self.weariness.get(k, 0) + 0.15
                    if self.weariness[k] > 25 + 15 * rng.random() and rng.random() < 0.15:
                        self.war.discard(k)
                        self.rel[k] = 10.0
                        self.weariness[k] = 0
                elif self.relation(a, b) < -35 and c > 0:
                    self.war.add(k)
                    self.weariness[k] = 0

    def _regrow(self):
        rng = self.rng
        for _ in range(300):
            t = rng.randrange(N)
            v = self.terr[t]
            if v == FOREST:
                if self.wood[t] < 4 and rng.random() < 0.4:
                    self.wood[t] += 1
            elif v == PLAIN and self.use[t] == NONE and self.foot[t] < 1:
                if not self.wild[t]:
                    continue
                nf = sum(1 for u in NB8[t] if self.terr[u] == FOREST)
                p = 0.01 + 0.02 * nf
                if rng.random() < p:
                    self.terr[t] = FOREST
                    self.wood[t] = 1
        # settlements re-learn their paths now and then (new roads, felled forests)
        live = [s for s in self.settlements if s.alive]
        if live and self.tick % 100 == 0:
            s = live[(self.tick // 100) % len(live)]
            s.dist, s.parent, s.order = self._field(s.tile)

    def _rebellion(self):
        """Big empires crack: a far province and every town nearer to it than to the capital secede."""
        rng = self.rng
        alive = self.factions_alive()
        free = [f for f in range(MAX_FACTIONS) if f not in alive]
        if not free:
            return
        live = [s for s in self.settlements if s.alive]
        for f in alive:
            mine = [s for s in live if s.faction == f]
            n = len(mine)
            if n < 4:
                continue
            p = 0.02 * (n - 3) + 0.5 * max(0.0, n / len(live) - 0.5)
            if rng.random() > p:
                continue
            cap = next((s for s in mine if s.capital), None)

            def far(s):
                return cap.dist[s.tile] if cap and cap.dist[s.tile] >= 0 else 99

            cands = [s for s in mine if not s.capital and s.pop >= 8]
            if not cands:
                continue
            rebel = max(cands, key=lambda s: far(s) + rng.random() * 6)
            if far(rebel) < 10:
                continue
            new = free[0]
            region = [s for s in mine if not s.capital and 0 <= rebel.dist[s.tile] < far(s)]
            for s in region:
                s.faction = new
            rebel.capital = True
            rebel.pop += 4
            homes = set(map(id, region))
            for a in self.agents:
                if id(a.home) in homes:
                    if a.kind == "w":
                        a.alive = False  # armies of the old realm disband
                    a.faction = new
            self.aggression[new] = rng.uniform(0.6, 1.6)
            k = (min(f, new), max(f, new))
            self.rel[k] = -60
            self.war.add(k)
            self.weariness[k] = 0
            self._territory()
            return

    # ---------------------------------------------------------------- rendering
    def render(self):
        T = TILE
        img = Image.new("1", (GW * T, GH * T), 1)
        var = self.var
        px = img.load()
        draw = ImageDraw.Draw(img)
        terr, use, wood, foot = self.terr, self.use, self.wood, self.foot
        W_, H_ = GW * T, GH * T

        def put(gl, ox, oy, c=0):
            for dx, dy in gl:
                x, y = ox + dx, oy + dy
                if 0 <= x < W_ and 0 <= y < H_:
                    px[x, y] = c

        def halo(gl, ox, oy):
            for dx, dy in gl:
                for ex in (-1, 0, 1):
                    for ey in (-1, 0, 1):
                        x, y = ox + dx + ex, oy + dy + ey
                        if 0 <= x < W_ and 0 <= y < H_:
                            px[x, y] = 1
            put(gl, ox, oy)


        # terrain, fields
        for t in range(N):
            x, y = t % GW, t // GW
            ox, oy = x * T, y * T
            v = terr[t]
            if v == WATER:
                if (x * 7 + y * 13) % 11 == 0:
                    put(WAVE, ox, oy)
                for n in NB4[t]:  # coastline on the water side of the edge
                    if terr[n] != WATER:
                        nx, ny = n % GW, n // GW
                        if nx != x:
                            ex = ox + T - 1 if nx > x else ox
                            draw.line((ex, oy, ex, oy + T - 1), fill=0)
                        else:
                            ey = oy + T - 1 if ny > y else oy
                            draw.line((ox, ey, ox + T - 1, ey), fill=0)
                continue
            if use[t] == HOUSE:
                continue
            r = var[t]
            if v == MOUNT:
                put(PEAK, ox, oy) if r < 0.5 else put(PEAK_S, ox, oy) if r < 0.75 else None
            elif use[t] == FARM:
                put(FARM_V if (self.use_by[t] + x // 2 + y // 2) % 2 else FARM_H, ox, oy)
            elif v == FOREST:
                if wood[t] >= 3:
                    if r < 0.62:
                        put(FIR if r < 0.3 else TREE if r < 0.5 else BUSH, ox + int(r * 7) % 2, oy)
                elif wood[t] >= 1:
                    put(SAPLING, ox, oy)

        # roads: the steps people actually take, once worn enough
        c0 = T // 2
        for (u, v), f in self.efoot.items():
            if f >= ROAD:
                draw.line(((u % GW) * T + c0, (u // GW) * T + c0, (v % GW) * T + c0, (v // GW) * T + c0), fill=0)

        # territory borders: dotted, on own side of the edge
        of = self.owner_f
        for t in range(N):
            f = of[t]
            if f < 0:
                continue
            x, y = t % GW, t // GW
            ox, oy = x * T, y * T
            for n in NB4[t]:
                g = of[n]
                if g != f and terr[n] != WATER:
                    nx, ny = n % GW, n // GW
                    if nx != x:
                        ex = ox + T - 1 if nx > x else ox
                        for i in range((x + y) % 2, T, 2):
                            px[ex, oy + i] = 0
                    else:
                        ey = oy + T - 1 if ny > y else oy
                        for i in range((x + y) % 2, T, 2):
                            px[ox + i, ey] = 0

        for tiles, f, _ in self.ruins:
            for t in tiles:
                put(RUIN, (t % GW) * T, (t // GW) * T)

        # settlements
        for s in self.settlements:
            if not s.alive:
                continue
            for t in s.houses[1:]:
                halo(HOUSES[s.faction], (t % GW) * T, (t // GW) * T)
            x, y = _xy(s.tile)
            cx, cy = x * T + c0, y * T + c0
            if s.level >= 2:
                halo(KEEPS[s.faction], cx - 4, cy - 4)
            else:
                halo(HOUSES[s.faction], x * T, y * T)
            if s.capital:
                halo(FLAG, cx - 1, cy - (11 if s.level >= 2 else 8))

        # people
        for a in self.agents:
            if not a.alive or a.delay > 0:
                continue
            x, y = _xy(a.tile)
            ox, oy = x * T + c0 + a.jx, y * T + c0 + a.jy
            if a.kind == "w":
                halo(WARRIOR, ox - 1, oy - 1)
            elif a.kind == "t":
                halo(CART, ox - 2, oy - 1)
            else:
                halo(PERSON, ox, oy)

        for x, y, _ in self.sparks:
            halo(SPARK, x - 2, y - 2)
        if (OX, OY) != (0, 0):
            full = Image.new("1", (400, 300), 1)
            full.paste(img, (OX, OY))
            return full
        return img

    def stats(self):
        al = [s for s in self.settlements if s.alive]
        by = {}
        for s in al:
            d = by.setdefault(s.faction, [0, 0])
            d[0] += 1
            d[1] += s.pop
        kinds = {}
        for a in self.agents:
            kinds[a.kind] = kinds.get(a.kind, 0) + 1
        return (f"t={self.tick} " + " ".join(f"F{f}:{n}v/{p}p" for f, (n, p) in sorted(by.items())) +
                f" agents={kinds} war={sorted(self.war)} rel=" +
                ",".join(f"{a}{b}:{v:.0f}" for (a, b), v in sorted(self.rel.items())))
