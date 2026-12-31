import { createHash, randomUUID } from "node:crypto";
import { mkdir, mkdtemp, readFile, rename, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { validatePost } from "../lib/mvp-snapshot.mjs";
import { renderArticle } from "./mvp-export.mjs";
import { collectArticleImages, optimizedCover } from "./article-images.mjs";
import {validateNewProductionPosts} from './new-production-content.mjs';
import {SITE, LEGACY_ID, articleRoute, collectionMetadata} from './collection-metadata.mjs';

const root = path.resolve(import.meta.dirname, "..");
const capacity = JSON.parse(await readFile(path.join(import.meta.dirname, "production-capacity.json"), "utf8"));
if (!Number.isInteger(capacity.bundleMiB) || capacity.bundleMiB < 1 || capacity.bundleMiB > 256) {
  throw Error("本番配備の容量設定が不正です。");
}
const hash = (bytes) => createHash("sha256").update(bytes).digest("hex");
const articlePath = (slug) => `posts/${slug}/index.html`;

import {CATEGORIES, INDEX_SCRIPT, postDate, categoryFor, searchableText} from './blog-index.mjs';

function dateLabel(value) {
  return new Intl.DateTimeFormat("ja-JP", { year: "numeric", month: "long", day: "numeric", timeZone: "Asia/Tokyo" }).format(new Date(value));
}

function renderIndex(posts, cssVersion, production = false, home = false, logoVersion) {
  const assets = home ? '/readings/' : './';
  return "<!doctype html>\n" + renderToStaticMarkup(h("html", { lang: "ja" },
    h("head", null,
      h("meta", { charSet: "utf-8" }),
      h("meta", { name: "viewport", content: "width=device-width, initial-scale=1" }),
      h("meta", { name: "robots", content: production ? "max-image-preview:large" : "noindex, nofollow" }),
      production ? h('link', {rel: 'canonical', href: SITE + (home ? '/' : '/readings/')}) : null,
      h("title", null, "記事一覧 | ComfyLabo"),
      h("link", { rel: "stylesheet", href: `${assets}styles.css?v=${cssVersion}` }),
    ),
    h("body", null, h("main", {className: home ? "blog-page" : undefined},
      production ? null : h("p", { className: "preview-note" }, "新システムの表示確認用"),
      h("header", null,
        h("img", { className: "logo", src: `${assets}comfylabo-logo.jpg?v=${logoVersion}`, alt: "ComfyLabo", width: 1536, height: 1024 }),
        h("h1", null, "暮らしに、少しの余白を。"),
        h("p", { className: "list-intro" }, "AIと小さな投資、日々の工夫を実際に試しながら、時間・お金・心のゆとりを探すブログです。"),
      ),
      home ? h("div", {className: "collection-layout", "data-blog-index": ""},
        h("aside", {className: "blog-sidebar", "aria-label": "記事の検索とカテゴリー"},
          h("fieldset", {disabled: true, "data-index-controls": ""},
            h("legend", {className: "sr-only"}, "記事を探す"),
            h("form", {role: "search", "data-search-form": ""},
              h("label", {htmlFor: "article-search"}, "記事を検索"),
              h("p", {id: "search-help", className: "search-help"}, "タイトル・本文から探せます。"),
              h("input", {id: "article-search", name: "q", type: "search", placeholder: "キーワードを入力", maxLength: 200, "aria-describedby": "search-help", "data-search-input": ""}),
              h("button", {type: "submit", className: "search-submit"}, "検索"),
            ),
            h("div", {className: "category-filters", role: "group", "aria-labelledby": "category-title"},
              h("h2", {id: "category-title"}, "カテゴリー"),
              ...[{id: 'all', label: 'すべて'}, ...CATEGORIES].filter(c => c.id !== 'uncategorized' || posts.some(p => categoryFor(p) === c.id)).map(category => {
                const count = category.id === 'all' ? posts.length : posts.filter(p => categoryFor(p) === category.id).length;
                return h("button", {key: category.id, type: "button", disabled: count === 0, "data-category-filter": category.id, "aria-pressed": category.id === 'all'}, `${category.label}（${count}）`);
              }),
            ),
            h("button", {type: "button", className: "clear-filters", "data-clear-filters": ""}, "絞り込みを解除"),
          ),
          h("noscript", null, "検索とカテゴリーの絞り込みにはJavaScriptが必要です。全記事はこのまま読めます。"),
        ),
        renderPostList(posts, production, true),
      ) : renderPostList(posts, production, false),
      h("footer", null, "ComfyLabo"),
      home ? h("script", {id: "comfylabo-index-script", dangerouslySetInnerHTML: {__html: INDEX_SCRIPT}}) : null,
    )),
  ));
}

function renderPostList(posts, production, interactive) {
  return h("section", {className: "post-list", "aria-label": "記事一覧"},
    h("p", {className: "post-count", "data-result-count": interactive ? "" : undefined, "aria-live": interactive ? "polite" : undefined, "aria-atomic": interactive ? "true" : undefined}, `全${posts.length}記事`),
    h("p", {className: "no-results", hidden: true, "data-no-results": ""}, "一致する記事がありません。キーワードやカテゴリーを変えてみてください。"),
    h("ul", null, posts.map(post => h("li", {key: post._id, "data-post": interactive ? "" : undefined, "data-category": interactive ? categoryFor(post) : undefined, "data-search": interactive ? searchableText(post) : undefined},
      postDate(post) ? h("time", {dateTime: postDate(post)}, `${dateLabel(postDate(post))}${!post.publishedAt ? '（作成日）' : ''}`) : null,
      h("h2", null, h("a", {href: production ? articleRoute(post) : `./posts/${post.slug}/`}, post.title)),
      interactive ? h("p", {className: "post-category"}, CATEGORIES.find(c => c.id === categoryFor(post)).label) : null,
    ))),
  );
}

export async function buildBlogRelease(input, {
  releaseDirectory = path.join(root, ".mvp/blog-releases"),
  imageOptions,
  source = { kind: "local" },
  production = false,
  home = false,
} = {}) {
  if (typeof home !== 'boolean' || (home && !production)) throw Error('本番トップは明示した本番生成だけで有効です。');
  if (!Array.isArray(input) || !input.length || input.length > (production ? 101 : 100)) throw new Error("公開記事の件数が不正です。");
  let legacyMetadata;
  if (production) {
    if (source.kind !== 'sanity-published' || source.projectId !== '0lwnb6yi' || source.dataset !== 'production' || Object.keys(source).length !== 3 ||
        input.filter(p => p._id === LEGACY_ID && p.slug === '4484').length !== 1) throw Error('本番の取得元または既存記事が不正です。');
    validateNewProductionPosts(input.filter(p => p._id !== LEGACY_ID));
    legacyMetadata = JSON.parse(await readFile(path.join(root, 'config/obsidian-production-metadata.json'), 'utf8'));
    if (legacyMetadata.target !== SITE + '/4484/') throw Error('既存の正規URLが不正です。');
  }
  const slugs = new Set();
  const ids = new Set();
  for (const post of input) {
    validatePost(post);
    if (post._id.startsWith("versions.") || !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(post.slug) ||
        slugs.has(post.slug) || ids.has(post._id) ||
        (post.publishedAt != null && (typeof post.publishedAt !== "string" || !Number.isFinite(Date.parse(post.publishedAt))))) {
      throw new Error("記事のID・slug・公開日時が不正、または重複しています。");
    }
    postDate(post);
    if (home) categoryFor(post);
    slugs.add(post.slug);
    ids.add(post._id);
  }
  const posts = [...input].sort((a, b) =>
    (Date.parse(postDate(b) || "1970-01-01") - Date.parse(postDate(a) || "1970-01-01")) || a._id.localeCompare(b._id),
  );
  const limit = (production ? capacity.bundleMiB : 10) * 1024 * 1024;
  const styles = await readFile(path.join(root, "app/mvp/export.css"));
  const cssVersion = hash(styles).slice(0, 12);
  const logo = await readFile(path.join(root, "public/comfylabo-logo.jpg"));
  const logoVersion = hash(logo).slice(0, 12);
  const files = {
    "index.html": Buffer.from(renderIndex(posts, cssVersion, production, home, logoVersion)),
    "styles.css": styles,
    "comfylabo-logo.jpg": logo,
  };
  if (home) {
    const urls = ['/', ...posts.map(articleRoute)].map(route => `<url><loc>${SITE}${route}</loc></url>`).join('');
    files['sitemap-new.xml'] = Buffer.from(`<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">${urls}</urlset>\n`);
  }
  const imageAliases = new Map();
  for (const post of posts) {
    let metadata = production ? collectionMetadata(post, legacyMetadata) : undefined;
    if (production && post._id !== LEGACY_ID && post.mainImage?.asset) {
      const cover = await optimizedCover(metadata.structuredData.image, imageOptions?.fetcher);
      metadata = collectionMetadata(post, legacyMetadata, cover);
    }
    const collected = await collectArticleImages(renderArticle(post, !production, cssVersion, production ? (home ? '/' : '/readings/') : "../../",
      production ? SITE + articleRoute(post) : undefined, metadata), {...imageOptions, optimize: production});
    let html = collected.html;
    const assetPrefix = production ? '/readings/' : '../../';
    // 画像とスタイルはルートで共有し、深い記事URLからも参照できるようにする。
    for (const name of ["styles.css", "comfylabo-logo.jpg", ...Object.keys(collected.files)]) {
      html = html.replaceAll(`src="./${name}"`, `src="${assetPrefix}${name}"`)
        .replaceAll(`href="./${name}"`, `href="${assetPrefix}${name}"`);
    }
    html = html.replace(`href="./styles.css?v=${cssVersion}"`, `href="${assetPrefix}styles.css?v=${cssVersion}"`);
    html = html.replace(`src="${assetPrefix}comfylabo-logo.jpg"`, `src="${assetPrefix}comfylabo-logo.jpg?v=${logoVersion}"`);
    files[production && post._id === LEGACY_ID ? 'legacy/4484/index.html' : articlePath(post.slug)] = Buffer.from(html);
    Object.assign(files, collected.files);
    for (const [oldName, name] of collected.imageAliases) {
      if (imageAliases.has(oldName) && imageAliases.get(oldName) !== name) {
        throw new Error("記事間で旧画像URLの対応先が異なります。");
      }
      imageAliases.set(oldName, name);
    }
    if (Object.values(files).reduce((sum, bytes) => sum + bytes.length, 0) > limit) {
      throw new Error(`記事一覧を含む成果物全体の容量上限を超えています（上限${limit}バイト）。`);
    }
  }
  // 全記事を検証してから新しい版を作る。1件の失敗でも部分的な一覧を公開しない。
  await mkdir(releaseDirectory, { recursive: true });
  const staging = await mkdtemp(path.join(releaseDirectory, ".building-"));
  try {
    const legacy = production ? posts.find(p => p._id === LEGACY_ID) : null;
    const manifest = { version: production ? (home ? 5 : 4) : 2, kind: production ? (home ? 'production-collection-home' : 'production-collection') : "article-list", source,
      ...(production ? {target: SITE, postId: LEGACY_ID, revision: legacy._rev} : {}),
      ...(home ? {indexScriptSha256: hash(INDEX_SCRIPT)} : {}),
      posts: posts.map((post) => ({ id: post._id, revision: post._rev, slug: post.slug,
        ...(production && post._id !== LEGACY_ID ? {publicationSystem: post.publicationSystem} : {})})), files: {} };
    for (const name of Object.keys(files).sort()) {
      const bytes = files[name];
      await mkdir(path.dirname(path.join(staging, name)), { recursive: true });
      await writeFile(path.join(staging, name), bytes, { flag: "wx" });
      if (hash(await readFile(path.join(staging, name))) !== hash(bytes)) throw new Error("生成したファイルの照合に失敗しました。");
      manifest.files[name] = hash(bytes);
    }
    if (imageAliases.size) {
      for (const oldName of imageAliases.keys()) {
        if (Object.hasOwn(files, oldName)) throw new Error("旧画像URLが現行ファイルと衝突しています。");
      }
      manifest.imageAliases = Object.fromEntries([...imageAliases].sort());
    }
    const manifestBytes = Buffer.from(JSON.stringify(manifest, null, 2) + "\n");
    if (production && Object.values(files).reduce((sum, bytes) => sum + bytes.length, manifestBytes.length) > limit) {
      throw Error("manifestを含めた配備容量上限を超えています。");
    }
    await writeFile(path.join(staging, "manifest.json"), manifestBytes);
    await writeFile(path.join(staging, "SHA256SUMS"), Object.entries(manifest.files).map(([name, digest]) => `${digest}  ${name}\n`).join(""));
    const destination = path.join(releaseDirectory, `${new Date().toISOString().replaceAll(":", "-")}-${randomUUID()}`);
    await rename(staging, destination);
    return destination;
  } catch (error) {
    await rm(staging, { recursive: true, force: true });
    throw error;
  }
}
