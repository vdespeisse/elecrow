"""Zoomed-in pixel civilisation: every villager is an individual you can watch.

Three tribes on a 25x18 map of 16px tiles. People are born, grow up, farm (crops visibly grow),
chop trees (they shrink to stumps), carry food and logs home, build houses, idle and chat, found new
villages, march to war with spears, fight, get wounded (bent over a cane, a + overhead, limping home
to heal) and die (a body, then a grave). Tribes are told apart by their heads and house styles.
Children come from couples: two adults meet at a door, go inside (a heart over the house) and come
out with a baby.

    w = World(seed=1)
    for _ in range(100):
        w.step()
    img = w.render()        # 400x300 mode '1'

Two controls, used by the phone page (eink/webapp.py); call them between steps:

    w.give_aids()           # one random healthy villager gets sick (drawn as a skeleton in black); couples pass it on
    w.set_genocide(True)    # the largest village hunts down the smallest one, then the next, until off
    w.status()              # live counts
"""
import heapq
import math
import random
from collections import deque

from PIL import Image, ImageDraw

T = 16
GW, GH = 25, 18
N = GW * GH
OX, OY = (400 - GW * T) // 2, (300 - GH * T) // 2
WATER, PLAIN, FOREST, MOUNT = 0, 1, 2, 3
TRIBES = 3
SPEED = 3.0          # px per tick when walking
ROAD = 14.0          # footfall before a step shows as road
TICKS_PER_FRAME = 3
INSIDE = 24          # ticks a couple spends in the house
SICK_LIFE = (1800, 2800)  # ticks left to live once infected (healthy lives: 4000-6500)
HUNTER_HP = 6


# ---------------------------------------------------------------- sprites

def _g(rows):
    return [(x, y) for y, r in enumerate(rows) for x, c in enumerate(r) if c == "#"]


def _mirror(gl, w):
    return [(w - 1 - x, y) for x, y in gl]


HEADS = [
    _g(["..###..", "..###..", "..###.."]),   # tribe 0: solid head
    _g(["..###..", "..#.#..", "..###.."]),   # tribe 1: hollow head
    _g([".#####.", "..###..", "..#.#.."]),   # tribe 2: wide-brimmed hat
]
# bodies: 7 wide, rows 3..9 (drawn under the head); feet at row 9
BODY = {
    "stand": _g(["...#...", "..###..", ".#.#.#.", "...#...", "..#.#..", "..#.#..", "..#.#.."]),
    "walk1": _g(["...#...", "..###..", ".#.#.#.", "...#...", "..#.#..", ".#...#.", ".#...#."]),
    "walk2": _g(["...#...", "..###..", "..###..", "...#...", "...#...", "..#.#..", "..#.#.."]),
    "carry1": _g([".#.#.#.", "..###..", "...#...", "...#...", "..#.#..", ".#...#.", ".#...#."]),
    "carry2": _g([".#.#.#.", "..###..", "...#...", "...#...", "...#...", "..#.#..", "..#.#.."]),
    "hoe1": _g(["...#..#", "..####.", ".#.#...", "...#...", "..#.#..", "..#.#..", "..#.#.."]),
    "hoe2": _g(["...#...", "..###..", "..#.##.", "...#.#.", "..#.#.#", "..#.#..", "..#.#.."]),
    "axe1": _g(["##.#...", ".####..", "...##..", "...#...", "..#.#..", "..#.#..", "..#.#.."]),
    "axe2": _g(["...#...", "..####.", "..#.###", "...#.##", "..#.#..", "..#.#..", "..#.#.."]),
    "spear1": _g(["...#..#", "..#####", ".#.#..#", "...#..#", "..#.#.#", ".#...##", ".#....#"]),
    "spear2": _g(["...#..#", "..#####", "..##..#", "...#..#", "...#..#", "..#.#.#", "..#.#.#"]),
    "stab1": _g(["...#...", "..#####", ".#.#...", "...#...", "..#.#..", ".#...#.", ".#...#."]),
    "stab2": _g(["...#...", "..#####", "..##..#", "...#..#", "..#.#..", ".#...#.", ".#...#."]),
    "sit": _g([".......", ".......", "...#...", "..###..", ".#.#.#.", "..####.", "..#..#."]),
}
SPEAR_TIP = _g(["......#", "......#", "......#"])  # above the head, rows 0..2 shifted up
HAMMER1 = _g(["#####..", "..#....", "..#...."])
LOAD = {"food": _g(["..###..", ".#####.", ".#####."]), "wood": _g(["#######", ".......", "#######"])}
WOUNDED = _g([".......", ".......", "..###..", "..#.#..", "..###..", "...##..", "#.#.#..",
              "#..##..", "#..#.#.", "#.#..#."])
PLUS = _g([".#.", "###", ".#."])
CHILD = _g(["..##...", "..##...", ".####..", "..##...", "..#.#.."])
CORPSE = _g(["###.......", "###########", "###.#..#.#."])
GRAVE = _g(["..#..", ".###.", "..#..", "..#..", ".###.", "#####"])
SPARK = _g(["#...#", ".#.#.", "..#..", ".#.#.", "#...#"])
HEART = _g([".##.##.", "#######", "#######", ".#####.", "..###..", "...#..."])
SKULL = _g([".#####.", "#######", "#..#..#", "#..#..#", "###.###", ".#####.", ".#.#.#."])
SKULL_SMALL = _g([".###.", "#.#.#", "#####", ".#.#."])
FIRE = [_g(["....#....", "...##....", "...###.#.", ".#.####..", ".######..", "####.###.", "###...###",
            "##.....##", "##..#..##", ".##.#.##."]),
        _g(["......#..", "....##...", ".#.###...", "..#####..", ".######.#", ".###.###.", "###...###",
            "##..#..##", "##..#..##", ".##...##."])]
ZZZ = _g(["###", "..#", ".#.", "###"])

FIR = [_g(["...", ".#.", "###", ".#."]),
       _g([".....", "..#..", ".###.", "..#..", ".###.", "#####", "..#.."]),
       _g(["....#....", "...###...", "..#####..", "...###...", "..#####..", ".#######.",
           "..#####..", ".#######.", "#########", "....#....", "....#...."])]
OAK = [_g(["...", ".#.", "###", ".#."]),
       _g([".###.", "#####", "##.##", ".###.", "..#..", "..#.."]),
       _g(["..#####..", ".###.###.", "####.####", "#.#####.#", "####.####", ".#######.",
           "..#####..", "....#....", "....#....", "...###..."])]
STUMP = _g([".###.", "#####"])
PEAK = _g([".....#......", "....#.#.....", "...#.#.#....", "..#...#.#...", ".#.....#.#..", "#.........#."])
WAVE = _g([".##....", "#..##.#", "......."])

HOUSES = [
    _g(["......#......", ".....###.....", "....#####....", "...#######...", "..#########..",
        ".###########.", "#############", ".#.........#.", ".#.##...##.#.", ".#.##.#.##.#.",
        ".#....#....#.", ".#...###...#.", ".###########."]),
    _g(["......#......", ".....#.#.....", "....#...#....", "...#.....#...", "..#.......#..",
        ".#.........#.", "#############", ".###########.", ".#..#####..#.", ".#..##.##..#.",
        ".#####.#####.", ".#####.#####.", ".###########."]),
    _g(["....#####....", "..##.#.#.##..", ".#.#.#.#.#.#.", "#.#.#.#.#.#.#", "#############",
        ".#.........#.", ".#.........#.", ".#...###...#.", ".#...#.#...#.", ".#...#.#...#.",
        ".#...#.#...#.", ".###########."]),
]
SCAFFOLD = _g(["......#......", ".....#.#.....", "....#...#....", "...#.....#...", "..#.......#..",
               ".#.........#.", "#############", ".#....#....#.", ".#...#.#...#.", ".#..#...#..#.",
               ".#.#.....#.#.", ".##.......##.", ".###########."])
