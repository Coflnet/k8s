"""sky-global-redis needs a startup probe: its data loads longer than liveness allows."""
import subprocess
import unittest

import yaml

from test_redis_reloader_cpu import EU, SKY, fleet_values

GLOBAL = 'sky-global-redis-upgrade'


def redis_containers():
    command = ['helm', 'template', 'sky', str(SKY / 'chart'), '-n', 'sky',
               '-s', 'templates/redis-upgrade-candidates.yaml']
    for name in fleet_values(EU):
        command += ['-f', str(SKY / name)]
    rendered = subprocess.run(command, check=True, capture_output=True, text=True).stdout
    return {
        document['metadata']['name']: container
        for document in yaml.safe_load_all(rendered)
        if document and document['kind'] == 'Deployment'
        for container in document['spec']['template']['spec']['containers']
        if container['name'] == 'redis'
    }


class RedisStartupProbeTest(unittest.TestCase):
    def test_global_redis_gets_five_minutes_to_load(self):
        container = redis_containers()[GLOBAL]
        startup = container['startupProbe']
        self.assertEqual(startup['periodSeconds'] * startup['failureThreshold'], 300)
        self.assertEqual(startup['exec'], container['livenessProbe']['exec'])

    def test_other_redis_are_unchanged(self):
        with_probe = {name for name, container in redis_containers().items()
                      if 'startupProbe' in container}
        self.assertEqual(with_probe, {GLOBAL})


if __name__ == '__main__':
    unittest.main()
