// GET /history?days=30&province=Gauteng&industry=Construction&buyer=Johannesburg&q=road&limit=50
import { clamp, dates, readDays } from './store.mjs';

const has = (field, want) => !want || String(field || '').toLowerCase().includes(String(want).toLowerCase());

export async function history(q = {}, read = readDays) {
  const days = clamp(q.days, 1, 90, 30);
  const limit = clamp(q.limit, 1, 200, 50);
  const window = dates(days);
  const all = (await read(window)).filter((t) => q.letters === '1' || (t.notice_type || 'Tender') === 'Tender');
  const hits = all.filter((t) => has(t.province, q.province) && has(t.industries_all || t.industry_primary, q.industry)
    && has(t.buyer, q.buyer) && has(`${t.title} ${t.description} ${t.reference}`, q.q));
  const count = (k) => Object.entries(hits.reduce((a, t) => ((a[t[k] || 'Unknown'] = (a[t[k] || 'Unknown'] || 0) + 1), a), {}))
    .sort((a, b) => b[1] - a[1]).slice(0, 12).map(([name, n]) => ({ name, count: n }));
  hits.sort((a, b) => String(b.published).localeCompare(String(a.published)));
  return { days, matched: hits.length, stored_in_window: all.length,
    filters: { province: q.province, industry: q.industry, buyer: q.buyer, q: q.q },
    by_day: window.slice().reverse().map((d) => ({ day: d, count: hits.filter((t) => t.day === d).length })),
    by_industry: count('industry_primary'), by_province: count('province'), by_buyer: count('buyer'),
    tenders: hits.slice(0, limit).map(({ description, documents, ...t }) => ({ ...t, documents: (documents || []).length })) };
}
