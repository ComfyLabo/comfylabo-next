import assert from 'node:assert/strict';
import {mkdtemp, readFile, rm} from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import {buildBlogRelease} from './blog-export.mjs';
import {LEGACY_ID} from './collection-metadata.mjs';

const source = {kind: 'sanity-published', projectId: '0lwnb6yi', dataset: 'production'};
const legacy = {_id: LEGACY_ID, _rev: 'existing', slug: '4484', title: '既存記事', body: '既存の本文。'};
const post = {_id: 'home-new', _rev: 'published', slug: 'home-new', title: '新しい記事', publicationSystem: 'comfylabo-next', body: '公開済みの本文。'};

test('本番トップを明示すると互換一覧・旧URL・素材URLを維持しcanonicalとサイトマップを生成する', async () => {
  const temp = await mkdtemp(path.join(os.tmpdir(), 'comfy-home-'));
  try {
    const dir = await buildBlogRelease([legacy, post], {production: true, home: true, source, releaseDirectory: temp});
    const manifest = JSON.parse(await readFile(path.join(dir, 'manifest.json')));
    assert.equal(manifest.version, 5);
    assert.equal(manifest.kind, 'production-collection-home');
    const index = await readFile(path.join(dir, 'index.html'), 'utf8');
    assert.ok(index.includes('rel="canonical" href="https://comfylabo.com/"'));
    assert.ok(index.includes(`src="/readings/comfylabo-logo.jpg?v=${manifest.files["comfylabo-logo.jpg"].slice(0, 12)}"`));
    assert.ok(index.includes('href="/readings/styles.css?v='));
    assert.ok(index.includes('href="/4484/"'));
    assert.ok(index.includes('href="/posts/home-new/"'));
    assert.ok(!index.includes('noindex'));
    const article = await readFile(path.join(dir, 'posts/home-new/index.html'), 'utf8');
    assert.ok(article.includes('href="/"'));
    assert.ok(article.includes(`src="/readings/comfylabo-logo.jpg?v=${manifest.files["comfylabo-logo.jpg"].slice(0, 12)}"`));
    assert.ok(article.includes('https://comfylabo.com/posts/home-new/'));
    const sitemap = await readFile(path.join(dir, 'sitemap-new.xml'), 'utf8');
    assert.deepEqual([...sitemap.matchAll(/<loc>(.*?)<\/loc>/g)].map(m => m[1]).sort(),
      ['https://comfylabo.com/', 'https://comfylabo.com/4484/', 'https://comfylabo.com/posts/home-new/'].sort());
    assert.equal(manifest.files['sitemap.xml'], undefined);
    await assert.rejects(buildBlogRelease([legacy, post], {home: true, source, releaseDirectory: temp}));
    await assert.rejects(buildBlogRelease([legacy, {...post, _id: 'drafts.private'}], {production: true, home: true, source, releaseDirectory: temp}));
  } finally { await rm(temp, {recursive: true, force: true}); }
});