RUIN = _g([".............", "......#......", ".#....#......", ".#...##...#..", ".#.......##..",
           ".##..#...#.#.", ".#.#.##..#.#.", ".#.#.#.#.###.", ".###########."])
FLAGS = [_g(["#####", "####.", "###..", "#....", "#....", "#....", "#....", "#...."]),
         _g(["#####", "#..#.", "####.", "#....", "#....", "#....", "#....", "#...."]),
         _g(["#.#.#", "##.#.", "#.#..", "#....", "#....", "#....", "#....", "#...."])]


# ---------------------------------------------------------------- terrain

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


def _fbm(rng, scales, weights):
    layers = [_value_noise(rng, s) for s in scales]
    tot = sum(weights)
    return [sum(w * l[i] for w, l in zip(weights, layers)) / tot for i in range(N)]


def _nb():
    n4, n8 = [], []
    for t in range(N):
        x, y = t % GW, t // GW
        n4.append([(x + dx) + (y + dy) * GW for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                   if 0 <= x + dx < GW and 0 <= y + dy < GH])
        n8.append([(x + dx) + (y + dy) * GW for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                   if (dx or dy) and 0 <= x + dx < GW and 0 <= y + dy < GH])
    return n4, n8


NB4, NB8 = _nb()


def _center(t):
    return (t % GW) * T + T / 2, (t // GW) * T + T / 2


def _tile_at(x, y):
    tx, ty = int(x // T), int(y // T)
    return min(GW - 1, max(0, tx)) + min(GH - 1, max(0, ty)) * GW


def _tdist(a, b):
    return math.hypot(a % GW - b % GW, a // GW - b // GW)


# ---------------------------------------------------------------- actors

class Village:
    def __init__(self, vid, tile, tribe):
        self.id, self.tile, self.tribe = vid, tile, tribe
        self.food, self.wood = 40.0, 6.0
        self.houses = []          # tiles
        self.building = None      # tile under construction
        self.build_left = 0
        self.fields = []
        self.alive = True
        self.capital = False
        self.cool = 200

    def people(self, world):
        return [p for p in world.people if p.home is self and p.alive]


class Person:
    _ids = 0

    def __init__(self, world, home, x, y, child=False):
        Person._ids += 1
        self.id = Person._ids
        self.w = world
        self.home, self.tribe = home, home.tribe
        self.x, self.y = x, y
        self.path, self.pi = [], 0
        self.state = "idle"
        self.task = None
        self.timer = world.rng.randint(5, 25)
        self.hp = self.maxhp = 3
        self.age = 0 if child else world.rng.randint(0, 1500)
        self.life = world.rng.randint(4000, 6500)
        self.child_until = 700 if child else 0
        self.carry = None
        self.target = None
        self.foe = None
        self.face = 1
        self.soldier = False
        self.alive = True
        self.dead_t = 0
        self.ox, self.oy = world.rng.uniform(-3, 3), world.rng.uniform(-2, 3)
        self.moved = 0.0
        self.sitting = False
        self.partner = None       # while visiting a house as a couple
        self.house = None
        self.love_cool = 0        # tick before which no new visit
        self.sick = False
        self.prey = None

    @property
    def child(self):
        return self.age < self.child_until

    @property
    def wounded(self):
        return self.hp <= 1

    @property
    def tile(self):
        return _tile_at(self.x, self.y)

    def spot(self):
        """Idle spot: in front of one of the village's houses, three people per house."""
        v = self.home
        folk = sorted(q.id for q in self.w.people if q.home is v and q.alive)
        i = folk.index(self.id) if self.id in folk else 0
        houses = v.houses or [v.tile]
        h = houses[(i // 3) % len(houses)]
        k = i % 3
        cx, cy = _center(h)
        return cx + (k - 1) * 5 + (2 if i // (3 * len(houses)) else 0), cy + 9 + (k % 2)


# ---------------------------------------------------------------- world

class World:
    def __init__(self, seed=None):
        self.seed = seed if seed is not None else random.randrange(1 << 30)
        self.rng = random.Random(self.seed)
        self.tick = 0
        self.frame = 0
        self._gen()
        self.field = {}           # tile -> [village, stage 0..3]
        self.efoot = {}
        self.foot = [0.0] * N
        self.villages = []
        self.people = []
        self.graves = []          # [x, y, expiry]
        self.ruins = []           # [tile, expiry]
        self.sparks = []          # [x, y, expiry]
        self.rel = {}
        self.war = set()
        self.weary = {}
        self.temper = [self.rng.uniform(0.5, 1.8) for _ in range(TRIBES)]
        self.owner = [-1] * N
        self.births = 0
        self.genocide = False
        self.hunt = None          # (attacking village, target village) while genocide is on
        self.pings = []           # [person, expiry]: ring around the newly infected
        self._place()
        self._territory()

    # ---- map
    def _gen(self):
        rng = self.rng
        for _ in range(30):
            elev = _fbm(rng, (9, 5, 3), (1, .5, .25))
            veg = _fbm(rng, (5, 3, 2), (1, .6, .3))
            for t in range(N):
                dx, dy = (t % GW - GW / 2) / (GW / 2), (t // GW - GH / 2) / (GH / 2)
                elev[t] -= 0.3 * (dx * dx + dy * dy) ** 1.6
            se, sv = sorted(elev), sorted(veg)
            sea, peak = se[int(N * rng.uniform(0.25, 0.35))], se[int(N * 0.97)]
            woods = sv[int(N * rng.uniform(0.62, 0.72))]
            terr = [WATER if e < sea else MOUNT if e > peak else FOREST if v > woods else PLAIN
                    for e, v in zip(elev, veg)]
            self.terr = terr
            main = self._component()
            if len(main) > N * 0.5:
                break
        self.mainland = main
        self.wood = [3 if v == FOREST else 0 for v in self.terr]
        self.wild = [v == FOREST for v in self.terr]
        self.var = [rng.random() for _ in range(N)]
        self.stump = [0] * N

    def _component(self):
        seen, best = [False] * N, []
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
        return set(best)

    def passable(self, t):
        return self.terr[t] in (PLAIN, FOREST)

    def _dijkstra(self, src, stop=None):
        dist = {src: 0.0}
        par = {src: None}
        heap = [(0.0, src)]
        done = set()
        terr, var, foot = self.terr, self.var, self.foot
        while heap:
            d, u = heapq.heappop(heap)
            if u in done:
                continue
            done.add(u)
            if u == stop:
                break
            ux, uy = u % GW, u // GW
            for v in NB8[u]:
                if v in done or terr[v] in (WATER, MOUNT):
                    continue
                vx, vy = v % GW, v // GW
                step = 1.0
                if vx != ux and vy != uy:
                    if terr[ux + vy * GW] in (WATER, MOUNT) or terr[vx + uy * GW] in (WATER, MOUNT):
                        continue
                    step = 1.42
                c = (1.0 if terr[v] != FOREST else 1.6) + 0.5 * var[v]
                if foot[v] > ROAD:
                    c *= 0.6
                nd = d + step * c
                if nd < dist.get(v, 1e9):
                    dist[v] = nd
                    par[v] = u
                    heapq.heappush(heap, (nd, v))
        return dist, par

    def route(self, a, b):
        """Tiles from a to b (inclusive), or None."""
        if a == b:
            return [b]
        dist, par = self._dijkstra(b, stop=a)
        if a not in par:
            return None
        path = [a]
        while path[-1] != b:
            path.append(par[path[-1]])
        return path

    def _site_score(self, t):
        sc = 0.0
        for v in NB8[t] + [u for n in NB8[t] for u in NB8[n]]:
            sc += {PLAIN: 1.0, FOREST: 0.7, WATER: 0.2, MOUNT: 0.0}[self.terr[v]]
        return sc

    def _place(self):
        rng = self.rng
        cands = [t for t in self.mainland if self.terr[t] == PLAIN and
                 all(self.passable(v) for v in NB8[t]) and len(NB8[t]) == 8]
        if len(cands) < TRIBES:
            cands = [t for t in self.mainland if self.terr[t] == PLAIN]
        chosen = [rng.choice(cands)]
        while len(chosen) < TRIBES:
            chosen.append(max(rng.sample(cands, min(200, len(cands))),
                              key=lambda t: min(_tdist(t, c) for c in chosen) + rng.random()))
        for i, t in enumerate(chosen):
            v = self._found(t, i)
            v.capital = True
            for _ in range(5):
                cx, cy = _center(t)
                p = Person(self, v, cx, cy)
                p.x, p.y = p.spot()
                self.people.append(p)

    def _found(self, tile, tribe):
        v = Village(len(self.villages), tile, tribe)
        self.villages.append(v)
        self._clear(tile)
        v.houses.append(tile)
        return v

    def _clear(self, t):
        if self.terr[t] == FOREST:
            self.terr[t] = PLAIN
            self.wood[t] = 0
        self.field.pop(t, None)

    # ---- queries
    def used(self, t):
        return t in self.field or any(t in v.houses or t == v.building for v in self.villages if v.alive)

    def tribes_alive(self):
        return sorted({v.tribe for v in self.villages if v.alive})

    def at_war(self, a, b):
        return a != b and (min(a, b), max(a, b)) in self.war

    def _rel(self, a, b, d=0.0):
        k = (min(a, b), max(a, b))
        self.rel[k] = max(-100.0, min(100.0, self.rel.get(k, 0.0) + d))
        return self.rel[k]

    # ---- simulation
    def step(self):
        self.tick += 1
        rng = self.rng
        for v in self.villages:
            if v.alive:
                self._village(v)
        if self.genocide:
            self._genocide()
        for p in list(self.people):
            if p.alive:
                self._person(p)
            else:
                p.dead_t -= 1
                if p.dead_t <= 0:
                    self.graves.append([p.x, p.y, self.tick + 900])
                    self.people.remove(p)
        if self.tick % 15 == 0:
            self._territory()
            self._diplomacy()
        if self.tick % 30 == 0:
            self._nature()
        self.graves = [g for g in self.graves if g[2] > self.tick]
        self.ruins = [r for r in self.ruins if r[1] > self.tick]
        self.sparks = [s for s in self.sparks if s[2] > self.tick]
        self.pings = [g for g in self.pings if g[1] > self.tick and g[0].alive]
        if self.tick % 50 == 0:
            self._rebellion()
        if not any(p.alive for p in self.people):
            on = self.genocide
            self.__init__(seed=rng.randrange(1 << 30))
            self.genocide = on

    # ---- controls (call between steps)
    def give_aids(self):
        """Infect one random healthy villager, an adult if possible. False if there is none."""
        well = [p for p in self.people if p.alive and not p.sick]
        pool = [p for p in well if not p.child and p.state != "inside" and p.life - p.age > 1200] or \
            [p for p in well if not p.child] or well
        if not pool:
            return False
        p = self.rng.choice(pool)
        self._infect(p)
        self.pings.append([p, self.tick + 18])
        return True

    def set_genocide(self, on):
        """While on, the largest village hunts down the smallest, then the next smallest..."""
        self.genocide = bool(on)
        if not self.genocide:
            self.hunt = None
            for p in self.people:
                if p.alive and p.state == "hunt":
                    self._stand_down(p)

    def status(self):
        alive = [p for p in self.people if p.alive]
        out = {"people": len(alive), "sick": sum(p.sick for p in alive),
               "villages": sum(v.alive for v in self.villages), "births": self.births,
               "genocide": self.genocide, "hunt": None}
        if self.hunt:
            out["hunt"] = [len(v.people(self)) for v in self.hunt]
        return out

    def _village(self, v):
        rng = self.rng
        folk = v.people(self)
        if not folk:
            self._abandon(v)
            return
        adults = [p for p in folk if not p.child]
        v.food -= 0.012 * len(adults) + 0.006 * (len(folk) - len(adults))
        if v.food < 0:
            v.food = 0
            if rng.random() < 0.01:
                self._die(rng.choice(folk))  # famine
        cap = 3 * len(v.houses)
        if self.tick % 12 == v.id % 12 and len(adults) >= 2:
            self._matchmake(v, folk, adults, cap)
        want_fields = min(5, 2 + len(adults) // 3)
        if len(v.fields) < want_fields and self.tick % 20 == 0:
            t = self._free_tile(v, 2.2, 3.7, plain_only=True)
            if t is not None:
                self.field[t] = [v, 2 if self.tick < 50 else 0]
                v.fields.append(t)
        if v.building is None and len(folk) >= cap - 1 and v.wood >= 5 and len(v.houses) < 5:
            t = self._free_tile(v, 1.4, 2.0)
            if t is not None:
                v.building, v.build_left = t, 24
                v.wood -= 5
                self._clear(t)
        if self.hunt and v in self.hunt:
            return                # under attack / busy attacking: no settlers, traders or raids
        if v.cool > 0:
            v.cool -= 1
        elif len(adults) >= 4:
            self._ambition(v, adults)

    def _free_tile(self, v, rmin, rmax, plain_only=False):
        cands = []
        vx, vy = v.tile % GW, v.tile // GW
        r = int(rmax) + 1
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                x, y = vx + dx, vy + dy
                if not (0 <= x < GW and 0 <= y < GH):
                    continue
                t = x + y * GW
                d = math.hypot(dx, dy)
                if not rmin <= d <= rmax or self.used(t) or not self.passable(t):
                    continue
                if plain_only and self.terr[t] != PLAIN:
                    continue
                if self.owner[t] not in (-1, v.tribe):
                    continue
                cands.append((d + self.rng.random() * 0.8, t))
        return min(cands)[1] if cands else None

    def _ambition(self, v, adults):
        rng = self.rng
        v.cool = rng.randint(100, 220)
        idle = [p for p in adults if p.state == "idle" and not p.wounded]
        # war party
        foes = [o for o in self.villages if o.alive and self.at_war(v.tribe, o.tribe)]
        if foes and len(idle) >= 3:
            tgt = min(foes, key=lambda o: _tdist(o.tile, v.tile))
            if _tdist(tgt.tile, v.tile) < 16:
                n = min(len(idle) - 1, 2 + len(adults) // 4, 5)
                path = self.route(v.tile, tgt.tile)
                if path:
                    for i, p in enumerate(idle[:n]):
                        p.soldier = True
                        p.hp = p.maxhp = 4
                        self._go(p, path[:], "raid", delay=i * 3)
                        p.target = tgt
                    return
        # settlers
        mine = sum(1 for o in self.villages if o.alive and o.tribe == v.tribe)
        if len(adults) >= 6 and v.food > 20 and v.wood >= 4 and mine < 3 and len(idle) >= 3:
            site = self._site(v)
            if site is not None:
                path = self.route(v.tile, site)
                if path:
                    v.food -= 10
                    v.wood -= 4
                    for i, p in enumerate(idle[:3]):
                        p.carry = "wood" if i == 0 else "food"
                        self._go(p, path[:], "settle", delay=i * 2)
                        p.target = site
                    return
        # trade
        partners = [o for o in self.villages if o.alive and o is not v and not self.at_war(v.tribe, o.tribe)
                    and _tdist(o.tile, v.tile) < 14]
        if partners and idle and v.food > 15 and rng.random() < 0.6:
            o = rng.choice(partners)
            path = self.route(v.tile, o.tile)
            if path:
                p = idle[0]
                p.carry = "food"
                v.food -= 4
                self._go(p, path, "trade")
                p.target = o

    def _site(self, v):
        rng = self.rng
        others = [o.tile for o in self.villages if o.alive] + \
                 [p.target for p in self.people if p.task == "settle" and p.alive]
        best, bv = None, -1e9
        for t in self.mainland:
            d = _tdist(t, v.tile)
            if not 4.5 <= d <= 9 or self.terr[t] != PLAIN or self.used(t):
                continue
            if self.owner[t] not in (-1, v.tribe) or any(_tdist(t, o) < 4.5 for o in others if isinstance(o, int)):
                continue
            s = self._site_score(t) - d * 0.4 + rng.random() * 2
            if s > bv:
                best, bv = t, s
        return best if bv > 12 else None

    def _abandon(self, v):
        v.alive = False
        for t in v.houses:
            self.ruins.append([t, self.tick + 1500])
        for t in v.fields:
            self.field.pop(t, None)
        v.houses, v.fields, v.building = [], [], None
        if not any(o.alive and o.tribe == v.tribe for o in self.villages):
            self._extinct(v.tribe)

    def _extinct(self, tribe):
        for k in [k for k in self.war if tribe in k]:
            self.war.discard(k)
        for k in [k for k in self.rel if tribe in k]:
            del self.rel[k]

    # ---- people
    def _go(self, p, path, task, delay=0):
        p.path, p.pi, p.task, p.state = path, 0, task, "go"
        p.timer = delay
        p.sitting = False

    def _ground(self, t):
        """t, or the closest walkable tile if t is water or rock (house fronts can hang over the shore)."""
        return t if t in self.mainland else min(self.mainland, key=lambda n: (_tdist(n, t), n))

    def _go_home(self, p):
        here = self._ground(p.tile)
        path = self.route(here, p.home.tile) if p.home.alive else None
        if path is None:
            homes = [v for v in self.villages if v.alive and v.tribe == p.tribe]
            if not homes:
                self._die(p)
                return
            p.home = min(homes, key=lambda v: _tdist(v.tile, p.tile))
            path = self.route(here, p.home.tile)
            if path is None:
                self._die(p)
                return
        p.path, p.pi, p.state = path, 0, "return"

    def _walk(self, p, speed):
        """Advance along p.path; True when the end is reached."""
        if p.pi >= len(p.path):
            return True
        t = p.path[p.pi]
        tx, ty = _center(t)
        tx += p.ox
        ty += p.oy
        if p.pi == len(p.path) - 1 and p.state in ("return",):
            tx, ty = p.spot()
        dx, dy = tx - p.x, ty - p.y
        d = math.hypot(dx, dy)
        if dx:
            p.face = 1 if dx > 0 else -1
        if d <= speed:
            p.x, p.y = tx, ty
            if p.pi > 0:
                u, w_ = p.path[p.pi - 1], t
                k = (min(u, w_), max(u, w_))
                self.efoot[k] = self.efoot.get(k, 0) + (0.5 if p.soldier else 1)
                self.foot[t] += 1
            p.pi += 1
            p.moved += d
            return p.pi >= len(p.path)
        p.x += dx / d * speed
        p.y += dy / d * speed
        p.moved += speed
        return False

    def _person(self, p):
        rng = self.rng
        p.age += 1
        if p.age > p.life:
            self._die(p)
            return
        if p.wounded and p.state == "idle" and rng.random() < 0.01:
            p.hp += 1
        # fighting overrides everything
        if not p.child and not (p.wounded) and p.state not in ("fight", "hunt", "inside"):
            foe = self._enemy_near(p, 30 if p.soldier else 18 if self._near_home(p) else 0)
            if foe:
                p.state, p.foe = "fight", foe
                p.sitting = False
                self._part(p)
        speed = SPEED * (0.4 if p.wounded else 0.7 if p.child else 1.0)
        s = p.state
        if s == "idle":
            if p.soldier:
                p.soldier = False
                p.maxhp = 3
                p.hp = min(p.hp, 3)
            tx, ty = p.spot()
            if math.hypot(tx - p.x, ty - p.y) > 2:
                d = math.hypot(tx - p.x, ty - p.y)
                p.x += (tx - p.x) / d * min(speed, d)
                p.y += (ty - p.y) / d * min(speed, d)
                p.moved += min(speed, d)
                p.face = 1 if tx > p.x else -1
                return
            p.timer -= 1
            if rng.random() < 0.02:
                p.sitting = not p.sitting
            if rng.random() < 0.03:
                p.face = -p.face
            if p.timer <= 0 and not p.child and not p.wounded:
                self._choose(p)
        elif s == "go":
            if p.timer > 0:
                p.timer -= 1
                return
            if self._walk(p, speed):
                self._arrive(p)
        elif s == "work":
            p.timer -= 1
            if p.timer <= 0:
                self._work_done(p)
        elif s in ("door", "inside", "family"):
            self._visit(p)
        elif s == "hunt":
            self._hunting(p, speed)
        elif s == "return":
            if self._walk(p, speed):
                v = p.home
                if p.carry == "food":
                    v.food += 7
                elif p.carry == "wood":
                    v.wood += 2
                p.carry = None
                p.state, p.task = "idle", None
                p.timer = rng.randint(8, 30)
        elif s == "fight":
            f = p.foe
            if f is None or not f.alive or f.wounded or math.hypot(f.x - p.x, f.y - p.y) > 40:
                p.foe = None
                nxt = self._enemy_near(p, 30 if p.soldier else 18)
                if nxt:
                    p.foe = nxt
                elif p.soldier and p.target is not None and p.target.alive and \
                        p.target.tribe != p.tribe and self.at_war(p.tribe, p.target.tribe):
                    path = self.route(p.tile, p.target.tile)
                    if path:
                        self._go(p, path, "raid")
                    else:
                        self._go_home(p)
                else:
                    self._go_home(p)
                return
            dx, dy = f.x - p.x, f.y - p.y
            d = math.hypot(dx, dy)
            p.face = 1 if dx > 0 else -1
            if d > 8:
                p.x += dx / d * min(speed, d - 7)
                p.y += dy / d * min(speed, d - 7)
                p.moved += speed
            elif rng.random() < 0.12:
                self._hit(p, f)

    def _hit(self, p, f):
        f.hp -= 1
        self.sparks.append([f.x, f.y - 6, self.tick + 3])
        k = (min(p.tribe, f.tribe), max(p.tribe, f.tribe))
        self.weary[k] = self.weary.get(k, 0) + 1
        if f.hp <= 0:
            self._die(f)
        elif f.wounded:
            f.foe = None
            f.carry = None
            self._part(f)
            self._go_home(f)

    # ---- couples
    def _matchmake(self, v, folk, adults, cap):
        """Send two free adults to a house of the village; they come out with a baby."""
        rng = self.rng
        if self.hunt and v is self.hunt[1]:
            return
        free = [p for p in adults if p.state == "idle" and not p.wounded and p.love_cool <= self.tick]
        well = [p for p in free if not p.sick]
        # a carrier looks for someone healthy even when food or room is short, or it would rarely spread
        carriers = [p for p in free if p.sick] if well else []
        couples = sum(1 for p in adults if p.partner is not None) // 2
        if len(free) < 2 or len(folk) + couples >= cap + (3 if carriers else 0):
            return
        if v.food <= 10 + len(folk) and not carriers:
            return
        taken = {p.house for p in adults if p.partner is not None}
        houses = [t for t in v.houses if t not in taken]
        if not houses:
            return
        if carriers:
            a, b = rng.choice(carriers), rng.choice(well)
        else:
            a, b = rng.sample(free, 2)
        house = rng.choice(houses)
        paths = [self.route(self._ground(p.tile), house) for p in (a, b)]
        if None in paths:
            return
        for p, q, path in ((a, b, paths[0]), (b, a, paths[1])):
            self._go(p, path, "love")
            p.partner, p.house = q, house

    def _part(self, p):
        """Call off p's visit (if any)."""
        q, p.partner, p.house = p.partner, None, None
        if q is not None and q.partner is p:
            q.partner = q.house = None
            if q.alive and (q.task == "love"):
                q.state, q.task, q.timer = "idle", None, 10

    def _visit(self, p):
        """At the door, inside, or just out again with the baby."""
        q, v = p.partner, p.home
        p.timer -= 1
        if p.state == "family":
            if p.timer <= 0:
                p.state, p.task, p.timer = "idle", None, self.rng.randint(8, 30)
            return
        if q is None or not q.alive or q.partner is not p or q.home is not v or p.house not in v.houses:
            self._part(p)
            p.state, p.task, p.timer = "idle", None, 10
        elif p.state == "door":
            if q.state == "door":
                p.state = q.state = "inside"
                p.timer = q.timer = INSIDE
            elif p.timer <= 0:    # stood up
                self._part(p)
                p.state, p.task, p.timer = "idle", None, 10
        elif p.timer <= 0:
            self._family(p, q)

    def _family(self, p, q):
        v = p.home
        cx, cy = _center(p.house)
        c = Person(self, v, cx, cy + 11, child=True)
        c.state = "family"
        c.timer = 9
        self.people.append(c)
        self.births += 1
        v.food = max(0.0, v.food - 2)
        sick = p.sick or q.sick
        for who, dx in ((p, -7), (q, 7), (c, 0)):
            if sick:
                self._infect(who)
            who.x, who.y = cx + dx, cy + (11 if who is c else 9)
            who.partner = who.house = None
            if who is not c:
                who.state, who.timer, who.face = "family", 9, 1 if dx < 0 else -1
            who.love_cool = self.tick + 150

    def _infect(self, p):
        if not p.sick:
            p.sick = True
            p.life = min(p.life, p.age + self.rng.randint(*SICK_LIFE))

    # ---- genocide
    def _ready(self, v):
        """Adults of v who can be sent hunting right now."""
        return [p for p in v.people(self) if not p.child and not p.wounded and p.partner is None and
                p.state in ("idle", "go", "work", "return") and
                p.task not in ("settle", "settle-wait", "trade", "raid")]

    def _genocide(self):
        """Pick attacker and target (kept until one of them is gone) and keep hunters coming."""
        live = [v for v in self.villages if v.alive and v.people(self)]
        if self.hunt:
            a, b = self.hunt
            if a not in live or b not in live:
                if b not in live and a in live:
                    a.food += 25  # plunder
                self.hunt = None
            elif self.tick % 25 == 0 and not self._hunters(a) and not self._ready(a):
                self.hunt = None  # nobody left who can fight: let another village take over
        if self.hunt is None:
            size = {v: len(v.people(self)) for v in live}
            able = [v for v in live if self._hunters(v) or self._ready(v)]
            if len(live) < 2 or not able:
                for p in self.people:
                    if p.alive and p.state == "hunt":
                        self._stand_down(p)
                return
            a = max(able, key=lambda v: (size[v], -v.id))
            b = min((v for v in live if v is not a), key=lambda v: (size[v], v.id))
            self.hunt = (a, b)
            for p in self.people:
                if p.alive and p.state == "hunt":
                    p.prey, p.path = None, []
                    if p.home is a:
                        p.hp = p.maxhp
                    else:
                        self._stand_down(p)
        elif self.tick % 25:
            return
        a, b = self.hunt
        adults = sum(1 for p in a.people(self) if not p.child)
        stay = min(adults - 1, max(1, adults // 4))   # someone has to feed the village
        want = adults - stay - len(self._hunters(a))
        ready = sorted(self._ready(a), key=lambda p: p.state != "idle")
        for i, p in enumerate(ready[:max(0, want)]):
            p.state, p.task, p.timer = "hunt", None, i * 2
            p.path, p.pi, p.prey, p.foe, p.target, p.carry = [], 0, None, None, None, None
            p.soldier, p.sitting = True, False
            p.hp = p.maxhp = HUNTER_HP

    def _hunters(self, v):
        return [p for p in self.people if p.alive and p.state == "hunt" and p.home is v]

    def _stand_down(self, p):
        p.prey = p.foe = None
        self._go_home(p)

    def _hunting(self, p, speed):
        if self.hunt is None or p.home is not self.hunt[0]:
            self._stand_down(p)
            return
        if p.timer > 0:
            p.timer -= 1
            return
        p.soldier = True
        f = p.prey
        if f is None or not f.alive or f.home is not self.hunt[1]:
            busy = {}
            for q in self._hunters(p.home):
                if q is not p and q.prey is not None:
                    busy[q.prey] = busy.get(q.prey, 0) + 1
            f = min((q for q in self.hunt[1].people(self)), default=None,
                    key=lambda q: math.hypot(q.x - p.x, q.y - p.y) + 20 * busy.get(q, 0))
            p.prey, p.path = f, []
            if f is None:
                return
        dx, dy = f.x - p.x, f.y - p.y
        d = math.hypot(dx, dy)
        if f.state == "inside" and d < 14:   # dragged out of the house
            q = f.partner
            self._part(f)
            for who in (f, q):
                if who is not None and who.alive:
                    who.state, who.task, who.timer = "idle", None, 5
        if d <= 9:
            p.path = []
            p.face = 1 if dx > 0 else -1
            if self.rng.random() < 0.2:
                self._hit(p, f)
            return
        speed *= 1.2
        if d > 26:
            goal = self._ground(f.tile)
            if not p.path or p.pi >= len(p.path) or (p.path[-1] != goal and self.tick % 8 == p.id % 8):
                p.path, p.pi = self.route(self._ground(p.tile), goal) or [], 0
                if len(p.path) > 1:
                    p.pi = 1
            if p.path:
                self._walk(p, speed)
                return
        # close (or no way round): straight at them
        p.path = []
        p.face = 1 if dx > 0 else -1
        p.x += dx / d * min(speed, d - 7)
        p.y += dy / d * min(speed, d - 7)
        p.moved += speed

    def _hostile(self, p, q):
        if self.hunt:
            a, b = self.hunt
            if (p.home is a and q.home is b and p.state == "hunt") or \
                    (p.home is b and q.home is a and q.state == "hunt"):
                return True
        return self.at_war(p.tribe, q.tribe)

    def _near_home(self, p):
        return _tdist(p.tile, p.home.tile) <= 3

    def _enemy_near(self, p, r):
        if r <= 0:
            return None
        best, bd = None, r
        for q in self.people:
            if q.alive and q is not p and not q.child and not q.wounded and q.state != "inside" and \
                    self._hostile(p, q):
                if not (p.soldier or q.soldier):
                    continue  # civilians don't start fights with civilians
                d = math.hypot(q.x - p.x, q.y - p.y)
                if d < bd:
                    best, bd = q, d
        return best

    def _choose(self, p):
        rng = self.rng
        v = p.home
        folk = len(v.people(self))
        # build
        if v.building is not None and not any(q.task == "build" and q.alive for q in self.people if q.home is v):
            path = self.route(p.tile, v.building)
            if path:
                self._go(p, path, "build")
                return
        need_food = v.food < 12 + 2.5 * folk
        need_wood = v.wood < 6
        opts = []
        ripe = [t for t in v.fields if t in self.field and self.field[t][1] >= 3]
        green = [t for t in v.fields if t in self.field and self.field[t][1] < 3]
        if ripe:
            opts += [("harvest", 5 if need_food else 2)]
        if green:
            opts += [("tend", 3 if need_food else 1)]
        opts += [("chop", 4 if need_wood else 2 if v.wood < 12 else 0.3)]
        opts += [("rest", 2.5)]
        r = rng.random() * sum(w for _, w in opts)
        for job, w in opts:
            r -= w
            if r <= 0:
                break
        if job == "rest":
            p.timer = rng.randint(15, 50)
            return
        if job in ("harvest", "tend"):
            t = rng.choice(ripe if job == "harvest" else green)
        else:
            t = self._tree(p)
            if t is None:
                p.timer = 20
                return
        path = self.route(p.tile, t)
        if path:
            self._go(p, path, job)
            p.target = t

    def _tree(self, p):
        busy = {q.target for q in self.people if q.task == "chop" and q.alive}
        best, bd = None, 6.5
        for t in range(N):
            if self.terr[t] == FOREST and self.wood[t] > 0 and t not in busy and \
                    self.owner[t] in (-1, p.tribe):
                d = _tdist(t, p.home.tile)
                if d < bd:
                    best, bd = t, d
        return best

    def _arrive(self, p):
        rng = self.rng
        task = p.task
        if task == "love":
            cx, cy = _center(p.house or p.home.tile)
            p.state, p.timer = "door", 60
            left = p.partner is None or p.partner.state != "door" or p.partner.x > cx
            p.x, p.y, p.face = cx + (-7 if left else 7), cy + 9, 1 if left else -1
        elif task in ("tend", "harvest", "chop", "build"):
            p.state = "work"
            p.timer = {"tend": 14, "harvest": 12, "chop": 18, "build": 30}[task]
            # stand beside the work, facing it
            cx, cy = _center(p.target if task != "build" else p.home.building or p.tile)
            p.x, p.y = cx - 7 * p.face, cy + 3
        elif task == "settle":
            self._settle(p)
        elif task == "trade":
            o = p.target
            if o.alive:
                o.food += 6
                if o.tribe != p.tribe:
                    self._rel(o.tribe, p.tribe, 4)
                p.home.wood += 1
            p.carry = "wood"
            self._go_home(p)
        elif task == "raid":
            o = p.target
            if o.alive and o.tribe != p.tribe and self.at_war(p.tribe, o.tribe):
                defenders = [q for q in o.people(self) if not q.child and not q.wounded and
                             q.state != "inside" and
                             _tdist(q.tile, o.tile) <= 3]
                if not defenders:
                    self._capture(o, p)
                    return
            self._go_home(p)
        else:
            self._go_home(p)

    def _work_done(self, p):
        rng = self.rng
        task, t = p.task, p.target
        if task == "tend":
            f = self.field.get(t)
            if f:
                f[1] = min(3, f[1] + 1)
        elif task == "harvest":
            f = self.field.get(t)
            if f and f[1] >= 3:
                f[1] = 0
                p.carry = "food"
        elif task == "chop":
            if self.terr[t] == FOREST and self.wood[t] > 0:
                self.wood[t] -= 1
                p.carry = "wood"
                if self.wood[t] == 0:
                    self.terr[t] = PLAIN
                    self.stump[t] = self.tick + 900
        elif task == "build":
            v = p.home
            if v.building is not None:
                v.build_left -= 30
                if v.build_left <= 0:
                    v.houses.append(v.building)
                    v.building = None
        self._go_home(p)

    def _settle(self, p):
        site = p.target
        group = [q for q in self.people if q.alive and q.task == "settle" and q.target == site]
        if any(q.state == "go" for q in group if q is not p):
            p.state = "work"   # wait for the others
            p.timer = 3
            p.task = "settle-wait"
            return
        ok = not self.used(site) and self.owner[site] in (-1, p.tribe) and \
            not any(o.alive and _tdist(o.tile, site) < 4 for o in self.villages)
        if not ok:
            for q in group:
                q.task = None
                self._go_home(q)
            return
        v = self._found(site, p.tribe)
        for q in group + [q for q in self.people if q.task == "settle-wait" and q.target == site]:
            q.home, q.task, q.carry = v, None, None
            q.state, q.timer = "idle", self.rng.randint(5, 20)
        self._territory()

    def _capture(self, v, p):
        old = v.tribe
        v.tribe = p.tribe
        v.capital = False
        v.cool = 150
        for q in self.people:
            if q.alive and q.home is v:
                q.tribe = p.tribe
                q.soldier = False
        for q in self.people:
            if q.alive and q.soldier and q.target is v:
                q.home, q.soldier, q.task, q.target = v, False, None, None
                q.state, q.timer = "idle", 20
        self._territory()
        if not any(o.alive and o.tribe == old for o in self.villages):
            self._extinct(old)
        elif not any(o.alive and o.tribe == old and o.capital for o in self.villages):
            max((o for o in self.villages if o.alive and o.tribe == old),
                key=lambda o: len(o.people(self))).capital = True

    def _die(self, p):
        self._part(p)
        p.alive = False
        p.dead_t = 25
        p.carry = None

    # ---- world processes
    def _territory(self):
        own = [-1] * N
        best = [1e9] * N
        for v in self.villages:
            if not v.alive:
                continue
            r = 2.2 + 0.3 * math.sqrt(len(v.people(self)))
            vx, vy = v.tile % GW, v.tile // GW
            R = int(r) + 1
            for dy in range(-R, R + 1):
                for dx in range(-R, R + 1):
                    x, y = vx + dx, vy + dy
                    if 0 <= x < GW and 0 <= y < GH:
                        d = math.hypot(dx, dy)
                        t = x + y * GW
                        if d <= r and d < best[t] and self.terr[t] != WATER:
                            best[t] = d
                            own[t] = v.tribe
        self.owner = own

    def _diplomacy(self):
        rng = self.rng
        alive = self.tribes_alive()
        contact = {}
        for t in range(N):
            f = self.owner[t]
            if f < 0:
                continue
            for u in NB4[t]:
                g = self.owner[u]
                if g > f:
                    contact[(f, g)] = contact.get((f, g), 0) + 1
        near = {}
        live = [v for v in self.villages if v.alive]
        for i, v in enumerate(live):
            for o in live[i + 1:]:
                if v.tribe != o.tribe:
                    k = (min(v.tribe, o.tribe), max(v.tribe, o.tribe))
                    near[k] = near.get(k, 0) + max(0.0, 11 - _tdist(v.tile, o.tile)) * 0.2
        for i, a in enumerate(alive):
            for b in alive[i + 1:]:
                k = (a, b)
                c = contact.get(k, 0)
                mood = (self.temper[a] + self.temper[b]) / 2
                r = self._rel(a, b, -(0.3 * min(c, 12) + near.get(k, 0)) * mood
                              - 0.03 * self._rel(a, b) + rng.uniform(-1.5, 1.5))
                if k in self.war:
                    self.weary[k] = self.weary.get(k, 0) + 0.2
                    if self.weary[k] > 30 and rng.random() < 0.05:
                        self.war.discard(k)
                        self.rel[k] = 15.0
                        for p in self.people:
                            if p.alive and p.soldier and p.tribe in k and p.state != "hunt":
                                p.foe = None
                                self._go_home(p)
                elif r < -35 and (c > 0 or near.get(k, 0) > 0.5):
                    self.war.add(k)
                    self.weary[k] = 0

    def _nature(self):
        rng = self.rng
        for f in self.field.values():
            if f[1] < 3 and rng.random() < 0.08:
                f[1] += 1
        for _ in range(40):
            t = rng.randrange(N)
            if self.terr[t] == FOREST and self.wood[t] < 3 and rng.random() < 0.3:
                self.wood[t] += 1
            elif self.terr[t] == PLAIN and self.wild[t] and not self.used(t) and self.foot[t] < 2 \
                    and self.stump[t] < self.tick and rng.random() < 0.05:
                self.terr[t] = FOREST
                self.wood[t] = 1
        self.efoot = {k: f * 0.97 for k, f in self.efoot.items() if f > 0.3}
        self.foot = [f * 0.97 for f in self.foot]

    def _rebellion(self):
        rng = self.rng
        alive = self.tribes_alive()
        free = [f for f in range(TRIBES) if f not in alive]
        if not free:
            return
        for tr in alive:
            mine = [v for v in self.villages if v.alive and v.tribe == tr]
            if len(mine) < 3 or rng.random() > 0.04 * (len(mine) - 2) + (0.1 if len(alive) == 1 else 0):
                continue
            cap = next((v for v in mine if v.capital), mine[0])
            far = [v for v in mine if v is not cap and len(v.people(self)) >= 4]
            if not far:
                continue
            reb = max(far, key=lambda v: _tdist(v.tile, cap.tile))
            new = free[0]
            region = [v for v in mine if v is not cap and _tdist(v.tile, reb.tile) < _tdist(v.tile, cap.tile)]
            for v in region:
                v.tribe = new
                for p in v.people(self):
                    p.tribe = new
                    if p.soldier and p.state != "hunt":
                        p.foe = None
                        self._go_home(p)
            reb.capital = True
            k = (min(tr, new), max(tr, new))
            self.temper[new] = rng.uniform(0.5, 1.8)
            self.rel[k] = -60
            self.war.add(k)
            self.weary[k] = 0
            self._territory()
            return

    # ---------------------------------------------------------------- rendering
    def render(self):
        self.frame += 1
        fr = self.frame
        img = Image.new("1", (GW * T, GH * T), 1)
        px = img.load()
        draw = ImageDraw.Draw(img)
        W_, H_ = GW * T, GH * T

        def put(gl, ox, oy, c=0, mirror=0):
            ox, oy = int(ox), int(oy)
            for dx, dy in gl:
                if mirror:
                    dx = mirror - 1 - dx
                x, y = ox + dx, oy + dy
                if 0 <= x < W_ and 0 <= y < H_:
                    px[x, y] = c

        def halo(gl, ox, oy, mirror=0):
            ox, oy = int(ox), int(oy)
            for dx, dy in gl:
                if mirror:
                    dx = mirror - 1 - dx
                for ex in (-1, 0, 1):
                    for ey in (-1, 0, 1):
                        x, y = ox + dx + ex, oy + dy + ey
                        if 0 <= x < W_ and 0 <= y < H_:
                            px[x, y] = 1
            put(gl, ox, oy, 0, mirror)

        def negative(gl, ox, oy, mirror=0):
            """White sprite in a solid black silhouette, itself edged in white."""
            ox, oy = int(ox), int(oy)
            pts = {(ox + (mirror - 1 - dx if mirror else dx), oy + dy) for dx, dy in gl}
            for rad, c in ((3, 1), (2, 0)):
                for x, y in pts:
                    for ex in range(-rad, rad + 1):
                        for ey in range(-rad, rad + 1):
                            if abs(ex) + abs(ey) <= rad + 1 and 0 <= x + ex < W_ and 0 <= y + ey < H_:
                                px[x + ex, y + ey] = c
            for x, y in pts:
                if 0 <= x < W_ and 0 <= y < H_:
                    px[x, y] = 1

        terr = self.terr
        # water + coast
        for t in range(N):
            x, y = t % GW, t // GW
            ox, oy = x * T, y * T
            if terr[t] == WATER:
                if (x * 7 + y * 5) % 6 == 0:
                    put(WAVE, ox + 4 + (fr // 4 + x) % 3, oy + 6)
                for n in NB4[t]:
                    if terr[n] != WATER:
                        nx, ny = n % GW, n // GW
                        if nx != x:
                            ex = ox + T - 1 if nx > x else ox
                            draw.line((ex, oy, ex, oy + T - 1), fill=0)
                        else:
                            ey = oy + T - 1 if ny > y else oy
                            draw.line((ox, ey, ox + T - 1, ey), fill=0)

        # roads: dotted
        for (u, v), f in self.efoot.items():
            if f >= ROAD:
                (ax, ay), (bx, by) = _center(u), _center(v)
                n = int(max(abs(bx - ax), abs(by - ay)))
                for i in range(0, n + 1, 2):
                    xx, yy = int(ax + (bx - ax) * i / max(n, 1)), int(ay + (by - ay) * i / max(n, 1)) + 3
                    if 0 <= xx < W_ and 0 <= yy < H_:
                        px[xx, yy] = 0

        # borders between tribes / wilderness (dotted)
        own = self.owner
        for t in range(N):
            f = own[t]
            if f < 0:
                continue
            x, y = t % GW, t // GW
            ox, oy = x * T, y * T
            for n in NB4[t]:
                if own[n] != f and terr[n] != WATER:
                    nx, ny = n % GW, n // GW
                    if nx != x:
                        ex = ox + T - 1 if nx > x else ox
                        for i in range(0, T, 4):
                            px[ex, oy + i] = 0
                    else:
                        ey = oy + T - 1 if ny > y else oy
                        for i in range(0, T, 4):
                            px[ox + i, ey] = 0

        # fields: furrows, sprouts, stalks, ripe ears
        for t, (v, st) in self.field.items():
            ox, oy = (t % GW) * T, (t // GW) * T
            for ry in (7, 14):
                for i in range(1, 15, 3):
                    px[ox + i, oy + ry] = 0
                for cx in (3, 8, 13):
                    if st >= 1:
                        px[ox + cx, oy + ry - 1] = 0
                    if st >= 2:
                        px[ox + cx, oy + ry - 2] = 0
                        px[ox + cx, oy + ry - 3] = 0
                    if st >= 3:
                        px[ox + cx - 1, oy + ry - 4] = 0
                        px[ox + cx + 1, oy + ry - 4] = 0
                        px[ox + cx, oy + ry - 5] = 0

        # mountains, trees, stumps (back to front)
        for t in range(N):
            x, y = t % GW, t // GW
            ox, oy = x * T, y * T
            v = terr[t]
            r = self.var[t]
            if v == MOUNT:
                put(PEAK, ox + 2, oy + 8)
            elif v == FOREST:
                w = self.wood[t]
                kind = FIR if r < 0.55 else OAK
                gl = kind[max(0, w - 1)]
                gw = max(dx for dx, _ in gl) + 1
                gh = max(dy for _, dy in gl) + 1
                put(gl, ox + (T - gw) // 2 + int(r * 3) - 1, oy + T - gh)
            elif self.stump[t] > self.tick:
                put(STUMP, ox + 5, oy + 12)

        for t, _ in self.ruins:
            put(RUIN, (t % GW) * T + 1, (t // GW) * T + 4)
        for gx, gy, _ in self.graves:
            halo(GRAVE, gx - 2, gy - 6)

        # houses
        for v in self.villages:
            if not v.alive:
                continue
            for t in v.houses:
                halo(HOUSES[v.tribe], (t % GW) * T + 1, (t // GW) * T + 1)
            if v.building is not None:
                put(SCAFFOLD, (v.building % GW) * T + 1, (v.building // GW) * T + 1)
            ox, oy = (v.tile % GW) * T, (v.tile // GW) * T
            fx, fy = ox + 13, oy - (9 if v.capital else 4)
            halo(FLAGS[v.tribe], fx, fy)
            if v.capital:  # taller pole
                halo(_g(["#"] * 5), fx, fy + 8)

        # a couple inside: heart over the house. Village being wiped out: houses on fire
        for h, p in {p.house: p for p in self.people if p.alive and p.state == "inside" and p.house is not None}.items():
            hx, hy = (h % GW) * T + 4, max(1, (h // GW) * T - 5 - fr % 2)
            if p.sick or (p.partner and p.partner.sick):
                negative(SKULL, hx + 6, max(2, hy - 1))
                hx -= 5
            halo(HEART, hx, hy)
        if self.hunt and any(_tdist(p.tile, self.hunt[1].tile) <= 4 for p in self._hunters(self.hunt[0])):
            for i, t in enumerate(self.hunt[1].houses):
                halo(FIRE[(fr + i) % 2], (t % GW) * T + 3, max(0, (t // GW) * T - 5))

        # people, back to front; the sick (a white skeleton in a black silhouette) on top
        banner = min((p.id for p in self._hunters(self.hunt[0])), default=None) if self.hunt else None
        for p in sorted(self.people, key=lambda q: (q.alive and q.sick, q.y)):
            show = negative if p.sick else halo
            if p.alive and p.state == "inside":
                continue
            x, y = int(p.x) - 3, int(p.y) - 9
            m = 7 if p.face < 0 else 0
            if not p.alive:
                halo(CORPSE, x - 1, y + 7, 10 if p.face < 0 else 0)
                continue
            if p.child:
                if p.sick:
                    negative([(dx, dy + 6) for dx, dy in CHILD if dy > 1] + [(dx, dy + 3) for dx, dy in SKULL_SMALL],
                             x, y, 5 if m else 0)
                else:
                    halo(CHILD, x, y + 4, m)
                continue
            if p.wounded:
                if p.sick:
                    negative([g for g in WOUNDED if g[1] > 4] + [(dx, dy - 2) for dx, dy in SKULL], x, y, m)
                    halo(PLUS, x + 2, y - 8)
                else:
                    halo(WOUNDED, x, y, m)
                    halo(PLUS, x + 2, y - 3)
                continue
            phase = fr % 2
            moving = p.state in ("go", "return") and p.timer <= 0 or \
                (p.state == "fight" and p.foe and math.hypot(p.foe.x - p.x, p.foe.y - p.y) > 8)
            stab = p.state == "hunt" and p.prey and math.hypot(p.prey.x - p.x, p.prey.y - p.y) <= 10
            if p.state == "work":
                pose = {"tend": "hoe", "harvest": "hoe", "chop": "axe", "build": "axe"}.get(p.task)
                body = BODY[(pose or "walk2") + ("1" if phase else "2")] if pose else BODY["stand"]
            elif p.state == "fight":
                body = BODY["stab1" if phase else "stab2"] if not moving else BODY["spear1" if phase else "spear2"]
            elif stab:
                body = BODY["stab1" if phase else "stab2"]
            elif moving and p.soldier or p.state == "hunt":
                body = BODY["spear1" if phase else "spear2"]
            elif moving and p.carry:
                body = BODY["carry1" if phase else "carry2"]
            elif moving:
                body = BODY["walk1" if phase else "walk2"]
            elif p.state == "idle" and p.sitting:
                body = BODY["sit"]
            else:
                body = BODY["stand"]
            sit = p.state == "idle" and p.sitting and not moving
            head_y = y + (2 if sit else 0)
            head = [(dx, dy - 4) for dx, dy in SKULL] if p.sick else HEADS[p.tribe]
            up = 4 if p.sick else 0
            gl = [(dx, dy + 3) for dx, dy in body] + [(dx, dy + (2 if sit else 0)) for dx, dy in head]
            if p.soldier and p.state != "fight" and not stab:
                gl += [(dx, dy - 3 + k) for dx, dy in SPEAR_TIP for k in ((0, -3) if up else (0,))]
            if p.carry and moving and not p.soldier:
                gl += [(dx, dy - 4 - up) for dx, dy in LOAD[p.carry]] if up else \
                    [(dx, dy - 3) for dx, dy in LOAD[p.carry]]
            show(gl, x, y, m)
            if p.state == "idle" and sit and (fr // 3 + p.id) % 7 == 0:
                halo(ZZZ, x + 6, head_y - 6)
            if p.id == banner:
                halo(FLAGS[p.tribe], x + (6 if m == 0 else 0), y - 11)

        for sx, sy, _ in self.sparks:
            halo(SPARK, sx - 2, sy - 2)

        for p, until in self.pings:
            rad = 15 + (until - self.tick) % 6
            for k in (0, 1):
                draw.ellipse((p.x - rad - k, p.y - 7 - rad - k, p.x + rad + k, p.y - 7 + rad + k), outline=0)

        out = Image.new("1", (400, 300), 1)
        out.paste(img, (OX, OY))
        return out

    def stats(self):
        alive = [p for p in self.people if p.alive]
        by = {}
        for v in self.villages:
            if v.alive:
                by.setdefault(v.tribe, [0, 0])[0] += 1
        for p in alive:
            by.setdefault(p.tribe, [0, 0])[1] += 1
        states = {}
        for p in alive:
            k = "hunter" if p.state == "hunt" else "child" if p.child else "wounded" if p.wounded else "soldier" if p.soldier else (p.task or p.state)
            states[k] = states.get(k, 0) + 1
        return (f"t={self.tick} " + " ".join(f"T{t}:{n}v/{c}p" for t, (n, c) in sorted(by.items())) +
                f" graves={len(self.graves)} war={sorted(self.war)} births={self.births}"
                f" sick={sum(p.sick for p in alive)} genocide={'on' if self.genocide else 'off'} {states}")
