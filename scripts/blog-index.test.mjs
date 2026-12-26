import assert from 'node:assert/strict';
import {mkdtemp, readFile, rm} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import {postDate, categoryFor, INDEX_SCRIPT} from './blog-index.mjs';
import {buildBlogRelease} from './blog-export.mjs';
import {LEGACY_ID} from './collection-metadata.mjs';

test('新着順は公開日時を優先し、未設定だけ作成日時を使う', () => {
  assert.equal(postDate({publishedAt: '2026-03-20T01:08:00Z', _createdAt: '2026-11-25T00:00:00Z'}), '2026-03-20T01:08:00Z');
  assert.equal(postDate({publishedAt: null, _createdAt: '2026-12-06T10:39:51Z'}), '2026-12-06T10:39:51Z');
  assert.throws(() => postDate({_createdAt: 'invalid'}));
});

test('カテゴリーは明示値と既存記事を優先し、不明な記事を推測で分類しない', () => {
  assert.equal(categoryFor({_id: 'new', title: 'AIと投資', category: '暮らし'}), 'life');
  assert.equal(categoryFor({_id: '9d26db87-bbf4-4c12-a683-84e705624637', title: 'レビュー'}), 'gadgets');
  for (const [title, category] of [['ChatGPTを試す', 'ai'], ['Apple Watchレビュー', 'gadgets'], ['Obsidianの設定', 'life'], ['NISAを始める', 'investment'], ['未知の話題', 'uncategorized']]) {
    assert.equal(categoryFor({_id: 'new', title}), category);
  }
  assert.throws(() => categoryFor({category: [], title: 'AI'}));
});

test('本文検索データをJSから分離し、新着順と検索コードの整合を生成時に保つ', async () => {
  const temp = await mkdtemp(path.join(os.tmpdir(), 'comfy-index-'));
  const legacy = {_id: LEGACY_ID, _rev: 'existing', slug: '4484', title: '旧記事', body: '旧本文', publishedAt: '2026-03-20T00:00:00Z'};
  const input = {_id: 'new-post', _rev: 'published', slug: 'new-post', publicationSystem: 'comfylabo-next', title: 'NotebookLMの話', body: '</script><script>alert("x")</script>\n検索だけの語句', _createdAt: '2026-12-06T00:00:00Z'};
  try {
    const dir = await buildBlogRelease([legacy, input], {production: true, home: true, source: {kind: 'sanity-published', projectId: '0lwnb6yi', dataset: 'production'}, releaseDirectory: temp});
    const manifest = JSON.parse(await readFile(path.join(dir, 'manifest.json')));
    const html = await readFile(path.join(dir, 'index.html'), 'utf8');
    assert.equal(manifest.posts[0].id, input._id);
    assert.ok(html.includes('（作成日）'));
    assert.ok(html.includes('検索だけの語句'));
    assert.ok(html.includes('&lt;/script&gt;&lt;script&gt;'));
    const scripts = [...html.matchAll(/<script\b[^>]*>(.*?)<\/script>/gs)];
    assert.equal(scripts.length, 1);
    assert.equal(scripts[0][1], INDEX_SCRIPT);
    assert.equal(createHash('sha256').update(INDEX_SCRIPT).digest('hex'), manifest.indexScriptSha256);
    assert.ok(!INDEX_SCRIPT.includes('fetch(') && !INDEX_SCRIPT.includes('innerHTML'));
    assert.ok(html.includes('記事を検索') && html.includes('カテゴリー'));
  } finally { await rm(temp, {recursive: true, force: true}); }
});
