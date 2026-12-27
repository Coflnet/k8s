"""Every Redis image the sky bundle runs must start with our restrictions and load data written by an older patch."""
import subprocess
import unittest
import uuid

from test_redis_cache_only import EU, render

OLDER = 'redis:7.2.16@sha256:0637954999d01b7c9ce9167db2da50656e2590d3b884f1c600c5f63bb6e6773c'
WAIT = 'until redis-cli PING | grep -q PONG; do sleep 0.2; done; exec redis-cli "$@"'


def docker(*args):
    return subprocess.run(['docker', *args], check=True, capture_output=True, text=True, timeout=60).stdout.strip()


def running_redis_images():
    deployments = [d['spec'] for target in (EU, 'talos-cloudfanatic', 'talos-linode') for d in render(target)
                   if d['kind'] == 'Deployment' and d['spec'].get('replicas') != 0]
    images = {c['image'] for spec in deployments for c in spec['template']['spec']['containers']}
    return {image for image in images if image.startswith('redis:')}


class RedisImageTest(unittest.TestCase):
    def on(self, image, volume, persistence, *command):
        name = f'{volume}-{uuid.uuid4().hex[:8]}'
        docker('run', '-d', '--name', name, '--network', 'none', '--read-only', '--user', '999',
               '--cap-drop', 'ALL', '--volume', f'{volume}:/data', image, *persistence)
        try:
            return docker('exec', name, 'sh', '-c', WAIT, '-', *command)
        finally:
            docker('stop', name)
            docker('rm', name)

    def test_loads_data_of_an_older_patch(self):
        images = running_redis_images()
        self.assertTrue(images)
        for image in images:
            for persistence in (['--appendonly', 'yes'], ['--save', '5 1', '--appendonly', 'no']):
                with self.subTest(image=image, persistence=persistence):
                    volume = f'redis-image-test-{uuid.uuid4().hex[:8]}'
                    self.addCleanup(docker, 'volume', 'rm', volume)
                    self.on(OLDER, volume, persistence, 'XADD', 'stream', '1-1', 'field', 'value')
                    self.assertEqual(self.on(image, volume, persistence, 'XLEN', 'stream'), '1')


if __name__ == '__main__':
    unittest.main()
