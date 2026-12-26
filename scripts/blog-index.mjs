// Published content only. Explicit category metadata wins over the small title rules.
export const CATEGORIES = [
  {id: 'ai', label: 'AI'},
  {id: 'gadgets', label: 'ガジェット'},
  {id: 'life', label: '暮らし'},
  {id: 'investment', label: '投資'},
  {id: 'uncategorized', label: '未分類'},
];

const existing = new Map([
  ['8821ed96-a75a-43fd-bc79-f422863ca22b', 'ai'],
  ['comfylabo-development-record-20261128', 'ai'],
  ['9d26db87-bbf4-4c12-a683-84e705624637', 'gadgets'],
  ['6a6732df-f6d2-434e-9fca-7e745ad0b11a', 'life'],
]);

export function postDate(post) {
  for (const name of ['publishedAt', '_createdAt']) {
    if (post[name] != null && (typeof post[name] !== 'string' || !Number.isFinite(Date.parse(post[name])))) {
      throw Error('記事の日付が不正です。公開日時と作成日時を確認してください。');
    }
  }
  return post.publishedAt ?? post._createdAt ?? null;
}

export function categoryFor(post) {
  if (post.category != null) {
    if (typeof post.category !== 'string') throw Error('カテゴリーの形式が不正です。');
    return CATEGORIES.find(c => c.id === post.category || c.label === post.category)?.id ?? 'uncategorized';
  }
  if (existing.has(post._id)) return existing.get(post._id);
  const title = post.title.normalize('NFKC');
  if (/投資|仮想通貨|暗号資産|ビットコイン|株式|NISA|イーサリアム/i.test(title)) return 'investment';
  if (/\bAI\b|ChatGPT|NotebookLM|人工知能|生成AI|Claude|Gemini/i.test(title)) return 'ai';
  if (/ガジェット|Apple Watch|iPhone|iPad|MacBook|パソコン|スマートフォン|イヤホン|キーボード|モニター/i.test(title)) return 'gadgets';
  if (/暮らし|Obsidian|ノートアプリ|家事|料理|コーヒー|整理|収納|読書|習慣/i.test(title)) return 'life';
  return 'uncategorized';
}

export function searchableText(post) {
  const body = typeof post.body === 'string' ? post.body : post.body.map(b => b.children.map(c => c.text).join('')).join('\n');
  return `${post.title}\n${body}`;
}

// The script is fixed code; article text stays in escaped HTML attributes, never JS.
export const INDEX_SCRIPT = `(() => {
  const root = document.querySelector('[data-blog-index]');
  if (!root) return;
  const form = root.querySelector('[data-search-form]');
  const input = root.querySelector('[data-search-input]');
  const items = [...root.querySelectorAll('[data-post]')];
  const buttons = [...root.querySelectorAll('[data-category-filter]')];
  const count = root.querySelector('[data-result-count]');
  const empty = root.querySelector('[data-no-results]');
  const normalize = value => value.normalize('NFKC').toLocaleLowerCase('ja-JP').replace(/\\s+/gu, ' ').trim();
  const texts = items.map(item => normalize(item.dataset.search));
  let category = 'all';
  const update = () => {
    const terms = normalize(input.value).split(' ').filter(Boolean);
    let visible = 0;
    items.forEach((item, i) => {
      const matches = (category === 'all' || item.dataset.category === category) && terms.every(term => texts[i].includes(term));
      item.hidden = !matches;
      if (matches) visible += 1;
    });
    buttons.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.categoryFilter === category)));
    count.textContent = !terms.length && category === 'all' ? '全' + items.length + '記事' : items.length + '記事中' + visible + '記事を表示';
    empty.hidden = visible !== 0;
  };
  form.addEventListener('submit', event => { event.preventDefault(); update(); });
  input.addEventListener('input', update);
  buttons.forEach(button => button.addEventListener('click', () => { category = button.dataset.categoryFilter; update(); }));
  root.querySelector('[data-clear-filters]').addEventListener('click', () => { input.value = ''; category = 'all'; update(); input.focus(); });
  root.querySelector('[data-index-controls]').disabled = false;
  update();
})();`;
