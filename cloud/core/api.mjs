// Shared HTTP layer for the cloud versions of Tender Radar (Azure Functions and AWS Lambda).
// GET ?industries=ICT %26 Software,Consulting %26 Advisory&provinces=Gauteng&cidb=0&days=2&size=15
import { code } from './tender-radar-core.mjs';

const clamp = (v, lo, hi, dflt) => {
  const n = Number(v);
  return Number.isFinite(n) ? Math.min(hi, Math.max(lo, Math.round(n))) : dflt;
};

// Small in-memory cache per warm instance: the eTenders API is slow, and agents often ask twice in a row.
const CACHE = new Map();
const TTL_MS = 20 * 60 * 1000;

export async function shortlist(query = {}) {
  const started = Date.now();
  const inputs = {
    client_industries: String(query.industries || 'ICT & Software, Consulting & Advisory').slice(0, 300),
    client_provinces: String(query.provinces || 'Gauteng, Western Cape').slice(0, 300),
    client_cidb_grade: clamp(query.cidb, 0, 9, 0),
    days_back: clamp(query.days, 0, 3, 2),   // capped: this is a public demo endpoint
    shortlist_size: clamp(query.size, 1, 30, 15),
    page_size: 50,
    max_pages: 20,
  };
  const key = JSON.stringify(inputs);
  const hit = CACHE.get(key);
  if (hit && Date.now() - hit.at < TTL_MS) return { status: 200, body: { ...hit.body, cached: true } };
  try {
    const result = await code(inputs);
    const body = { ...result, source: 'National Treasury eTenders OCDS API', seconds: (Date.now() - started) / 1000 };
    if (!result.fetch_errors || result.fetched > 0) CACHE.set(key, { at: Date.now(), body });
    return { status: 200, body };
  } catch (e) {
    return { status: 502, body: { error: 'Could not build the shortlist', detail: String(e && e.message || e) } };
  }
}
