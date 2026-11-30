"""redis-tls-reloader CPU limits: only services listed for EU get a higher limit."""
from pathlib import Path
import subprocess
import unittest

import yaml

SKY = Path(__file__).resolve().parents[2] / 'main/sky'
DEFAULT_LIMIT = '100m'
EU = 'talos-eu-hcloud'
# Deployments approved to differ from the default. Each restarts when its limit changes.
RAISED_EU = {
    'sky-api-redis-upgrade',
    'sky-auctions-redis-upgrade',
    'sky-bfcs-redis-shared',
    'sky-commands-redis-upgrade',
    'sky-mc-connect-redis-upgrade',
    'sky-player-name-redis-upgrade',
    'sky-player-state-redis-upgrade',
    'sky-profiles-redis-upgrade',
    'sky-proxy-redis-upgrade',
}


def fleet_values(cluster):
    fleet = yaml.safe_load((SKY / 'fleet.yaml').read_text())
    names = list(fleet['helm']['valuesFiles'])
    for target in fleet['targetCustomizations']:
        if target['name'] == cluster:
            names += [name for name in target['helm']['valuesFiles'] if name not in names]
    return names


def reloader_limits(cluster, *extra_args):
    """Return the CPU limit by Deployment for each shared-template reloader sidecar."""
    command = ['helm', 'template', 'sky', str(SKY / 'chart'), '-n', 'sky']
    for name in fleet_values(cluster):
        command += ['-f', str(SKY / name)]
    command += extra_args
    rendered = subprocess.run(command, check=True, capture_output=True, text=True).stdout
    limits = {}
    for document in yaml.safe_load_all(rendered):
        if not isinstance(document, dict) or document.get('kind') != 'Deployment':
            continue
        for container in document['spec']['template']['spec']['containers']:
            if container['name'] == 'redis-tls-reloader':
                limits[document['metadata']['name']] = container['resources']['limits']['cpu']
    return limits


def other_targets():
    fleet = yaml.safe_load((SKY / 'fleet.yaml').read_text())
    return [target['name'] for target in fleet['targetCustomizations'] if target['name'] != EU]


class ReloaderCpuTest(unittest.TestCase):
    def test_exactly_the_approved_eu_deployments_get_500m(self):
        raised = {name: limit for name, limit in reloader_limits(EU).items()
                  if limit != DEFAULT_LIMIT}
        self.assertEqual(raised, {name: '500m' for name in RAISED_EU})

    def test_unlisted_services_fall_back_to_the_default(self):
        limits = reloader_limits(EU, '--set', 'global.redisOptionalTls.reloaderCpuLimits=null')
        self.assertLessEqual(RAISED_EU, set(limits))
        self.assertEqual(set(limits.values()), {DEFAULT_LIMIT})

    def test_other_fleet_targets_keep_the_default(self):
        for cluster in other_targets():
            with self.subTest(cluster=cluster):
                self.assertLessEqual(set(reloader_limits(cluster).values()), {DEFAULT_LIMIT})


if __name__ == '__main__':
    unittest.main()
