"""A new sky-commands release is spread over nodes without counting the old release's pods."""
import unittest

from test_redis_cache_only import render


class CommandsRolloutSpreadTest(unittest.TestCase):
    def test_spread_counts_each_release_alone(self):
        rollout = next(d for d in render()
                       if d['kind'] == 'Rollout' and d['metadata']['name'] == 'sky-commands')
        spread, = rollout['spec']['template']['spec']['topologySpreadConstraints']
        self.assertEqual(spread['whenUnsatisfiable'], 'DoNotSchedule')
        self.assertEqual(spread['matchLabelKeys'], ['rollouts-pod-template-hash'])


if __name__ == '__main__':
    unittest.main()
