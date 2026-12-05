import React, { useEffect, useMemo, useRef, useState } from 'react';

const SHORTLIST = import.meta.env.VITE_SHORTLIST_URL;
const HISTORY = import.meta.env.VITE_HISTORY_URL;
const ASK = import.meta.env.VITE_ASK_URL;
const INDUSTRIES = ['Construction & Civil Works', 'ICT & Software', 'Security Services', 'Cleaning & Facilities Management',
  'Medical & Pharmaceutical', 'Consulting & Advisory', 'Engineering & Electrical', 'Transport & Fleet', 'Catering & Events',
  'Training & Education', 'Printing, Stationery & Office', 'Legal Services', 'Financial Services', 'Energy & Water'];
const PROVINCES = ['Gauteng', 'Western Cape', 'KwaZulu-Natal', 'Eastern Cape', 'Limpopo', 'Mpumalanga', 'North West',
  'Free State', 'Northern Cape'];

// ---------- small helpers ----------
const qs = (o) => Object.entries(o).filter(([, v]) => v !== '' && v != null).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&');
const verdict = (t) => (t.fit_score >= 70 && (t.days_left ?? 99) >= 7 ? 'GO' : t.fit_score >= 50 ? 'MAYBE' : 'NO-GO');
const keyOf = (t) => t.tender_id || t.reference || t.title;
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode: keep in memory only */ } },
};
const fromUrl = () => Object.fromEntries(new URLSearchParams(location.search));
const day = (s) => (s ? String(s).slice(0, 10) : '');

function download(name, text, type) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([text], { type }));
  a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
function toCsv(rows) {
  const cols = ['verdict', 'fit_score', 'title', 'buyer', 'province', 'closing_date', 'days_left', 'cidb_grade', 'briefing_compulsory', 'briefing_date', 'fit_reasons', 'link'];
  const esc = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
  return [cols.join(','), ...rows.map((t) => cols.map((c) => esc(c === 'verdict' ? verdict(t) : t[c])).join(','))].join('\n');
}
function toIcs(t) {
  const d = (s) => day(s).replace(/-/g, '');
  const events = [[`Closes: ${t.title}`, t.closing_date]];
  if (t.briefing_date) events.push([`Compulsory briefing: ${t.title}`, t.briefing_date]);
  return ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//SA Tender Radar//EN',
    ...events.filter(([, s]) => day(s)).flatMap(([summary, s], i) => ['BEGIN:VEVENT', `UID:${keyOf(t)}-${i}@tender-radar`,
      `DTSTAMP:${new Date().toISOString().replace(/[-:]/g, '').slice(0, 15)}Z`, `DTSTART;VALUE=DATE:${d(s)}`,
      `SUMMARY:${summary.replace(/[,;]/g, ' ')}`, `DESCRIPTION:${t.buyer} · ${t.link || ''}`, 'END:VEVENT']),
    'END:VCALENDAR'].join('\r\n');
}

// ---------- pieces ----------
function Dial({ days }) {
  const d = days ?? null;
  const frac = d === null ? 0 : Math.max(0, Math.min(1, d / 30));
  const tone = d === null ? 'muted' : d < 3 ? 'urgent' : d < 7 ? 'soon' : 'ok';
  const r = 20, c = 2 * Math.PI * r;
  return (
    <div className={`dial ${tone}`} title={d === null ? 'No closing date' : `${d} day${d === 1 ? '' : 's'} left`}>
      <svg viewBox="0 0 48 48" aria-hidden="true">
        <circle cx="24" cy="24" r={r} className="track" />
        <circle cx="24" cy="24" r={r} className="fill" strokeDasharray={`${c * frac} ${c}`} transform="rotate(-90 24 24)" />
      </svg>
      <span><b>{d ?? '–'}</b><small>{d === 1 ? 'day' : 'days'}</small></span>
    </div>
  );
}

