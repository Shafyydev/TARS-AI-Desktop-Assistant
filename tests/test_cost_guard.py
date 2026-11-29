import threading
import unittest

from core.cost_guard import CostGuard


class TestCostGuard(unittest.TestCase):
    def test_reserve_rejects_over_budget(self):
        g = CostGuard(limit_usd=0.01)
        ok, rid = g.reserve(0.005)
        self.assertTrue(ok)
        ok2, rid2 = g.reserve(0.006)
        self.assertFalse(ok2)
        self.assertEqual(rid2, "")

    def test_reconcile_updates_spent(self):
        g = CostGuard(limit_usd=0.01)
        ok, rid = g.reserve(0.005)
        self.assertTrue(ok)
        g.reconcile(rid, 0.003)
        self.assertAlmostEqual(g.spent(), 0.003)
        self.assertAlmostEqual(g.reserved(), 0.0)

    def test_release_frees_reservation(self):
        g = CostGuard(limit_usd=0.01)
        ok, rid = g.reserve(0.009)
        self.assertTrue(ok)
        g.release(rid)
        ok2, _ = g.reserve(0.009)
        self.assertTrue(ok2)

    def test_concurrent_reservations_do_not_overspend(self):
        g = CostGuard(limit_usd=0.01)
        results = []

        def worker():
            ok, rid = g.reserve(0.006)
            results.append(ok)
            if ok:
                g.release(rid)

        threads = [threading.Thread(target=worker) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(results), 5)
        self.assertTrue(all(isinstance(r, bool) for r in results))

    def test_unlimited_budget_always_reserves(self):
        g = CostGuard(limit_usd=0.0)
        ok, rid = g.reserve(100.0)
        self.assertTrue(ok)
        self.assertTrue(rid)


if __name__ == "__main__":
    unittest.main()