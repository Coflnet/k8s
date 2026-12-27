"""A deployment keeps the selectors that Argo Rollouts set on its Services."""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yaml

from test_redis_cache_only import render
from test_redis_reloader_cpu import EU, SKY, fleet_values

SERVICES = '/api/v1/namespaces/sky/services/'
ANSWERS = {
    '/version': {'major': '1', 'minor': '36', 'gitVersion': 'v1.36.8'},
    '/api': {'kind': 'APIVersions', 'versions': ['v1']},
    '/apis': {'kind': 'APIGroupList', 'apiVersion': 'v1', 'groups': []},
    '/api/v1': {'kind': 'APIResourceList', 'groupVersion': 'v1', 'resources': [
        {'name': 'services', 'kind': 'Service', 'namespaced': True, 'verbs': ['get']}]},
}


def current_selector(service):
    return {'rollouts-pod-template-hash': f'hash-of-{service}'}


class ClusterApi(BaseHTTPRequestHandler):
    """Just enough of a Kubernetes API for Helm's `lookup`; every Service has its own selector."""

    def do_GET(self):
        path = self.path.split('?')[0]
        name = path.removeprefix(SERVICES)
        service = {'kind': 'Service', 'apiVersion': 'v1', 'metadata': {'name': name, 'namespace': 'sky'},
                   'spec': {'selector': current_selector(name)}}
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(ANSWERS.get(path, service)).encode())

    def log_message(self, *_):
        pass


def is_needed(template):
    return template.suffix == '.tpl' or template.name in (
        'service.yaml', 'service-preview.yaml', 'preview-service.yaml', 'stable-service.yaml')


def render_services(api_server):
    """Render only the Service templates, so that the API needs to know no other kind."""
    with tempfile.TemporaryDirectory() as directory:
        chart = Path(directory, 'chart')
        shutil.copytree(SKY / 'chart', chart)
        for template in chart.glob('**/templates/**/*'):
            if template.is_file() and not is_needed(template):
                template.unlink()
        command = ['helm', 'template', 'sky', str(chart), '-n', 'sky', '--is-upgrade', '--dry-run=server',
                   '--disable-openapi-validation', '--kube-apiserver', api_server]
        for name in fleet_values(EU):
            command += ['-f', str(SKY / name)]
        environment = {**os.environ, 'HOME': directory, 'KUBECONFIG': os.devnull}
        result = subprocess.run(command, capture_output=True, text=True, env=environment)
    if result.returncode:
        raise AssertionError(result.stderr[-2000:])
    return {d['metadata']['name']: d['spec'] for d in yaml.safe_load_all(result.stdout)
            if d and d['kind'] == 'Service'}


class RolloutServiceSelectorsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.documents = render()
        strategies = [s for d in cls.documents if d['kind'] == 'Rollout' for s in d['spec']['strategy'].values()]
        cls.managed = {s[key] for s in strategies for key in s if key.endswith('Service')}

    def test_a_deployment_keeps_the_current_selectors(self):
        with ThreadingHTTPServer(('127.0.0.1', 0), ClusterApi) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            services = render_services(f'http://127.0.0.1:{server.server_port}')
            server.shutdown()
        self.assertEqual(len(self.managed), 10)
        for name in self.managed:
            with self.subTest(service=name):
                self.assertEqual(services[name].get('selector'), current_selector(name))
        self.assertEqual(services['sky-api']['selector'], {'app': 'sky-api'})

    def test_the_first_install_leaves_the_selector_to_argo_rollouts(self):
        first_install = {d['metadata']['name']: d['spec'] for d in self.documents if d['kind'] == 'Service'}
        for name in self.managed:
            with self.subTest(service=name):
                self.assertNotIn('selector', first_install[name])

    def test_fleet_does_not_report_a_switched_selector_as_drift(self):
        patches = yaml.safe_load((SKY / 'fleet.yaml').read_text())['diff']['comparePatches']
        service, = (patch for patch in patches if patch['kind'] == 'Service')
        self.assertEqual(service, {'apiVersion': 'v1', 'kind': 'Service', 'jsonPointers': ['/spec/selector']})


if __name__ == '__main__':
    unittest.main()
