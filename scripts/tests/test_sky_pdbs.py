"""User-facing sky workloads: one PDB each that lets a drain evict a single pod at a time."""
from functools import lru_cache
from pathlib import Path
import subprocess
import unittest

import yaml

SKY = Path(__file__).resolve().parents[2] / 'main/sky'
NAMES = ('sky-player-state', 'sky-api', 'sky-commands', 'sky-mod-commands')
WORKLOADS = ('StatefulSet', 'Rollout', 'Deployment')


def targets():
    fleet = yaml.safe_load((SKY / 'fleet.yaml').read_text())
    base = list(fleet['helm']['valuesFiles'])
    for target in fleet['targetCustomizations']:
        extra = target['helm']['valuesFiles']
        yield target['name'], tuple(base + [name for name in extra if name not in base])


@lru_cache(maxsize=None)
def render(values):
    command = ['helm', 'template', 'sky', str(SKY / 'chart'), '-n', 'sky']
    for name in values:
        command += ['-f', str(SKY / name)]
    output = subprocess.run(command, check=True, capture_output=True, text=True).stdout
    return [doc for doc in yaml.safe_load_all(output) if isinstance(doc, dict)]


def pdbs(documents, name):
    """PDBs whose selector matches the pods of one workload."""
    return [doc for doc in documents if doc['kind'] == 'PodDisruptionBudget'
            and doc['spec']['selector']['matchLabels'].get('app') == name]


def workloads(documents, name):
    return [doc for doc in documents
            if doc['kind'] in WORKLOADS and doc['metadata']['name'] == name]


class SkyPdbTest(unittest.TestCase):
    def test_eu_evicts_one_pod_at_a_time(self):
        documents = render(dict(targets())['talos-eu-hcloud'])
        for name in NAMES:
            with self.subTest(workload=name):
                budgets = pdbs(documents, name)
                self.assertEqual(len(budgets), 1)
                self.assertEqual(budgets[0]['spec'], {
                    'maxUnavailable': 1,
                    'unhealthyPodEvictionPolicy': 'AlwaysAllow',
                    'selector': {'matchLabels': {'app': name}},
                })
                pod, = workloads(documents, name)
                self.assertEqual(pod['spec']['template']['metadata']['labels']['app'], name)
                self.assertGreater(pod['spec']['replicas'], 1)

    def test_targets_without_the_workload_get_no_budget(self):
        for target, values in targets():
            for name in NAMES:
                with self.subTest(target=target, workload=name):
                    documents = render(values)
                    self.assertEqual(len(pdbs(documents, name)), len(workloads(documents, name)))


if __name__ == '__main__':
    unittest.main()
