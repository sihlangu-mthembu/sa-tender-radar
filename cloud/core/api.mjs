// Shared HTTP layer for the cloud versions of Tender Radar (Azure Functions and AWS Lambda).
// GET ?industries=ICT %26 Software,Consulting %26 Advisory&provinces=Gauteng&cidb=0&days=2&size=15
import { code } from './tender-radar-core.mjs';

const clamp = (v, lo, hi, dflt) => {
  const n = Number(v);
  return Number.isFinite(n) ? Math.min(hi, Math.max(lo, Math.round(n))) : dflt;
};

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
  try {
    const result = await code(inputs);
    return { status: 200, body: { ...result, source: 'National Treasury eTenders OCDS API', seconds: (Date.now() - started) / 1000 } };
  } catch (e) {
    return { status: 502, body: { error: 'Could not build the shortlist', detail: String(e && e.message || e) } };
  }
}
