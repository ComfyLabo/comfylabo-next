"""Index search: exact script hash, bounded CSP and recovery to the prior homepage."""
import json
import unittest
import production_home_test as home
import production_pull as pull
import production_collection as collection
import production_deploy as deploy

POLICY = b'Header always set Content-Security-Policy "default-src \'none\'; img-src \'self\' data:; style-src \'self\' \'unsafe-inline\'; script-src \'none\'; connect-src \'none\'; form-action \'none\'"\n'


class IndexTest(unittest.TestCase):
    def setUp(self):
        self.h = home.HomepageTest()
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.h.original = POLICY + self.h.original
        version, plan, package = pull.prepared_package(self.h.v4_files, self.h.original, collection=True)
        dest = self.h.private / 'incoming' / version
        for name, data in package.items():
            (dest / name).write_bytes(data)
        self.h.config.write_bytes(package['after.htaccess'])
        self.h.baseline = self.h.config.read_bytes()
        self.enable_search()

    def enable_search(self, script=b'(() => { document.title = "Search fixture"; })();'):
        self.script = script
        manifest = json.loads(self.h.files['manifest.json'])
        self.h.files['index.html'] += b'<script id="comfylabo-index-script">' + script + b'</script>'
        manifest['files']['index.html'] = deploy.digest(self.h.files['index.html'])
        manifest['indexScriptSha256'] = deploy.digest(script)
        self.h.files['manifest.json'] = json.dumps(manifest).encode()
        self.h.fixture.fixture.archive = self.h.fixture.fixture.zip_files(self.h.files)

    def test_hash_tampering_extra_scripts_and_missing_hash_are_refused(self):
        collection.validate(self.h.files, home=True)
        for html in [self.h.files['index.html'].replace(self.script, b'other'),
                     self.h.files['index.html'] + b'<script>other</script>']:
            files = dict(self.h.files)
            manifest = json.loads(files['manifest.json'])
            files['index.html'] = html
            manifest['files']['index.html'] = deploy.digest(html)
            files['manifest.json'] = json.dumps(manifest).encode()
            with self.assertRaises(ValueError): collection.validate(files, home=True)
        files = dict(self.h.files)
        manifest = json.loads(files['manifest.json'])
        del manifest['indexScriptSha256']
        files['manifest.json'] = json.dumps(manifest).encode()
        with self.assertRaises(ValueError): collection.validate(files, home=True)

    def test_policy_allows_one_hash_only_on_index_paths(self):
        version, plan, package = pull.prepared_package(self.h.files, self.h.original, collection=True, home=True)
        text = package['after.htaccess'].decode()
        self.assertIn("script-src 'sha256-", text)
        self.assertNotIn("script-src 'unsafe-inline'", text)
        self.assertIn("connect-src 'none'", text)
        self.assertIn('expr=%{REQUEST_URI} =~ m#^/(?:readings/|_comfy_next_4484/' + version + r'/index\.html)?$#', text)
        with self.assertRaises(ValueError):
            pull.prepared_package(self.h.files, self.h.original.replace(b"script-src 'none'", b"script-src 'self'"), collection=True, home=True)

    def test_update_rollback_and_no_reapply_restore_exact_previous_policy(self):
        self.assertIn('updated:', self.h.apply())
        initial = self.h.config.read_bytes()
        self.h.make_home('search-update')
        self.enable_search(b'(() => { document.title = "Updated search"; })();')
        self.h.apply()
        pull.rollback(self.h.private, self.h.public, lambda p, f: None, collection=True, home=True)
        self.assertEqual(self.h.config.read_bytes(), initial)
        self.assertEqual(self.h.apply(), 'No new production release')
        pull.rollback(self.h.private, self.h.public, lambda p, f: None, collection=True, home=True, version=self.h.v4_version)
        self.assertEqual(self.h.config.read_bytes(), self.h.baseline)
        self.assertNotIn(b"script-src 'sha256-", self.h.config.read_bytes())


if __name__ == '__main__':
    unittest.main()
