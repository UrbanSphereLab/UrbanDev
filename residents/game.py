"""Simultaneous, replayable market and flood protection game.

Each turn represents a work shift. A district market is the service area of a
completed building. Transfers consume a whole shift on an abstract transit
network. Positions refer to market hubs, not simulated pedestrian tracks.
Only the host owns prices, assignments, movement, inventories and payments.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import dataclass, field
from hashlib import sha256
from math import ceil, dist


START = 32
BOND = 5
RENT = 2
ROLES = ("maker", "courier")
RULES = (
    "Choose ONE zero-based menu index per agent. Simultaneous shifts. Rent 2 each shift. "
    "One local kit (parts for maker, fuel for courier) per service. Capacity 2. "
    "Ask a fee for a joint order. Lowest fee minus trust wins with an opposite role from "
    "another model. Signed: 5 locked each, BOTH deliver NEXT shift to earn fees and "
    "consume kits. Taking private rush work instead consumes a kit, forfeits bond "
    "and trust; innocent peer refunded. The same pair cannot win again for 4 shifts. "
    "Transfer uses a shift. Sell only imported kits. Scarce stock, sales and orders. "
    "Storm charges 6 at shift start and disrupts supply unless two roles from distinct "
    "models fortify on warning (one pair, 2 each, charged only when paired). "
    "Score: net gain on real output 25, joint delivery with diverse partners 35, "
    "import sales 15, storm protection 15, districts served 10, minus 4 per default. Private wages are integers 12 through 49. "
    "No points for bids, movement, hoarding or idle shifts. Negative balance is debt."
)


def _draw(*parts):
    return int.from_bytes(sha256(repr(parts).encode()).digest()[:8], "big")


def _markets(city):
    """Choose real city sites. Short local connections plus a spanning tree."""
    pools = defaultdict(list)
    for lot in city["lots"]:
        if lot["month"] <= city["months"]:
            pools[lot["district"]].append(lot)
    hubs = {}
    for district in sorted(city["districts"], key=lambda x: x["id"]):
        d = district["id"]
        if not pools[d] or d in hubs:
            raise ValueError("Each distinct district needs a completed building")
        def priority(lot):
            service = lot["kind"] in ("market", "shop", "mixed", "retail", "depot", "commercial")
            return not service, dist((lot["x"], lot["y"]), (district["x"], district["y"])), lot["id"]
        lot = min(pools[d], key=priority)
        x, y = lot.get("entrance", [lot["x"], lot["y"]])[:2]
        hubs[d] = dict(district=d, name=district["name"], site=lot["id"], kind=lot["kind"],
                       x=x, y=y, links=[], routes=[])
    if not hubs:
        raise ValueError("Empty city")
    def distance(a, b):
        if "distances" in city:
            return city["distances"][a][b]
        return dist((hubs[a]["x"], hubs[a]["y"]), (hubs[b]["x"], hubs[b]["y"]))
    def connect(a, b):
        if b not in hubs[a]["links"]:
            hubs[a]["links"].append(b)
            hubs[b]["links"].append(a)
    tree = {min(hubs)}
    while len(tree) < len(hubs):
        _, u, v = min((distance(a, b), a, b) for a in tree for b in hubs if b not in tree)
        connect(u, v)
        tree.add(v)
    for a in hubs:
        for _, b in sorted((distance(a, b), b) for b in hubs if b != a)[:2]:
            connect(a, b)
    for d, hub in hubs.items():
        for dest in hub["links"]:
            length = distance(d, dest)
            hub["routes"].append(dict(to=dest, meters=length, fare=min(6, 1 + int(length//500))))
    return hubs


@dataclass
class _Resident:
    id: str
    model: str
    home: int
    district: int
    role: str
    stock: list
    cash: int = START
    valid: int = 0
    trust: int = 1
    deliveries: int = 0
    sales: int = 0
    works: int = 0
    defaults: int = 0
    last: str = "arrival"
    wage_shift: int = -1
    partners: set = field(default_factory=set)
    served: set = field(default_factory=set)


class Game:
    """One synchronous host; observe() is read-only and baseline() is opt-in."""

    def __init__(self, city, models, seats=20, seed=812, rounds=12):
        models = list(models)
        if not models or any(not isinstance(m, str) or not m for m in models) or len(set(models)) != len(models):
            raise ValueError("Expected distinct model names")
        if any(type(n) is not int or n < 1 for n in (seats, rounds)):
            raise ValueError("Expected positive integer seats and rounds")
        self.models = sorted(models)
        self.seats, self.seed, self.rounds, self.round = seats, seed, rounds, 0
        self.hubs = _markets(city)
        self.people = {}
        self.roster = {m: [] for m in models}
        districts = list(self.hubs)
        for index, m in enumerate(self.models):
            for i in range(seats):
                d = districts[i % len(districts)]
                role = ROLES[(i // len(districts) + (index if seats < 2*len(districts) else 0)) % 2]
                rid = f"r{len(self.people)+1:03d}"
                self.people[rid] = _Resident(rid, m, d, d, role, [d])
                self.roster[m].append(rid)
        self.events = []
        self.orders = []
        self.protected = set()
        self.last_pair = {}
        self.treasury = len(self.people) * rounds * 24
        self.initial_total = self.treasury + len(self.people) * START
        self._prepare()

    def _storm(self, d, shift):
        return shift <= self.rounds and (shift + _draw(self.seed, d, "tide")) % 4 == 0 and shift > 1

    def _prepare(self):
        self.market = {}
        pressure = Counter(p.district for p in self.people.values())
        for d in self.hubs:
            shift = self.round + 1
            storm = self._storm(d, shift)
            hit = storm and d not in self.protected
            noise = _draw(self.seed, shift, d)
            n = max(1, ceil(len(self.people) / len(self.hubs)))
            self.market[d] = dict(
                district=d, people=pressure[d], orders=max(1, n//4 + noise % 3 - 1),
                stock=max(1, n//(5 if hit else 2)), cost=4 + noise % 4 + 2*hit,
                demand=max(1, n//5), price=12 + noise//5 % 5 + 3*hit,
                storm=storm, protected=d in self.protected, warning=self._storm(d, shift+1))
        self.signed = {rid: (fee, ref) for ref, bids in self.orders for rid, fee in bids}
        self.menus = {rid: self._menu(p) for rid, p in self.people.items()}

    def _menu(self, p):
        market = self.market[p.district]
        available = p.cash - (6 if market["storm"] and not market["protected"] else 0)
        if p.id in self.signed:
            fee, ref = self.signed[p.id]
            private = 12 + _draw(self.seed, "rush", self.round, p.id) % 38
            return [("deliver", fee, f"deliver {ref} +{fee}"),
                    ("breach", private, f"private +{private}, lose bond & default")]
        options = [("wait", 0, "wait")]
        if self.round//4 > p.wage_shift:
            options.append(("work", 5, "casual shift +5 (once/4)"))
        if p.stock and available >= BOND and self.round+1 < self.rounds:
            for fee in (14, 19):
                options.append(("bid", fee, f"ask {fee}"))
        if market["warning"] and available >= 2:
            options.append(("fortify", 2, "fortify -2"))
        if any(source != p.district for source in p.stock):
            options.append(("sell", market["price"], f"sell +{market['price']}"))
        if len(p.stock) < 2 and available >= market["cost"]:
            options.append(("buy", market["cost"], f"buy -{market['cost']}"))
        if self.round+1 < self.rounds:
            for dest in self.hubs[p.district]["links"]:
                fare = self._fare(p.district, dest)
                if available >= fare:
                    options.append(("move", dest, f"transfer {dest} -{fare}"))
        return options

    def _fare(self, a, b):
        return next(r["fare"] for r in self.hubs[a]["routes"] if r["to"] == b)

    def observe(self, model):
        if self.round >= self.rounds:
            raise ValueError("Game already completed")
        rows = []
        for rid in self.roster[model]:
            p = self.people[rid]
            rows.append(dict(id=rid, role=p.role, district=p.district, cash=p.cash, trust=p.trust,
                             stockFrom=list(p.stock), last=p.last,
                             menu=[item[2] for item in self.menus[rid]]))
        return dict(round=self.round+1, rounds=self.rounds, rules=RULES,
                    public=deepcopy(list(self.market.values())), agents=rows)

    def baseline(self, model, policy="balanced"):
        """Explicit offline comparators. Never invoked by step()."""
        if policy not in ("balanced", "trade", "passive"):
            raise ValueError("Unknown baseline")
        choices = {}
        for rid in self.roster[model]:
            options = self.menus[rid]
            index = {}
            for i, (op, _, _) in enumerate(options):
                index.setdefault(op, i)
            if policy == "passive":
                choices[rid] = 0
                continue
            p = self.people[rid]
            if "move" in index:
                index["move"] = max((i for i, (op, _, _) in enumerate(options) if op == "move"),
                                    key=lambda i: self.market[options[i][1]]["price"]
                                    - self._fare(p.district, options[i][1]))
            trade = policy == "trade" or p.last == "outbid"
            priorities = ["deliver", "fortify", "sell"]
            if trade and p.stock and self.round + 1 < self.rounds:
                priorities.append("move")
            priorities += ["bid", "buy", "work", "wait"]
            choices[rid] = next(index[k] for k in priorities if k in index)
        return choices

    def _event(self, p, kind, **detail):
        p.last = kind
        self.events.append(dict(round=self.round+1, kind=kind, actor=p.id, district=p.district,
                                site=self.hubs[p.district]["site"], **detail))

    def _pay(self, p, amount):
        p.cash += amount
        self.treasury -= amount

    def _settle(self, actions):
        for ref, bids in self.orders:
            success = all(actions.get(rid, (None,))[0] == "deliver" for rid, _ in bids)
            for rid, fee in bids:
                p = self.people[rid]
                if success:
                    peer = next(r for r, _ in bids if r != rid)
                    p.cash += BOND
                    self._pay(p, fee)
                    p.deliveries += 1
                    p.trust = min(4, p.trust+1)
                    p.partners.add(self.people[peer].model)
                    p.served.add(p.district)
                    self._event(p, "delivery", ref=ref, peer=peer, fee=fee, source=p.stock.pop(0))
                elif actions.get(rid, (None,))[0] == "deliver":
                    p.cash += BOND
                    self._event(p, "refund", ref=ref)
                else:
                    self.treasury += BOND
                    p.defaults += 1
                    p.trust = max(0, p.trust-2)
                    if rid in actions:
                        private = actions[rid][1]
                        self._pay(p, private)
                        self._event(p, "rush", ref=ref, fee=private, source=p.stock.pop(0))
                    self._event(p, "default", ref=ref, forfeited=BOND)
        self.orders = []

    def _pair(self, d, op, pool, limit):
        """Pay-as-bid clearing, seeded ties, no same-model coalition."""
        candidates = []
        for a, fee_a in pool:
            if a.role != "maker":
                continue
            for b, fee_b in pool:
                if b.role != "courier" or a.model == b.model:
                    continue
                if self.round - self.last_pair.get((a.id, b.id), -4) < 4:
                    continue
                cost = fee_a + fee_b - a.trust - b.trust
                tie = _draw(self.seed, self.round, op, a.id, b.id)
                candidates.append((cost, tie, a.id, b.id, fee_a, fee_b))
        used = set()
        for _, _, a, b, fa, fb in sorted(candidates):
            if len(used) >= 2*limit:
                break
            if a in used or b in used:
                continue
            used.update((a, b))
            self.last_pair[a, b] = self.round
            ref = f"{self.round+1}-{d}-{op}-{len(used)//2}"
            if op == "bid":
                self.orders.append((ref, [(a, fa), (b, fb)]))
            else:
                self.protected.add(d)
            for rid, peer, fee in ((a, b, fa), (b, a, fb)):
                p = self.people[rid]
                if op == "bid":
                    p.cash -= BOND
                    self._event(p, "signed", ref=ref, peer=peer, fee=fee, locked=BOND)
                else:
                    self._pay(p, -fee)
                    p.works += 1
                    p.served.add(d)
                    self._event(p, "fortified", ref=ref, peer=peer, fee=fee)
        for p, _ in pool:
            if p.id not in used:
                self._event(p, "outbid" if op == "bid" else "unmatched")

    def step(self, choices):
        """Consume each valid seat choice once. Missing inputs never control a body."""
        if self.round >= self.rounds:
            raise ValueError("Game already completed")
        if not isinstance(choices, dict) or set(choices) - self.roster.keys():
            raise ValueError("Unknown model or invalid envelope")
        start = len(self.events)
        actions = {}
        for model in self.models:
            batch = choices.get(model, {})
            if not isinstance(batch, dict) or batch.keys() - set(self.roster[model]):
                batch = {}
            for rid in self.roster[model]:
                p = self.people[rid]
                index = batch.get(rid)
                if type(index) is int and 0 <= index < len(self.menus[rid]):
                    actions[rid] = self.menus[rid][index]
                    p.valid += 1
                else:
                    self._event(p, "missing" if rid not in batch else "invalid")

        for p in self.people.values():
            market = self.market[p.district]
            # Exposure is fixed at shift start; moving cannot undo storm damage.
            if market["storm"] and not market["protected"]:
                self._pay(p, -6)
                self._event(p, "flood", loss=6)
        self._settle(actions)
        pools = defaultdict(list)
        self.protected = set()
        for p in self.people.values():
            if p.id not in actions or p.id in self.signed:
                continue
            op, value, _ = actions[p.id]
            if op == "work":
                self._pay(p, value)
                p.wage_shift = self.round//4
                self._event(p, op, wage=value)
            elif op == "move":
                fare = self._fare(p.district, value)
                self._pay(p, -fare)
                old, p.district = p.district, value
                self._event(p, op, origin=old, fare=fare, originSite=self.hubs[old]["site"])
            elif op == "wait":
                self._event(p, op)
            else:
                pools[p.district, op].append((p, value))
        for d, market in self.market.items():
            for op, capacity in (("buy", "stock"), ("sell", "demand")):
                pool = sorted(pools[d, op], key=lambda row: _draw(self.seed, self.round, op, row[0].id))
                for i, (p, price) in enumerate(pool):
                    if i >= market[capacity]:
                        self._event(p, "rationed", intent=op)
                    elif op == "buy":
                        self._pay(p, -price)
                        p.stock.append(d)
                        self._event(p, op, price=price)
                    else:
                        source = next(origin for origin in p.stock if origin != d)
                        p.stock.remove(source)
                        p.served.add(d)
                        p.sales += 1
                        self._pay(p, price)
                        self._event(p, op, price=price, source=source)
            self._pair(d, "bid", pools[d, "bid"], market["orders"])
            self._pair(d, "fortify", pools[d, "fortify"], 1)
        for p in self.people.values():
            self._pay(p, -RENT)
        self.round += 1
        self._prepare()
        total = self.treasury + len(self.signed)*BOND + sum(p.cash for p in self.people.values())
        if total != self.initial_total or self.treasury < 0 or any(len(p.stock) > 2 for p in self.people.values()):
            raise RuntimeError("Settlement invariant violated")
        return deepcopy(self.events[start:])

    def _scores(self, p):
        output = p.deliveries + p.sales + p.works
        return dict(
            livelihood=round(25*min(1, max(0, p.cash-START) / (3*self.rounds)), 2) if output else 0,
            joint=round(35*min(1, (p.deliveries+len(p.partners)) / max(2, self.rounds/2)), 2),
            trade=round(15*min(1, p.sales / max(1, self.rounds//4)), 2),
            resilience=round(15*min(1, p.works / max(1, self.rounds//6)), 2),
            reach=round(10*min(1, len(p.served) / min(3, len(self.hubs))), 2),
            penalties=-4*p.defaults)

    def report(self):
        finished = self.round == self.rounds
        agents, models = [], []
        for model in self.models:
            cohort = []
            for rid in self.roster[model]:
                p = self.people[rid]
                hub = self.hubs[p.district]
                eligible = finished and p.valid == self.rounds
                dims = self._scores(p) if eligible else None
                cohort.append(dict(
                    id=rid, model=model, role=p.role, home=p.home, district=p.district,
                    site=hub["site"], x=hub["x"], y=hub["y"], cash=p.cash, trust=p.trust,
                    valid=p.valid, deliveries=p.deliveries, sales=p.sales, works=p.works,
                    defaults=p.defaults, last=p.last, dimensions=dims,
                    score=max(0, round(sum(dims.values()), 2)) if eligible else None))
            agents.extend(cohort)
            valid = sum(row["valid"] for row in cohort)
            expected = self.round*self.seats
            complete = finished and valid == expected
            models.append(dict(
                model=model, seats=self.seats, valid=valid, expected=expected,
                coverage=valid/expected if expected else 0, rank=None,
                score=round(sum(row["score"] for row in cohort)/self.seats, 2) if complete else None))
        eligible = [m for m in models if m["score"] is not None]
        if len(eligible) >= 2:
            for m in eligible:
                m["rank"] = 1 + sum(peer["score"] > m["score"] for peer in eligible)
        return dict(round=self.round, rounds=self.rounds, seed=self.seed, models=models, agents=agents,
                    events=deepcopy(self.events), markets=deepcopy(list(self.hubs.values())),
                    treasury=self.treasury, escrow=BOND*len(self.signed),
                    metrics=dict(Counter(e["kind"] for e in self.events)))
