"""Explicit collection format; existing single-article receivers reject it by default."""
import json
import re
import xml.etree.ElementTree as ET
from production_deploy import ARTICLE, BASE, IMAGE, digest, BUNDLE_BYTES, usage

TARGET = 'https://comfylabo.com'
LEGACY_FILE = 'legacy/4484/index.html'
POST_FILE = re.compile(r'posts/[a-z0-9]+(?:-[a-z0-9]+)*/index\.html')
MAX_ARTICLES = 101
MAX_FILES = 3 + MAX_ARTICLES * 11


def allowed_file(name, home=False):
    return name in BASE or name == LEGACY_FILE or IMAGE.fullmatch(name) or POST_FILE.fullmatch(name) or (home and name == 'sitemap-new.xml')


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate manifest key')
        result[key] = value
    return result


def validate_aliases(manifest, files):
    aliases = manifest.get('imageAliases', {})
    if not isinstance(aliases, dict) or len(aliases) > len(manifest['posts']) * 10:
        raise ValueError('Invalid image alias table')
    for old, target in aliases.items():
        if (not IMAGE.fullmatch(old) or old in files or not isinstance(target, str) or
                not IMAGE.fullmatch(target) or not target.endswith('.webp') or target not in files):
            raise ValueError('Invalid image alias')
        data = files[target]
        if data[:4] != b'RIFF' or data[8:12] != b'WEBP':
            raise ValueError('Alias target is not WebP')


def validate(files, home=False):
    manifest = json.loads(files['manifest.json'].decode('utf-8'), object_pairs_hook=unique_keys)
    is_home = manifest.get('version') == 5
    if (manifest.get('version') not in (4, 5) or (is_home and not home) or
            manifest.get('kind') != ('production-collection-home' if is_home else 'production-collection') or
            manifest.get('target') != TARGET or manifest.get('postId') != ARTICLE or
            manifest.get('source') != {'kind': 'sanity-published', 'projectId': '0lwnb6yi', 'dataset': 'production'}):
        raise ValueError('Unexpected production collection')
    posts = manifest.get('posts')
    if not isinstance(posts, list) or not 1 <= len(posts) <= MAX_ARTICLES:
        raise ValueError('Unexpected article count')
    ids, slugs, required = set(), set(), set(BASE) | {LEGACY_FILE}
    if is_home:
        required.add('sitemap-new.xml')
    legacy = None
    for post in posts:
        identifier, revision, slug = post.get('id'), post.get('revision'), post.get('slug')
        if (not isinstance(identifier, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}', identifier) or
                identifier.startswith(('drafts.', 'versions.')) or identifier == 'comfylabo-mvp-welcome' or
                not isinstance(revision, str) or not revision.strip() or
                not isinstance(slug, str) or len(slug) > 96 or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', slug) or
                identifier in ids or slug in slugs):
            raise ValueError('Invalid collection identity')
        ids.add(identifier)
        slugs.add(slug)
        if identifier == ARTICLE:
            if slug != '4484':
                raise ValueError('Legacy URL must stay unchanged')
            legacy = post
        else:
            if post.get('publicationSystem') != 'comfylabo-next':
                raise ValueError('Unapproved legacy migration')
            required.add('posts/' + slug + '/index.html')
    if legacy is None or manifest.get('revision') != legacy['revision']:
        raise ValueError('Existing production article is missing')
    expected = manifest.get('files', {})
    if (not isinstance(expected, dict) or not required.issubset(expected) or
            len(expected) > len(required) + len(posts) * 10 or
            any(n not in required and not IMAGE.fullmatch(n) for n in expected) or
            set(files) != set(expected) | {'manifest.json'}):
        raise ValueError('Unexpected collection files')
    for name, checksum in expected.items():
        data = files[name]
        if not data or digest(data) != checksum or (IMAGE.fullmatch(name) and name[6:70] != checksum):
            raise ValueError('Collection checksum mismatch')
    validate_aliases(manifest, files)
    size = sum(map(len, files.values()))
    if size > BUNDLE_BYTES:
        raise ValueError(usage('expandedBytes', size, BUNDLE_BYTES))
    index_script = manifest.get('indexScriptSha256')
    if index_script is not None:
        scripts = re.findall(rb'<script\b([^>]*)>(.*?)</script>', files['index.html'], re.S)
        if (not is_home or not isinstance(index_script, str) or
                not re.fullmatch(r'[a-f0-9]{64}', index_script) or len(scripts) != 1 or
                scripts[0][0].strip() != b'id="comfylabo-index-script"' or digest(scripts[0][1]) != index_script):
            raise ValueError('Index script differs from its approved hash')
    elif b'id="comfylabo-index-script"' in files['index.html']:
        raise ValueError('Index script hash is missing')
    if is_home:
        xml = files['sitemap-new.xml']
        if b'<!' in xml:
            raise ValueError('Unexpected sitemap declaration')
        sitemap = ET.fromstring(xml)
        ns = '{http://www.sitemaps.org/schemas/sitemap/0.9}'
        expected_urls = {TARGET + '/', TARGET + '/4484/'} | {
            TARGET + '/posts/' + p['slug'] + '/' for p in posts if p['id'] != ARTICLE}
        urls = [loc.text for loc in sitemap.findall(ns + 'url/' + ns + 'loc')]
        if sitemap.tag != ns + 'urlset' or len(urls) != len(expected_urls) or set(urls) != expected_urls:
            raise ValueError('Sitemap differs from published article URLs')
    return manifest


def routes(manifest):
    result = [{'url': '/readings/', 'file': 'index.html'}, {'url': '/4484/', 'file': LEGACY_FILE}]
    if manifest.get('version') == 5:
        result.extend([{'url': '/', 'file': 'index.html'}, {'url': '/sitemap-new.xml', 'file': 'sitemap-new.xml'}])
    result.extend({'url': '/posts/' + p['slug'] + '/', 'file': 'posts/' + p['slug'] + '/index.html'}
                  for p in manifest['posts'] if p['id'] != ARTICLE)
    for name in sorted(manifest['files']):
        if name in {'styles.css', 'comfylabo-logo.jpg'} or IMAGE.fullmatch(name):
            # Keep previously published asset URLs valid for cached HTML and existing links.
            result.extend([{'url': '/readings/' + name, 'file': name}, {'url': '/4484/' + name, 'file': name}])
    for old, target in manifest.get('imageAliases', {}).items():
        for prefix in ('/readings/', '/4484/'):
            result.append({'url': prefix + old, 'file': target})
    return sorted(result, key=lambda r: r['url'])


def preserve_articles(previous, incoming):
    if incoming.get('version') not in (4, 5):
        return
    old = previous.get('posts', [{'id': ARTICLE, 'slug': '4484'}])
    new = {p['id']: p['slug'] for p in incoming['posts']}
    if any(new.get(p['id']) != p['slug'] for p in old):
        raise ValueError('Article removal or URL change requires separate approval')
