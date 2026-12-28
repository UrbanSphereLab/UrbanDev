"""Exercise the standalone market host without model access or engine data."""
import json
from random import Random
import unittest

from island_harness.game import BOND, Game


def city(count=1):
    districts = [dict(id=i, name=f"Bay {i}", x=i*100, y=0) for i in range(count)]
    lots = [dict(id=f"L{i}", district=i, x=i*100, y=5, entrance=[i*100, 3, 0],
                 kind="market", month=1) for i in range(count)]
    # River crossing: the bus route is much longer than the straight line.
    distances = [[abs(a-b)*1500 for b in range(count)] for a in range(count)]
    return dict(districts=districts, lots=lots, months=5, distances=distances)


def choose(game, model, actions):
    menu = {a["id"]: a["menu"] for a in game.observe(model)["agents"]}
    return {rid: next(i for i, label in enumerate(menu[rid]) if label.startswith(action))
            for rid, action in actions.items()}


def order_game(rounds=2):
    game = Game(city(), ["left", "right"], seats=2, rounds=rounds)
    inputs = {"left": choose(game, "left", {"r001": "ask 14", "r002": "wait"}),
              "right": choose(game, "right", {"r003": "wait", "r004": "ask 19"})}
    game.step(inputs)
    return game


class MarketTests(unittest.TestCase):
    def test_real_sites_equal_roles_and_travel(self):
        g = Game(city(10), ["a", "b"])
        seats = g.observe("a")["agents"]
        self.assertEqual({(p["district"], p["role"]) for p in seats},
                         {(i, role) for i in range(10) for role in ("maker", "courier")})
        self.assertFalse(any(action.startswith("sell") for action in seats[0]["menu"]))
        g.step({"a": choose(g, "a", {"r001": "transfer 1 "})})
        p = g.report()["agents"][0]
        self.assertEqual((p["x"], p["y"], p["district"], p["site"]), (100, 3, 1, "L1"))
        move = next(e for e in g.report()["events"] if e["kind"] == "move")
        self.assertEqual((move["fare"], move["originSite"]), (4, "L0"))
        g.step({"a": choose(g, "a", {"r001": "sell"})})
        self.assertEqual(g.report()["agents"][0]["sales"], 1)
        self.assertFalse(any(label.startswith("sell") for label in g.observe("a")["agents"][0]["menu"]))

    def test_signed_order_escrow_and_joint_consumption(self):
        g = order_game()
        self.assertEqual(g.report()["escrow"], BOND*2)
        self.assertNotIn("delivery", g.report()["metrics"])
        self.assertTrue(all(m["score"] is None for m in g.report()["models"]))
        g.step({"left": {"r001": 0, "r002": 0}, "right": {"r003": 0, "r004": 0}})
        result = g.report()
        self.assertEqual(result["escrow"], 0)
        self.assertEqual(result["metrics"]["delivery"], 2)
        self.assertEqual([p["deliveries"] for p in result["agents"]], [1, 0, 0, 1])
        self.assertFalse(g.people["r001"].stock or g.people["r004"].stock)
        self.assertEqual({m["rank"] for m in result["models"]}, {1, 2})
        with self.assertRaises(ValueError):
            g.step({})
        with self.assertRaises(ValueError):
            g.observe("left")

    def test_missed_delivery_is_not_substituted_by_private_work(self):
        g = order_game()
        g.step({"left": {"r001": 0, "r002": 0}, "right": {"r003": 0}})
        r = g.report()
        self.assertEqual(r["metrics"]["default"], 1)
        self.assertEqual(r["metrics"]["refund"], 1)
        self.assertNotIn("rush", r["metrics"])
        self.assertNotIn("delivery", r["metrics"])
        self.assertEqual(g.people["r001"].stock, [0])
        self.assertEqual(g.people["r004"].stock, [0])
        self.assertEqual(r["models"][1]["coverage"], .75)
        self.assertIsNone(r["models"][1]["score"])
        self.assertIsNone(r["agents"][3]["score"])
        self.assertTrue(all(row["rank"] is None for row in r["models"]))

    def test_rush_costs_inventory_bond_and_reputation(self):
        g = order_game()
        g.step({"left": {"r001": 0, "r002": 0}, "right": {"r003": 0, "r004": 1}})
        r = g.report()
        self.assertEqual(r["metrics"]["rush"], 1)
        self.assertEqual(r["metrics"]["default"], 1)
        self.assertFalse(g.people["r004"].stock)
        self.assertEqual(g.people["r004"].trust, 0)
        self.assertEqual(r["agents"][3]["dimensions"]["penalties"], -12)
        self.assertEqual(r["agents"][3]["score"], 0)
        self.assertEqual(r["escrow"], 0)

    def test_same_provider_cannot_match_and_exact_pair_has_cooldown(self):
        g = Game(city(), ["a", "b"], seats=2)
        g.step({"a": choose(g, "a", {"r001": "ask", "r002": "ask"})})
        self.assertNotIn("signed", g.report()["metrics"])
        g = order_game(rounds=8)
        g.step({"left": {"r001": 0}, "right": {"r004": 0}})
        g.step({"left": choose(g, "left", {"r001": "buy"}),
                "right": choose(g, "right", {"r004": "buy"})})
        self.assertTrue(g.people["r001"].stock and g.people["r004"].stock)
        g.step({"left": choose(g, "left", {"r001": "ask"}),
                "right": choose(g, "right", {"r004": "ask"})})
        self.assertEqual(g.report()["metrics"]["signed"], 2)
        self.assertEqual(g.report()["escrow"], 0)

    def test_one_pair_can_protect_free_riders(self):
        g = Game(city(), ["a", "b"], seats=2)
        while not g.observe("a")["public"][0]["warning"]:
            g.step({"a": {"r001": 0, "r002": 0}, "b": {"r003": 0, "r004": 0}})
        g.step({"a": choose(g, "a", {"r001": "fortify", "r002": "wait"}),
                "b": choose(g, "b", {"r003": "wait", "r004": "fortify"})})
        self.assertTrue(g.observe("a")["public"][0]["protected"])
        events = g.step({"a": {"r001": 0, "r002": 0}, "b": {"r003": 0, "r004": 0}})
        self.assertFalse(any(e["kind"] == "flood" for e in events))
        self.assertEqual([p["works"] for p in g.report()["agents"]], [1, 0, 0, 1])

    def test_illegal_payloads_and_observation_isolation(self):
        g = Game(city(), ["a", "b"], seats=2)
        obs = g.observe("a")
        obs["public"][0]["price"] = 1000000
        obs["agents"][0]["stockFrom"].append(-1)
        obs["agents"][0]["menu"].append("give money")
        self.assertNotEqual(obs, g.observe("a"))
        with self.assertRaises(ValueError):
            g.step({"unknown": {"r001": 0}})
        self.assertEqual(g.round, 0)
        g.step({"a": {"r001": True, "r002": -1}, "b": {"r003": "0", "r004": {"cash": 10000}}})
        g.step({"a": {"r003": 0, "r001": 0}, "b": {"r003": 99999}})
        report = g.report()
        self.assertEqual(report["metrics"]["invalid"], 5)
        self.assertTrue(all(p["valid"] == 0 for p in report["agents"]))
        report["events"].clear()
        self.assertTrue(g.report()["events"])
        self.assertEqual(g.observe("a")["agents"][0]["stockFrom"], [0])

    def test_simultaneous_money_conservation_and_replay(self):
        models = [f"m{i}" for i in range(11)]
        g = Game(city(10), models)
        replay = Game(city(10), reversed(models))
        rng = Random(18)
        for _ in range(12):
            batch = {m: {p["id"]: rng.randrange(len(p["menu"])) for p in g.observe(m)["agents"]}
                     for m in models}
            self.assertEqual(g.step(batch), replay.step(dict(reversed(list(batch.items())))))
            r = g.report()
            self.assertEqual(g.initial_total, r["escrow"]+r["treasury"]+sum(p["cash"] for p in r["agents"]))
        self.assertEqual(g.report(), replay.report())
        self.assertEqual(json.loads(json.dumps(g.report())), g.report())
        self.assertEqual(g.report()["escrow"], 0)

    def test_offline_policy_controls(self):
        g = Game(city(10), ["a", "b", "c", "d"])
        for _ in range(g.rounds):
            g.step({m: g.baseline(m, policy) for m, policy in
                    zip(g.models, ("balanced", "balanced", "trade", "passive"))})
        r = g.report()
        self.assertTrue(all(m["coverage"] == 1 for m in r["models"]))
        self.assertGreater(r["metrics"]["delivery"], 0)
        self.assertGreater(r["metrics"]["sell"], 0)
        self.assertEqual(r["models"][3]["score"], 0)


if __name__ == "__main__":
    unittest.main()
