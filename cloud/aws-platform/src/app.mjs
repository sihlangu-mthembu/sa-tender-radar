// The Tender Radar site and API: one Lambda behind a throttled API Gateway HTTP API.
//   GET /            the dashboard            GET /shortlist  tenders scored for a client profile
//   GET /history     what buyers published    GET /health     when the collector last ran
// Everything is read from the tenders the daily collector saved, so an answer takes a second and never waits on eTenders.
import { readFile } from 'node:fs/promises';
import { extname, join, normalize } from 'node:path';
import { code } from './core/tender-radar-core.mjs';
import { clamp, dates, readDays, lastRun } from './store.mjs';
import { history } from './history.mjs';

const SITE = join(import.meta.dirname, 'site');
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
  '.svg': 'image/svg+xml', '.png': 'image/png', '.ico': 'image/x-icon', '.woff2': 'font/woff2' };
const SAFE = { 'x-content-type-options': 'nosniff', 'referrer-policy': 'strict-origin-when-cross-origin',
  'strict-transport-security': 'max-age=31536000' };
const CSP = "default-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
  + "img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'";

const json = (statusCode, body, maxAge = 300) => ({ statusCode, body: JSON.stringify(body),
  headers: { ...SAFE, 'content-type': 'application/json', 'cache-control': statusCode === 200 ? `public, max-age=${maxAge}` : 'no-store',
    'access-control-allow-origin': '*' } });

export async function shortlist(q = {}, read = readDays) {
  const days = clamp(q.days, 0, 14, 2);
  const saved = await read(dates(days + 1));
  const body = await code({
    client_industries: String(q.industries || 'ICT & Software, Consulting & Advisory').slice(0, 300),
    client_provinces: String(q.provinces || 'Gauteng, Western Cape').slice(0, 300),
    client_cidb_grade: clamp(q.cidb, 0, 9, 0), shortlist_size: clamp(q.size, 1, 30, 15), saved_rows: saved });
  return { ...body, days, source: 'National Treasury eTenders OCDS API, saved daily' };
}

export async function site(path) {
  const rel = normalize(decodeURIComponent(path === '/' ? '/index.html' : path)).replace(/^([/\\]|\.\.)+/, '');
  const type = TYPES[extname(rel)];
  if (!type || rel.includes('..')) return json(404, { error: 'Not found' });
  try {
    const data = await readFile(join(SITE, rel));
    const text = /text|javascript|svg/.test(type);
    return { statusCode: 200, body: data.toString(text ? 'utf8' : 'base64'), isBase64Encoded: !text,
      headers: { ...SAFE, 'content-type': type, 'content-security-policy': CSP,
        'cache-control': rel.startsWith('assets') ? 'public, max-age=31536000, immutable' : 'public, max-age=300' } };
  } catch { return json(404, { error: 'Not found' }); }
}

export const handler = async (event = {}) => {
  const path = event.rawPath || '/';
  const q = event.queryStringParameters || {};
  try {
    if (path === '/shortlist') return json(200, await shortlist(q));
    if (path === '/history') return json(200, await history(q));
    if (path === '/health') {
      const run = await lastRun();
      const hours = run ? (Date.now() - new Date(run.finished_at)) / 36e5 : null;
      return json(run && hours < 30 ? 200 : 503, { ok: Boolean(run && hours < 30), last_collection: run, hours_ago: hours && Math.round(hours) }, 60);
    }
    return await site(path);
  } catch (e) {
    console.error(JSON.stringify({ path, error: String((e && e.stack) || e).slice(0, 800) }));
    return json(500, { error: 'Something went wrong. Try again in a minute.' });
  }
};
