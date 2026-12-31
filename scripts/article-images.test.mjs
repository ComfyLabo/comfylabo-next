import assert from "node:assert/strict";
import test from "node:test";
import sharp from "sharp";
import { collectArticleImages, optimizedCover } from "./article-images.mjs";

const source = "https://cdn.sanity.io/images/test123/production/abcdef-1x1.png";
const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=", "base64");
const config = { projectId: "test123", dataset: "production" };
const response = () => new Response(png, { headers: { "content-type": "image/png" } });

test("本文画像を一度だけ取得し、画像と原寸リンクを同梱ファイルへ置き換える", async () => {
  let calls = 0;
  const result = await collectArticleImages(`<img src="${source}"/><img src="${source}"/><a href="${source}">原寸</a>`, {
    ...config, fetcher: async (url, options) => {
      calls++;
      assert.equal(url.href, source);
      assert.equal(options.redirect, "error");
      return response();
    },
  });
  assert.equal(calls, 1);
  const [name] = Object.keys(result.files);
  assert.match(name, /^image-[a-f0-9]{64}\.png$/);
  assert.deepEqual(result.files[name], png);
  assert.ok(!result.html.includes("cdn.sanity.io"));
  assert.ok(result.html.includes(`href="./${name}"`));
});

test("外部URL・別プロジェクト・相対画像・SVG・認証付きURLは取得しない", async () => {
  for (const url of ["http://127.0.0.1/private.png", "https://example.com/a.png", "./missing.png",
    source.replace("test123", "other"), source + "?download=1", source.replace(".png", ".svg"),
    source.replace("https://", "https://user:secret@")]) {
    await assert.rejects(collectArticleImages(`<img src="${url}"/>`, {
      ...config, fetcher: () => assert.fail("must not fetch"),
    }));
  }
});

test("画像の欠落・形式不一致・容量超過・枚数超過を失敗にする", async () => {
  for (const fetcher of [
    async () => new Response("missing", { status: 404 }),
    async () => new Response("<html>error</html>", { headers: { "content-type": "image/png" } }),
    async () => new Response(png, { headers: { "content-type": "text/html" } }),
    async () => new Response(Buffer.alloc(5 * 1024 * 1024 + 1), { headers: { "content-type": "image/png" } }),
    async () => { throw new Error("network unavailable"); },
  ]) {
    await assert.rejects(collectArticleImages(`<img src="${source}"/>`, { ...config, fetcher }));
  }
  const html = Array.from({ length: 11 }, (_, i) => `<img src="${source.replace("abcdef", i.toString(16))}"/>`).join("");
  await assert.rejects(collectArticleImages(html, { ...config, fetcher: () => assert.fail("must not fetch") }));
  const threeImages = Array.from({ length: 3 }, (_, i) => `<img src="${source.replace("abcdef", i.toString(16))}"/>`).join("");
  const largePng = Buffer.concat([png, Buffer.alloc(3 * 1024 * 1024)]);
  await assert.rejects(collectArticleImages(threeImages, { ...config, fetcher: async () =>
    new Response(largePng, { headers: { "content-type": "image/png" } }),
  }), /容量上限/);
});

test("本番の大型画像はSanityで縮小し、ハッシュ名で一度だけ同梱する", async () => {
  const url = source.replace("1x1", "1600x900");
  const raw = await sharp({create:{width:1600,height:900,channels:3,background:"white"}}).png().toBuffer();
  const original = Buffer.concat([raw, Buffer.alloc(210 * 1024)]);
  const webp = await sharp(raw).resize(1200).webp().toBuffer();
  const calls = [];
  const fetcher = async u => {
    calls.push(u.href);
    return u.search ? new Response(webp, {headers: {"content-type":"image/webp"}})
      : new Response(original, {headers: {"content-type":"image/png"}});
  };
  const result = await collectArticleImages(`<img src="${url}"/><img src="${url}"/>`, {...config, optimize:true, fetcher});
  assert.deepEqual(calls, [url, url+"?w=1200&fit=max&fm=webp&q=85"]);
  assert.equal(Object.keys(result.files).length, 1);
  assert.deepEqual(Object.values(result.files)[0], webp);
  assert.equal(result.html.split(".webp").length, 3);
  for (const bad of [new Response("missing",{status:404}), new Response(webp, {headers:{"content-type":"image/png"}}),
    new Response(await sharp(raw).webp().toBuffer(), {headers:{"content-type":"image/webp"}})]) {
    await assert.rejects(collectArticleImages(`<img src="${url}"/>`, {...config, optimize:true,
      fetcher: async u => u.search ? bad : fetcher(u)}));
  }
});

test("透過画像の縮小でアルファを保ち、小さい画像は引き伸ばさない", async () => {
  for (const width of [64, 1600]) {
    const url = source.replace("1x1", width+"x100");
    const raw = await sharp({create:{width,height:100,channels:4,background:{r:10,g:20,b:30,alpha:0.5}}}).png().toBuffer();
    const result = await collectArticleImages(`<img src="${url}"/>`, {...config, optimize:true,
      fetcher: async u => {
        assert.equal(u.href,url);
        return new Response(raw,{headers:{"content-type":"image/png"}});
      }});
    const bytes = Object.values(result.files)[0];
    const info = await sharp(bytes).metadata();
    assert.equal(info.width, Math.min(1200,width));
    assert.ok(info.hasAlpha);
    if (width === 64) assert.deepEqual(bytes,raw);
  }
});

test("共有画像の実寸と形式を検証し、変換漏れは拒否する", async () => {
  const image = {url:source.replace("1x1","1600x900"),width:1600,height:900};
  const raw = await sharp({create:{width:1600,height:900,channels:3,background:"red"}}).png().toBuffer();
  const jpeg = await sharp(raw).resize(1200).jpeg().toBuffer();
  const cover = await optimizedCover(image, async u => u.search
    ? new Response(jpeg,{headers:{"content-type":"image/jpeg"}})
    : new Response(raw,{headers:{"content-type":"image/png"}}));
  assert.equal(cover.width,1200);
  assert.equal(cover.height,675);
  assert.ok(cover.url.endsWith("w=1200&fit=max&fm=jpg&q=85"));
  await assert.rejects(optimizedCover(image,async () => new Response(raw,{headers:{"content-type":"image/png"}})));
});
