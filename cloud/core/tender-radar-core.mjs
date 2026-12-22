// GENERATED from activepieces/fetch-and-classify.ts by cloud/build-core.sh: edit the .ts file, then rebuild.
const FETCH_ERRORS = [];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function getJSON(url, first = 1) {
  for (let attempt = first; attempt <= 4; attempt++) {
    try {
      const res = await fetch(url, { headers: { Accept: "application/json" } });
      if (res.ok) return await res.json();
      if (attempt === 4) FETCH_ERRORS.push(`HTTP ${res.status}: ${url}`);
    } catch (e) {
      if (attempt === 4) FETCH_ERRORS.push(`${e.message}: ${url}`);
    }
    await sleep(1500 * attempt);
  }
  return null;
}
async function rescuePage(day, page, pageSize, stop) {
  const from = (page - 1) * pageSize;
  const found = [];
  let lost = 0, deadTens = 0;
  const ask = (n, size, first) => getJSON(
    `https://ocds-api.etenders.gov.za/api/OCDSReleases?PageNumber=${n}&PageSize=${size}&dateFrom=${day}&dateTo=${day}`,
    first
  );
  const list = (body) => Array.isArray(body) ? body : body.releases || body.data || [];
  for (let ten = from / 10 + 1; ten <= (from + pageSize) / 10; ten++) {
    if (stop()) return { found, lost: lost + 1, ended: true, gaveUp: true };
    const body = await ask(ten, 10, 3);
    if (body) {
      found.push(...list(body));
      if (list(body).length < 10) return { found, lost, ended: true, gaveUp: false };
      continue;
    }
    let missed = 0;
    for (let one = (ten - 1) * 10 + 1; one <= ten * 10; one++) {
      if (stop()) return { found, lost: lost + missed + 1, ended: true, gaveUp: true };
      const single = await ask(one, 1, 4);
      if (!single) {
        missed++;
        continue;
      }
      if (!list(single).length) return { found, lost: lost + missed, ended: true, gaveUp: false };
      found.push(...list(single));
    }
    lost += missed;
    if (missed === 10 && ++deadTens === 2) return { found, lost, ended: true, gaveUp: true };
  }
  return { found, lost, ended: false, gaveUp: false };
}
async function fetchReleases(inputs) {
  const daysBack = Number(inputs.days_back ?? 2);
  const pageSize = Number(inputs.page_size ?? 50);
  const maxPages = Number(inputs.max_pages ?? 20);
  const fmt = (d) => d.toISOString().slice(0, 10);
  const all = [];
  for (let d = daysBack; d >= Number(inputs.days_until ?? 0); d--) {
    const day = fmt(new Date(Date.now() - d * 864e5));
    let failures = 0;
    for (let page = 1; page <= maxPages; page++) {
      const url = `https://ocds-api.etenders.gov.za/api/OCDSReleases?PageNumber=${page}&PageSize=${pageSize}&dateFrom=${day}&dateTo=${day}`;
      const body = await getJSON(url);
      if (!body && inputs.rescue_until) {
        const before = FETCH_ERRORS.length - 1;
        const r = await rescuePage(day, page, pageSize, () => Date.now() > Number(inputs.rescue_until));
        FETCH_ERRORS.length = before;
        for (let i = 0; i < r.lost; i++) FETCH_ERRORS.push(`${r.gaveUp ? "gave up on" : "damaged tender on"} ${day}, page ${page}`);
        all.push(...r.found);
        if (r.ended) break;
        continue;
      }
      if (!body) {
        if (++failures >= 2) break;
        else continue;
      }
      failures = 0;
      const batch = Array.isArray(body) ? body : body.releases || body.data || [];
      all.push(...batch);
      if (batch.length < pageSize || !(body.links && body.links.next)) break;
    }
  }
  return all;
}
const code = async (inputs) => {
  FETCH_ERRORS.length = 0; // warm cloud instances reuse this module: start each run clean
  const PROVINCES = [
    "Eastern Cape",
    "Free State",
    "Gauteng",
    "KwaZulu-Natal",
    "Limpopo",
    "Mpumalanga",
    "North West",
    "Northern Cape",
    "Western Cape"
  ];
  const PROVINCE_ALIASES = {
    "kzn": "KwaZulu-Natal",
    "kwazulu natal": "KwaZulu-Natal",
    "gp": "Gauteng",
    "wc": "Western Cape",
    "ec": "Eastern Cape",
    "nw": "North West",
    "nc": "Northern Cape",
    "fs": "Free State",
    // cities, metros & towns -> province (procuring entity names often only mention a place)
    "johannesburg": "Gauteng",
    "pretoria": "Gauteng",
    "tshwane": "Gauteng",
    "ekurhuleni": "Gauteng",
    "soweto": "Gauteng",
    "midrand": "Gauteng",
    "sedibeng": "Gauteng",
    "west rand": "Gauteng",
    "vaal": "Gauteng",
    "cape town": "Western Cape",
    "stellenbosch": "Western Cape",
    "george": "Western Cape",
    "drakenstein": "Western Cape",
    "boland": "Western Cape",
    "overberg": "Western Cape",
    "west coast": "Western Cape",
    "cape winelands": "Western Cape",
    "port elizabeth": "Eastern Cape",
    "gqeberha": "Eastern Cape",
    "nelson mandela bay": "Eastern Cape",
    "east london": "Eastern Cape",
    "buffalo city": "Eastern Cape",
    "mthatha": "Eastern Cape",
    "makhanda": "Eastern Cape",
    "walter sisulu": "Eastern Cape",
    "king sabata": "Eastern Cape",
    "durban": "KwaZulu-Natal",
    "ethekwini": "KwaZulu-Natal",
    "pietermaritzburg": "KwaZulu-Natal",
    "msunduzi": "KwaZulu-Natal",
    "richards bay": "KwaZulu-Natal",
    "umhlathuze": "KwaZulu-Natal",
    "newcastle": "KwaZulu-Natal",
    "zululand": "KwaZulu-Natal",
    "mangosuthu": "KwaZulu-Natal",
    "bloemfontein": "Free State",
    "mangaung": "Free State",
    "welkom": "Free State",
    "matjhabeng": "Free State",
    "polokwane": "Limpopo",
    "thohoyandou": "Limpopo",
    "vhembe": "Limpopo",
    "capricorn": "Limpopo",
    "mopani": "Limpopo",
    "sekhukhune": "Limpopo",
    "waterberg": "Limpopo",
    "mbombela": "Mpumalanga",
    "nelspruit": "Mpumalanga",
    "emalahleni": "Mpumalanga",
    "witbank": "Mpumalanga",
    "secunda": "Mpumalanga",
    "ehlanzeni": "Mpumalanga",
    "nkangala": "Mpumalanga",
    "gert sibande": "Mpumalanga",
    "kimberley": "Northern Cape",
    "upington": "Northern Cape",
    "sol plaatje": "Northern Cape",
    "namakwa": "Northern Cape",
    "mahikeng": "North West",
    "mafikeng": "North West",
    "rustenburg": "North West",
    "potchefstroom": "North West",
    "klerksdorp": "North West",
    "bojanala": "North West",
    "orbit tvet": "North West"
  };
  const BUYER_TYPES = {
    "State-owned company": ["eskom", "transnet", "sanral", "prasa", "denel", "saa", "acsa", "rand water", "telkom", "sabc", "post office"],
    "Municipality / Metro": ["municipality", "metropolitan", "city of", "district municipality", "local municipality"],
    "University / TVET": ["university", "tvet", "college"],
    "Health facility": ["hospital", "clinic"],
    "Provincial department": ["provincial", "gauteng department", "western cape government", "kzn department", "eastern cape department"],
    "National department": ["department of", "national treasury", "sars", "statistics south africa"],
    "Public entity / Agency": ["agency", "authority", "board", "council", "fund", "institute", "commission", "seta"]
  };
  const INDUSTRIES = {
    "Construction & Civil Works": ["construction", "civil", "road", "building", "renovation", "paving", "bridge", "pipeline", "sanitation", "reservoir"],
    "ICT & Software": ["ict", "software", "network", "server", "licen", "data centre", "it services", "cyber", "laptop", "computer", "website", "digital"],
    "Security Services": ["security services", "guarding", "cctv", "access control", "armed response"],
    "Cleaning & Facilities Management": ["cleaning", "hygiene", "pest control", "facilities management", "garden", "waste removal"],
    "Medical & Pharmaceutical": ["medical", "pharmaceutical", "medicine", "surgical", "laboratory", "dental", "ppe"],
    "Consulting & Advisory": ["consult", "advisory", "feasibility", "strategy", "audit", "valuation", "research", "evaluation study"],
    "Engineering & Electrical": ["electrical", "mechanical", "engineering", "substation", "transformer", "hvac", "generator", "solar"],
    "Transport & Fleet": ["vehicle", "fleet", "transport", "bus ", "logistics", "courier", "tyre"],
    "Catering & Events": ["catering", "food", "events", "venue", "accommodation", "conference"],
    "Training & Education": ["training", "skills development", "learnership", "workshop", "capacity building"],
    "Printing, Stationery & Office": ["printing", "stationery", "office furniture", "toner", "branding"],
    "Legal Services": ["legal", "attorney", "litigation", "panel of attorneys"],
    "Financial Services": ["financial", "insurance", "banking", "debt collection", "actuarial", "accounting"],
    "Energy & Water": ["energy", "water", "electricity", "borehole", "fuel", "diesel"]
  };
  const FLAGS = [
    ["B-BBEE level required", /b-?bbee|bee level|broad[- ]based/i],
    ["Local content / production requirement", /local content|local production/i],
    ["CSD registration required", /\bcsd\b|central supplier database/i],
    ["Tax compliance (SARS PIN) required", /tax compliance|sars pin|tcs pin/i],
    ["CIDB grading required", /\bcidb\b/i],
    ["Professional registration (e.g. ECSA, SACPCMP)", /\becsa\b|sacpcmp|sacap|sacnasp|professional registration/i],
    ["Security clearance / PSIRA", /psira|security clearance/i],
    ["Site visit required", /site (visit|inspection)/i]
  ];
  const lc = (s) => (s || "").toString().toLowerCase();
  const has = (text, w) => w.trim().length <= 4 ? new RegExp(`\\b${w.trim()}\\b`).test(text) : text.includes(w);
  const firstMatch = (text, dict, fallback) => {
    for (const [label, words] of Object.entries(dict)) {
      if (words.some((w) => has(text, w))) return label;
    }
    return fallback;
  };
  const allMatches = (text, dict) => Object.entries(dict).filter(([, words]) => words.some((w) => has(text, w))).map(([label]) => label);
  const MUNICIPALITIES = {
    "Eastern Cape": ["winnie madikizela-mandela", "king sabata dalindyebo", "sundays river valley", "nelson mandela bay", "blue crane route", "dr beyers naude", "inxuba yethemba", "raymond mhlaba", "sarah baartman", "enoch mgijima", "intsika yethu", "port st johns", "walter sisulu", "buffalo city", "ingquza hill", "alfred nzo", "chris hani", "dr ab xuma", "ntabankulu", "o.r. tambo", "sakhisizwe", "amahlathi", "great kei", "joe gqabi", "kou-kamma", "matatiele", "umzimvubu", "amathole", "elundini", "koukamma", "mhlontlo", "ngqushwa", "nyandeni", "or tambo", "engcobo", "mbhashe", "mbizana", "ndlambe", "makana", "mnquma", "kouga", "senqu"],
    "Free State": ["thabo mofutsanyana", "maluti a phofung", "maluti-a-phofung", "lejweleputswa", "fezile dabi", "masilonyana", "metsimaholo", "matjhabeng", "tswelopele", "dihlabeng", "letsemeng", "phumelela", "kopanong", "mangaung", "mantsopa", "mohokare", "nketoana", "tokologo", "moqhaka", "ngwathe", "setsoto", "xhariep", "mafube", "nala"],
    "Gauteng": ["city of johannesburg", "rand west city", "mogale city", "ekurhuleni", "west rand", "emfuleni", "merafong", "sedibeng", "midvaal", "tshwane", "lesedi"],
    "KwaZulu-Natal": ["dr nkosazana dlamini zuma", "inkosi langalibalele", "big five hlabisa", "umhlabuyalingana", "greater kokstad", "king cetshwayo", "umgungundlovu", "mkhambathini", "ray nkonyeni", "umkhanyakude", "umuziwabantu", "alfred duma", "harry gwala", "mthonjaneni", "ubuhlebezwe", "dannhauser", "okhahlamba", "umhlathuze", "umzimkhulu", "umzinyathi", "abaqulusi", "ethekwini", "kwadukuza", "maphumulo", "mtubatuba", "newcastle", "umshwathi", "uphongolo", "endumeni", "impendle", "msunduzi", "richmond", "umfolozi", "umlalazi", "uthukela", "zululand", "amajuba", "mandeni", "mpofana", "ndwedwe", "nkandla", "nongoma", "umngeni", "umzumbe", "edumbe", "ilembe", "jozini", "msinga", "nquthu", "ulundi", "umdoni", "umvoti", "ugu"],
    "Limpopo": ["elias motsoaledi", "collins chabane", "greater tzaneen", "ephraim mogale", "greater giyani", "greater letaba", "lepelle nkumpi", "lepelle-nkumpi", "makhuduthamaga", "ba-phalaborwa", "mogalakwena", "sekhukhune", "thabazimbi", "bela-bela", "capricorn", "fetakgomo", "lephalale", "modimolle", "polokwane", "thulamela", "waterberg", "blouberg", "maruleng", "molemole", "makhado", "mopani", "musina", "vhembe"],
    "Mpumalanga": ["dr pixley ka isaka seme", "chief albert luthuli", "city of mbombela", "thembisile hani", "bushbuckridge", "steve tshwete", "victor khanye", "dr js moroka", "gert sibande", "govan mbeki", "lekwa", "thaba chweu", "dipaleseng", "emakhazeni", "emalahleni", "msukaligwa", "ehlanzeni", "nkangala", "mkhondo", "nkomazi"],
    "North West": ["dr ruth segomotsi mompati", "ngaka modiri molema", "city of matlosana", "dr kenneth kaunda", "ramotshere moiloa", "kagisano-molopo", "kgetlengrivier", "maquassi hills", "greater taung", "lekwa teemane", "lekwa-teemane", "moses kotane", "ditsobotla", "rustenburg", "matlosana", "bojanala", "jb marks", "kagisano", "madibeng", "mahikeng", "moretele", "tswaing", "mamusa", "naledi", "ratlou"],
    "Northern Cape": ["john taolo gaetsewe", "karoo hoogland", "pixley ka seme", "dawid kruiper", "frances baard", "ga-segonyana", "joe morolong", "renosterberg", "richtersveld", "sol plaatjie", "kgatelopele", "sol plaatje", "thembelihle", "tsantsabane", "dikgatlong", "emthanjeni", "kai !garib", "kamiesberg", "siyathemba", "z f mgcawu", "kai garib", "kareeberg", "nama khoi", "siyancuma", "umsobomvu", "zf mgcawu", "gamagara", "magareng", "phokwane", "khai ma", "khai-ma", "namakwa", "!kheis", "hantam", "ubuntu"],
    "Western Cape": ["city of cape town", "theewaterskloof", "cape winelands", "beaufort west", "breede valley", "central karoo", "prince albert", "cape agulhas", "garden route", "saldanha bay", "stellenbosch", "drakenstein", "bergrivier", "laingsburg", "mossel bay", "oudtshoorn", "overstrand", "swellendam", "west coast", "witzenberg", "cederberg", "kannaland", "langeberg", "matzikama", "swartland", "hessequa", "overberg", "george", "knysna", "bitou"]
  };
  function buyerProvince(buyer) {
    const b = lc(buyer);
    if (!/municipality|metro|\bcity of\b/.test(b)) return null;
    if (b.includes("eastern cape")) return "Eastern Cape";
    let best = null;
    for (const [prov, names] of Object.entries(MUNICIPALITIES))
      for (const n of names) if (b.includes(n) && (!best || n.length > best[0])) best = [n.length, prov];
    return best && best[1];
  }
  const NOTICES = [
    ["Award or regret", /\bregret(s|ted)?\b|notice of award|award(ed)? (notice|notification|letter)|notification of award|intention to award|intent to award|(tender|bid|contract) (was |has been |is )?awarded/],
    ["Validity extension", /validity.{0,25}exten|exten.{0,30}validity|\bvalidity\b.{0,12}letter/],
    ["Cancelled", /\bcancel(l?ed|lation)\b/],
    ["Bids received", /(publication|list|names|register|schedule) of (the )?(bidder|tenderer|bid|respondent)|bid(ders)? (opening )?register|(bids|tenders) received/]
  ];
  function noticeType(text) {
    if (/re-?advert|re-?issue/.test(text)) return "Tender";
    for (const [label, re] of NOTICES) if (re.test(text)) return label;
    return "Tender";
  }
  function findProvince(...candidates) {
    const text = lc(candidates.filter(Boolean).join(" "));
    for (const p of PROVINCES) if (text.includes(lc(p))) return p;
    for (const [alias, p] of Object.entries(PROVINCE_ALIASES)) {
      if (new RegExp(`\\b${alias}\\b`).test(text)) return p;
    }
    return "National / Unspecified";
  }
  function valueBand(amount) {
    if (amount == null || isNaN(amount) || amount <= 0) return "Unknown";
    if (amount < 5e5) return "< R500k";
    if (amount < 5e6) return "R500k \u2013 R5m";
    if (amount < 5e7) return "R5m \u2013 R50m";
    return "> R50m";
  }
  function urgency(days) {
    if (days == null) return "Unknown closing date";
    if (days < 0) return "Closed";
    if (days <= 3) return "Closing within 3 days";
    if (days <= 7) return "Closing within 7 days";
    if (days <= 14) return "Closing within 14 days";
    return "More than 14 days";
  }
  function procurementCategory(t, text, cats) {
    const c = lc(t.mainProcurementCategory || t.category || cats);
    if (c.includes("works")) return "Works (construction)";
    if (/consult|professional/.test(text)) return "Consultancy / Professional services";
    if (c.includes("goods")) return "Goods";
    if (c.includes("services")) return "Services";
    if (/disposal|lease|rental of/.test(text)) return "Disposal / Lease";
    return t.category || t.mainProcurementCategory || "Unspecified";
  }
  const saved = Array.isArray(inputs.saved_rows) ? inputs.saved_rows : null;
  const releases = saved ? [] : await fetchReleases(inputs);
  const today = /* @__PURE__ */ new Date();
  const seen = /* @__PURE__ */ new Set();
  const rows = [];
  for (const r of releases) {
    const t = r.tender || {};
    const key = r.ocid || t.id;
    if (!key || seen.has(key)) continue;
    seen.add(key);
    const description = t.description || "";
    const reference = t.title || "";
    const title = description ? description.length > 160 ? description.slice(0, 157) + "..." : description : reference || "(no title)";
    const buyer = r.buyer && r.buyer.name || t.procuringEntity && t.procuringEntity.name || "";
    const cats = Array.isArray(t.additionalProcurementCategories) ? t.additionalProcurementCategories.join(" ") : "";
    const text = lc(`${reference} ${description} ${t.category || ""} ${t.eligibilityCriteria || ""} ${t.specialConditions || ""}`);
    const closing = t.tenderPeriod && t.tenderPeriod.endDate || t.closingDate || null;
    const daysLeft = closing ? Math.ceil((new Date(closing).getTime() - today.getTime()) / 864e5) : null;
    const briefing = t.briefingSession || {};
    const briefingCompulsory = briefing.compulsory === true || /compulsory briefing/i.test(text);
    const cidbMatch = `${reference} ${description}`.match(/\b([1-9])\s*(CE|GB|EE|EB|ME|SB)\b/i);
    const amount = t.value && t.value.amount != null ? Number(t.value.amount) : null;
    const industries = allMatches(text, INDUSTRIES);
    const flags = FLAGS.filter(([, re]) => re.test(text)).map(([label]) => label);
    if (briefingCompulsory && !flags.includes("Compulsory briefing session")) flags.push("Compulsory briefing session");
    if (cidbMatch && !flags.includes("CIDB grading required")) flags.push("CIDB grading required");
    const docs = Array.isArray(t.documents) ? t.documents : [];
    rows.push({
      tender_id: t.id || "",
      reference,
      ocid: r.ocid || "",
      title,
      buyer,
      buyer_type: firstMatch(lc(buyer), BUYER_TYPES, "Other public body"),
      province: buyerProvince(buyer) || findProvince(t.province, t.deliveryLocation, buyer, description),
      notice_type: noticeType(text),
      delivery_location: t.deliveryLocation || "",
      procurement_category: procurementCategory(t, text, cats),
      buyer_category: lc(t.mainProcurementCategory),
      // exactly what the buyer chose; the line above adds our own rules
      procurement_method: t.procurementMethodDetails || t.procurementMethod || "",
      industry_primary: industries[0] || "Other",
      industries_all: industries.join("; "),
      cidb_grade: cidbMatch ? `${cidbMatch[1]}${cidbMatch[2].toUpperCase()}` : "",
      value_zar: amount,
      value_band: valueBand(amount),
      published: r.date || t.tenderPeriod && t.tenderPeriod.startDate || "",
      closing_date: closing || "",
      days_left: daysLeft,
      urgency: urgency(daysLeft),
      briefing_compulsory: briefingCompulsory ? "Yes" : "No",
      briefing_date: briefing.date || "",
      briefing_venue: briefing.venue || "",
      requirement_flags: flags.join("; "),
      status: t.status || "",
      document_count: docs.length,
      first_document_url: docs[0] ? docs[0].url || "" : "",
      documents: docs.slice(0, 10).map((d) => ({ title: d.title || d.description || "", url: d.url || "" })),
      contact: t.contactPerson && (t.contactPerson.email || t.contactPerson.name) || "",
      source_url: r.ocid ? `https://ocds-api.etenders.gov.za/api/OCDSReleases/release/${r.ocid}` : "",
      description: description.slice(0, 1500)
    });
  }
  for (const t of saved || []) {
    const daysLeft = t.closing_date ? Math.ceil((new Date(t.closing_date).getTime() - today.getTime()) / 864e5) : null;
    rows.push({
      industries_all: "",
      cidb_grade: "",
      first_document_url: "",
      source_url: "",
      requirement_flags: "",
      ...t,
      days_left: daysLeft,
      urgency: urgency(daysLeft)
    });
  }
  rows.sort((a, b) => (a.days_left ?? 9999) - (b.days_left ?? 9999));
  const isTender = (r) => (r.notice_type || "Tender") === "Tender";
  const open = rows.filter((r) => isTender(r) && (r.days_left === null || r.days_left >= 0));
  const list = (v) => v ? String(v).split(",").map((x) => x.trim().toLowerCase()).filter(Boolean) : [];
  const profile = {
    industries: list(inputs.client_industries ?? "ICT & Software, Consulting & Advisory"),
    provinces: list(inputs.client_provinces ?? "Gauteng, Western Cape"),
    cidb: Number(inputs.client_cidb_grade ?? 0)
  };
  for (const r of open) {
    let score = 0;
    const why = [];
    const inds = lc(r.industries_all).split("; ").filter(Boolean);
    if (profile.industries.includes(lc(r.industry_primary))) {
      score += 40;
      why.push("core industry match");
    } else if (inds.some((i) => profile.industries.includes(i))) {
      score += 25;
      why.push("secondary industry match");
    }
    if (profile.provinces.includes(lc(r.province))) {
      score += 25;
      why.push(`in ${r.province}`);
    } else if (r.province === "National / Unspecified") {
      score += 10;
      why.push("national/unspecified location");
    }
    if (r.cidb_grade) {
      const g = Number(r.cidb_grade[0]);
      if (profile.cidb >= g) {
        score += 15;
        why.push(`CIDB ${r.cidb_grade} within grade`);
      } else {
        score -= 50;
        why.push(`needs CIDB ${r.cidb_grade} (client grade ${profile.cidb || "none"})`);
      }
    }
    if (r.days_left !== null && r.days_left < 3) {
      score -= 15;
      why.push("closes in under 3 days");
    } else if (r.days_left !== null && r.days_left >= 7) {
      score += 10;
      why.push("enough time to prepare");
    }
    if (r.briefing_compulsory === "Yes") why.push("compulsory briefing: check date");
    r.fit_score = score;
    r.fit_reasons = why.join("; ");
  }
  const size = Number(inputs.shortlist_size ?? 15);
  const shortlist = open.filter((r) => r.fit_score >= 40).sort((a, b) => b.fit_score - a.fit_score).slice(0, size).map((r) => ({
    title: r.title,
    buyer: r.buyer,
    buyer_type: r.buyer_type,
    province: r.province,
    industry: r.industry_primary,
    cidb_grade: r.cidb_grade,
    value_band: r.value_band,
    closing_date: r.closing_date,
    days_left: r.days_left,
    briefing_compulsory: r.briefing_compulsory,
    briefing_date: r.briefing_date,
    requirement_flags: r.requirement_flags,
    fit_score: r.fit_score,
    fit_reasons: r.fit_reasons,
    tender_id: r.tender_id,
    reference: r.reference,
    ocid: r.ocid,
    link: r.first_document_url || r.source_url,
    description: (r.description || "").slice(0, 300)
  }));
  const countBy = (k) => Object.entries(open.reduce((a, t) => (a[t[k]] = (a[t[k]] || 0) + 1, a), {})).sort((a, b) => b[1] - a[1]).slice(0, 10).map(([name, count]) => ({ name, count }));
  const stats = {
    by_province: countBy("province"),
    by_industry: countBy("industry_primary"),
    by_buyer_type: countBy("buyer_type"),
    closing_within_7_days: open.filter((t) => t.days_left !== null && t.days_left <= 7).length
  };
  return {
    run_date: today.toISOString().slice(0, 10),
    fetched: saved ? rows.length : releases.length,
    open_count: open.length,
    not_tenders: rows.filter((r) => !isTender(r)).length,
    shortlist_count: shortlist.length,
    skipped_pages: FETCH_ERRORS.length,
    fetch_errors: FETCH_ERRORS.slice(0, 5),
    client_profile: { industries: profile.industries.join(", "), provinces: profile.provinces.join(", "), cidb: profile.cidb },
    stats,
    shortlist,
    ...inputs.include_all ? { all: rows } : {}
  };
};
export {
  code
};
