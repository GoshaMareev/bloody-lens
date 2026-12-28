"""Run in a disposable container without networking or the Docker socket."""

import unittest

from collect import counters, rates
from metrics import Monitor, MIB


class Collection(unittest.TestCase):
    def test_cgroup_memory_and_interfaces(self):
        raw = dict(
            cpu_stats=dict(
                cpu_usage=dict(total_usage=12), system_cpu_usage=40, online_cpus=4
            ),
            memory_stats=dict(usage=120, limit=500, stats=dict(inactive_file=30)),
            networks=dict(
                eth0=dict(rx_bytes=6, tx_bytes=8), eth1=dict(rx_bytes=7, tx_bytes=1)
            ),
        )
        sample = counters(raw, 3)
        self.assertEqual(
            (sample["ram"], sample["capacity"], sample["rx"], sample["tx"]),
            (90, 500, 13, 9),
        )
        raw["memory_stats"]["stats"] = dict(total_inactive_file=14)
        self.assertEqual(counters(raw, 3)["ram"], 106)

    def test_cpu_can_exceed_one_core(self):
        a = dict(time=1, total=1, system=1, cores=4, ram=13, capacity=100, rx=14, tx=8)
        b = dict(a, time=6, total=41, system=101, rx=114, tx=258)
        data = rates(a, b)
        self.assertEqual((data["cpu"], data["rx"], data["tx"]), (160, 20, 50))

    def test_gaps_and_counter_reset(self):
        a = dict(
            time=1, total=100, system=1000, cores=4, ram=10, capacity=20, rx=100, tx=100
        )
        for b in [
            dict(a, time=19),
            dict(a, time=5, total=1),
            dict(a, time=6, system=0, rx=5, tx=None),
        ]:
            v = rates(a, b)
            self.assertTrue(all(v[k] is None for k in ["cpu", "rx", "tx"]))
        self.assertIsNone(rates(None, a)["cpu"])


class Anomalies(unittest.TestCase):
    def setUp(self):
        self.monitor = Monitor()
        self.t = 100000

    def step(self, cid="a", **data):
        self.t += 5000
        row = dict(cid=cid, cpu=2, ram=10 * MIB, capacity=200 * MIB, rx=5, tx=6)
        row.update(data)
        return self.monitor.observe(dict(stamp=self.t, rows=[row]))[0]

    def test_sustained_change_and_first_peak(self):
        for _ in range(6):
            self.assertFalse(self.step()["alerts"])
        self.assertFalse(self.step(cpu=80)["alerts"])
        first = self.t
        confirm = self.step(cpu=56)
        self.assertEqual(confirm["alerts"], {"cpu": first})
        self.assertEqual(confirm["confirmed"]["cpu"], 80)
        self.assertEqual(self.step(cpu=60)["alerts"], {"cpu": first})
        self.assertEqual(self.step()["alerts"], {})

    def test_absolute_and_relative_memory(self):
        self.step(ram=171 * MIB)
        self.assertIn("ram", self.step(ram=171 * MIB)["alerts"])
        for _ in range(6):
            self.step()
        self.step(ram=90 * MIB)
        self.assertIn("ram", self.step(ram=90 * MIB)["alerts"])

    def test_reset_on_restart_and_gap(self):
        self.step(cpu=100)
        self.assertFalse(self.step(cid="b", cpu=100)["alerts"])
        self.t += 20000
        self.assertFalse(self.step(cid="b", cpu=100)["alerts"])
        self.assertEqual(self.monitor.observe(dict(stamp=self.t, rows=[])), [])

    def test_no_alert_for_single_spike_or_missing_metric(self):
        self.step(cpu=120)
        self.assertFalse(self.step(cpu=None)["alerts"])
        self.assertFalse(self.step(cpu=120)["alerts"])
        self.assertFalse(self.step()["alerts"])

    def test_network_baseline(self):
        for _ in range(7):
            self.step(rx=MIB, tx=MIB)
        self.step(rx=3 * MIB, tx=6 * MIB)
        self.assertEqual(set(self.step(rx=3 * MIB, tx=6 * MIB)["alerts"]), {"tx"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
