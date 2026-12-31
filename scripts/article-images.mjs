import { createHash } from "node:crypto";
import sharp from "sharp";
import { MAX_IMAGES } from "../lib/site-files.mjs";

const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
const MAX_TOTAL_BYTES = 8 * 1024 * 1024;
const WIDTH = 1200;
const TARGET_BYTES = 200 * 1024;
const QUALITY = 85;

function imageFormat(bytes) {
  if (bytes.subarray(0, 3).equals(Buffer.from([0xff, 0xd8, 0xff]))) return "jpg";
  if (bytes.subarray(0, 8).equals(Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]))) return "png";
  if (bytes.toString("ascii", 0, 4) === "RIFF" && bytes.toString("ascii", 8, 12) === "WEBP") return "webp";
  throw new Error("本文画像はJPEG・PNG・WebPだけに対応しています。");
}

async function readImage(url, fetcher, expected, budget = {total: 0}) {
  const response = await fetcher(url, { redirect: "error", signal: AbortSignal.timeout(15000) });
  if (response.status !== 200 || !response.body) throw new Error("本文画像を取得できません。生成を中止しました。");
  const reader = response.body.getReader();
  const chunks = [];
  let size = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.length;
      budget.total += value.length;
      if (size > MAX_IMAGE_BYTES || budget.total > MAX_TOTAL_BYTES) throw new Error("本文画像の容量上限を超えています。");
      chunks.push(Buffer.from(value));
    }
  } finally {
    await reader.cancel();
    reader.releaseLock();
  }
  const bytes = Buffer.concat(chunks);
  const format = imageFormat(bytes);
  const mime = format === "jpg" ? "image/jpeg" : `image/${format}`;
  if (response.headers.get("content-type")?.split(";")[0].trim() !== mime || format !== expected) {
    throw new Error("本文画像の形式が応答内容と一致しません。");
  }
  return bytes;
}

async function inspect(bytes, width, height) {
  const image = sharp(bytes, {failOn: "error", limitInputPixels: 25000000});
  const metadata = await image.metadata();
  if (metadata.width !== width || Math.abs(metadata.height - height) > 1 ||
      (metadata.pages || 1) !== 1 || (metadata.orientation || 1) !== 1) {
    throw Error("画像の寸法・向き・フレーム数が不正です。");
  }
  await image.raw().toBuffer();
  return metadata;
}

async function bodyImage(url, original, fetcher) {
  const [, width, height] = /-(\d+)x(\d+)\./.exec(url.pathname).map(Number);
  const info = await inspect(original, width, height);
  if (width <= WIDTH && (original.length <= TARGET_BYTES || info.hasAlpha)) return original;
  const outputWidth = Math.min(width, WIDTH);
  const outputHeight = Math.round(height * outputWidth / width);
  let bytes;
  if (info.hasAlpha || original.length <= TARGET_BYTES) {
    // Small screenshots and transparent artwork retain lossless edges after resizing.
    bytes = await sharp(original).resize({width: outputWidth, withoutEnlargement: true})
      .webp({lossless: true}).toBuffer();
  } else {
    const variant = new URL(url);
    variant.search = `w=${outputWidth}&fit=max&fm=webp&q=${QUALITY}`;
    bytes = await readImage(variant, fetcher, "webp");
  }
  const converted = await inspect(bytes, outputWidth, outputHeight);
  if (info.hasAlpha && !converted.hasAlpha) throw Error("画像の透過情報が失われました。");
  if (bytes.length > MAX_IMAGE_BYTES) throw Error("変換後の画像が大きすぎます。");
  return width <= WIDTH && bytes.length >= original.length ? original : bytes;
}

export async function optimizedCover(image, fetcher = fetch) {
  const url = new URL(image.url);
  const original = await readImage(url, fetcher, url.pathname.split(".").pop());
  const info = await inspect(original, image.width, image.height);
  if (image.width <= WIDTH && original.length <= TARGET_BYTES) return image;
  const width = Math.min(image.width, WIDTH);
  const format = info.hasAlpha ? "png" : "jpg";
  url.search = `w=${width}&fit=max&fm=${format}&q=${QUALITY}`;
  const bytes = await readImage(url, fetcher, format);
  const result = await inspect(bytes, width, Math.round(image.height * width / image.width));
  if (info.hasAlpha && !result.hasAlpha) throw Error("共有画像の透過情報が失われました。");
  if (image.width <= WIDTH && bytes.length >= original.length) return image;
  return {...image, url: url.href, width, height: result.height};
}

export async function collectArticleImages(html, {
  projectId = process.env.NEXT_PUBLIC_SANITY_PROJECT_ID,
  dataset = process.env.NEXT_PUBLIC_SANITY_DATASET,
  fetcher = fetch,
  optimize = false,
} = {}) {
  const sources = [...new Set([...html.matchAll(/<img\b[^>]*\bsrc="([^"]*)"/g)]
    .map((match) => match[1]).filter((src) => src !== "./comfylabo-logo.jpg"))];
  if (sources.length > MAX_IMAGES) throw new Error("本文画像は10枚以内にしてください。");
  if (sources.length && (!/^[a-z0-9]+$/.test(projectId || "") || !/^[A-Za-z0-9_-]+$/.test(dataset || ""))) {
    throw new Error("本文画像のSanity接続先を確認してください。");
  }
  const files = {};
  const imageAliases = new Map();
  let outputTotal = 0;
  const budget = {total: 0};
  for (const source of sources) {
    const url = new URL(source, "https://invalid.local/");
    const prefix = `/images/${projectId}/${dataset}/`;
    if (url.origin !== "https://cdn.sanity.io" || url.username || url.password || url.search || url.hash ||
        !url.pathname.startsWith(prefix) ||
        !/^[a-f0-9]+-[1-9][0-9]*x[1-9][0-9]*\.(jpg|png|webp)$/.test(url.pathname.slice(prefix.length))) {
      throw new Error("本文画像は同じSanityプロジェクトの元画像URLを指定してください。");
    }
    const original = await readImage(url, fetcher, url.pathname.split(".").pop(), budget);
    const bytes = optimize ? await bodyImage(url, original, fetcher) : original;
    outputTotal += bytes.length;
    if (outputTotal > MAX_TOTAL_BYTES) throw Error("公開用画像の容量上限を超えています。");
    const format = imageFormat(bytes);
    const name = `image-${createHash("sha256").update(bytes).digest("hex")}.${format}`;
    if (bytes !== original) {
      const oldName = `image-${createHash("sha256").update(original).digest("hex")}.${imageFormat(original)}`;
      if (oldName !== name) {
        if (imageAliases.has(oldName) && imageAliases.get(oldName) !== name) {
          throw new Error("旧画像URLの対応先が重複しています。");
        }
        imageAliases.set(oldName, name);
      }
    }
    files[name] = bytes;
    html = html.replaceAll(`src="${source}"`, `src="./${name}"`)
      .replaceAll(`href="${source}"`, `href="./${name}"`);
  }
  return { html, files, imageAliases };
}
