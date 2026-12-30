"""Homepage migration uses the existing receiver; no network or real server paths."""
import json
import unittest
import zipfile
from unittest.mock import patch
import production_collection_test as fixtures
import production_collection as collection
import production_deploy as deploy
import production_bundle as bundle
import production_pull as pull


class HomepageTest(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.CollectionTest()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.private, self.public = self.fixture.private, self.fixture.public
        self.config = self.fixture.config
        # Add a legacy homepage to the stored baseline before installing v4.
        original = self.fixture.fixture.fixture.before + b'RewriteCond %{REQUEST_URI} ^/$\nRewriteRule ^ "/_comfy_release_abc123/public-files.review/index.html" [END]\n'
        version, plan, package = pull.prepared_package(self.fixture.files, original, collection=True)
        dest = self.private / 'incoming' / version
        dest.mkdir()
        for n, data in package.items():
            (dest/n).parent.mkdir(exist_ok=True, parents=True)
            (dest/n).write_bytes(data)
        for n, data in self.fixture.files.items():
            if n == 'manifest.json':
                continue
            p = self.public / plan['directory'] / n
            p.parent.mkdir(exist_ok=True, parents=True)
            p.write_bytes(data)
        self.config.write_bytes(package['after.htaccess'])
        self.baseline = self.config.read_bytes()
        self.original = original
        pull.save_state(self.private, {'current':version, 'previous':None, 'handled':None})
        self.v4_version = version
        self.v4_files = dict(self.fixture.files)
        self.make_home('home-1')

    def make_home(self, revision):
        self.fixture.make_collection([('new-one', 'new-one', revision)])
        files = dict(self.fixture.files)
        manifest = json.loads(files['manifest.json'])
        manifest.update(version=5, kind='production-collection-home')
        urls = ['/', '/4484/', '/posts/new-one/']
        files['sitemap-new.xml'] = ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + ''.join('<url><loc>https://comfylabo.com'+u+'</loc></url>' for u in urls) + '</urlset>').encode()
        manifest['files']['sitemap-new.xml'] = deploy.digest(files['sitemap-new.xml'])
        files['manifest.json'] = json.dumps(manifest).encode()
        self.files = files
        self.fixture.fixture.archive = self.fixture.fixture.zip_files(files)

    def apply(self, verify=lambda p,f:None):
        return pull.apply(self.private, self.public, self.fixture.fixture.fetch, verify, collection=True, home=True)

    def test_migration_updates_rollback_to_v4_and_no_reapply(self):
        self.assertIn('updated:', self.apply())
        first = self.config.read_bytes()
        self.assertEqual(first.count(b'RewriteCond %{REQUEST_URI} ^/$'), 1)
        self.assertNotIn(b'public-files.review/index.html', first)
        self.make_home('home-2')
        self.assertIn('updated:', self.apply())
        self.assertIn('restored', pull.rollback(self.private, self.public, lambda p,f:None, collection=True, home=True))
        self.assertEqual(self.config.read_bytes(), first)
        self.assertEqual(self.apply(), 'No new production release')

    def test_initial_home_rollback_restores_exact_v4(self):
        self.apply()
        pull.rollback(self.private, self.public, lambda p,f:None, collection=True, home=True)
        self.assertEqual(self.config.read_bytes(), self.baseline)
        self.assertEqual(self.apply(), 'No new production release')
        self.assertEqual(self.fixture.fixture.fixture.legacy.read_bytes(), b'Original article')

    def test_pinned_v4_can_be_restored_after_multiple_home_updates(self):
        self.apply()
        self.make_home('home-2')
        self.apply()
        pull.rollback(self.private, self.public, lambda p,f:None, collection=True, home=True, version=self.v4_version)
        self.assertEqual(self.config.read_bytes(), self.baseline)
        self.assertEqual(self.apply(), 'No new production release')
        with self.assertRaises(ValueError):
            pull.rollback(self.private, self.public, lambda p,f:None, collection=True, home=True, version='../outside')

    def test_home_retention_keeps_pre_home_recovery_and_legacy(self):
        with patch.object(pull, 'HOME_RECOVERY', self.v4_version):
            for revision in range(9):
                self.make_home('home-' + str(revision))
                self.apply()
            root = pull.archive_root(self.private)
            self.assertEqual(len(list(root.iterdir())), pull.ARCHIVE_COUNT)
            self.assertEqual(pull.dry_run_retention(self.private, self.public)['expire'], [])
            self.assertEqual(self.fixture.fixture.fixture.legacy.read_bytes(), b'Original article')
            pull.rollback(self.private, self.public, lambda p, f: None, collection=True, home=True,
                          version=self.v4_version)
            self.assertEqual(self.config.read_bytes(), self.baseline)

    def test_explicit_scope_and_new_format_required(self):
        with self.assertRaises(ValueError):
            bundle.unpack(self.fixture.fixture.archive, collection=True)
        with self.assertRaises(ValueError):
            pull.apply(self.private, self.public, self.fixture.fixture.fetch, collection=True)
        self.assertEqual(self.config.read_bytes(), self.baseline)
        self.fixture.fixture.archive = self.fixture.fixture.zip_files(self.v4_files)
        with self.assertRaises(ValueError):
            self.apply()
        self.assertEqual(self.config.read_bytes(), self.baseline)

    def test_publisher_conflict_before_download_and_during_verification(self):
        self.config.write_bytes(b'Other publisher settings')
        with self.assertRaises(ValueError):
            self.apply()
        self.assertEqual(self.config.read_bytes(), b'Other publisher settings')
        self.config.write_bytes(self.baseline)
        def concurrent(p,f):
            self.config.write_bytes(b'Concurrent publisher settings')
            raise ValueError('Conflict')
        with self.assertRaises(ValueError):
            self.apply(concurrent)
        self.assertEqual(self.config.read_bytes(), b'Concurrent publisher settings')

    def test_failed_verification_restores_v4_and_keeps_handled(self):
        def fail(p,f): raise ValueError('HTTP mismatch')
        with self.assertRaises(ValueError): self.apply(fail)
        self.assertEqual(self.config.read_bytes(), self.baseline)
        self.assertEqual(self.apply(), 'No new production release')

    def test_missing_or_duplicate_home_rule_and_reserved_sitemap_refused(self):
        for before in [self.original.split(b'RewriteCond %{REQUEST_URI} ^/$')[0],
                       self.original + b'RewriteCond %{REQUEST_URI} ^/$\nRewriteRule ^ other [END]\n',
                       self.original + b'RewriteCond %{REQUEST_URI} ^/sitemap-new\\.xml$\nRewriteRule ^ other [END]\n']:
            with self.assertRaises(ValueError): pull.prepared_package(self.files, before, collection=True, home=True)
        crlf = self.original.replace(b'\n',b'\r\n')
        self.assertIn(b'\r\n', pull.prepared_package(self.files, crlf, collection=True, home=True)[2]['after.htaccess'])

    def test_sitemap_tampering_article_loss_and_resource_failures(self):
        files = dict(self.files)
        manifest = json.loads(files['manifest.json'])
        files['sitemap-new.xml'] = files['sitemap-new.xml'].replace(b'/posts/new-one/',b'/private/')
        manifest['files']['sitemap-new.xml'] = deploy.digest(files['sitemap-new.xml'])
        files['manifest.json'] = json.dumps(manifest).encode()
        with self.assertRaises(ValueError): collection.validate(files, home=True)
        with patch.object(pull, 'STORAGE_LIMIT', 1), self.assertRaises(ValueError): self.apply()
        self.assertEqual(self.config.read_bytes(), self.baseline)
        def fail(url): raise OSError('Download failed')
        with self.assertRaises(OSError): pull.apply(self.private,self.public,fail,collection=True,home=True)
        self.assertEqual(self.config.read_bytes(), self.baseline)

    def test_article_removal_and_url_changes_remain_blocked_in_home_mode(self):
        self.apply()
        current = json.loads(self.files['manifest.json'])
        for posts in [current['posts'][:1], [current['posts'][0], dict(current['posts'][1], slug='renamed')]]:
            with self.assertRaises(ValueError):
                collection.preserve_articles(current, dict(current, posts=posts))

    def test_corrupt_home_archive_keeps_exact_v4_state(self):
        archive = self.fixture.fixture.archive
        self.fixture.fixture.archive = b'corrupt archive'
        with self.assertRaises(zipfile.BadZipFile): self.apply()
        self.assertEqual(self.config.read_bytes(), self.baseline)
        self.fixture.fixture.archive = archive
        self.assertIn('updated:', self.apply())


if __name__ == '__main__':
    unittest.main()
