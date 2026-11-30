"""sky-player-state: one PDB that lets a drain evict a single pod at a time."""
from pathlib import Path
import subprocess
import unittest

import yaml

SKY = Path(__file__).resolve().parents[2] / 'main/sky'
NAME = 'sky-player-state'


def targets():
    fleet = yaml.safe_load((SKY / 'fleet.yaml').read_text())
    base = list(fleet['helm']['valuesFiles'])
    for target in fleet['targetCustomizations']:
        extra = target['helm']['valuesFiles']
        yield target['name'], base + [name for name in extra if name not in base]


def render(values):
    command = ['helm', 'template', 'sky', str(SKY / 'chart'), '-n', 'sky']
    for name in values:
        command += ['-f', str(SKY / name)]
    output = subprocess.run(command, check=True, capture_output=True, text=True).stdout
    return [doc for doc in yaml.safe_load_all(output) if isinstance(doc, dict)]


def pdbs(documents):
    """PDBs whose selector matches the player-state pods."""
    return [doc for doc in documents if doc['kind'] == 'PodDisruptionBudget'
            and doc['spec']['selector']['matchLabels'].get('app') == NAME]


class PlayerStatePdbTest(unittest.TestCase):
    def test_eu_evicts_one_pod_at_a_time(self):
        documents = render(dict(targets())['talos-eu-hcloud'])
        budgets = pdbs(documents)
        self.assertEqual(len(budgets), 1)
        self.assertEqual(budgets[0]['spec'], {
            'maxUnavailable': 1,
            'unhealthyPodEvictionPolicy': 'AlwaysAllow',
            'selector': {'matchLabels': {'app': NAME}},
        })
        pod = next(doc for doc in documents
                   if doc['kind'] == 'StatefulSet' and doc['metadata']['name'] == NAME)
        self.assertEqual(pod['spec']['template']['metadata']['labels']['app'], NAME)
        self.assertGreater(pod['spec']['replicas'], 1)

    def test_targets_without_player_state_get_no_budget(self):
        for name, values in targets():
            with self.subTest(target=name):
                documents = render(values)
                has_pods = any(doc['kind'] == 'StatefulSet' and doc['metadata']['name'] == NAME
                               for doc in documents)
                self.assertEqual(len(pdbs(documents)), int(has_pods))


if __name__ == '__main__':
    unittest.main()
