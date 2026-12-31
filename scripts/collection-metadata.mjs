export const SITE = 'https://comfylabo.com';
export const LEGACY_ID = '6a6732df-f6d2-434e-9fca-7e745ad0b11a';
export const articleRoute = post => post._id === LEGACY_ID ? '/4484/' : `/posts/${post.slug}/`;

export function collectionMetadata(post, legacy, cover) {
  const existing = post._id === LEGACY_ID;
  const url = SITE + articleRoute(post);
  const description = existing ? legacy.description : post.seoDescription?.trim() || `${post.title} | ComfyLabo`;
  let image = existing ? legacy.image : {'@type': 'ImageObject', url: SITE + '/readings/comfylabo-logo.jpg', width: 1536, height: 1024};
  if (!existing && post.mainImage?.asset) {
    const match = /^image-([a-f0-9]{40})-([1-9][0-9]*)x([1-9][0-9]*)-(jpg|png|webp)$/.exec(post.mainImage.asset._ref);
    if (!match || Number(match[2]) > 20000 || Number(match[3]) > 20000) throw Error('共有画像の参照が不正です。');
    image = {'@type': 'ImageObject', url: `https://cdn.sanity.io/images/0lwnb6yi/production/${match[1]}-${match[2]}x${match[3]}.${match[4]}`,
      width: Number(match[2]), height: Number(match[3])};
  }
  if (cover && !existing) image = cover;
  const author = existing ? legacy.author : post.author ? {'@type': 'Person', name: post.author} : {'@type': 'Organization', name: 'ComfyLabo'};
  return {description, openGraph: {'og:type': 'article', 'og:description': description, 'og:title': post.title,
    'og:url': url, 'og:image': image.url,
    ...(!existing ? {'og:image:width': String(image.width), 'og:image:height': String(image.height)} : {}),
    ...(post.mainImage?.alt && !existing ? {'og:image:alt': post.mainImage.alt} : {}),
    'og:site_name': 'ComfyLabo', 'og:locale': 'ja_JP'},
    ...(!existing ? {twitter: {'twitter:card': 'summary_large_image', 'twitter:title': post.title, 'twitter:description': description, 'twitter:image': image.url,
      ...(post.mainImage?.alt ? {'twitter:image:alt': post.mainImage.alt} : {})}} : {}),
    structuredData: {'@context': 'https://schema.org', '@type': 'Article', mainEntityOfPage: {'@type': 'WebPage', '@id': url},
      headline: post.title, image, ...(post.publishedAt ? {datePublished: post.publishedAt} : {}), author, description}};
}
