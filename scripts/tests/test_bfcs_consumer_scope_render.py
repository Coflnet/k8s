"""EU-local Redis connection topology must not enter remote BFCS Pod specs."""
from pathlib import Path
import subprocess
import unittest
import yaml

CHART = Path(__file__).resolve().parents[2] / 'main/sky/chart'
CONNECTION = ('sky-bfcs-redis-shared-tls.sky.svc.cluster.local:6380,ssl=true,'
              'sslHost=sky-bfcs-redis-shared.sky.svc.cluster.local,syncTimeout=1000')


def render(cluster):
    files = ['eu.yaml']
    if cluster == 'eu': files += ['talos.yaml', 'redis-optional-tls-eu.yaml', 'bfcs-shared-redis-eu.yaml']
    elif cluster == 'contabo': files += ['talos-datawagon.yaml', 'talos-contabo.yaml']
    else: files += ['talos-' + cluster + '.yaml']
    command = ['helm', 'template', 'sky', str(CHART), '-n', 'sky']
    for name in files: command += ['-f', str(CHART / name)]
    result = subprocess.run(command, capture_output=True, text=True, check=True)
    return {(o['kind'], o['metadata']['name']): o for o in yaml.safe_load_all(result.stdout) if o}


class BfcsConsumerScope(unittest.TestCase):
    def test_exact_eu_entries_and_original_publisher_ref(self):
        objects = render('eu')
        for kind, name, index in [('Deployment', 'sky-bfcs', 3), ('Rollout', 'sky-mod-commands', 4)]:
            env = objects[kind, name]['spec']['template']['spec']['containers'][0]['env']
            self.assertEqual([e for e in env if e['name'] == 'REDIS_FLIP_INSTANCES__' + str(index)],
                             [{'name': 'REDIS_FLIP_INSTANCES__' + str(index), 'value': CONNECTION}])
        env = objects['Deployment', 'sky-bfcs']['spec']['template']['spec']['containers'][0]['env']
        self.assertEqual([e for e in env if e['name'] == 'FLIP_REDIS_OPTIONS'], [{'name': 'FLIP_REDIS_OPTIONS',
            'valueFrom': {'secretKeyRef': {'name': 'sky-bfcs-redis-auth', 'key': 'connection'}}}])

    def test_eu_shared_broker_declares_a_tls_proven_disposable_restart(self):
        objects = render('eu')
        service = objects['Service', 'sky-bfcs-redis-shared-tls']
        self.assertEqual(service['metadata']['labels'], {'maintenance.coflnet.com/drain-policy': 'restart'})
        self.assertEqual(service['metadata']['annotations'], {'maintenance.coflnet.com/max-downtime-seconds': '120',
                                                              'maintenance.coflnet.com/restart-proof': 'tls'})
        spec = objects['Deployment', 'sky-bfcs-redis-shared']['spec']
        self.assertEqual((spec['replicas'], spec['strategy']), (1, {'type': 'Recreate'}))
        pod = spec['template']['spec']
        self.assertIn({'name': 'data', 'emptyDir': {}}, pod['volumes'])
        self.assertFalse(any('persistentVolumeClaim' in v for v in pod['volumes']))
        self.assertNotIn('affinity', pod)
        labels = spec['template']['metadata']['labels']
        selecting = [name for (kind, name), o in objects.items() if kind == 'Service'
                     and o['spec'].get('selector') and o['spec']['selector'].items() <= labels.items()]
        self.assertEqual(selecting, ['sky-bfcs-redis-shared-tls'])
        for cluster in ('linode', 'cloudfanatic', 'datawagon', 'contabo'):
            self.assertNotIn(('Service', 'sky-bfcs-redis-shared-tls'), render(cluster))

    def test_all_remote_consumers_keep_their_existing_topology(self):
        for cluster in ('linode', 'cloudfanatic', 'datawagon', 'contabo'):
            with self.subTest(cluster=cluster):
                objects = render(cluster)
                env = objects['Deployment', 'sky-bfcs']['spec']['template']['spec']['containers'][0]['env']
                self.assertFalse(any(e.get('value') == CONNECTION for e in env))


class BfcsTrackingKey(unittest.TestCase):
    def test_eu_with_all_fleet_overlays_keeps_revision_annotations(self):
        bundle = CHART.parent
        fleet = yaml.safe_load((bundle / 'fleet.yaml').read_text())
        target = next(item for item in fleet['targetCustomizations'] if item['name'] == 'talos-eu-hcloud')
        command = ['helm', 'template', 'sky', str(CHART), '-n', 'sky']
        for path in target['helm']['valuesFiles']:
            command.extend(['-f', str(bundle / path)])
        result = subprocess.run(command, capture_output=True, text=True, check=True)
        objects = {(doc['kind'], doc['metadata']['name']): doc for doc in yaml.safe_load_all(result.stdout) if doc}
        api = objects['Rollout', 'sky-api']['spec']['template']
        bfcs = objects['Deployment', 'sky-bfcs']['spec']['template']
        self.assertIn('security.coflnet.com/pki-revision', api['metadata']['annotations'])
        self.assertIn('security.coflnet.com/pki-revision', bfcs['metadata']['annotations'])
        self.assert_bfcs_openbao(bfcs['spec'], 'jwt-talos-eu')

    def test_linode_reads_bfcs_key_via_openbao(self):
        bfcs = render('linode')['Deployment', 'sky-bfcs']['spec']['template']['spec']
        self.assert_bfcs_openbao(bfcs, 'jwt-talos-linode')

    def test_remote_edges_use_managed_secret_reference(self):
        for cluster in ('cloudfanatic', 'datawagon', 'contabo'):
            with self.subTest(cluster=cluster):
                bfcs = render(cluster)['Deployment', 'sky-bfcs']['spec']['template']['spec']
                env = [item for item in bfcs['containers'][0]['env'] if item['name'] == 'TRACK_FOUND_API_KEY']
                self.assertEqual(env, [{'name': 'TRACK_FOUND_API_KEY', 'valueFrom': {'secretKeyRef': {
                    'name': 'sky-bfcs-flip-tracking', 'key': 'api-key', 'optional': True}}}])

    def assert_bfcs_openbao(self, pod, auth_path):
        env = {item['name']: item.get('value') for item in pod['containers'][0]['env']}
        self.assertNotIn('TRACK_FOUND_API_KEY', env)
        self.assertEqual(env['OPENBAO__AUTH_PATH'], auth_path)
        self.assertEqual(env['OPENBAO__PATH'], 'sky/sky-bfcs')


if __name__ == '__main__': unittest.main()
