import React, { useEffect, useState } from 'react';

const SHORTLIST = import.meta.env.VITE_SHORTLIST_URL;
const HISTORY = import.meta.env.VITE_HISTORY_URL;
const INDUSTRIES = ['Construction & Civil Works', 'ICT & Software', 'Security Services', 'Cleaning & Facilities Management',
  'Medical & Pharmaceutical', 'Consulting & Advisory', 'Engineering & Electrical', 'Transport & Fleet', 'Catering & Events',
  'Training & Education', 'Printing, Stationery & Office', 'Legal Services', 'Financial Services', 'Energy & Water'];
const PROVINCES = ['Gauteng', 'Western Cape', 'KwaZulu-Natal', 'Eastern Cape', 'Limpopo', 'Mpumalanga', 'North West',
  'Free State', 'Northern Cape'];

const qs = (o) => Object.entries(o).filter(([, v]) => v !== '' && v != null).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&');
const verdict = (t) => (t.fit_score >= 70 && (t.days_left ?? 99) >= 7 ? 'GO' : t.fit_score >= 50 ? 'MAYBE' : 'NO-GO');

function Bars({ rows, max }) {
  const top = max ?? Math.max(1, ...rows.map((r) => r.count));
  return (
    <ul className="bars">
      {rows.map((r) => (
        <li key={r.name}>
          <span className="bar-label" title={r.name}>{r.name}</span>
          <span className="bar"><span style={{ width: `${(100 * r.count) / top}%` }} /></span>
          <span className="bar-n">{r.count}</span>
        </li>
      ))}
    </ul>
  );
}

function Daily({ rows }) {
  const top = Math.max(1, ...rows.map((r) => r.count));
  return (
    <div className="daily" role="img" aria-label="Tenders published per day">
      {rows.map((r) => (
        <div key={r.day} className="col" title={`${r.day}: ${r.count}`}>
          <span style={{ height: `${(100 * r.count) / top}%` }} />
        </div>
      ))}
    </div>
  );
}

export default function App() {
  const [profile, setProfile] = useState({ industries: 'Construction & Civil Works', provinces: 'Gauteng', cidb: 6, days: 2 });
  const [short, setShort] = useState(null);
  const [hist, setHist] = useState(null);
  const [filter, setFilter] = useState({ days: 30, province: '', industry: '', q: '' });
  const [busy, setBusy] = useState({ s: false, h: false });
  const [err, setErr] = useState('');

  async function runShortlist(e) {
    e?.preventDefault();
    setBusy((b) => ({ ...b, s: true })); setErr('');
    try {
      const r = await fetch(`${SHORTLIST}?${qs({ ...profile, size: 15 })}`);
      setShort(await r.json());
    } catch { setErr('Could not reach the shortlist API. Try again in a minute.'); }
    setBusy((b) => ({ ...b, s: false }));
  }
  async function runHistory(e) {
    e?.preventDefault();
    setBusy((b) => ({ ...b, h: true }));
    try {
      const r = await fetch(`${HISTORY}?${qs({ ...filter, limit: 25 })}`);
      setHist(await r.json());
    } catch { setErr('Could not reach the history API.'); }
    setBusy((b) => ({ ...b, h: false }));
  }
  useEffect(() => { runHistory(); }, []);

  return (
    <div className="page">
      <header className="top">
        <h1>SA Tender Radar</h1>
        <p>Open South African government tenders from the National Treasury eTenders feed, scored against your company. Code scores every tender and explains why; read the full tender before bidding.</p>
      </header>

      <section className="panel">
        <h2>Your shortlist</h2>
        <form className="row" onSubmit={runShortlist}>
          <label>Industry
            <select value={profile.industries} onChange={(e) => setProfile({ ...profile, industries: e.target.value })}>
              {INDUSTRIES.map((i) => <option key={i}>{i}</option>)}
            </select>
          </label>
          <label>Province
            <select value={profile.provinces} onChange={(e) => setProfile({ ...profile, provinces: e.target.value })}>
              {PROVINCES.map((p) => <option key={p}>{p}</option>)}
            </select>
          </label>
          <label>CIDB grade
            <select value={profile.cidb} onChange={(e) => setProfile({ ...profile, cidb: Number(e.target.value) })}>
              {[0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map((g) => <option key={g} value={g}>{g === 0 ? 'Not graded' : g}</option>)}
            </select>
          </label>
          <button disabled={busy.s}>{busy.s ? 'Scanning eTenders…' : 'Find tenders'}</button>
        </form>
        {err && <p className="err">{err}</p>}
        {short && (
          <>
            <p className="meta">{short.fetched} tenders scanned · {short.open_count} still open · {short.shortlist_count} fit your profile{short.cached ? ' · cached' : ''}</p>
            {short.shortlist_count === 0 && <p className="empty">Nothing fits yet. Try a neighbouring province or another industry.</p>}
            <ol className="tenders">
              {short.shortlist.map((t) => (
                <li key={t.tender_id || t.reference}>
                  <span className={`badge ${verdict(t).toLowerCase()}`}>{verdict(t)}</span>
                  <div>
                    <a href={t.link} target="_blank" rel="noreferrer">{t.title}</a>
                    <p>{t.buyer} · {t.province} · closes {t.closing_date?.slice(0, 10)} ({t.days_left} days){t.cidb_grade ? ` · CIDB ${t.cidb_grade}` : ''}</p>
                    <p className="why">Score {t.fit_score}: {t.fit_reasons}</p>
                  </div>
                </li>
              ))}
            </ol>
          </>
        )}
      </section>

      <section className="panel">
        <h2>Tender history</h2>
        <form className="row" onSubmit={runHistory}>
          <label>Days
            <select value={filter.days} onChange={(e) => setFilter({ ...filter, days: e.target.value })}>
              {[7, 14, 30, 60, 90].map((d) => <option key={d}>{d}</option>)}
            </select>
          </label>
          <label>Province
            <select value={filter.province} onChange={(e) => setFilter({ ...filter, province: e.target.value })}>
              <option value="">All</option>{PROVINCES.map((p) => <option key={p}>{p}</option>)}
            </select>
          </label>
          <label>Industry
            <select value={filter.industry} onChange={(e) => setFilter({ ...filter, industry: e.target.value })}>
              <option value="">All</option>{INDUSTRIES.map((i) => <option key={i}>{i}</option>)}
            </select>
          </label>
          <label>Keyword<input value={filter.q} placeholder="e.g. road, laptops" onChange={(e) => setFilter({ ...filter, q: e.target.value })} /></label>
          <button disabled={busy.h}>{busy.h ? 'Loading…' : 'Show history'}</button>
        </form>
        {hist && (
          <>
            <p className="meta">{hist.matched} tenders match out of {hist.stored_in_window} saved in the last {hist.days} days</p>
            <Daily rows={hist.by_day} />
            <div className="grid">
              <div><h3>Industries</h3><Bars rows={hist.by_industry} /></div>
              <div><h3>Buyers</h3><Bars rows={hist.by_buyer.slice(0, 8)} /></div>
              <div><h3>Provinces</h3><Bars rows={hist.by_province} /></div>
            </div>
          </>
        )}
      </section>
      <footer>Built by Sihlangu Mthembu with AI assistance (Claude). AWS Lambda · DynamoDB · Amplify. Data: National Treasury eTenders OCDS API.</footer>
    </div>
  );
}