function Bars({ rows, onPick, active }) {
  const top = Math.max(1, ...rows.map((r) => r.count));
  return (
    <ul className="bars">
      {rows.map((r) => (
        <li key={r.name}>
          <button type="button" className={active === r.name ? 'on' : ''} onClick={() => onPick?.(r.name)} title={`Filter by ${r.name}`}>
            <span className="bar-label">{r.name}</span>
            <span className="bar"><span style={{ width: `${(100 * r.count) / top}%` }} /></span>
            <span className="bar-n">{r.count}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}

function Daily({ rows }) {
  const [hover, setHover] = useState(null);
  const top = Math.max(1, ...rows.map((r) => r.count));
  const total = rows.reduce((a, r) => a + r.count, 0);
  return (
    <div className="daily-wrap">
      <div className="daily-head">
        <span>{hover ? `${new Date(hover.day).toLocaleDateString('en-ZA', { weekday: 'short', day: 'numeric', month: 'short' })}: ${hover.count} tenders` : `${total} tenders published · busiest day ${Math.max(...rows.map((r) => r.count))}`}</span>
      </div>
      <div className="daily" onMouseLeave={() => setHover(null)}>
        {rows.map((r) => {
          const weekend = [0, 6].includes(new Date(r.day).getDay());
          return (
            <div key={r.day} className={`col${weekend ? ' weekend' : ''}`} onMouseEnter={() => setHover(r)} onFocus={() => setHover(r)} tabIndex={0}
                 aria-label={`${r.day}: ${r.count} tenders`}>
              <span style={{ height: `${Math.max(2, (100 * r.count) / top)}%` }} />
            </div>
          );
        })}
      </div>
    </div>
  );
}

function Scanning({ seconds }) {
  const notes = ['Asking National Treasury for new tenders', 'Reading buyers, provinces and CIDB grades', 'Scoring each tender against your profile', 'Still going: eTenders can be slow on busy days'];
  return (
    <div className="scanning" role="status">
      <div className="sweep" aria-hidden="true" />
      <p>{notes[Math.min(notes.length - 1, Math.floor(seconds / 8))]}… <span className="mono">{seconds}s</span></p>
    </div>
  );
}

function Toast({ text }) {
  return text ? <div className="toast" role="status">{text}</div> : null;
}

// ---------- app ----------
// ---------- Tender Q&A: answers from the tender documents, with page citations ----------
const SUGGEST = ['Is there a compulsory briefing session, and where?', 'What CIDB grade is required?',
  'Which documents must be submitted with the bid?', 'How are bids scored?'];
function Answer({ r }) {
  const byN = Object.fromEntries((r.sources || []).map((s) => [s.n, s]));
  const parts = r.answer.split(/(\[\d+\])/g);
  return (
    <div className="answer">
      <p>{parts.map((p, i) => {
        const m = p.match(/^\[(\d+)\]$/); const s = m && byN[Number(m[1])];
        return s ? <a key={i} className="cite" href={`${s.url}#page=${s.page}`} target="_blank" rel="noreferrer"
                     title={`${s.title} · ${s.doc}, page ${s.page}`}>{m[1]}</a> : <span key={i}>{p}</span>;
      })}</p>
      {r.sources?.length > 0 && (
        <ol className="sources">{r.sources.map((s) => (
          <li key={s.n} value={s.n}><a href={`${s.url}#page=${s.page}`} target="_blank" rel="noreferrer">{s.doc}, page {s.page}</a>
            <span className="muted small"> · {s.title}</span></li>))}</ol>
      )}
    </div>
  );
}
function AskPanel({ target, clearTarget, inputRef }) {
  const [q, setQ] = useState('');
  const [log, setLog] = useState([]);
  const [busy, setBusy] = useState(false);
  async function ask(question) {
    const text = (question ?? q).trim();
    if (text.length < 5 || busy) return;
    setBusy(true); setQ('');
    const entry = { q: text, about: target?.title };
    try {
      const r = await fetch(ASK, { method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ question: text, ocid: target?.ocid }) });
      entry.r = r.ok ? await r.json() : { answer: 'The question service did not answer. Try again in a moment.', sources: [] };
    } catch { entry.r = { answer: 'Could not reach the question service.', sources: [] }; }
    setLog((l) => [entry, ...l].slice(0, 6)); setBusy(false);
  }
  return (
    <section className="panel wide ask" id="ask">
      <h2>Ask the tender documents</h2>
      <p className="muted small">Answers come only from the PDFs attached to each tender, with the page they came from. If the documents don&apos;t say, it tells you.</p>
      <form className="ask-row" onSubmit={(e) => { e.preventDefault(); ask(); }}>
        {target && <button type="button" className="chip on" onClick={clearTarget} title="Ask across all tenders instead">{target.title.slice(0, 48)}{target.title.length > 48 ? '…' : ''} ×</button>}
        <input ref={inputRef} value={q} onChange={(e) => setQ(e.target.value)} maxLength={500}
               placeholder={target ? 'Ask about this tender' : 'e.g. Which tenders need CIDB grade 7 for roads?'} aria-label="Question" />
        <button className="primary" disabled={busy}>{busy ? 'Reading…' : 'Ask'}</button>
      </form>
      <div className="tools suggest">{SUGGEST.map((s) => <button key={s} type="button" className="chip" onClick={() => ask(s)} disabled={busy}>{s}</button>)}</div>
      {busy && <p className="muted small reading">Searching the documents…</p>}
      {log.map((e, i) => (
        <article key={log.length - i} className="qa">
          <h3>{e.q}{e.about && <span className="muted small"> · {e.about}</span>}</h3>
          <Answer r={e.r} />
        </article>
      ))}
    </section>
  );
}

export default function App() {
  const url = fromUrl();
  const [profile, setProfile] = useState(() => ({
    industries: url.industries || store.get('tr.profile', {}).industries || 'Construction & Civil Works',
    provinces: url.provinces || store.get('tr.profile', {}).provinces || 'Gauteng',
    cidb: Number(url.cidb ?? store.get('tr.profile', {}).cidb ?? 6), days: 2,
  }));
  const [short, setShort] = useState(null);
  const [hist, setHist] = useState(null);
  const [filter, setFilter] = useState({ days: 7, province: '', industry: '', buyer: '', q: '' });
  const [busy, setBusy] = useState({ s: false, h: false });
  const [secs, setSecs] = useState(0);
  const [err, setErr] = useState('');
  const [show, setShow] = useState({ GO: true, MAYBE: true, 'NO-GO': false });
  const [sort, setSort] = useState('score');
  const [find, setFind] = useState('');
  const [watch, setWatch] = useState(() => store.get('tr.watch', []));
  const [toast, setToast] = useState('');
  const findRef = useRef(null);
  const askRef = useRef(null);
  const [askAbout, setAskAbout] = useState(null);
  const askThis = (t) => { setAskAbout(t); document.getElementById('ask')?.scrollIntoView({ behavior: 'smooth' }); setTimeout(() => askRef.current?.focus(), 400); };

  const say = (t) => { setToast(t); setTimeout(() => setToast(''), 2200); };
  useEffect(() => store.set('tr.watch', watch), [watch]);
  useEffect(() => {
    const k = (e) => { if (e.key === '/' && document.activeElement?.tagName !== 'INPUT') { e.preventDefault(); findRef.current?.focus(); } };
    addEventListener('keydown', k); return () => removeEventListener('keydown', k);
  }, []);
  useEffect(() => {
    if (!busy.s) return; setSecs(0);
    const t = setInterval(() => setSecs((s) => s + 1), 1000); return () => clearInterval(t);
  }, [busy.s]);

  async function runShortlist(e) {
    e?.preventDefault();
    setBusy((b) => ({ ...b, s: true })); setErr('');
    store.set('tr.profile', profile);
    history.replaceState(null, '', `?${qs({ industries: profile.industries, provinces: profile.provinces, cidb: profile.cidb })}`);
    try {
      const r = await fetch(`${SHORTLIST}?${qs({ ...profile, size: 30 })}`);
      if (!r.ok) throw new Error(r.status);
      setShort(await r.json());
    } catch { setErr('The eTenders feed did not answer in time. Try again in a minute; results are cached for 20 minutes once they load.'); }
    setBusy((b) => ({ ...b, s: false }));
  }
  async function runHistory(f = filter) {
    setBusy((b) => ({ ...b, h: true }));
    try { const r = await fetch(`${HISTORY}?${qs({ ...f, limit: 25 })}`); setHist(await r.json()); }
    catch { setErr('Could not reach the history service.'); }
    setBusy((b) => ({ ...b, h: false }));
  }
  const pick = (k) => (v) => { const f = { ...filter, [k]: filter[k] === v ? '' : v }; setFilter(f); runHistory(f); };
  useEffect(() => { runHistory(); if (url.industries) runShortlist(); }, []);

  const list = useMemo(() => {
    if (!short) return [];
    const words = find.toLowerCase().split(/\s+/).filter(Boolean);
    const rows = short.shortlist.filter((t) => show[verdict(t)] &&
      words.every((w) => `${t.title} ${t.buyer} ${t.fit_reasons}`.toLowerCase().includes(w)));
    return rows.sort(sort === 'closing' ? (a, b) => (a.days_left ?? 999) - (b.days_left ?? 999) : (a, b) => b.fit_score - a.fit_score);
  }, [short, show, sort, find]);
  const counts = useMemo(() => (short?.shortlist || []).reduce((a, t) => ((a[verdict(t)] = (a[verdict(t)] || 0) + 1), a), {}), [short]);
  const watching = (t) => watch.some((w) => keyOf(w) === keyOf(t));
  const toggleWatch = (t) => { setWatch((w) => (watching(t) ? w.filter((x) => keyOf(x) !== keyOf(t)) : [...w, t])); say(watching(t) ? 'Removed from your watchlist' : 'Saved to your watchlist'); };
  const liveWatch = watch.map((t) => ({ ...t, days_left: t.closing_date ? Math.ceil((new Date(t.closing_date) - new Date()) / 864e5) : null }))
    .sort((a, b) => (a.days_left ?? 999) - (b.days_left ?? 999));

  return (
    <div className="page">
      <header className="masthead">
        <div className="brand">
          <span className="logo" aria-hidden="true" />
          <div>
            <h1>SA Tender Radar</h1>
            <p>Government tenders from the National Treasury eTenders feed, scored against your company.</p>
          </div>
        </div>
        <div className="stamp">{new Date().toLocaleDateString('en-ZA', { weekday: 'long', day: 'numeric', month: 'long' })}</div>
      </header>

      <main className="layout">
        <section className="panel main">
          <form className="profile" onSubmit={runShortlist}>
            <label>Your industry
              <select value={profile.industries} onChange={(e) => setProfile({ ...profile, industries: e.target.value })}>
                {INDUSTRIES.map((i) => <option key={i}>{i}</option>)}
              </select>
            </label>
            <label>Where you work
              <select value={profile.provinces} onChange={(e) => setProfile({ ...profile, provinces: e.target.value })}>
                {PROVINCES.map((p) => <option key={p}>{p}</option>)}
              </select>
            </label>
            <label>CIDB grade
              <select value={profile.cidb} onChange={(e) => setProfile({ ...profile, cidb: Number(e.target.value) })}>
                {[0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map((g) => <option key={g} value={g}>{g === 0 ? 'Not graded' : `Grade ${g}`}</option>)}
              </select>
            </label>
            <button className="primary" disabled={busy.s}>{busy.s ? 'Scanning…' : 'Find my tenders'}</button>
          </form>

          {busy.s && <Scanning seconds={secs} />}
          {err && <p className="err" role="alert">{err}</p>}

          {!short && !busy.s && (
            <div className="hello">
              <h2>Which tenders are worth bidding for?</h2>
              <p>Pick your industry, province and CIDB grade. Every new tender is scored out of 100 with the reasons shown, so you can see why it made the list.</p>
            </div>
          )}

          {short && !busy.s && (
            <>
              <div className="summary">
                <p><b className="mono">{short.fetched}</b> new tenders scanned · <b className="mono">{short.open_count}</b> still open · <b className="mono">{short.shortlist_count}</b> fit you{short.cached ? ' · from cache' : ''}</p>
                <div className="tools">
                  {['GO', 'MAYBE', 'NO-GO'].map((v) => (
                    <button key={v} type="button" className={`chip ${v.toLowerCase()} ${show[v] ? 'on' : ''}`} aria-pressed={show[v]}
                            onClick={() => setShow({ ...show, [v]: !show[v] })}>{v} <span className="mono">{counts[v] || 0}</span></button>
                  ))}
                  <select value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Sort">
                    <option value="score">Best fit first</option><option value="closing">Closing soonest</option>
                  </select>
                  <input ref={findRef} className="find" value={find} onChange={(e) => setFind(e.target.value)} placeholder="Search results  ( / )" />
                </div>
              </div>

              {list.length === 0 && <p className="empty">Nothing here with these filters. Switch on NO-GO, clear the search, or try a neighbouring province.</p>}
              <ol className="tenders">
                {list.map((t, i) => (
                  <li key={keyOf(t)} style={{ '--i': i }}>
                    <Dial days={t.days_left} />
                    <div className="body">
                      <div className="title-row">
                        <span className={`badge ${verdict(t).toLowerCase()}`}>{verdict(t)}</span>
                        <a href={t.link} target="_blank" rel="noreferrer">{t.title}</a>
                      </div>
                      <p className="who">{t.buyer} · {t.province}{t.cidb_grade ? ` · CIDB ${t.cidb_grade}` : ''} · closes {day(t.closing_date)}</p>
                      <div className="score"><span className="meter"><span style={{ width: `${Math.max(0, Math.min(100, t.fit_score))}%` }} /></span>
                        <span className="mono">{t.fit_score}</span><span className="why">{t.fit_reasons}</span></div>
                      {t.briefing_compulsory === 'Yes' && <p className="flag">Compulsory briefing{t.briefing_date ? ` on ${day(t.briefing_date)}` : ': check the tender document for the date'}</p>}
                    </div>
                    <div className="acts">
                      <button type="button" className={`icon ${watching(t) ? 'on' : ''}`} onClick={() => toggleWatch(t)} aria-pressed={watching(t)}
                              title={watching(t) ? 'Remove from watchlist' : 'Save to watchlist'}>{watching(t) ? '★' : '☆'}</button>
                      <button type="button" className="icon" title="Add deadline (and briefing) to your calendar"
                              onClick={() => { download('tender-deadline.ics', toIcs(t), 'text/calendar'); say('Calendar file downloaded'); }}>📅</button>
                      {ASK && t.ocid && <button type="button" className="icon" title="Ask a question about this tender's documents" onClick={() => askThis(t)}>?</button>}
                    </div>
                  </li>
                ))}
              </ol>
              <div className="foot-tools">
                <button type="button" onClick={() => { download('tender-shortlist.csv', toCsv(list), 'text/csv'); say(`Exported ${list.length} tenders`); }}>Export to Excel (CSV)</button>
                <button type="button" onClick={async () => { try { await navigator.clipboard.writeText(location.href); say('Link copied: it opens this search'); } catch { say('Copy the address bar to share this search'); } }}>Copy share link</button>
              </div>
            </>
          )}
        </section>

        <aside className="panel watch">
          <h2>Watchlist <span className="mono muted">{watch.length}</span></h2>
          {watch.length === 0 ? <p className="muted small">Tap ☆ on a tender to keep it here with a live countdown. Saved on this device only.</p> : (
            <ul>
              {liveWatch.map((t) => (
                <li key={keyOf(t)} className={t.days_left !== null && t.days_left < 7 ? 'soon' : ''}>
                  <a href={t.link} target="_blank" rel="noreferrer">{t.title}</a>
                  <span className="small muted">{t.buyer}</span>
                  <span className="small"><b className="mono">{t.days_left === null ? '–' : t.days_left < 0 ? 'closed' : `${t.days_left}d`}</b> left
                    <button type="button" className="link" onClick={() => toggleWatch(t)}>remove</button></span>
                </li>
              ))}
            </ul>
          )}
        </aside>

        {ASK && <AskPanel target={askAbout} clearTarget={() => setAskAbout(null)} inputRef={askRef} />}

        <section className="panel wide">
          <div className="hist-head">
            <h2>What government has been buying</h2>
            <div className="tools">
              {[7, 30, 90].map((d) => (
                <button key={d} type="button" className={`chip ${String(filter.days) === String(d) ? 'on' : ''}`}
                        onClick={() => { const f = { ...filter, days: d }; setFilter(f); runHistory(f); }}>{d} days</button>
              ))}
              <form onSubmit={(e) => { e.preventDefault(); runHistory(); }}>
                <input value={filter.q} onChange={(e) => setFilter({ ...filter, q: e.target.value })} placeholder="Keyword, e.g. road, laptops" aria-label="Keyword" />
              </form>
            </div>
          </div>
          {['province', 'industry', 'buyer'].some((k) => filter[k]) && (
            <p className="active-filters">Showing {['province', 'industry', 'buyer'].filter((k) => filter[k]).map((k) => (
              <button key={k} type="button" className="chip on" onClick={pick(k)(filter[k])}>{filter[k]} ×</button>))}</p>
          )}
          {busy.h && !hist && <p className="muted">Loading history…</p>}
          {hist && (
            <div className={busy.h ? 'dim' : ''}>
              <p className="summary-line"><b className="mono">{hist.matched}</b> tenders match, from <b className="mono">{hist.stored_in_window}</b> saved in the last {hist.days} days. Click a bar to filter.</p>
              <Daily rows={hist.by_day} />
              <div className="grid">
                <div><h3>Industries</h3><Bars rows={hist.by_industry.slice(0, 8)} onPick={pick('industry')} active={filter.industry} /></div>
                <div><h3>Biggest buyers</h3><Bars rows={hist.by_buyer.slice(0, 8)} onPick={pick('buyer')} active={filter.buyer} /></div>
                <div><h3>Provinces</h3><Bars rows={hist.by_province.slice(0, 8)} onPick={pick('province')} active={filter.province} /></div>
              </div>
              {hist.tenders?.length > 0 && (
                <>
                  <h3 className="recent-h">Latest matching tenders</h3>
                  <ul className="recent">
                    {hist.tenders.slice(0, 10).map((t) => (
                      <li key={t.ocid}><span className="mono muted">{day(t.published)}</span>
                        <a href={t.first_document_url || t.source_url} target="_blank" rel="noreferrer">{t.title}</a>
                        <span className="muted small">{t.buyer}</span></li>
                    ))}
                  </ul>
                </>
              )}
            </div>
          )}
        </section>
      </main>

      <footer>
        <p>Scores are a first filter, not bid advice: always read the full tender document. Data from the National Treasury eTenders OCDS API, refreshed daily at 06:00.</p>
        <p>Built by Sihlangu Mthembu with AI assistance (Claude) · AWS Lambda, DynamoDB, RDS (pgvector) and Amplify · Q&A with LangGraph and Gemini · <a href="https://github.com/sihlangu-mthembu/sa-tender-radar">source on GitHub</a></p>
      </footer>
      <Toast text={toast} />
    </div>
  );
}
