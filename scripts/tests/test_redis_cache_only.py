"""Cache-only Redis start empty on any node; the ones with lasting data keep their volume."""
import subprocess
import unittest

import yaml

from test_redis_reloader_cpu import EU, SKY, fleet_values

CACHES = {'sky-commands-redis-upgrade', 'sky-profiles-redis-upgrade', 'sky-proxy-redis-upgrade'}


def render(target=EU):
    command = ['helm', 'template', 'sky', str(SKY / 'chart'), '-n', 'sky']
    for name in fleet_values(target):
        command += ['-f', str(SKY / name)]
    rendered = subprocess.run(command, check=True, capture_output=True, text=True).stdout
    return [document for document in yaml.safe_load_all(rendered) if document]


class RedisCacheOnlyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.documents = render()
        cls.claims = {d['metadata']['name'] for d in cls.documents
                      if d['kind'] == 'PersistentVolumeClaim' and d['metadata']['name'].endswith('-redis-upgrade')}
        cls.pods = {d['metadata']['name']: d['spec']['template']['spec'] for d in cls.documents
                    if d['kind'] == 'Deployment' and d['metadata']['name'].endswith('-redis-upgrade')}

    def test_caches_have_no_volume_and_do_not_need_activation(self):
        for name in CACHES:
            with self.subTest(redis=name):
                pod = self.pods[name]
                redis = next(c for c in pod['containers'] if c['name'] == 'redis')
                self.assertIn({'name': 'data', 'emptyDir': {}}, pod['volumes'])
                self.assertNotIn('initContainers', pod)
                self.assertEqual(redis['args'][:6],
                                 ['--save', '', '--appendonly', 'no', '--protected-mode', 'no'])
                self.assertIn('--tls-port', redis['args'])
                self.assertEqual(redis['readinessProbe']['tcpSocket'], {'port': 6379})
                self.assertNotIn('exec', redis['readinessProbe'])

    def test_every_other_redis_keeps_its_volume(self):
        self.assertEqual(self.claims, set(self.pods) - CACHES)
        for name in self.claims:
            with self.subTest(redis=name):
                claim = {'name': 'data', 'persistentVolumeClaim': {'claimName': name}}
                self.assertIn(claim, self.pods[name]['volumes'])
                self.assertIn('/data/active', str(self.pods[name]['containers'][0]['readinessProbe']))

    def test_only_the_caches_allow_a_short_restart_during_a_drain(self):
        declared = {d['metadata']['name'] + '-upgrade': d['metadata']['annotations'] for d in self.documents
                    if d['kind'] == 'Service' and d['metadata']['name'].endswith('-redis')
                    and (d['metadata'].get('labels') or {}).get('maintenance.coflnet.com/drain-policy') == 'restart'}
        self.assertEqual(set(declared), CACHES)
        for annotations in declared.values():
            self.assertEqual(annotations['maintenance.coflnet.com/max-downtime-seconds'], '120')


if __name__ == '__main__':
    unittest.main()
