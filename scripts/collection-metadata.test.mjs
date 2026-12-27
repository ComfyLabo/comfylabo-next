import assert from 'node:assert/strict';
import test from 'node:test';
import {collectionMetadata, LEGACY_ID, SITE} from './collection-metadata.mjs';
import {renderArticle} from './mvp-export.mjs';

const post = {_id: 'renewal', title: 'リニューアル', slug: 'renewal', body: '本文', seoDescription: '説明',
  mainImage: {asset: {_ref: 'image-31315699f7664ae4b7efa4aaf4ebf981132060de-1672x941-png'}, alt: '暮らしの余白'}};
const expected = 'https://cdn.sanity.io/images/0lwnb6yi/production/31315699f7664ae4b7efa4aaf4ebf981132060de-1672x941.png';

test('共有画像をアイキャッチから生成しOGP・Xカード・構造化データへ同じURLを出力する', () => {
  const m = collectionMetadata(post, {});
  assert.equal(m.openGraph['og:image'], expected);
  assert.equal(m.openGraph['og:image:width'], '1672');
  assert.equal(m.openGraph['og:image:alt'], '暮らしの余白');
  assert.equal(m.twitter['twitter:image'], expected);
  assert.equal(m.structuredData.image.url, expected);
  const html = renderArticle(post, false, 'test', '/', SITE+'/posts/renewal/', m);
  assert.ok(html.includes(`property="og:image" content="${expected}"`));
  assert.ok(html.includes(`name="twitter:image" content="${expected}"`));
  assert.ok(html.includes('name="twitter:card" content="summary_large_image"'));
  assert.equal((html.match(/<h1\b/g) || []).length, 1);
  assert.ok(!html.includes('noindex'));
});

test('アイキャッチ未指定時は共通ロゴを維持し、既存4484の画像も変えない', () => {
  assert.equal(collectionMetadata({...post, mainImage: undefined}, {}).openGraph['og:image'], SITE+'/readings/comfylabo-logo.jpg');
  const legacy = {description: '旧説明', image: {'@type':'ImageObject',url:'https://comfylabo.com/old.jpg',width:100,height:60}, author:{name:'author'}};
  assert.equal(collectionMetadata({...post,_id:LEGACY_ID},legacy).openGraph['og:image'], legacy.image.url);
});

test('共有画像の外部URL・破損参照・不正寸法を拒否する', () => {
  for (const ref of ['https://evil.invalid/image.png','image-test-1x1-png',
    'image-'+'a'.repeat(40)+'-999999x1-png', 'image-'+'a'.repeat(40)+'-1x1-svg']) {
    assert.throws(()=>collectionMetadata({...post,mainImage:{asset:{_ref:ref}}},{}));
  }
});
