"""Render four durable renewers and event runtime reconciliation without changing workloads."""
import copy
from pathlib import Path
import subprocess
import tempfile
import unittest
import yaml

CHART = Path(__file__).resolve().parents[2] / 'main/sky/chart'
SERVICES = {'sky-global-redis', 'sky-mod-commands-redis', 'sky-settings-redis', 'sky-sniper-redis'}
EVENT_BROKER = 'sky-event-broker-redis'
ALL_EXTERNAL = SERVICES | {EVENT_BROKER}


def render(values):
    with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml') as stream:
        yaml.safe_dump(values, stream)
        stream.flush()
        result = subprocess.run(['helm', 'template', 'sky', str(CHART), '--namespace', 'sky',
            '-f', str(CHART / 'eu.yaml'), '-f', str(CHART / 'talos.yaml'), '-f', stream.name],
            text=True, capture_output=True, check=True)
    return {(obj['kind'], obj['metadata']['name']): obj
            for obj in yaml.safe_load_all(result.stdout) if obj}


class ExternalRedisTLS(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        active = yaml.safe_load((CHART / 'redis-optional-tls-eu.yaml').read_text())
        cls.active = render(active)
        previous = copy.deepcopy(active)
        config = previous['global']['redisOptionalTls']
        config['listenerServices'] = [name for name in config['listenerServices'] if name not in ALL_EXTERNAL]
        config['externalReloaderServices'] = []
        cls.previous = render(previous)

    def test_every_existing_resource_stays_identical(self):
        for key, obj in self.previous.items():
            with self.subTest(resource=key):
                self.assertEqual(self.active[key], obj)
        jobs = {name for kind, name in self.active.keys() - self.previous.keys() if kind == 'CronJob'}
        self.assertEqual(jobs, {name + '-tls-renewal' for name in ALL_EXTERNAL})

    def test_workers_are_bounded_and_share_only_the_matching_pvc_node(self):
        for name in SERVICES:
            job = self.active['CronJob', name + '-tls-renewal']['spec']
            self.assertEqual(job['schedule'], '*/15 * * * *')
            self.assertEqual(job['concurrencyPolicy'], 'Forbid')
            self.assertEqual(job['jobTemplate']['spec']['activeDeadlineSeconds'], 60)
            pod = job['jobTemplate']['spec']['template']['spec']
            self.assertFalse(pod['automountServiceAccountToken'])
            self.assertEqual(pod['restartPolicy'], 'Never')
            self.assertEqual(pod['volumes'][0]['persistentVolumeClaim']['claimName'], name + '-upgrade')
            affinity = pod['affinity']['podAffinity']['requiredDuringSchedulingIgnoredDuringExecution']
            self.assertEqual(affinity, [{'labelSelector': {'matchLabels': {'redis-upgrade-candidate': name}},
                                         'topologyKey': 'kubernetes.io/hostname'}])

    def test_event_worker_reconciles_runtime_on_the_existing_pvc_without_recreate(self):
        job = self.active['CronJob', EVENT_BROKER + '-tls-renewal']['spec']
        self.assertEqual(job['schedule'], '* * * * *')
        self.assertEqual(job['concurrencyPolicy'], 'Forbid')
        spec = job['jobTemplate']['spec']
        self.assertEqual(spec['activeDeadlineSeconds'], 45)
        self.assertEqual(spec['ttlSecondsAfterFinished'], 30)
        self.assertEqual(spec['backoffLimit'], 0)
        pod = spec['template']['spec']
        self.assertFalse(pod['automountServiceAccountToken'])
        self.assertEqual(pod['restartPolicy'], 'Never')
        self.assertEqual(pod['volumes'][0]['persistentVolumeClaim']['claimName'], EVENT_BROKER)
        affinity = pod['affinity']['podAffinity']['requiredDuringSchedulingIgnoredDuringExecution']
        self.assertEqual(affinity, [{'labelSelector': {'matchLabels': {'app': EVENT_BROKER}},
                                   'topologyKey': 'kubernetes.io/hostname'}])
        environment = {value['name']: value.get('value') for value in pod['containers'][0]['env']}
        self.assertEqual(environment['REDIS_TLS_RECONCILE_RUNTIME'], 'true')
        self.assertEqual(environment['REDIS_TLS_HOST'], EVENT_BROKER + '-tls.sky.svc.cluster.local')
        self.assertEqual(self.active['Deployment', EVENT_BROKER]['spec']['template'],
                         self.previous['Deployment', EVENT_BROKER]['spec']['template'])

    def test_workers_declare_no_kubernetes_api_access(self):
        # Kyverno workload-api-access-contract-pods-cel flags pods without this label.
        for name in ALL_EXTERNAL:
            template = self.active['CronJob', name + '-tls-renewal']['spec']['jobTemplate']['spec']['template']
            with self.subTest(job=name):
                self.assertEqual(template['metadata']['labels']['security.coflnet.com/k8s-api-access'], 'false')
                self.assertFalse(template['spec']['automountServiceAccountToken'])


if __name__ == '__main__':
    unittest.main()
