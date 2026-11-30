/* Erdacht und programmiert von Fabian Hammer.
   (c) 2026 Fabian Hammer - Alle Rechte vorbehalten. */
/* Notizen: Dateibaum, Tabs, Editor mit [[Links]], Lesemodus, Rückverweise, Suche und Graph.
   Alles wird per DOM gebaut; nur das gerenderte Markdown kommt als HTML – und das entsteht
   ausschließlich aus maskiertem Text (siehe md()). */
(function () {
  "use strict";
  const NZ = document.getElementById("nz");
  if (!NZ) return;
  const $ = (s, w) => (w || document).querySelector(s);
  const BAUM = $("#nz-baum"), TABS = $("#nz-tabs"), ANSICHT = $("#nz-ansicht"), RECHTS = $("#nz-rechts");
  const MENUE = $("#nz-menue"), VORSCHLAG = $("#nz-vorschlag"), DIALOG = $("#nz-dialog"), TOAST = $("#nz-toast");
  const SUCHFELD = $("#nz-suchfeld"), TREFFER = $("#nz-treffer");
  const PAUSE = 800;

  const lokal = {
    lesen(k, std) { try { const v = localStorage.getItem("nz-" + k); return v === null ? std : JSON.parse(v); } catch (e) { return std; } },
    schreiben(k, v) { try { localStorage.setItem("nz-" + k, JSON.stringify(v)); } catch (e) { /* privat */ } },
  };
  const S = {
    tabs: [], aktiv: -1, baum: null, namen: { notizen: [], anhaenge: [], dokumente: [] }, I: null,
    offen: lokal.lesen("offen", {}), modus: lokal.lesen("modus", "lesen") === "bearbeiten" ? "bearbeiten" : "lesen",
  };

  // ── Helfer ───────────────────────────────────────────────────────────
  function el(tag, attr) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attr || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "text") e.textContent = v;
      else if (k === "klasse") e.className = v;
      else if (k === "daten") for (const [dk, dv] of Object.entries(v)) e.dataset[dk] = dv;
      else if (k.slice(0, 2) === "on") e.addEventListener(k.slice(2), v);
      else if (k === "value") e.value = v;
      else if (k === "checked") e.checked = !!v;
      else e.setAttribute(k, v === true ? "" : v);
    }
    for (let i = 2; i < arguments.length; i++) anhaengen(e, arguments[i]);
    return e;
  }
  function anhaengen(e, k) {
    if (k === null || k === undefined || k === false) return;
    if (Array.isArray(k)) { k.forEach(x => anhaengen(e, x)); return; }
    e.append(k instanceof Node ? k : String(k));
  }
  const enc = encodeURIComponent;
  const fold = s => String(s || "").normalize("NFC").toLowerCase().replace(/ß/g, "ss");
  const basis = p => String(p).split("/").pop().replace(/\.md$/i, "");
  const dateiname = p => String(p).split("/").pop();
  const ordnerVon = p => { const i = String(p).lastIndexOf("/"); return i < 0 ? "" : p.slice(0, i); };
  const tiefe = p => (String(p).match(/\//g) || []).length;
  const istSchmal = () => window.innerWidth < 900;
  const aktiverTab = () => S.tabs[S.aktiv] || null;
  function datumDe(d) { const m = /^(\d{4})-(\d\d)-(\d\d)/.exec(d || ""); return m ? `${m[3]}.${m[2]}.${m[1]}` : (d || ""); }

  async function api(url, daten, opt) {
    const init = { credentials: "same-origin", headers: {} };
    if (daten instanceof FormData) { init.method = "POST"; init.body = daten; }
    else if (daten !== undefined) { init.method = "POST"; init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(daten); }
    if (opt && opt.keepalive) init.keepalive = true;
    const r = await fetch(url, init);
    if (r.status === 401) { location.href = "/anmelden"; throw new Error("Bitte neu anmelden."); }
    let j = null;
    try { j = await r.json(); } catch (e) { /* kein JSON */ }
    if (!r.ok) { const f = new Error((j && j.fehler) || `Das hat nicht geklappt (Fehler ${r.status}).`); f.status = r.status; throw f; }
    return j;
  }
  let toastUhr = 0;
  function meldung(text) {
    TOAST.textContent = text; TOAST.hidden = false;
    clearTimeout(toastUhr); toastUhr = setTimeout(() => { TOAST.hidden = true; }, 3800);
  }

  // ── Namensverzeichnis: wohin zeigt ein [[Link]]? (wie notizen.py) ─────
  function indexBauen() {
    const I = { nachName: {}, nachPfad: {}, zahl: {}, anhangName: {}, anhangPfad: {}, anhangZahl: {}, dokStamm: {}, dokId: {} };
    const ordnung = (a, b) => tiefe(a) - tiefe(b) || a.length - b.length || (a < b ? -1 : a > b ? 1 : 0);
    for (const p of S.namen.notizen.map(n => n.pfad).sort(ordnung)) {
      const k = fold(basis(p));
      if (!(k in I.nachName)) I.nachName[k] = p;
      I.zahl[k] = (I.zahl[k] || 0) + 1;
      I.nachPfad[fold(p.replace(/\.md$/i, ""))] = p;
    }
    for (const a of S.namen.anhaenge.slice().sort(ordnung)) {
      const k = fold(dateiname(a));
      if (!(k in I.anhangName)) I.anhangName[k] = a;
      I.anhangZahl[k] = (I.anhangZahl[k] || 0) + 1;
      I.anhangPfad[fold(a)] = a;
    }
    for (const d of S.namen.dokumente) {
      I.dokId[d.id] = d;
      const k = fold(d.stamm);
      if (!(k in I.dokStamm)) I.dokStamm[k] = d;
    }
    S.I = I;
  }
  function normal(z) {
    let s = String(z).trim().replace(/\\/g, "/").replace(/^\/+|\/+$/g, "");
    if (/\.md$/i.test(s)) s = s.slice(0, -3);
    return fold(s);
  }
  function aufloesen(zielRoh) {
    const I = S.I, z = normal(zielRoh);
    if (!I || !z) return null;
    const m = /^dok:(\d{1,9})$/.exec(z);
    if (m) { const d = I.dokId[m[1]]; return d ? { typ: "d", id: d.id, d } : null; }
    if (I.nachPfad[z]) return { typ: "n", pfad: I.nachPfad[z] };
    const flach = z.indexOf("/") < 0;
    if (flach && I.nachName[z]) return { typ: "n", pfad: I.nachName[z] };
    if (I.anhangPfad[z]) return { typ: "a", pfad: I.anhangPfad[z] };
    if (flach && I.anhangName[z]) return { typ: "a", pfad: I.anhangName[z] };
    if (flach && I.dokStamm[z]) { const d = I.dokStamm[z]; return { typ: "d", id: d.id, d }; }
    return null;
  }
  const linkZiel = p => (S.I && S.I.zahl[fold(basis(p))] > 1) ? p.replace(/\.md$/i, "") : basis(p);
  const anhangZiel = p => (S.I && S.I.anhangZahl[fold(dateiname(p))] > 1) ? p : dateiname(p);
  const dokLink = d => `[[dok:${d.id}|${d.stamm}]]`;
  const istBild = p => /\.(png|jpe?g|gif|webp)$/i.test(p);
  const dateiUrl = p => "/api/notizen/datei?pfad=" + enc(p);

  async function namenLaden() { S.namen = await api("/api/notizen/namen"); indexBauen(); }
  async function baumLaden() { S.baum = await api("/api/notizen/baum"); baumZeigen(); }
  async function nachAenderung() {
    const [baum, namen] = await Promise.all([api("/api/notizen/baum"), api("/api/notizen/namen")]);
    S.baum = baum; S.namen = namen;
    indexBauen(); baumZeigen();
  }
  // Markdown einer Zeile als ruhiger Klartext (für Rückverweise und Suchtreffer)
  const klartext = s => String(s || "")
    .replace(/!?\[\[([^\]|]*)\|([^\]]*)\]\]/g, "$2").replace(/!?\[\[([^\]]*)\]\]/g, (m, z) => z.replace(/^dok:\d+$/, "Dokument"))
    .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1").replace(/(\*\*|__|==|~~|`)/g, "").replace(/^\s*(#{1,6}\s+|>\s*|[-*+]\s+(\[[ xX]\]\s+)?)/, "");

  // ── Markdown → HTML (alles Eingegebene wird vorher maskiert) ─────────
  const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  const esc = s => String(s).replace(/[&<>"']/g, c => ESC[c]);
  const TAG = /(^|[\s(,;])#((?:[\p{L}_][\p{L}\p{N}_/-]*)|(?:\p{N}+[\p{L}_][\p{L}\p{N}_/-]*))/gu;

  function teile(innen) {
    const [vorne, ...rest] = innen.split("|");
    const anzeige = rest.join("|").trim();
    const i = vorne.indexOf("#");
    return i < 0 ? [vorne.trim(), "", anzeige] : [vorne.slice(0, i).trim(), vorne.slice(i + 1).trim(), anzeige];
  }
  function wikilink(bang, innen) {
    const [ziel, abschnitt, anzeige] = teile(innen);
    if (!ziel && abschnitt) {
      return `<a href="#" class="nz-link" data-ziel="" data-abschnitt="${esc(abschnitt)}">${esc(anzeige || abschnitt)}</a>`;
    }
    const t = aufloesen(ziel);
    if (bang && t && t.typ === "a" && istBild(t.pfad)) {
      const breite = /^\d{1,4}$/.test(anzeige) ? ` width="${anzeige}"` : "";
      return `<img class="nz-bild" src="${esc(dateiUrl(t.pfad))}" alt="${esc(/^\d+$/.test(anzeige) ? dateiname(t.pfad) : (anzeige || dateiname(t.pfad)))}"${breite} loading="lazy">`;
    }
    let text = anzeige;
    if (!text) text = t && t.typ === "d" ? t.d.titel : (abschnitt ? `${ziel} › ${abschnitt}` : ziel);
    const klasse = "nz-link" + (!t ? " fehlt" : t.typ === "d" ? " dok" : "");
    const titel = !t ? ` title="Noch nicht angelegt – anklicken legt die Notiz an"` :
      t.typ === "d" ? ` title="${esc(t.d.titel + " · " + datumDe(t.d.datum) + " · " + t.d.absender)}"` : "";
    return `${bang ? "↪ " : ""}<a href="#" class="${klasse}" data-ziel="${esc(ziel)}" data-abschnitt="${esc(abschnitt)}"${titel}>${esc(text)}</a>`;
  }
  function mdLink(text, url) {
    if (/^(https?:|mailto:)/i.test(url)) return `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(text)}</a>`;
    if (/^[a-z][\w+.-]*:/i.test(url)) return esc(text);           // javascript: & Co. nie als Link
    let ziel = url;
    try { ziel = decodeURIComponent(url); } catch (e) { /* so lassen */ }
    const [z, abschnitt] = teile(ziel.replace(/^\.\//, ""));
    const t = aufloesen(z);
    return `<a href="#" class="nz-link${t ? (t.typ === "d" ? " dok" : "") : " fehlt"}" data-ziel="${esc(z)}" data-abschnitt="${esc(abschnitt)}">${esc(text)}</a>`;
  }
  function mdBild(alt, url) {
    if (/^https?:/i.test(url)) return `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">🖼 ${esc(alt || url)}</a>`;
    if (/^[a-z][\w+.-]*:/i.test(url)) return esc(alt);
    let z = url;
    try { z = decodeURIComponent(url); } catch (e) { /* so lassen */ }
    const t = aufloesen(z.replace(/^\.\//, ""));
    if (t && t.typ === "a" && istBild(t.pfad)) return `<img class="nz-bild" src="${esc(dateiUrl(t.pfad))}" alt="${esc(alt)}" loading="lazy">`;
    return esc(alt || z);
  }
  function inline(text) {
    const platz = [];
    const halt = html => "\u0000" + (platz.push(html) - 1) + "\u0000";
    let t = String(text).replace(/\u0000/g, "");
    t = t.replace(/(`+)([\s\S]*?[^`])\1(?!`)/g, (m, z, code) => halt(`<code>${esc(code)}</code>`));
    t = t.replace(/(!?)\[\[([^\[\]\n]+?)\]\]/g, (m, bang, innen) => halt(wikilink(bang, innen)));
    t = t.replace(/!\[([^\]\n]*)\]\(<?([^)\s>]+)>?(?:\s+"[^"]*")?\)/g, (m, alt, url) => halt(mdBild(alt, url)));
    t = t.replace(/\[([^\]\n]+)\]\(<?([^)\s>]+)>?(?:\s+"[^"]*")?\)/g, (m, txt, url) => halt(mdLink(txt, url)));
    t = t.replace(/\bhttps?:\/\/[^\s<>"'\u0000]*[^\s<>"'.,;:!?)\]\u0000]/g,
      url => halt(`<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(url)}</a>`));
    t = esc(t)
      .replace(/\*\*(?=\S)([\s\S]*?\S)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^\w])__(?=\S)([\s\S]*?\S)__(?!\w)/g, "$1<strong>$2</strong>")
      .replace(/(^|[^*])\*(?=[^\s*])([^*\n]*?[^\s*])\*(?!\*)/g, "$1<em>$2</em>")
      .replace(/(^|[^\w])_(?=[^\s_])([^_\n]*?[^\s_])_(?!\w)/g, "$1<em>$2</em>")
      .replace(/~~(?=\S)([\s\S]*?\S)~~/g, "<del>$1</del>")
      .replace(/==(?=\S)([\s\S]*?\S)==/g, "<mark>$1</mark>")
      .replace(TAG, (m, vor, tag) => `${vor}<a href="#" class="nz-tag" data-tag="${tag}">#${tag}</a>`);
    return t.replace(/\u0000(\d+)\u0000/g, (m, i) => platz[Number(i)]);
  }
  const RE_LISTE = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/;
  const RE_FENCE = /^\s*(`{3,}|~{3,})/;
  const RE_KOPF = /^(#{1,6})\s+(.*?)\s*#*\s*$/;
  const RE_TRENN = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)+\|?\s*$/;
  const RE_LINIE = /^\s*([-*_])(\s*\1){2,}\s*$/;
  function zellen(z) { return z.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map(c => c.trim()); }
  function blockStart(z, naechste) {
    return RE_FENCE.test(z) || RE_KOPF.test(z) || /^\s*>/.test(z) || RE_LISTE.test(z) || RE_LINIE.test(z)
      || (z.indexOf("|") >= 0 && naechste !== undefined && RE_TRENN.test(naechste));
  }
  function md(text, versatz) {
    const zeilen = String(text).replace(/\r\n?/g, "\n").split("\n");
    const aus = [], n = zeilen.length;
    versatz = versatz || 0;
    let i = 0;
    if (!versatz && zeilen[0] === "---") {
      let j = 1;
      while (j < n && zeilen[j] !== "---" && zeilen[j] !== "...") j++;
      if (j < n) {
        const paare = zeilen.slice(1, j).map(z => /^([\w .-]+):\s*(.*)$/.exec(z)).filter(Boolean);
        if (paare.length) {
          aus.push(`<div class="nz-eigenschaften"><dl>${paare.map(m => `<dt>${esc(m[1])}</dt><dd>${inline(m[2])}</dd>`).join("")}</dl></div>`);
        }
        i = j + 1;
      }
    }
    while (i < n) {
      const z = zeilen[i];
      if (/^\s*$/.test(z)) { i++; continue; }
      let m = RE_FENCE.exec(z);
      if (m) {
        const zaun = m[1], koerper = [];
        i++;
        while (i < n && !zeilen[i].trim().startsWith(zaun)) koerper.push(zeilen[i++]);
        i++;
        aus.push(`<pre><code>${esc(koerper.join("\n"))}</code></pre>`);
        continue;
      }
      m = RE_KOPF.exec(z);
      if (m) {
        aus.push(`<h${m[1].length} data-zeile="${i + versatz}">${inline(m[2])}</h${m[1].length}>`);
        i++; continue;
      }
      if (RE_LINIE.test(z)) { aus.push("<hr>"); i++; continue; }
      if (/^\s*>/.test(z)) {
        const innen = [];
        while (i < n && /^\s*>/.test(zeilen[i])) innen.push(zeilen[i++].replace(/^\s*> ?/, ""));
        const c = /^\[!([\w-]+)\]([+-]?)\s*(.*)$/.exec(innen[0] || "");
        if (c) {
          const art = c[1].toLowerCase();
          const titel = c[3] || art.charAt(0).toUpperCase() + art.slice(1);
          aus.push(`<div class="nz-callout ${esc(art)}"><div class="nz-callout-titel">${inline(titel)}</div>${md(innen.slice(1).join("\n"), -1e6)}</div>`);
        } else {
          aus.push(`<blockquote>${md(innen.join("\n"), -1e6)}</blockquote>`);
        }
        continue;
      }
      if (z.indexOf("|") >= 0 && i + 1 < n && RE_TRENN.test(zeilen[i + 1])) {
        const kopf = zellen(z), ausr = zellen(zeilen[i + 1]).map(c => /^:-+:$/.test(c) ? "mitte" : /-:$/.test(c) ? "rechts" : "");
        i += 2;
        const reihen = [];
        while (i < n && zeilen[i].indexOf("|") >= 0 && !/^\s*$/.test(zeilen[i])) reihen.push(zellen(zeilen[i++]));
        const td = (tag, c, k) => `<${tag}${ausr[k] ? ` class="${ausr[k]}"` : ""}>${inline(c)}</${tag}>`;
        aus.push(`<table><thead><tr>${kopf.map((c, k) => td("th", c, k)).join("")}</tr></thead><tbody>` +
          reihen.map(r => `<tr>${kopf.map((x, k) => td("td", r[k] || "", k)).join("")}</tr>`).join("") + "</tbody></table>");
        continue;
      }
      if (RE_LISTE.test(z)) {
        const [html, weiter] = liste(zeilen, i, versatz);
        aus.push(html); i = weiter; continue;
      }
      const absatz = [];
      while (i < n && !/^\s*$/.test(zeilen[i]) && (absatz.length === 0 || !blockStart(zeilen[i], zeilen[i + 1]))) absatz.push(zeilen[i++]);
      aus.push(`<p>${absatz.map(inline).join("<br>")}</p>`);
    }
    return aus.join("\n");
  }
  function liste(zeilen, start, versatz) {
    const n = zeilen.length, punkte = [];
    let i = start;
    while (i < n) {
      const z = zeilen[i], m = RE_LISTE.exec(z);
      if (m) {
        let text = m[3], aufgabe = null;
        const a = /^\[([ xX])\](?:\s+(.*))?$/.exec(text);
        if (a) { aufgabe = a[1] !== " "; text = a[2] || ""; }
        punkte.push({ einzug: m[1].replace(/\t/g, "    ").length, geordnet: /\d/.test(m[2]), nr: parseInt(m[2], 10), text, zeile: i, aufgabe });
        i++; continue;
      }
      if (/^\s*$/.test(z)) {
        let j = i + 1;
        while (j < n && /^\s*$/.test(zeilen[j])) j++;
        if (j < n && RE_LISTE.test(zeilen[j]) && /^\s/.test(zeilen[j])) { i = j; continue; }
        break;
      }
      if (/^\s+\S/.test(z) && punkte.length) { punkte[punkte.length - 1].text += "\n" + z.trim(); i++; continue; }
      break;
    }
    let html = "";
    const stapel = [];
    for (const p of punkte) {
      while (stapel.length && p.einzug < stapel[stapel.length - 1].einzug) html += `</li></${stapel.pop().tag}>`;
      const oben = stapel[stapel.length - 1];
      if (!oben || p.einzug > oben.einzug) {
        const tag = p.geordnet ? "ol" : "ul";
        html += `<${tag}${p.geordnet && p.nr !== 1 ? ` start="${p.nr}"` : ""}${p.aufgabe !== null ? ' class="nz-aufgaben"' : ""}>`;
        stapel.push({ einzug: p.einzug, tag });
      } else {
        html += "</li>";
      }
      const kasten = p.aufgabe === null ? "" :
        `<input type="checkbox" aria-label="Erledigt" data-zeile="${versatz < 0 ? "" : p.zeile + versatz}"${p.aufgabe ? " checked" : ""}${versatz < 0 ? " disabled" : ""}>`;
      html += `<li${p.aufgabe !== null ? ` class="nz-aufgabe${p.aufgabe ? " erledigt" : ""}"` : ""}>${kasten}${p.text.split("\n").map(inline).join("<br>")}`;
    }
    while (stapel.length) html += `</li></${stapel.pop().tag}>`;
    return [html, i];
  }
  function gliederung(text) {
    const aus = [];
    let imCode = false;
    String(text).split("\n").forEach((z, i) => {
      if (RE_FENCE.test(z)) { imCode = !imCode; return; }
      const m = !imCode && RE_KOPF.exec(z);
      if (m) aus.push({ ebene: m[1].length, zeile: i, text: m[2].replace(/\[\[([^\]|]+)\|?([^\]]*)\]\]/g, (x, a, b) => b || a).replace(/[*_`=~]/g, "") });
    });
    return aus;
  }

  // ── Dateibaum ────────────────────────────────────────────────────────
  function zeileBauen(attr, kinder, mehr) {
    const knopf = el("button", Object.assign({ type: "button" }, attr), kinder);
    const huelle = el("div", { klasse: "nz-zeile-huelle" }, knopf);
    if (mehr) huelle.append(el("button", { type: "button", klasse: "nz-zeile-mehr", "aria-label": "Aktionen", title: "Aktionen", text: "⋯" }));
    return huelle;
  }
  function ordnerListe(knoten) {
    const ul = el("ul");
    for (const o of knoten.ordner) {
      const offen = !!S.offen[o.pfad];
      const li = el("li", null, zeileBauen(
        { klasse: "nz-zeile", "aria-expanded": String(offen), draggable: "true", daten: { pfad: o.pfad, art: "ordner" } },
        [el("span", { klasse: "nz-pfeil", text: "▶", "aria-hidden": "true" }), el("span", { klasse: "nz-name", text: o.name })], true));
      if (offen) li.append(ordnerListe(o));
      ul.append(li);
    }
    for (const d of knoten.dateien) {
      ul.append(el("li", null, zeileBauen(
        { klasse: "nz-zeile", draggable: "true", daten: { pfad: d.pfad, art: d.art } },
        [el("span", { klasse: "nz-pfeil", "aria-hidden": "true" }), el("span", { klasse: "nz-name", text: d.name }),
          d.art !== "notiz" ? el("span", { klasse: "nz-endung", text: d.pfad.split(".").pop().toUpperCase() }) : null], true)));
    }
    return ul;
  }
  function dokBaum() {
    const offen = k => !!S.offen[k];
    const kopfZeile = (schluessel, name, zahl) => zeileBauen(
      { klasse: "nz-zeile", "aria-expanded": String(offen(schluessel)), daten: { art: "gruppe", schluessel } },
      [el("span", { klasse: "nz-pfeil", text: "▶", "aria-hidden": "true" }), el("span", { klasse: "nz-name", text: name }),
        el("span", { klasse: "nz-zahl", text: String(zahl) })], false);
    const wurzel = el("div", { klasse: "nz-dok-baum" }, kopfZeile("§dok", "Dokumente aus der Ablage", S.namen.dokumente.length));
    if (!offen("§dok")) return wurzel;
    const arten = {};
    for (const d of S.namen.dokumente) ((arten[d.art] = arten[d.art] || {})[d.absender] = arten[d.art][d.absender] || []).push(d);
    const ul = el("ul");
    for (const art of Object.keys(arten).sort((a, b) => a.localeCompare(b, "de"))) {
      const k = "§art:" + art, absender = arten[art];
      const li = el("li", null, kopfZeile(k, art, Object.values(absender).reduce((s, l) => s + l.length, 0)));
      if (offen(k)) {
        const ul2 = el("ul");
        for (const ab of Object.keys(absender).sort((a, b) => a.localeCompare(b, "de"))) {
          const k2 = "§abs:" + art + "\u0001" + ab;
          const li2 = el("li", null, kopfZeile(k2, ab, absender[ab].length));
          if (offen(k2)) {
            const ul3 = el("ul");
            for (const d of absender[ab].slice().sort((a, b) => (a.datum < b.datum ? 1 : a.datum > b.datum ? -1 : 0))) {
              ul3.append(el("li", null, zeileBauen(
                { klasse: "nz-zeile", draggable: "true", title: d.titel, daten: { art: "dok", id: String(d.id) } },
                [el("span", { klasse: "nz-pfeil", "aria-hidden": "true" }), el("span", { klasse: "nz-name", text: `${datumDe(d.datum)} ${d.titel}` })], true)));
            }
            li2.append(ul3);
          }
          ul2.append(li2);
        }
        li.append(ul2);
      }
      ul.append(li);
    }
    wurzel.append(ul);
    return wurzel;
  }
  function baumZeigen() {
    if (!S.baum || BAUM.querySelector(".nz-zeile-eingabe")) return;   // nicht mitten im Umbenennen neu zeichnen
    const oben = BAUM.scrollTop, fokus = document.activeElement && BAUM.contains(document.activeElement) ? document.activeElement : null;
    const merke = fokus && fokus.dataset ? (fokus.dataset.pfad || fokus.dataset.schluessel || fokus.dataset.id || "") : null;
    BAUM.textContent = "";
    const kopf = el("div", { klasse: "nz-abschnitt" },
      el("button", { type: "button", klasse: "nz-abschnitt-titel nz-zeile", daten: { art: "wurzel", pfad: "" }, title: "Hierher ziehen = oberste Ebene", text: "Notizen" }));
    BAUM.append(kopf, ordnerListe(S.baum));
    if (!S.baum.ordner.length && !S.baum.dateien.length) {
      BAUM.append(el("p", { klasse: "nz-leer-hinweis", text: "Noch keine Notizen. Oben mit „＋ Notiz“ die erste anlegen." }));
    }
    BAUM.append(el("div", { klasse: "nz-abschnitt" }, el("span", { klasse: "nz-abschnitt-titel", text: "Ablage" })), dokBaum());
    BAUM.scrollTop = oben;
    aktivMarkieren();
    if (merke !== null) {
      const z = Array.from(BAUM.querySelectorAll(".nz-zeile")).find(x => (x.dataset.pfad || x.dataset.schluessel || x.dataset.id || "") === merke);
      if (z) z.focus({ preventScroll: true });
    }
  }
  function aktivMarkieren() {
    const t = aktiverTab();
    BAUM.querySelectorAll('.nz-zeile[aria-current="true"]').forEach(z => z.removeAttribute("aria-current"));
    if (!t) return;
    const sel = t.typ === "dok" ? `.nz-zeile[data-art="dok"][data-id="${t.ziel}"]` : null;
    const z = sel ? BAUM.querySelector(sel) : Array.from(BAUM.querySelectorAll(".nz-zeile[data-pfad]")).find(x => x.dataset.pfad === t.ziel);
    if (z) z.setAttribute("aria-current", "true");
  }
  function zeileZu(e) { const h = e.target.closest(".nz-zeile-huelle"); return h ? $(".nz-zeile", h) : e.target.closest(".nz-zeile"); }

  BAUM.addEventListener("click", e => {
    const mehr = e.target.closest(".nz-zeile-mehr");
    const z = zeileZu(e);
    if (!z) return;
    if (mehr) { const r = mehr.getBoundingClientRect(); baumMenue(z, r.left, r.bottom + 2); return; }
    const art = z.dataset.art, neuerTab = e.metaKey || e.ctrlKey;
    if (art === "ordner" || art === "gruppe") {
      const k = art === "ordner" ? z.dataset.pfad : z.dataset.schluessel;
      S.offen[k] = !S.offen[k];
      if (!S.offen[k]) delete S.offen[k];
      lokal.schreiben("offen", S.offen);
      baumZeigen();
    } else if (art === "notiz") oeffnen("notiz", z.dataset.pfad, { neuerTab });
    else if (art === "bild" || art === "pdf") oeffnen("datei", z.dataset.pfad, { neuerTab });
    else if (art === "dok") oeffnen("dok", Number(z.dataset.id), { neuerTab });
  });
  BAUM.addEventListener("auxclick", e => {
    const z = zeileZu(e);
    if (e.button !== 1 || !z) return;
    if (z.dataset.art === "notiz") oeffnen("notiz", z.dataset.pfad, { neuerTab: true });
    else if (z.dataset.art === "dok") oeffnen("dok", Number(z.dataset.id), { neuerTab: true });
  });
  BAUM.addEventListener("contextmenu", e => {
    const z = zeileZu(e);
    if (!z) return;
    e.preventDefault();
    baumMenue(z, e.clientX, e.clientY);
  });
  BAUM.addEventListener("keydown", e => {
    const z = e.target.closest(".nz-zeile");
    if (!z) return;
    if (e.key === "F2" && z.dataset.pfad) { e.preventDefault(); umbenennenImBaum(z); }
    else if ((e.key === "ContextMenu" || (e.shiftKey && e.key === "F10"))) { e.preventDefault(); const r = z.getBoundingClientRect(); baumMenue(z, r.left + 20, r.bottom); }
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      const alle = Array.from(BAUM.querySelectorAll(".nz-zeile"));
      const i = alle.indexOf(z) + (e.key === "ArrowDown" ? 1 : -1);
      if (alle[i]) { e.preventDefault(); alle[i].focus(); }
    } else if ((e.key === "ArrowRight" || e.key === "ArrowLeft") && z.hasAttribute("aria-expanded")) {
      const auf = z.getAttribute("aria-expanded") === "true";
      if ((e.key === "ArrowRight") !== auf) { e.preventDefault(); z.click(); }
    }
  });

  // Ziehen: Notizen in Ordner verschieben; Notiz/Dokument in den Editor ziehen = Link einfügen
  let zugPfad = null;
  BAUM.addEventListener("dragstart", e => {
    const z = e.target.closest(".nz-zeile[draggable]");
    if (!z) return;
    const art = z.dataset.art;
    zugPfad = null;
    if (art === "dok") {
      const d = S.I.dokId[z.dataset.id];
      if (d) e.dataTransfer.setData("text/plain", dokLink(d));
      e.dataTransfer.effectAllowed = "copy";
      return;
    }
    if (art === "notiz") e.dataTransfer.setData("text/plain", `[[${linkZiel(z.dataset.pfad)}]]`);
    else if (art === "bild" || art === "pdf") e.dataTransfer.setData("text/plain", `![[${anhangZiel(z.dataset.pfad)}]]`);
    else e.dataTransfer.setData("text/plain", z.dataset.pfad);
    zugPfad = z.dataset.pfad;
    e.dataTransfer.effectAllowed = "copyMove";
  });
  BAUM.addEventListener("dragend", () => { zugPfad = null; BAUM.querySelectorAll(".ziel-drueber").forEach(x => x.classList.remove("ziel-drueber")); });
  function ablageZiel(e) {
    if (zugPfad === null) return null;
    return e.target.closest('.nz-zeile[data-art="ordner"], .nz-zeile[data-art="wurzel"]');
  }
  BAUM.addEventListener("dragover", e => {
    const z = ablageZiel(e);
    if (!z) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    BAUM.querySelectorAll(".ziel-drueber").forEach(x => { if (x !== z) x.classList.remove("ziel-drueber"); });
    z.classList.add("ziel-drueber");
  });
  BAUM.addEventListener("drop", e => {
    const z = ablageZiel(e);
    if (!z) return;
    e.preventDefault();
    z.classList.remove("ziel-drueber");
    const quelle = zugPfad, ziel = z.dataset.pfad || "";
    zugPfad = null;
    if (!quelle || quelle === ziel || ordnerVon(quelle) === ziel || (ziel + "/").startsWith(quelle + "/")) return;
    umbenennen(quelle, (ziel ? ziel + "/" : "") + dateiname(quelle));
  });

  function baumMenue(z, x, y) {
    const art = z.dataset.art, pfad = z.dataset.pfad;
    const eintraege = [];
    if (art === "wurzel" || art === "ordner") {
      eintraege.push({ text: "＋ Neue Notiz hier", tun: () => neueNotiz(pfad || "") },
        { text: "＋ Neuer Ordner hier", tun: () => neuerOrdner(pfad || "") });
      if (art === "ordner") {
        eintraege.push("-", { text: "Umbenennen (F2)", tun: () => umbenennenImBaum(z) },
          { text: "Verschieben …", tun: () => verschiebenFragen(pfad) }, "-",
          { text: "Ordner löschen …", gefahr: true, tun: () => loeschen(pfad, true) });
      }
    } else if (art === "notiz" || art === "bild" || art === "pdf") {
      eintraege.push({ text: "In neuem Tab öffnen", tun: () => oeffnen(art === "notiz" ? "notiz" : "datei", pfad, { neuerTab: true }) },
        { text: "Link kopieren", tun: () => kopieren(art === "notiz" ? `[[${linkZiel(pfad)}]]` : `![[${anhangZiel(pfad)}]]`) }, "-",
        { text: "Umbenennen (F2)", tun: () => umbenennenImBaum(z) },
        { text: "Verschieben …", tun: () => verschiebenFragen(pfad) }, "-",
        { text: "Löschen …", gefahr: true, tun: () => loeschen(pfad, false) });
    } else if (art === "dok") {
      const d = S.I.dokId[z.dataset.id];
      if (!d) return;
      eintraege.push({ text: "Öffnen", tun: () => oeffnen("dok", d.id) },
        { text: "In neuem Tab öffnen", tun: () => oeffnen("dok", d.id, { neuerTab: true }) },
        { text: "Link kopieren", tun: () => kopieren(dokLink(d)) },
        { text: "Notiz zu diesem Dokument anlegen", tun: () => notizZuDok(d) }, "-",
        { text: "In der Ablage bearbeiten", tun: () => { location.href = "/dokument/" + d.id; } });
    }
    if (eintraege.length) menueZeigen(eintraege, x, y, z);
  }
  function umbenennenImBaum(z) {
    const pfad = z.dataset.pfad, art = z.dataset.art;
    if (!pfad) return;
    const alt = art === "notiz" ? basis(pfad) : dateiname(pfad);
    const feld = el("input", { type: "text", value: alt, "aria-label": "Neuer Name", klasse: "nz-zeile-eingabe" });
    const huelle = z.closest(".nz-zeile-huelle");
    huelle.replaceWith(feld);
    feld.focus();
    feld.setSelectionRange(0, art === "bild" || art === "pdf" ? alt.lastIndexOf(".") : alt.length);
    let fertig = false;
    const ende = ok => {
      if (fertig) return;
      fertig = true;
      const neu = feld.value.trim();
      feld.replaceWith(huelle);
      if (ok && neu && neu !== alt) umbenennen(pfad, (ordnerVon(pfad) ? ordnerVon(pfad) + "/" : "") + neu);
      else baumZeigen();
    };
    feld.addEventListener("keydown", e => {
      if (e.key === "Enter") { e.preventDefault(); ende(true); }
      else if (e.key === "Escape") { e.preventDefault(); ende(false); }
    });
    feld.addEventListener("blur", () => ende(true));
  }
  function alleOrdner(knoten, aus) {
    aus = aus || [];
    for (const o of knoten.ordner) { aus.push(o.pfad); alleOrdner(o, aus); }
    return aus;
  }
  function verschiebenFragen(pfad) {
    const ordner = [""].concat(alleOrdner(S.baum || { ordner: [] })).filter(o => o !== pfad && !(o + "/").startsWith(pfad + "/") && o !== ordnerVon(pfad));
    auswahlDialog(`„${dateiname(pfad).replace(/\.md$/i, "")}“ verschieben nach …`,
      ordner.map(o => ({ name: o ? "📁 " + o : "📁 Oberste Ebene", wert: o })),
      o => umbenennen(pfad, (o ? o + "/" : "") + dateiname(pfad)));
  }

  // ── Datei-Aktionen ───────────────────────────────────────────────────
  async function neueNotiz(ordner, name, text) {
    try {
      const j = await api("/api/notizen/neu", { ordner: ordner || "", name: name || "", text: text || "" });
      if (ordner) { S.offen[ordner] = true; lokal.schreiben("offen", S.offen); }
      await nachAenderung();
      await oeffnen("notiz", j.pfad, { modus: "bearbeiten", titelWaehlen: !name, fokus: !!name });
      return j;
    } catch (e) { meldung(e.message); return null; }
  }
  async function neuerOrdner(ordner) {
    const name = window.prompt("Name des neuen Ordners:", "Neuer Ordner");
    if (name === null) return;
    try {
      const j = await api("/api/notizen/ordner", { ordner: ordner || "", name });
      S.offen[j.pfad] = true;
      if (ordner) S.offen[ordner] = true;
      lokal.schreiben("offen", S.offen);
      await baumLaden();
    } catch (e) { meldung(e.message); }
  }
  async function umbenennen(alt, neu) {
    for (const t of S.tabs) if (t.typ === "notiz" && t.dirty && (t.ziel === alt || t.ziel.startsWith(alt + "/"))) await speichern(t);
    let j;
    try { j = await api("/api/notizen/umbenennen", { alt, neu }); }
    catch (e) { meldung(e.message); baumZeigen(); notizKopfZuruecksetzen(); return null; }
    for (const t of S.tabs) {
      if ((t.typ === "notiz" || t.typ === "datei") && (t.ziel === alt || t.ziel.startsWith(alt + "/"))) {
        t.ziel = j.pfad + t.ziel.slice(alt.length);
        t.titel = t.typ === "notiz" ? basis(t.ziel) : dateiname(t.ziel);
      }
      if (t.typ === "notiz" && j.geaendert && !t.dirty) t.geladen = false;   // Links darin wurden angepasst
    }
    if (S.offen[alt]) { S.offen[j.pfad] = true; delete S.offen[alt]; lokal.schreiben("offen", S.offen); }
    await nachAenderung();
    tabsMerken(); tabsZeigen(); ansichtZeigen();
    meldung(j.geaendert ? `Umbenannt – Links in ${j.geaendert} ${j.geaendert === 1 ? "Notiz" : "Notizen"} angepasst.` : "Umbenannt.");
    return j;
  }
  async function loeschen(pfad, ordner) {
    const frage = ordner ? `Ordner „${dateiname(pfad)}“ samt Inhalt in den Papierkorb legen?` :
      `„${basis(pfad)}“ in den Papierkorb legen?`;
    if (!window.confirm(frage + "\n\nDer Papierkorb ist der unsichtbare Ordner .papierkorb im Notizen-Ordner – dort lässt sich alles im Finder zurückholen.")) return;
    try { await api("/api/notizen/loeschen", { pfad }); } catch (e) { meldung(e.message); return; }
    const weg = t => (t.typ === "notiz" || t.typ === "datei") && (t.ziel === pfad || t.ziel.startsWith(pfad + "/"));
    const aktiv = aktiverTab();
    S.tabs = S.tabs.filter(t => !weg(t));
    S.aktiv = aktiv && S.tabs.indexOf(aktiv) >= 0 ? S.tabs.indexOf(aktiv) : Math.min(S.aktiv, S.tabs.length - 1);
    await nachAenderung();
    tabsMerken(); tabsZeigen(); ansichtZeigen();
    meldung("In den Papierkorb gelegt.");
  }
  async function notizZuDok(d) {
    const name = String(d.titel).replace(/[\\/:*?"<>|#^[\]]/g, " ").replace(/\s+/g, " ").trim() || "Notiz zum Dokument";
    await neueNotiz("", name, `Zu ${dokLink(d)}\n\n`);
  }
  async function kopieren(text) {
    try { await navigator.clipboard.writeText(text); meldung("Link kopiert: " + text); }
    catch (e) { window.prompt("Link zum Kopieren:", text); }
  }

  // ── Tabs ─────────────────────────────────────────────────────────────
  function titelFuer(typ, ziel) {
    if (typ === "notiz") return basis(ziel);
    if (typ === "datei") return dateiname(ziel);
    if (typ === "graph") return "Graph";
    if (typ === "frage") return "Fragen";
    const d = S.I && S.I.dokId[ziel];
    return d ? d.titel : "Dokument";
  }
  function neuerTab(typ, ziel) {
    return { typ, ziel, titel: titelFuer(typ, ziel), geladen: false, modus: S.modus, dirty: false, text: "", stand: null };
  }
  function tabsMerken() {
    lokal.schreiben("tabs", S.tabs.map(t => ({ typ: t.typ, ziel: t.ziel })));
    lokal.schreiben("aktiv", S.aktiv);
  }
  function tabsZeigen() {
    TABS.textContent = "";
    S.tabs.forEach((t, i) => {
      const zeichen = t.typ === "graph" ? "◎ " : t.typ === "frage" ? "✦ " : t.typ === "dok" ? "📄 " : t.typ === "datei" ? "🖼 " : "";
      TABS.append(el("div", {
        klasse: "nz-tab", role: "tab", tabindex: i === S.aktiv ? "0" : "-1", "aria-selected": String(i === S.aktiv),
        title: t.typ === "notiz" ? t.ziel : t.titel, daten: { i: String(i) },
      }, el("span", { klasse: "nz-tab-name", text: zeichen + t.titel }),
        t.dirty ? el("span", { klasse: "nz-tab-punkt", text: "●", title: "Noch nicht gespeichert" }) : null,
        el("button", { type: "button", klasse: "nz-tab-zu", "aria-label": `${t.titel} schließen`, title: "Schließen", text: "×", daten: { zu: String(i) } })));
    });
    const aktiv = TABS.querySelector('[aria-selected="true"]');
    if (aktiv) aktiv.scrollIntoView({ block: "nearest", inline: "nearest" });
    aktivMarkieren();
  }
  TABS.addEventListener("click", e => {
    const zu = e.target.closest("[data-zu]");
    if (zu) { schliessen(Number(zu.dataset.zu)); return; }
    const t = e.target.closest(".nz-tab");
    if (t) aktivieren(Number(t.dataset.i));
  });
  TABS.addEventListener("auxclick", e => { const t = e.target.closest(".nz-tab"); if (t && e.button === 1) schliessen(Number(t.dataset.i)); });
  TABS.addEventListener("keydown", e => {
    const t = e.target.closest(".nz-tab");
    if (!t) return;
    const i = Number(t.dataset.i);
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      e.preventDefault();
      const j = (i + (e.key === "ArrowRight" ? 1 : -1) + S.tabs.length) % S.tabs.length;
      aktivieren(j);
      const neu = TABS.querySelector(`[data-i="${j}"]`);
      if (neu) neu.focus();
    } else if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); schliessen(i); }
  });
  function aktivieren(i) {
    if (i < 0 || i >= S.tabs.length) return;
    const alt = aktiverTab();
    if (alt && alt !== S.tabs[i] && alt.dirty) speichern(alt);
    S.aktiv = i;
    tabsMerken(); tabsZeigen(); ansichtZeigen();
  }
  async function schliessen(i) {
    const t = S.tabs[i];
    if (!t) return;
    if (t.dirty) {
      await speichern(t);
      if (t.dirty && !window.confirm(`„${t.titel}“ konnte nicht gespeichert werden (${t.konflikt ? "woanders geändert" : t.fehler || "Fehler"}).\n\nTab trotzdem schließen? Deine letzten Änderungen gehen dann verloren.`)) {
        aktivieren(S.tabs.indexOf(t));
        return;
      }
    }
    i = S.tabs.indexOf(t);
    if (i < 0) return;
    S.tabs.splice(i, 1);
    if (i < S.aktiv) S.aktiv--;
    else if (i === S.aktiv) S.aktiv = Math.min(S.aktiv, S.tabs.length - 1);
    if (!S.tabs.length) S.aktiv = -1;
    tabsMerken(); tabsZeigen(); ansichtZeigen();
  }
  async function oeffnen(typ, ziel, opt) {
    opt = opt || {};
    let i = S.tabs.findIndex(t => t.typ === typ && String(t.ziel) === String(ziel));
    if (i < 0) {
      const tab = neuerTab(typ, ziel), jetzt = aktiverTab();
      if (jetzt && jetzt.dirty) await speichern(jetzt);
      // Ungespeichertes nie wegwerfen: dann lieber einen neuen Tab daneben öffnen
      if (!opt.neuerTab && jetzt && jetzt.typ !== "graph" && jetzt.typ !== "frage" && !jetzt.dirty) {
        S.tabs[S.aktiv] = tab; i = S.aktiv;
      } else {
        S.tabs.splice(S.aktiv + 1, 0, tab); i = S.aktiv + 1;
      }
      while (S.tabs.length > 15) {
        const weg = S.tabs.findIndex((t, k) => k !== i && !t.dirty);
        if (weg < 0) break;
        S.tabs.splice(weg, 1);
        if (weg < i) i--;
      }
    }
    const t = S.tabs[i];
    if (opt.modus) t.modus = opt.modus;
    if (opt.abschnitt) t.springeZu = opt.abschnitt;
    if (opt.titelWaehlen) t.titelWaehlen = true;
    if (opt.fokus) t.fokus = true;
    if (istSchmal()) bereich("mitte");
    if (i === S.aktiv && !opt.neuZeigen) { tabsZeigen(); await ansichtZeigen(); tabsMerken(); return; }
    aktivieren(i);
  }

  // ── Speichern ────────────────────────────────────────────────────────
  function geaendert(t) {
    if (!t.dirty) { t.dirty = true; tabsZeigen(); }
    statusZeigen(t);
    clearTimeout(t.uhr);
    t.uhr = setTimeout(() => speichern(t), PAUSE);
  }
  async function speichern(t, opt) {
    opt = opt || {};
    if (t.typ !== "notiz" || !t.geladen) return;
    if (!t.dirty && !opt.erzwingen) { statusZeigen(t); return; }
    if (t.speichert) { t.nochmal = true; return; }
    clearTimeout(t.uhr);
    t.speichert = true; statusZeigen(t);
    const text = t.text;
    try {
      const j = await api("/api/notizen/speichern", { pfad: t.ziel, text, stand: t.stand, erzwingen: !!opt.erzwingen },
        { keepalive: opt.keepalive && text.length < 60000 });      // Browser erlauben beim Schließen nur ~64 KB
      t.stand = j.stand; t.fehler = ""; t.konflikt = false; t.weg = false;
      if (t.text === text) { t.dirty = false; tabsZeigen(); }
      verweiseSpaeter(t);
    } catch (e) {
      if (e.status === 409) { t.konflikt = true; konfliktZeigen(t); }
      else if (e.status === 404) { t.weg = true; t.fehler = e.message; }
      else t.fehler = e.message;
    } finally {
      t.speichert = false;
      statusZeigen(t);
      if (t.nochmal || (t.dirty && !t.konflikt && !t.weg && !t.fehler)) { t.nochmal = false; t.uhr = setTimeout(() => speichern(t), PAUSE); }
    }
  }
  function statusZeigen(t) {
    const s = $("#nz-status");
    if (!s || aktiverTab() !== t) return;
    const fehler = t.weg || t.konflikt || t.fehler;
    s.className = "nz-status" + (fehler ? " fehler" : "");
    s.textContent = t.weg ? "Datei nicht mehr da" : t.konflikt ? "Woanders geändert" : t.fehler ? "Nicht gespeichert" :
      t.speichert ? "Speichert …" : t.dirty ? "Ungespeichert" : "Gespeichert";
    s.title = t.fehler || "";
  }
  let verweisUhr = 0;
  function verweiseSpaeter(t) {
    clearTimeout(verweisUhr);
    verweisUhr = setTimeout(async () => {
      try {
        t.verweise = await api("/api/notizen/verweise?pfad=" + enc(t.ziel));
        if (aktiverTab() === t) rechtsZeigen(t);
      } catch (e) { /* nächstes Mal */ }
    }, 1200);
  }
  function konfliktLeiste() {
    return el("div", { klasse: "meldung achtung nz-konflikt" },
      el("strong", { text: "Diese Notiz wurde woanders geändert" }), " – zum Beispiel im Finder oder in einem anderen Fenster.",
      el("div", { klasse: "aktionen" },
        el("button", { type: "button", klasse: "knopf zweit", daten: { aktion: "konflikt-laden" }, text: "Andere Fassung laden" }),
        el("button", { type: "button", daten: { aktion: "konflikt-behalten" }, text: "Meine Fassung behalten" })),
      el("p", { klasse: "hinweis", text: "ⓘ „Andere Fassung laden“ verwirft deine letzten Änderungen hier. „Meine Fassung behalten“ überschreibt die andere Fassung." }));
  }
  function konfliktZeigen(t) {
    if (aktiverTab() !== t) return;
    const innen = $(".nz-blatt-innen", ANSICHT);
    if (innen && !$(".nz-konflikt", innen)) innen.prepend(konfliktLeiste());
  }
  async function neuLaden(t) {
    const j = await api("/api/notizen/notiz?pfad=" + enc(t.ziel));
    uebernehmen(t, j);
    if (aktiverTab() !== t) return;
    const ta = $(".nz-editor", ANSICHT), pos = ta ? ta.selectionStart : 0, fokus = ta && document.activeElement === ta;
    await ansichtZeigen();
    const neu = $(".nz-editor", ANSICHT);
    if (neu && fokus) { neu.focus({ preventScroll: true }); neu.setSelectionRange(Math.min(pos, neu.value.length), Math.min(pos, neu.value.length)); }
  }
  function uebernehmen(t, j) {
    if (j.hinweis) meldung(j.hinweis);
    Object.assign(t, { text: j.text, stand: j.stand, ziel: j.pfad, titel: j.name, geladen: true, dirty: false, konflikt: false, weg: false, fehler: "",
      verweise: { rueckverweise: j.rueckverweise || [], ausgehend: j.ausgehend || [], tags: j.tags || [] } });
  }

  // ── Mittlere Ansicht ─────────────────────────────────────────────────
  let zeigeNr = 0;
  async function ansichtZeigen() {
    const nr = ++zeigeNr;
    graphStoppen(); vorschlagZu();
    const t = aktiverTab();
    ANSICHT.textContent = "";
    if (!t) { startZeigen(); rechtsZeigen(null); return; }
    try {
      if (t.typ === "notiz") await notizZeigen(t, nr);
      else if (t.typ === "dok") await dokZeigen(t, nr);
      else if (t.typ === "datei") await dateiZeigen(t, nr);
      else if (t.typ === "graph") graphZeigen(t);
      else if (t.typ === "frage") frageZeigen(t);
    } catch (e) {
      if (nr !== zeigeNr) return;
      ANSICHT.textContent = "";
      ANSICHT.append(el("div", { klasse: "nz-blatt" }, el("div", { klasse: "meldung fehler", text: e.message })));
      rechtsZeigen(null);
    }
  }
  function kopfLeiste(brot, extra) {
    return el("div", { klasse: "nz-kopf" }, el("span", { klasse: "nz-brot", text: brot }), extra,
      el("button", { type: "button", klasse: "nz-mehr nz-rechts-knopf", title: "Rechte Leiste ein- oder ausblenden", "aria-label": "Rechte Leiste ein- oder ausblenden", text: "⇥", daten: { aktion: "rechts" } }));
  }
  async function notizZeigen(t, nr) {
    if (!t.geladen) {
      ANSICHT.append(el("div", { klasse: "nz-blatt" }, el("p", { klasse: "leer", text: "Lädt …" })));
      const j = await api("/api/notizen/notiz?pfad=" + enc(t.ziel));
      if (nr !== zeigeNr) return;
      uebernehmen(t, j);
      tabsZeigen();
      ANSICHT.textContent = "";
    }
    const ordner = ordnerVon(t.ziel);
    const kopf = kopfLeiste(ordner ? ordner.split("/").join(" › ") : "Notizen", [
      el("span", { klasse: "nz-status", id: "nz-status", "aria-live": "polite" }),
      el("span", { klasse: "nz-modus", role: "group", "aria-label": "Ansicht" },
        el("button", { type: "button", "aria-pressed": String(t.modus === "lesen"), daten: { modus: "lesen" }, title: "Lesen (⌘E / Strg+E)", text: "Lesen" }),
        el("button", { type: "button", "aria-pressed": String(t.modus === "bearbeiten"), daten: { modus: "bearbeiten" }, title: "Bearbeiten (⌘E / Strg+E)", text: "Bearbeiten" })),
      el("button", { type: "button", klasse: "nz-mehr", title: "Weitere Aktionen", "aria-label": "Weitere Aktionen", text: "⋯", daten: { aktion: "notizmenue" } })]);
    const blatt = el("div", { klasse: "nz-blatt" }), innen = el("div", { klasse: "nz-blatt-innen" });
    if (t.konflikt) innen.append(konfliktLeiste());
    const titel = el("input", { klasse: "nz-titel", value: t.titel, "aria-label": "Name der Notiz", spellcheck: "false", autocomplete: "off" });
    innen.append(titel, t.modus === "bearbeiten" ? editorBauen(t) : leseAnsicht(t));
    blatt.append(innen);
    ANSICHT.append(kopf, blatt);
    statusZeigen(t);
    titel.addEventListener("keydown", e => {
      if (e.key === "Enter") {
        e.preventDefault();
        const ta = $(".nz-editor", ANSICHT);
        t.weiterSchreiben = !!ta;
        if (ta) ta.focus(); else titel.blur();
      } else if (e.key === "Tab" && !e.shiftKey) t.weiterSchreiben = !!$(".nz-editor", ANSICHT);
      else if (e.key === "Escape") { titel.value = t.titel; titel.blur(); }
    });
    titel.addEventListener("change", () => {
      const neu = titel.value.trim();
      const weiter = t.weiterSchreiben;
      t.weiterSchreiben = false;
      if (!neu || neu === t.titel) { titel.value = t.titel; return; }
      if (weiter) t.fokus = true;      // nach dem Umbenennen gleich im Text weiterschreiben
      umbenennen(t.ziel, (ordner ? ordner + "/" : "") + neu);
    });
    blatt.scrollTop = t.scroll || 0;
    blatt.addEventListener("scroll", () => { t.scroll = blatt.scrollTop; }, { passive: true });
    if (t.titelWaehlen) { t.titelWaehlen = false; titel.focus(); titel.select(); }
    else if (t.fokus) { t.fokus = false; const ta = $(".nz-editor", ANSICHT); if (ta) ta.focus({ preventScroll: true }); }
    if (t.springeZu) { const a = t.springeZu; t.springeZu = null; requestAnimationFrame(() => springe(t, a)); }
    rechtsZeigen(t);
  }
  function notizKopfZuruecksetzen() {
    const t = aktiverTab(), titel = $(".nz-titel", ANSICHT);
    if (t && titel) titel.value = t.titel;
  }
  function leseAnsicht(t) {
    const div = el("div", { klasse: "nz-lesen" });
    if (!t.text.trim()) {
      div.append(el("p", { klasse: "nz-leer-notiz", text: "Leere Notiz – oben auf „Bearbeiten“ tippen oder ⌘E / Strg+E drücken." }));
      return div;
    }
    div.innerHTML = md(t.text);
    div.addEventListener("dblclick", e => {
      if (e.target.closest("a, input, img")) return;
      modusSetzen(t, "bearbeiten");
    });
    return div;
  }
  function modusSetzen(t, modus) {
    if (!t || t.typ !== "notiz" || t.modus === modus) return;
    if (t.dirty) speichern(t);
    const blatt = $(".nz-blatt", ANSICHT);
    const anteil = blatt && blatt.scrollHeight > blatt.clientHeight ? blatt.scrollTop / (blatt.scrollHeight - blatt.clientHeight) : 0;
    t.modus = modus; S.modus = modus; lokal.schreiben("modus", modus);
    t.fokus = modus === "bearbeiten";
    t.scroll = 0;
    ansichtZeigen().then(() => {
      const b = $(".nz-blatt", ANSICHT);
      if (b) b.scrollTop = anteil * (b.scrollHeight - b.clientHeight);
    });
  }
  function springe(t, abschnitt) {
    const ziel = fold(abschnitt);
    if (t.modus === "lesen") {
      const h = Array.from(ANSICHT.querySelectorAll(".nz-lesen h1,.nz-lesen h2,.nz-lesen h3,.nz-lesen h4,.nz-lesen h5,.nz-lesen h6"))
        .find(x => fold(x.textContent).trim() === ziel);
      if (h) h.scrollIntoView({ block: "start" });
      return;
    }
    const k = gliederung(t.text).find(x => fold(x.text).trim() === ziel);
    const ta = $(".nz-editor", ANSICHT);
    if (!k || !ta) return;
    const pos = t.text.split("\n").slice(0, k.zeile).join("\n").length + (k.zeile ? 1 : 0);
    ta.focus({ preventScroll: true });
    ta.setSelectionRange(pos, pos);
    const blatt = $(".nz-blatt", ANSICHT), c = caretPos(ta, pos);
    blatt.scrollTop = ta.offsetTop + c.top - 60;
  }
  function aufgabeUmschalten(zeile, an) {
    const t = aktiverTab();
    if (!t || t.typ !== "notiz") return;
    const zeilen = t.text.split("\n");
    if (zeile < 0 || zeile >= zeilen.length) return;
    zeilen[zeile] = zeilen[zeile].replace(/\[( |x|X)\]/, an ? "[x]" : "[ ]");
    t.text = zeilen.join("\n");
    geaendert(t);
    const li = ANSICHT.querySelector(`input[data-zeile="${zeile}"]`);
    if (li && li.closest("li")) li.closest("li").classList.toggle("erledigt", an);
  }

  // Editor
  function editorBauen(t) {
    const ta = el("textarea", { klasse: "nz-editor", spellcheck: "true", "aria-label": "Notiztext",
      placeholder: "Schreib los … Mit [[ verlinkst du andere Notizen und Dokumente der Ablage." });
    ta.value = t.text;
    const wachsen = () => { ta.style.height = "auto"; ta.style.height = (ta.scrollHeight + 2) + "px"; };
    requestAnimationFrame(wachsen);
    ta.addEventListener("input", () => { t.text = ta.value; wachsen(); geaendert(t); vorschlagPruefen(ta); });
    ta.addEventListener("keydown", e => editorTaste(e, ta));
    ta.addEventListener("blur", () => { setTimeout(() => { if (document.activeElement !== ta) vorschlagZu(); }, 150); if (t.dirty) speichern(t); });
    ta.addEventListener("click", () => vorschlagZu());
    ta.addEventListener("paste", e => dateienEinfuegen(e, e.clipboardData, ta));
    ta.addEventListener("drop", e => { if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) dateienEinfuegen(e, e.dataTransfer, ta); });
    ta.wachsen = wachsen;
    return ta;
  }
  function einsetzen(ta, text, von, bis) {
    von = von === undefined ? ta.selectionStart : von;
    bis = bis === undefined ? ta.selectionEnd : bis;
    ta.focus({ preventScroll: true });
    ta.setSelectionRange(von, bis);
    let ok = false;
    try { ok = document.execCommand("insertText", false, text); } catch (e) { ok = false; }
    if (!ok) { ta.setRangeText(text, von, bis, "end"); ta.dispatchEvent(new Event("input")); }
  }
  function editorTaste(e, ta) {
    if (V && vorschlagTaste(e)) return;
    const mod = e.metaKey || e.ctrlKey;
    if (mod && !e.shiftKey && !e.altKey && (e.key === "b" || e.key === "i")) { e.preventDefault(); umschliessen(ta, e.key === "b" ? "**" : "*"); return; }
    if (e.key === "Tab" && !mod && !e.altKey) { e.preventDefault(); einruecken(ta, e.shiftKey); return; }
    if (e.key === "Enter" && !e.shiftKey && !mod && !e.altKey && !e.isComposing && ta.selectionStart === ta.selectionEnd) {
      if (listeFortsetzen(ta)) e.preventDefault();
      return;
    }
    if (e.key === "Escape") ta.blur();
  }
  function umschliessen(ta, z) {
    const a = ta.selectionStart, b = ta.selectionEnd, sel = ta.value.slice(a, b);
    einsetzen(ta, z + sel + z, a, b);
    if (!sel) ta.setSelectionRange(a + z.length, a + z.length);
    else ta.setSelectionRange(a + z.length, b + z.length);
  }
  function einruecken(ta, raus) {
    const v = ta.value, a = ta.selectionStart, b = ta.selectionEnd;
    const start = v.lastIndexOf("\n", a - 1) + 1;
    let ende = v.indexOf("\n", b > a ? b - 1 : b);
    if (ende < 0) ende = v.length;
    const block = v.slice(start, ende), zeilen = block.split("\n");
    if (!raus && a === b && !RE_LISTE.test(zeilen[0])) { einsetzen(ta, "\t"); return; }
    const weg = z => (/^(\t| {1,4})/.exec(z) || [""])[0].length;
    const neu = zeilen.map(z => raus ? z.slice(weg(z)) : "\t" + z).join("\n");
    if (neu === block) return;
    einsetzen(ta, neu, start, ende);
    if (a === b) { const p = Math.max(start, a + (raus ? -weg(zeilen[0]) : 1)); ta.setSelectionRange(p, p); }
    else ta.setSelectionRange(start, start + neu.length);
  }
  function listeFortsetzen(ta) {
    const v = ta.value, pos = ta.selectionStart, start = v.lastIndexOf("\n", pos - 1) + 1;
    const zeile = v.slice(start, pos);
    const m = /^(\s*)([-*+]|(\d{1,9})([.)]))(\s+)(\[[ xX]\]\s+)?/.exec(zeile);
    if (!m) return false;
    let ende = v.indexOf("\n", pos);
    if (ende < 0) ende = v.length;
    if (!zeile.slice(m[0].length).trim() && !v.slice(pos, ende).trim()) { einsetzen(ta, "", start, ende); return true; }
    const marke = m[3] ? (parseInt(m[3], 10) + 1) + m[4] : m[2];
    einsetzen(ta, "\n" + m[1] + marke + m[5] + (m[6] ? "[ ] " : ""));
    return true;
  }
  async function dateienEinfuegen(e, dt, ta) {
    const dateien = Array.from((dt && dt.files) || []).filter(f => /^image\/(png|jpeg|gif|webp)$/.test(f.type) || f.type === "application/pdf");
    if (!dateien.length) return;
    e.preventDefault();
    for (const f of dateien) {
      let name = f.name || "Bild";
      if (!/\.[A-Za-z0-9]{2,5}$/.test(name)) name += "." + ({ "image/jpeg": "jpg", "application/pdf": "pdf" }[f.type] || f.type.split("/")[1]);
      const fd = new FormData();
      fd.append("datei", f, name);
      try {
        const j = await api("/api/notizen/anhang", fd);
        await namenLaden();
        einsetzen(ta, `![[${anhangZiel(j.pfad)}]]\n`);
        meldung("Angehängt: " + j.name);
        baumLaden();
      } catch (err) { meldung(err.message); }
    }
  }
  function caretPos(ta, pos) {
    const st = getComputedStyle(ta), spiegel = document.createElement("div");
    ["boxSizing", "width", "paddingTop", "paddingRight", "paddingBottom", "paddingLeft", "borderTopWidth", "borderLeftWidth",
      "fontStyle", "fontVariant", "fontWeight", "fontSize", "lineHeight", "fontFamily", "letterSpacing", "wordSpacing", "tabSize", "textIndent"]
      .forEach(p => { spiegel.style[p] = st[p]; });
    spiegel.style.position = "absolute"; spiegel.style.visibility = "hidden"; spiegel.style.whiteSpace = "pre-wrap";
    spiegel.style.overflowWrap = "break-word"; spiegel.style.top = "0"; spiegel.style.left = "-9999px";
    spiegel.textContent = ta.value.slice(0, pos);
    const marke = document.createElement("span");
    marke.textContent = ta.value.slice(pos, pos + 1) || ".";
    spiegel.append(marke);
    document.body.append(spiegel);
    const r = { top: marke.offsetTop, left: marke.offsetLeft, hoehe: parseFloat(st.lineHeight) || 24 };
    spiegel.remove();
    return r;
  }

  // [[-Vorschläge im Editor
  let V = null;
  function unscharf(text, q) { let i = 0; for (const c of text) { if (c === q[i]) i++; if (i === q.length) return true; } return !q.length; }
  function wertung(text, q) {
    if (!q) return 1;
    const t = fold(text), i = t.indexOf(q);
    return i === 0 ? 4 : i > 0 ? (/[\s/_-]/.test(t[i - 1]) ? 3 : 2) : unscharf(t, q) ? 1 : 0;
  }
  function treffer(q, mitDok, mitAnhang, mitNotiz) {
    const f = fold(String(q).trim()), aus = [];
    if (mitNotiz) for (const n of S.namen.notizen) {
      const w = Math.max(wertung(basis(n.pfad), f), wertung(n.pfad, f) ? 1 : 0);
      if (w) aus.push({ w: w + 0.5, typ: "n", name: basis(n.pfad), info: ordnerVon(n.pfad), pfad: n.pfad, einfuegen: linkZiel(n.pfad), zeit: n.geaendert });
    }
    if (mitAnhang) for (const a of S.namen.anhaenge) {
      const w = wertung(dateiname(a), f);
      if (w) aus.push({ w, typ: "a", name: dateiname(a), info: ordnerVon(a), pfad: a, einfuegen: anhangZiel(a) });
    }
    if (mitDok) for (const d of S.namen.dokumente) {
      const w = Math.max(wertung(d.titel, f), wertung(d.stamm, f), wertung(d.absender, f) ? 1 : 0);
      if (w) aus.push({ w, typ: "d", name: d.titel, info: `${datumDe(d.datum)} · ${d.absender}`, id: d.id, einfuegen: `dok:${d.id}|${d.stamm}` });
    }
    aus.sort((x, y) => y.w - x.w || x.name.localeCompare(y.name, "de"));
    return aus.slice(0, 40);
  }
  function vorschlagPruefen(ta) {
    const pos = ta.selectionStart;
    if (pos !== ta.selectionEnd) { vorschlagZu(); return; }
    const m = /(!?)\[\[([^\[\]\n|#]*)$/.exec(ta.value.slice(Math.max(0, pos - 160), pos));
    if (!m) { vorschlagZu(); return; }
    const liste = m[1] ? treffer(m[2], false, true, true) : treffer(m[2], true, false, true);
    if (!liste.length) { vorschlagZu(); return; }
    V = { ta, start: pos - m[2].length, liste, wahl: 0 };
    vorschlagZeigen();
  }
  function vorschlagZeigen() {
    VORSCHLAG.textContent = "";
    V.liste.forEach((x, i) => VORSCHLAG.append(el("button", { type: "button", role: "option", "aria-selected": String(i === V.wahl), daten: { i: String(i) } },
      el("span", { klasse: "nz-v-name", text: (x.typ === "d" ? "📄 " : x.typ === "a" ? "🖼 " : "") + x.name }),
      x.info ? el("span", { klasse: "nz-v-info", text: x.info }) : null)));
    VORSCHLAG.hidden = false;
    const r = V.ta.getBoundingClientRect(), c = caretPos(V.ta, V.ta.selectionStart);
    const b = VORSCHLAG.getBoundingClientRect();
    let top = r.top + c.top + c.hoehe + 4, left = r.left + c.left;
    if (top + b.height > window.innerHeight - 8) top = Math.max(8, r.top + c.top - b.height - 4);
    left = Math.max(8, Math.min(left, window.innerWidth - b.width - 8));
    VORSCHLAG.style.top = top + "px"; VORSCHLAG.style.left = left + "px";
    const s = VORSCHLAG.querySelector('[aria-selected="true"]');
    if (s) s.scrollIntoView({ block: "nearest" });
  }
  function vorschlagZu() { V = null; VORSCHLAG.hidden = true; VORSCHLAG.textContent = ""; }
  function vorschlagNehmen(i) {
    if (!V) return;
    const x = V.liste[i], ta = V.ta, pos = ta.selectionStart;
    if (!x) return;
    const schon = ta.value.slice(pos, pos + 2) === "]]";
    const start = V.start;
    vorschlagZu();
    einsetzen(ta, x.einfuegen + (schon ? "" : "]]"), start, pos);
    if (schon) { const p = ta.selectionStart + 2; ta.setSelectionRange(p, p); }
  }
  function vorschlagTaste(e) {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      V.wahl = (V.wahl + (e.key === "ArrowDown" ? 1 : -1) + V.liste.length) % V.liste.length;
      vorschlagZeigen(); return true;
    }
    if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); vorschlagNehmen(V.wahl); return true; }
    if (e.key === "Escape") { e.preventDefault(); vorschlagZu(); return true; }
    return false;
  }
  VORSCHLAG.addEventListener("mousedown", e => e.preventDefault());
  VORSCHLAG.addEventListener("click", e => { const b = e.target.closest("[data-i]"); if (b) vorschlagNehmen(Number(b.dataset.i)); });

  // Dokument und Anhang
  async function dokZeigen(t, nr) {
    const j = await api("/api/notizen/dokument/" + Number(t.ziel));
    if (nr !== zeigeNr) return;
    t.titel = j.titel; t.verweise = { rueckverweise: j.rueckverweise || [] }; t.dok = j;
    tabsZeigen();
    const innen = el("div", { klasse: "nz-blatt-innen nz-dok" },
      el("h1", { text: j.titel }),
      el("div", { klasse: "chips" }, el("span", { klasse: "chip", text: j.art }), el("span", { klasse: "chip", text: j.absender }),
        el("span", { klasse: "chip", text: datumDe(j.datum) })),
      el("div", { klasse: "aktionen" },
        el("a", { klasse: "knopf", href: "/datei/" + j.id, target: "_blank", rel: "noopener", text: "Datei öffnen" }),
        el("button", { type: "button", klasse: "knopf zweit", daten: { aktion: "notiz-zu-dok" }, text: "Notiz dazu anlegen" }),
        el("button", { type: "button", klasse: "knopf zweit", daten: { aktion: "dok-link" }, text: "Link kopieren" }),
        el("a", { klasse: "knopf zweit", href: "/dokument/" + j.id, text: "In der Ablage bearbeiten" })),
      j.endung === "pdf" ? el("iframe", { klasse: "nz-dok-vorschau", src: "/datei/" + j.id, title: "Vorschau: " + j.titel })
        : el("img", { klasse: "nz-dok-bild", src: "/vorschau/" + j.id, alt: "Vorschau: " + j.titel }));
    ANSICHT.append(kopfLeiste(`Ablage › ${j.art} › ${j.absender}`), el("div", { klasse: "nz-blatt" }, innen));
    rechtsZeigen(t);
  }
  async function dateiZeigen(t, nr) {
    let v = { rueckverweise: [] };
    try { v = await api("/api/notizen/verweise?pfad=" + enc(t.ziel)); } catch (e) { /* ohne Verweise */ }
    if (nr !== zeigeNr) return;
    t.verweise = v;
    const url = dateiUrl(t.ziel);
    const innen = el("div", { klasse: "nz-blatt-innen nz-dok" }, el("h1", { text: dateiname(t.ziel) }),
      el("div", { klasse: "aktionen" }, el("a", { klasse: "knopf zweit", href: url, target: "_blank", rel: "noopener", text: "In neuem Fenster öffnen" }),
        el("button", { type: "button", klasse: "knopf zweit", daten: { aktion: "anhang-link" }, text: "Link kopieren" })),
      /\.pdf$/i.test(t.ziel) ? el("iframe", { klasse: "nz-dok-vorschau", src: url, title: dateiname(t.ziel) })
        : el("img", { klasse: "nz-dok-bild", src: url, alt: dateiname(t.ziel) }));
    ANSICHT.append(kopfLeiste(ordnerVon(t.ziel) || "Notizen"), el("div", { klasse: "nz-blatt" }, innen));
    rechtsZeigen(t);
  }
  function startZeigen() {
    const zuletzt = S.namen.notizen.slice().sort((a, b) => b.geaendert - a.geaendert).slice(0, 8);
    const kbd = t => el("kbd", { text: t }), code = t => el("code", { text: t });
    const innen = el("div", { klasse: "nz-blatt-innen nz-start" },
      el("h1", { text: "Notizen" }),
      el("p", { klasse: "hinweis", text: `ⓘ Jede Notiz ist eine Markdown-Datei in ${NZ.dataset.anzeige || "deinem Notizen-Ordner"} auf dem NAS – auch im Finder lesbar. Gespeichert wird automatisch.` }),
      el("div", { klasse: "aktionen" },
        el("button", { type: "button", daten: { aktion: "neu" }, text: "＋ Neue Notiz" }),
        el("button", { type: "button", klasse: "knopf zweit", daten: { aktion: "schnell" }, text: "⌕ Schnell öffnen" }),
        el("button", { type: "button", klasse: "knopf zweit", daten: { aktion: "graph" }, text: "◎ Graph" }),
        el("button", { type: "button", klasse: "knopf zweit", daten: { aktion: "fragen" }, text: "✦ Fragen an die KI" })),
      zuletzt.length ? el("h2", { text: "Zuletzt bearbeitet" }) : null,
      zuletzt.length ? el("ul", { klasse: "nz-treffer-liste" }, zuletzt.map(n => el("li", null,
        el("button", { type: "button", daten: { oeffne: "notiz", ziel: n.pfad } }, el("span", { klasse: "nz-treffer-name", text: basis(n.pfad) }),
          ordnerVon(n.pfad) ? el("span", { klasse: "nz-treffer-text", text: ordnerVon(n.pfad) }) : null)))) : null,
      el("h2", { text: "So schreibst du" }),
      el("dl", null,
        el("dt", null, code("[[Name]]")), el("dd", { text: "Link auf eine Notiz – oder auf ein Dokument der Ablage. Nach [[ kommen Vorschläge." }),
        el("dt", null, code("![[Bild.png]]")), el("dd", { text: "Bild einbetten. Bilder einfach einfügen (⌘V) oder in den Text ziehen." }),
        el("dt", null, code("#tag")), el("dd", { text: "Schlagwort – ein Klick darauf sucht alle Notizen mit diesem Tag." }),
        el("dt", null, code("- [ ] Aufgabe")), el("dd", { text: "Aufgabe zum Abhaken (im Lesemodus anklickbar)." }),
        el("dt", null, code("> [!note] Titel")), el("dd", { text: "Hinweis-Kasten." })),
      el("h2", { text: "Tastenkürzel" }),
      el("dl", null,
        el("dt", null, kbd("⌘O")), el("dd", { text: "Schnell öffnen (Windows: Strg+O)" }),
        el("dt", null, kbd("⌘E")), el("dd", { text: "Lesen ↔ Bearbeiten" }),
        el("dt", null, kbd("Alt+N")), el("dd", { text: "Neue Notiz" }),
        el("dt", null, kbd("⌘⇧F")), el("dd", { text: "Suche" }),
        el("dt", null, kbd("⌘B / ⌘I")), el("dd", { text: "Fett / kursiv" }),
        el("dt", null, kbd("F2")), el("dd", { text: "Im Dateibaum: umbenennen" })));
    ANSICHT.append(el("div", { klasse: "nz-blatt" }, innen));
  }

  // ── Fragen an die KI (2.1) ───────────────────────────────────────────
  // Verlauf nur für diese Sitzung im Browser; Frage und Antwort werden nirgends gespeichert.
  const FRAGEN = { liste: [], laeuft: false, entwurf: "" };
  function frageZeigen(t) {
    const feld = el("textarea", { klasse: "nz-frage-feld", rows: "2", maxlength: "500", value: FRAGEN.entwurf,
      placeholder: "z. B. Wie hoch war die Nachzahlung der Nebenkosten 2025?", "aria-label": "Deine Frage" });
    feld.addEventListener("input", () => { FRAGEN.entwurf = feld.value; });
    const knopf = el("button", { type: "submit", klasse: "knopf", disabled: FRAGEN.laeuft, text: FRAGEN.laeuft ? "Antwort kommt …" : "Fragen" });
    const form = el("form", { klasse: "nz-frage-form" }, feld, knopf);
    form.addEventListener("submit", ev => { ev.preventDefault(); frageStellen(feld.value); });
    feld.addEventListener("keydown", ev => {
      if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); form.requestSubmit(); }
    });
    const liste = el("div", { klasse: "nz-frage-liste" });
    FRAGEN.liste.slice().reverse().forEach(e => liste.append(eintragBauen(e)));
    const innen = el("div", { klasse: "nz-blatt-innen nz-fragen" },
      el("h1", { text: "Fragen an die KI" }),
      el("p", { klasse: "hinweis", text: NZ.dataset.gpu === "1"
        ? "ⓘ Frag in Alltagssprache. Die KI sucht passende Notizen und Dokumente und antwortet nur daraus – mit Quellen. Sie rechnet auf dem GPU-PC im Heimnetz, meist in unter einer halben Minute. Ist er aus, rechnet die KI auf dem NAS (2–5 Minuten). Nichts geht ins Internet."
        : "ⓘ Frag in Alltagssprache. Die KI sucht passende Notizen und Dokumente und antwortet nur daraus – mit Quellen. Sie läuft auf dem NAS, nichts verlässt das Gerät. Eine Antwort dauert dort meist 2–5 Minuten (die KI rechnet auf 2 Kernen), länger, solange Dokumente eingelesen werden. Schneller geht es über einen PC mit Grafikkarte (Einstellungen)." }),
      form, liste);
    ANSICHT.append(kopfLeiste("Fragen an die KI"), el("div", { klasse: "nz-blatt" }, innen));
    rechtsZeigen(t);
    if (!FRAGEN.laeuft && !istSchmal()) feld.focus({ preventScroll: true });
  }
  function eintragBauen(e) {
    const antwort = el("div", { klasse: "nz-lesen nz-frage-antwort", "aria-live": "polite" });
    const quellen = el("div", { klasse: "nz-frage-quellen" });
    e.knoten = { antwort, quellen };
    eintragFuellen(e);
    return el("section", { klasse: "nz-frage-eintrag" }, el("p", { klasse: "nz-frage-text", text: e.frage }), antwort, quellen);
  }
  // [Q2] der KI → echter Link auf die Quelle; eigene [[Links]] der KI gibt es nicht (sie würden sonst Notizen anlegen).
  function mitQuellenLinks(text, quellen) {
    const nachNr = {};
    (quellen || []).forEach(q => { nachNr[q.nr] = q; });
    return String(text).replace(/\[\[|\]\]/g, "").replace(/\[(Q\d{1,2}(?:\s*[,;]\s*Q\d{1,2})*)\]/g, (m, innen) =>
      innen.split(/\s*[,;]\s*/).map(x => {
        const q = nachNr[Number(x.slice(1))];
        if (!q) return `[${x}]`;
        return q.typ === "dok" ? `[[dok:${q.ziel}|Q${q.nr}]]` : `[[${String(q.ziel).replace(/\.md$/i, "")}|Q${q.nr}]]`;
      }).join(" "));
  }
  function eintragFuellen(e) {
    if (!e.knoten) return;
    const { antwort, quellen } = e.knoten;
    antwort.textContent = "";
    if (e.text) antwort.innerHTML = md(mitQuellenLinks(e.text, e.quellen), -1);   // -1: Aufgaben nur ansehen, nicht abhaken
    if (e.laeuft) {
      const s = Math.round((Date.now() - e.start) / 1000);
      const wer = e.rechner === "gpu" ? "Der GPU-PC" : "Die KI";
      const was = !e.quellen ? "Sucht passende Notizen und Dokumente …"
        : e.text ? "schreibt …" : `${wer} liest ${e.quellen.length === 1 ? "eine Quelle" : e.quellen.length + " Quellen"} …`;
      if (e.wechsel) antwort.append(el("p", { klasse: "hinweis", text: "ⓘ " + e.wechsel }));
      antwort.append(el("p", { klasse: "leer nz-frage-status", text: `${was} (${s} s)` }));
    } else if (e.fehler) {
      antwort.append(el("div", { klasse: "meldung fehler", text: e.fehler }));
    } else if (e.sekunden !== undefined) {
      antwort.append(el("p", { klasse: "leer nz-frage-status",
        text: `Antwort ${e.rechner === "gpu" ? "vom GPU-PC" : "der KI auf dem NAS"} nach ${e.sekunden} s` }));
    }
    quellen.textContent = "";
    if (e.quellen && e.quellen.length) {
      quellen.append(el("h2", { text: "Quellen" }), el("ol", { klasse: "nz-treffer-liste" }, e.quellen.map(q => el("li", null,
        el("button", { type: "button", daten: { oeffne: q.typ === "dok" ? "dok" : "notiz", ziel: q.ziel } },
          el("span", { klasse: "nz-treffer-name", text: `Q${q.nr} · ${q.typ === "dok" ? "📄 " : ""}${q.titel}` }),
          q.info ? el("span", { klasse: "nz-treffer-text", text: q.info }) : (q.typ === "notiz" && ordnerVon(q.ziel) ? el("span", { klasse: "nz-treffer-text", text: ordnerVon(q.ziel) }) : null))))));
    }
  }
  async function frageStellen(roh) {
    const frage = String(roh || "").trim();
    if (FRAGEN.laeuft) return;
    if (frage.length < 3) { meldung("Bitte eine Frage eingeben."); return; }
    const e = { frage, text: "", quellen: null, fehler: "", laeuft: true, start: Date.now() };
    FRAGEN.liste.push(e);
    if (FRAGEN.liste.length > 20) FRAGEN.liste.shift();
    FRAGEN.laeuft = true; FRAGEN.entwurf = "";
    const neuZeigen = () => { const t = aktiverTab(); if (t && t.typ === "frage") ansichtZeigen(); };
    neuZeigen();
    const uhr = setInterval(() => eintragFuellen(e), 1000);
    try {
      const r = await fetch("/api/notizen/frage", { method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ frage }) });
      if (!r.ok || !r.body) {
        let m = `Die Frage ging gerade nicht (HTTP ${r.status}).`;
        try { m = (await r.json()).fehler || m; } catch (x) { /* kein JSON */ }
        throw new Error(m);
      }
      const leser = r.body.getReader(), dek = new TextDecoder();
      let puffer = "";
      for (;;) {
        const { value, done } = await leser.read();
        if (done) break;
        puffer += dek.decode(value, { stream: true });
        let i;
        while ((i = puffer.indexOf("\n")) >= 0) {
          const z = puffer.slice(0, i); puffer = puffer.slice(i + 1);
          let d;
          try { d = JSON.parse(z); } catch (x) { continue; }
          if (d.quellen) e.quellen = d.quellen;
          if (d.rechner) e.rechner = d.rechner;
          if (d.wechsel) { e.wechsel = d.wechsel; e.quellen = null; }   // neue, kürzere Quellen fürs NAS folgen
          if (d.t) e.text += d.t;
          if (d.fehler) e.fehler = d.fehler;
          if (d.fertig && d.sekunden !== undefined) e.sekunden = d.sekunden;
          eintragFuellen(e);
        }
      }
      if (!e.text && !e.fehler) e.fehler = "Keine Antwort bekommen – bitte noch einmal fragen.";
    } catch (x) {
      e.fehler = x.message || "Die Frage ging gerade nicht.";
    } finally {
      clearInterval(uhr);
      e.laeuft = false; FRAGEN.laeuft = false;
      neuZeigen();
    }
  }
  RECHTS.addEventListener("click", ev => {
    const b = ev.target.closest("[data-beispiel]");
    if (!b) return;
    FRAGEN.entwurf = b.dataset.beispiel;
    const f = $(".nz-frage-feld", ANSICHT);
    if (f) { f.value = FRAGEN.entwurf; f.focus(); }
    if (istSchmal()) bereich("mitte");
  });

  // ── Rechte Spalte ────────────────────────────────────────────────────
  function rechtsZeigen(t) {
    RECHTS.textContent = "";
    if (t && t.typ === "frage") {
      RECHTS.append(el("h2", { text: "So fragst du" }),
        el("p", { klasse: "hinweis", text: "ⓘ Gesucht wird nach den Wörtern deiner Frage, auch in zusammengesetzten Wörtern („Steuerbescheid“ findet den Einkommensteuerbescheid). Nenne, was im Brief oder in der Notiz steht – einen Absender, eine Art, ein Jahr oder einen Betrag. Mit „letzte“ oder „aktuelle“ kommen die neuesten Briefe zuerst." }),
        el("ul", { klasse: "nz-frage-beispiele" },
          ["Wie hoch war die Nachzahlung der Nebenkosten 2025?", "Was kostet der Mobilfunkvertrag im Monat?", "Welche Belege fehlen noch für die Steuer?"]
            .map(b => el("li", null, el("button", { type: "button", daten: { beispiel: b }, text: b })))),
        el("p", { klasse: "hinweis", text: "ⓘ Die Antwort stützt sich nur auf die gefundenen Quellen [Q1] … – ein Klick darauf öffnet sie." }));
      return;
    }
    if (!t || t.typ === "graph") {
      RECHTS.append(el("h2", { text: "Verweise" }),
        el("p", { klasse: "hinweis", text: "ⓘ Öffne eine Notiz oder ein Dokument – hier stehen dann alle Stellen, die darauf verweisen, die Links und die Gliederung." }));
      return;
    }
    const v = t.verweise || { rueckverweise: [] };
    const rv = v.rueckverweise || [];
    RECHTS.append(el("h2", { text: `Rückverweise (${rv.length})` }));
    if (!rv.length) {
      RECHTS.append(el("p", { klasse: "hinweis", text: t.typ === "dok" ? "ⓘ Noch keine Notiz verweist auf dieses Dokument."
        : "ⓘ Noch keine andere Notiz verweist hierher. Verlinke sie mit [[" + t.titel + "]]." }));
    } else {
      RECHTS.append(el("ul", null, rv.map(r => el("li", null, el("button", { type: "button", daten: { oeffne: "notiz", ziel: r.pfad } },
        el("span", { text: r.name }), r.zeilen && r.zeilen.length ? el("span", { klasse: "nz-kontext", text: r.zeilen.map(klartext).join(" … ") }) : null)))));
    }
    if (t.typ !== "notiz") return;
    const aus = v.ausgehend || [];
    RECHTS.append(el("h2", { text: `Ausgehende Links (${aus.length})` }));
    if (!aus.length) RECHTS.append(el("p", { klasse: "hinweis", text: "ⓘ Diese Notiz verlinkt noch nichts." }));
    else {
      RECHTS.append(el("ul", null, aus.map(a => {
        const daten = a.typ === "n" ? { oeffne: "notiz", ziel: a.pfad } : a.typ === "d" ? { oeffne: "dok", ziel: String(a.id) }
          : a.typ === "a" ? { oeffne: "datei", ziel: a.pfad } : { fehlt: a.roh };
        return el("li", null, el("button", { type: "button", klasse: a.typ === "fehlt" ? "fehlt" : null, daten,
          title: a.typ === "fehlt" ? "Gibt es noch nicht – anklicken legt die Notiz an" : null },
          el("span", { text: (a.typ === "d" ? "📄 " : a.typ === "fehlt" ? "○ " : "") + a.name })));
      })));
    }
    if (v.tags && v.tags.length) {
      RECHTS.append(el("h2", { text: "Tags" }), el("div", { klasse: "chips" },
        v.tags.map(tag => el("a", { href: "#", klasse: "nz-tag", daten: { tag }, text: "#" + tag }))));
    }
    const kopf = gliederung(t.text);
    if (kopf.length) {
      RECHTS.append(el("h2", { text: "Gliederung" }), el("ul", null, kopf.map(k => el("li", { klasse: "nz-ebene-" + k.ebene },
        el("button", { type: "button", daten: { springe: k.text }, text: k.text })))));
    }
  }
  RECHTS.addEventListener("click", e => {
    const o = e.target.closest("[data-oeffne]");
    if (o) { oeffnen(o.dataset.oeffne, o.dataset.oeffne === "dok" ? Number(o.dataset.ziel) : o.dataset.ziel, { neuerTab: e.metaKey || e.ctrlKey }); return; }
    const f = e.target.closest("[data-fehlt]");
    if (f) { linkFolgen(f.dataset.fehlt, "", false); return; }
    const s = e.target.closest("[data-springe]");
    if (s) { const t = aktiverTab(); if (t) springe(t, s.dataset.springe); if (istSchmal()) bereich("mitte"); return; }
    const tag = e.target.closest(".nz-tag");
    if (tag) { e.preventDefault(); sucheNach("#" + tag.dataset.tag); }
  });

  // ── Klicks in der Mitte ──────────────────────────────────────────────
  async function linkFolgen(zielRoh, abschnitt, neuerTab) {
    if (!zielRoh) { const t = aktiverTab(); if (t && abschnitt) springe(t, abschnitt); return; }
    const z = aufloesen(zielRoh);
    if (z && z.typ === "n") return oeffnen("notiz", z.pfad, { neuerTab, abschnitt });
    // Ein Dokument öffnet immer im Tab daneben: die Notiz bleibt offen (Praxistest 30.11.: sonst ersetzte der Brief die Notiz)
    if (z && z.typ === "d") return oeffnen("dok", z.id, { neuerTab: true });
    if (z && z.typ === "a") return oeffnen("datei", z.pfad, { neuerTab });
    const teilePfad = zielRoh.replace(/\.md$/i, "").split("/").map(x => x.trim()).filter(Boolean);
    const name = teilePfad.pop() || zielRoh;
    let ordner = teilePfad.join("/");
    if (ordner && !alleOrdner(S.baum || { ordner: [] }).includes(ordner)) ordner = "";
    const j = await neueNotiz(ordner, name);
    if (j) meldung(`Neue Notiz „${j.name}“ angelegt.`);
  }
  ANSICHT.addEventListener("click", e => {
    const a = e.target.closest("a.nz-link");
    if (a) { e.preventDefault(); linkFolgen(a.dataset.ziel, a.dataset.abschnitt, e.metaKey || e.ctrlKey); return; }
    const tag = e.target.closest("a.nz-tag");
    if (tag) { e.preventDefault(); sucheNach("#" + tag.dataset.tag); return; }
    const kasten = e.target.closest('input[type="checkbox"][data-zeile]');
    if (kasten && kasten.dataset.zeile !== "") { aufgabeUmschalten(Number(kasten.dataset.zeile), kasten.checked); return; }
    const m = e.target.closest("[data-modus]");
    if (m) { modusSetzen(aktiverTab(), m.dataset.modus); return; }
    const o = e.target.closest("[data-oeffne]");
    if (o) oeffnen(o.dataset.oeffne, o.dataset.ziel, { neuerTab: e.metaKey || e.ctrlKey });
  });
  ANSICHT.addEventListener("auxclick", e => {
    const a = e.target.closest("a.nz-link");
    if (a && e.button === 1) { e.preventDefault(); linkFolgen(a.dataset.ziel, a.dataset.abschnitt, true); }
  });

  // ── Aktionen (Knöpfe mit data-aktion, überall auf der Seite) ─────────
  document.addEventListener("click", e => {
    const k = e.target.closest("[data-aktion]");
    if (!k || !NZ.parentNode.contains(k)) return;
    const t = aktiverTab();
    switch (k.dataset.aktion) {
      case "neu": neueNotiz(""); break;
      case "ordner": neuerOrdner(""); break;
      case "schnell": schnellOeffnen(); break;
      case "graph": oeffnen("graph", "graph", { neuerTab: true }); break;
      case "fragen": oeffnen("frage", "frage", { neuerTab: true }); break;
      case "rechts": {
        const aus = !NZ.classList.contains("ohne-rechts");
        NZ.classList.toggle("ohne-rechts", aus); lokal.schreiben("rechts-aus", aus);
        if (istSchmal()) bereich("rechts");
        break;
      }
      case "notizmenue": {
        if (!t || t.typ !== "notiz") break;
        const r = k.getBoundingClientRect();
        menueZeigen([
          { text: "Umbenennen", tun: () => { const f = $(".nz-titel", ANSICHT); if (f) { f.focus(); f.select(); } } },
          { text: "Verschieben …", tun: () => verschiebenFragen(t.ziel) },
          { text: "Link kopieren", tun: () => kopieren(`[[${linkZiel(t.ziel)}]]`) },
          { text: "Im Graph zeigen", tun: () => oeffnen("graph", "graph", { neuerTab: true }) }, "-",
          { text: "Löschen …", gefahr: true, tun: () => loeschen(t.ziel, false) }], r.right - 200, r.bottom + 4, k);
        break;
      }
      case "notiz-zu-dok": if (t && t.dok) notizZuDok(t.dok); break;
      case "dok-link": if (t && t.dok) kopieren(dokLink(t.dok)); break;
      case "anhang-link": if (t) kopieren(`![[${anhangZiel(t.ziel)}]]`); break;
      case "konflikt-laden": if (t) neuLaden(t).catch(err => meldung(err.message)); break;
      case "konflikt-behalten": if (t) { t.konflikt = false; const l = $(".nz-konflikt", ANSICHT); if (l) l.remove(); speichern(t, { erzwingen: true }); } break;
      default: break;
    }
  });

  // ── Menü und Auswahl-Dialog ──────────────────────────────────────────
  let menueVon = null;
  function menueZeigen(eintraege, x, y, von) {
    MENUE.textContent = "";
    for (const m of eintraege) {
      if (m === "-") { MENUE.append(el("hr")); continue; }
      MENUE.append(el("button", { type: "button", role: "menuitem", klasse: m.gefahr ? "gefahr" : null, text: m.text,
        onclick: () => { menueZu(); m.tun(); } }));
    }
    menueVon = von || null;
    MENUE.hidden = false;
    const r = MENUE.getBoundingClientRect();
    MENUE.style.left = Math.max(6, Math.min(x, window.innerWidth - r.width - 6)) + "px";
    MENUE.style.top = Math.max(6, Math.min(y, window.innerHeight - r.height - 6)) + "px";
    const erster = MENUE.querySelector("button");
    if (erster) erster.focus();
  }
  function menueZu() {
    if (MENUE.hidden) return;
    MENUE.hidden = true; MENUE.textContent = "";
    if (menueVon && document.body.contains(menueVon)) menueVon.focus({ preventScroll: true });
    menueVon = null;
  }
  MENUE.addEventListener("keydown", e => {
    const alle = Array.from(MENUE.querySelectorAll("button")), i = alle.indexOf(document.activeElement);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); const n = alle[(i + (e.key === "ArrowDown" ? 1 : -1) + alle.length) % alle.length]; if (n) n.focus(); }
    else if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); menueZu(); }
  });
  document.addEventListener("pointerdown", e => {
    if (!MENUE.hidden && !MENUE.contains(e.target)) menueZu();
    if (V && !VORSCHLAG.contains(e.target) && e.target !== V.ta) vorschlagZu();
  });
  window.addEventListener("resize", () => { menueZu(); vorschlagZu(); hoeheSetzen(); const ta = $(".nz-editor", ANSICHT); if (ta && ta.wachsen) ta.wachsen(); });

  function auswahlDialog(titel, eintraege, nehmen, opt) {
    opt = opt || {};
    DIALOG.textContent = "";
    const feld = el("input", { type: "text", placeholder: titel, "aria-label": titel, autocomplete: "off", spellcheck: "false" });
    const liste = el("ul", { role: "listbox", "aria-label": titel });
    DIALOG.append(feld, liste, el("p", { klasse: "hinweis", text: opt.hinweis || "↑↓ wählen · Enter übernehmen · Esc schließen" }));
    let aktuell = [], wahl = 0;
    const filtern = () => {
      const q = fold(feld.value.trim());
      aktuell = opt.suche ? opt.suche(feld.value) : eintraege.filter(x => !q || unscharf(fold(x.name), q));
      wahl = 0; zeigen();
    };
    const zeigen = () => {
      liste.textContent = "";
      aktuell.forEach((x, i) => liste.append(el("li", null, el("button", { type: "button", role: "option", "aria-selected": String(i === wahl), daten: { i: String(i) } },
        el("span", { text: x.name }), x.info ? el("span", { klasse: "nz-v-info", text: x.info }) : null))));
      if (!aktuell.length) liste.append(el("li", { klasse: "nz-leer-hinweis", text: "Nichts gefunden." }));
      const s = liste.querySelector('[aria-selected="true"]');
      if (s) s.scrollIntoView({ block: "nearest" });
    };
    const fertig = (i, neuerTab) => { const x = aktuell[i]; if (!x) return; DIALOG.close(); nehmen(x.wert !== undefined ? x.wert : x, neuerTab); };
    feld.addEventListener("input", filtern);
    feld.addEventListener("keydown", e => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); if (aktuell.length) { wahl = (wahl + (e.key === "ArrowDown" ? 1 : -1) + aktuell.length) % aktuell.length; zeigen(); } }
      else if (e.key === "Enter") { e.preventDefault(); fertig(wahl, e.metaKey || e.ctrlKey); }
    });
    liste.addEventListener("click", e => { const b = e.target.closest("[data-i]"); if (b) fertig(Number(b.dataset.i), e.metaKey || e.ctrlKey); });
    filtern();
    DIALOG.showModal();
    feld.focus();
  }
  DIALOG.addEventListener("click", e => { if (e.target === DIALOG) DIALOG.close(); });
  function schnellOeffnen() {
    auswahlDialog("Notiz oder Dokument öffnen …", [], (x, neuerTab) => {
      if (x.typ === "n") oeffnen("notiz", x.pfad, { neuerTab });
      else if (x.typ === "d") oeffnen("dok", x.id, { neuerTab });
      else if (x.typ === "a") oeffnen("datei", x.pfad, { neuerTab });
      else if (x.typ === "neu") neueNotiz("", x.neuName);
    }, {
      hinweis: "↑↓ wählen · Enter öffnen · ⌘Enter in neuem Tab · Esc schließen",
      suche: q => {
        if (!q.trim()) {
          return S.namen.notizen.slice().sort((a, b) => b.geaendert - a.geaendert).slice(0, 15)
            .map(n => ({ typ: "n", pfad: n.pfad, name: basis(n.pfad), info: ordnerVon(n.pfad) || "zuletzt bearbeitet" }));
        }
        const aus = treffer(q, true, true, true).slice(0, 30).map(x => Object.assign({}, x, { name: (x.typ === "d" ? "📄 " : x.typ === "a" ? "🖼 " : "") + x.name }));
        if (!S.namen.notizen.some(n => fold(basis(n.pfad)) === fold(q.trim()))) {
          aus.push({ typ: "neu", neuName: q.trim(), name: `＋ Neue Notiz „${q.trim()}“`, info: "anlegen" });
        }
        return aus;
      },
    });
  }

  // ── Suche (linke Spalte) ─────────────────────────────────────────────
  function reiter(name) {
    NZ.querySelectorAll("[data-reiter]").forEach(b => b.setAttribute("aria-selected", String(b.dataset.reiter === name)));
    BAUM.hidden = name !== "dateien";
    $("#nz-suche").hidden = name !== "suche";
  }
  NZ.querySelectorAll("[data-reiter]").forEach(b => b.addEventListener("click", () => {
    reiter(b.dataset.reiter);
    if (b.dataset.reiter === "suche") SUCHFELD.focus();
  }));
  function ausschnitt(text) {
    const s = el("span", { klasse: "nz-treffer-text" });
    String(text || "").split("\u0001").forEach((stueck, i) => {
      const [treff, rest] = i === 0 ? ["", stueck] : stueck.split("\u0002");
      if (treff) s.append(el("mark", { text: treff }));
      if (rest !== undefined) s.append(rest);
    });
    return s;
  }
  let suchUhr = 0, suchNr = 0;
  SUCHFELD.addEventListener("input", () => { clearTimeout(suchUhr); suchUhr = setTimeout(() => suchen(SUCHFELD.value), 250); });
  async function suchen(q) {
    const nr = ++suchNr;
    if (!q.trim()) { TREFFER.textContent = ""; return; }
    let j;
    try { j = await api("/api/notizen/suche?q=" + enc(q)); } catch (e) { TREFFER.textContent = e.message; return; }
    if (nr !== suchNr) return;
    TREFFER.textContent = "";
    TREFFER.append(el("div", { klasse: "nz-treffer-kopf", text: `Notizen (${j.notizen.length})` }));
    if (!j.notizen.length) TREFFER.append(el("p", { klasse: "nz-leer-hinweis", text: "Keine Notiz gefunden." }));
    else TREFFER.append(el("ul", { klasse: "nz-treffer-liste" }, j.notizen.map(n => el("li", null,
      el("button", { type: "button", daten: { oeffne: "notiz", ziel: n.pfad } }, el("span", { klasse: "nz-treffer-name", text: n.name }), ausschnitt(klartext(n.ausschnitt)))))));
    if (!q.trim().startsWith("#")) {
      TREFFER.append(el("div", { klasse: "nz-treffer-kopf", text: `Dokumente der Ablage (${j.dokumente.length})` }));
      if (!j.dokumente.length) TREFFER.append(el("p", { klasse: "nz-leer-hinweis", text: "Kein Dokument gefunden." }));
      else TREFFER.append(el("ul", { klasse: "nz-treffer-liste" }, j.dokumente.map(d => el("li", null,
        el("button", { type: "button", daten: { oeffne: "dok", ziel: String(d.id) } }, el("span", { klasse: "nz-treffer-name", text: "📄 " + d.titel }),
          el("span", { klasse: "nz-treffer-text", text: `${datumDe(d.datum)} · ${d.absender} · ${d.art}` }))))));
    }
  }
  TREFFER.addEventListener("click", e => {
    const o = e.target.closest("[data-oeffne]");
    if (o) oeffnen(o.dataset.oeffne, o.dataset.oeffne === "dok" ? Number(o.dataset.ziel) : o.dataset.ziel, { neuerTab: e.metaKey || e.ctrlKey });
  });
  function sucheNach(q) {
    reiter("suche");
    SUCHFELD.value = q;
    suchen(q);
    if (istSchmal()) bereich("links");
  }

  // ── Graph: jede Datei ein Punkt, Links als Linien ────────────────────
  let G = null;
  const graphLage = new Map();
  function graphZeigen(t) {
    // Alle Dokumente der Ablage gehören von Anfang an in den Graph (Betreiber 22.11.)
    const opt = Object.assign({ alle: true, fehlende: true }, lokal.lesen("graph-v2", {}));
    const leinwand = el("canvas", { role: "img", "aria-label": "Graph der Notizen und Dokumente. Ein Punkt öffnet beim Anklicken die Datei." });
    const info = el("div", { klasse: "nz-graph-info", "aria-live": "polite" });
    const suche = el("input", { type: "search", placeholder: "Im Graph suchen …", "aria-label": "Im Graph suchen" });
    const offen = lokal.lesen("graph-steuer", false);
    const steuer = el("details", { klasse: "nz-graph-steuer", open: offen ? true : null },
      el("summary", { text: "Ansicht" }),
      suche,
      el("label", null, el("input", { type: "checkbox", daten: { g: "alle" }, checked: opt.alle }), "Alle Dokumente der Ablage (nach Absender)"),
      el("label", null, el("input", { type: "checkbox", daten: { g: "fehlende" }, checked: opt.fehlende }), "Noch nicht angelegte Notizen"),
      el("div", { klasse: "nz-legende" }, el("span", { klasse: "l-notiz", text: "Notiz" }), el("span", { klasse: "l-dok", text: "Dokument" }),
        el("span", { klasse: "l-absender", text: "Absender" }), el("span", { klasse: "l-fehlt", text: "fehlt noch" })),
      el("div", { klasse: "aktionen" },
        el("button", { type: "button", klasse: "knopf zweit", daten: { g: "einpassen" }, text: "Einpassen" }),
        el("button", { type: "button", klasse: "knopf zweit", daten: { g: "neu" }, text: "Neu anordnen" })),
      el("p", { klasse: "hinweis", text: "ⓘ Klick öffnet die Datei. Ziehen verschiebt, Mausrad oder zwei Finger zoomen. Mehr Links = größerer Punkt." }));
    ANSICHT.append(el("div", { klasse: "nz-graph" }, leinwand, steuer, info));
    rechtsZeigen(t);
    G = graphBauen(leinwand, info, opt, () => (steuer.open && leinwand.clientWidth - steuer.offsetWidth > 320 ? steuer.offsetWidth + 20 : 0));
    const dieser = G;
    // Neue Dokumente und Notizen kommen von selbst dazu, solange der Graph offen ist
    const uhr = setInterval(() => { if (G !== dieser) { clearInterval(uhr); return; } if (!document.hidden) G.laden(true); }, 30000);
    steuer.addEventListener("toggle", () => lokal.schreiben("graph-steuer", steuer.open));
    steuer.addEventListener("change", e => {
      const k = e.target.dataset.g;
      if (!k) return;
      opt[k] = e.target.checked; lokal.schreiben("graph-v2", opt); G.laden();
    });
    steuer.addEventListener("click", e => {
      const k = e.target.closest("[data-g]");
      if (!k || k.tagName !== "BUTTON") return;
      if (k.dataset.g === "einpassen") G.einpassen();
      if (k.dataset.g === "neu") G.neuAnordnen();
    });
    suche.addEventListener("input", () => G.suchen(suche.value));
    G.laden();
  }
  function graphStoppen() { if (G) { G.stopp(); G = null; } }
  function farbenLesen() {
    const css = getComputedStyle(NZ), v = n => css.getPropertyValue(n).trim();
    return { notiz: v("--akzent") || "#17694d", dok: "#5b8def", absender: v("--achtung") || "#9a5b00", fehlt: v("--leise") || "#888",
      leise: v("--leise") || "#888", text: v("--text") || "#222", grund: v("--grund") || "#fff" };
  }
  function quadBauen(K) {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const k of K) { if (k.x < x0) x0 = k.x; if (k.y < y0) y0 = k.y; if (k.x > x1) x1 = k.x; if (k.y > y1) y1 = k.y; }
    const wurzel = { x0, y0, w: Math.max(x1 - x0, y1 - y0) + 1, m: 0, cx: 0, cy: 0, k: null, kinder: null, extra: null };
    const rein = (q, k, tiefe) => {
      if (!q.kinder && !q.k && !q.extra) { q.k = k; return; }
      if (!q.kinder) {
        if (tiefe > 24) { (q.extra = q.extra || []).push(k); return; }
        const alt = q.k; q.k = null; q.kinder = [null, null, null, null];
        if (alt) kind(q, alt, tiefe);
      }
      kind(q, k, tiefe);
    };
    const kind = (q, k, tiefe) => {
      const h = q.w / 2, i = (k.x >= q.x0 + h ? 1 : 0) + (k.y >= q.y0 + h ? 2 : 0);
      if (!q.kinder[i]) q.kinder[i] = { x0: q.x0 + (i & 1 ? h : 0), y0: q.y0 + (i & 2 ? h : 0), w: h, m: 0, cx: 0, cy: 0, k: null, kinder: null, extra: null };
      rein(q.kinder[i], k, tiefe + 1);
    };
    const summe = q => {
      let m = 0, cx = 0, cy = 0;
      if (q.k) { m++; cx += q.k.x; cy += q.k.y; }
      if (q.extra) for (const k of q.extra) { m++; cx += k.x; cy += k.y; }
      if (q.kinder) for (const c of q.kinder) if (c) { summe(c); m += c.m; cx += c.cx * c.m; cy += c.cy * c.m; }
      q.m = m; q.cx = m ? cx / m : 0; q.cy = m ? cy / m : 0;
    };
    for (const k of K) rein(wurzel, k, 0);
    summe(wurzel);
    return wurzel;
  }
  function abstossen(q, k, staerke) {
    if (!q || !q.m) return;
    const dx = q.cx - k.x, dy = q.cy - k.y;
    let d2 = dx * dx + dy * dy;
    if (q.kinder && q.w * q.w < 0.64 * d2) {        // weit weg: ganze Gruppe als ein Punkt (Barnes-Hut)
      const f = staerke * q.m / Math.max(d2, 1);
      k.vx += dx * f; k.vy += dy * f;
      return;
    }
    if (q.kinder) for (const c of q.kinder) abstossen(c, k, staerke);
    const einzeln = q.k ? [q.k] : [];
    if (q.extra) einzeln.push(...q.extra);
    for (const o of einzeln) {
      if (o === k) continue;
      let ex = o.x - k.x, ey = o.y - k.y, e2 = ex * ex + ey * ey;
      if (e2 < 0.01) { ex = Math.random() - 0.5; ey = Math.random() - 0.5; e2 = ex * ex + ey * ey; }
      const f = staerke / Math.max(e2, 1);
      k.vx += ex * f; k.vy += ey * f;
    }
  }
  function graphBauen(canvas, info, opt, rechtsFrei) {
    const g = canvas.getContext("2d");
    let K = [], L = [], nachbarn = new Map(), ansicht = { x: 0, y: 0, s: 1 }, alpha = 0, raf = 0, aus = false;
    let ueber = null, suchtext = "", breite = 1, hoehe = 1, dpr = 1, selbstBewegt = false, einpassenNoch = true;
    const farben = farbenLesen(), zeiger = new Map();
    let zug = null;
    function groesse() {
      const r = canvas.getBoundingClientRect();
      dpr = window.devicePixelRatio || 1; breite = Math.max(1, r.width); hoehe = Math.max(1, r.height);
      canvas.width = Math.round(breite * dpr); canvas.height = Math.round(hoehe * dpr);
    }
    const beobachter = new ResizeObserver(() => { groesse(); zeichnen(); });
    beobachter.observe(canvas);
    groesse();
    const radius = k => k.typ === "notiz" ? 4.5 + Math.sqrt(k.grad) * 1.8 : k.typ === "absender" ? 4 + Math.sqrt(k.grad) * 1.3
      : k.typ === "dok" ? 3.8 + Math.sqrt(k.grad) : 3.8;
    let signatur = "";
    async function laden(still) {
      if (!still) info.textContent = "Lädt …";
      let j;
      try { j = await api(`/api/notizen/graph?alle=${opt.alle ? 1 : 0}&fehlende=${opt.fehlende ? 1 : 0}`); }
      catch (e) { if (!still) info.textContent = e.message; return; }
      if (aus) return;
      const neu = j.knoten.map(k => k.id + "\u0001" + k.name).join("\u0002") + "\u0003" + j.kanten.map(k => k.join("\u0001")).join("\u0002");
      if (still && neu === signatur) return;            // nichts Neues – Bild bleibt ruhig stehen
      signatur = neu;
      ueber = null;
      const jetzt = new Map(K.map(k => [k.id, k]));
      const idx = new Map();
      let bekannt = 0;
      K = j.knoten.map((k, i) => {
        idx.set(k.id, i);
        const alt = jetzt.get(k.id) || graphLage.get(k.id);
        if (alt) bekannt++;
        return Object.assign({}, k, { x: alt ? alt.x : NaN, y: alt ? alt.y : NaN, vx: 0, vy: 0, grad: 0 });
      });
      L = [];
      for (const [a, b] of j.kanten) {
        const s = K[idx.get(a)], t = K[idx.get(b)];
        if (!s || !t) continue;
        L.push({ s, t }); s.grad++; t.grad++;
      }
      nachbarn = new Map(K.map(k => [k, new Set()]));
      for (const l of L) { nachbarn.get(l.s).add(l.t); nachbarn.get(l.t).add(l.s); }
      let n = 0;
      for (const k of K) {
        if (!Number.isNaN(k.x)) continue;
        const nb = Array.from(nachbarn.get(k)).find(x => !Number.isNaN(x.x));
        const r = 12 * Math.sqrt(n + 0.5), w = n * Math.PI * (3 - Math.sqrt(5));
        k.x = (nb ? nb.x : 0) + r * Math.cos(w) * (nb ? 0.2 : 1); k.y = (nb ? nb.y : 0) + r * Math.sin(w) * (nb ? 0.2 : 1);
        n++;
      }
      const nN = K.filter(k => k.typ === "notiz").length, nD = K.filter(k => k.typ === "dok").length;
      info.textContent = K.length ? `${nN} ${nN === 1 ? "Notiz" : "Notizen"} · ${nD} ${nD === 1 ? "Dokument" : "Dokumente"} · ${L.length} ${L.length === 1 ? "Verbindung" : "Verbindungen"}`
        : "Noch nichts zu zeigen – lege Notizen an und verlinke sie mit [[…]].";
      einpassenNoch = !selbstBewegt;
      starten(bekannt > K.length * 0.8 ? 0.3 : 1);
    }
    function schritt() {
      if (!K.length) { alpha = 0; return; }
      const q = quadBauen(K), st = -130 * alpha;
      for (const k of K) abstossen(q, k, st);
      for (const l of L) {
        const s = l.s, t = l.t;
        let dx = t.x + t.vx - s.x - s.vx, dy = t.y + t.vy - s.y - s.vy;
        const d = Math.sqrt(dx * dx + dy * dy) || 1;
        const soll = s.typ === "absender" || t.typ === "absender" ? 28 : 60;
        const f = (d - soll) / d * alpha * 0.7 / Math.min(s.grad, t.grad);
        dx *= f; dy *= f;
        const b = s.grad / (s.grad + t.grad);
        t.vx -= dx * b; t.vy -= dy * b; s.vx += dx * (1 - b); s.vy += dy * (1 - b);
      }
      for (const k of K) {
        k.vx -= k.x * 0.03 * alpha; k.vy -= k.y * 0.03 * alpha;
        if (k.fest) { k.x = k.fx; k.y = k.fy; k.vx = k.vy = 0; continue; }
        k.vx *= 0.6; k.vy *= 0.6; k.x += k.vx; k.y += k.vy;
      }
      alpha += (0 - alpha) * 0.0228;
    }
    function starten(a) { alpha = Math.max(alpha, a); if (!raf) raf = requestAnimationFrame(lauf); }
    function lauf() {
      raf = 0;
      if (aus) return;
      const t0 = performance.now();
      do { schritt(); } while (alpha > 0.003 && performance.now() - t0 < 10);
      if (einpassenNoch && !selbstBewegt && alpha < 0.3) einpassen();     // Kamera folgt beim Anordnen
      if (alpha <= 0.003) einpassenNoch = false;
      zeichnen();
      if (alpha > 0.003 || (zug && zug.art === "punkt")) raf = requestAnimationFrame(lauf);
    }
    function welt(px, py) { return { x: (px - breite / 2 - ansicht.x) / ansicht.s, y: (py - hoehe / 2 - ansicht.y) / ansicht.s }; }
    function finde(px, py) {
      const w = welt(px, py);
      let best = null, bd = Infinity;
      for (const k of K) {
        const r = radius(k) + 5 / ansicht.s, dx = k.x - w.x, dy = k.y - w.y, d = dx * dx + dy * dy;
        if (d < r * r && d < bd) { best = k; bd = d; }
      }
      return best;
    }
    function zeichnen() {
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, breite, hoehe);
      if (!K.length) return;
      g.translate(breite / 2 + ansicht.x, hoehe / 2 + ansicht.y);
      g.scale(ansicht.s, ansicht.s);
      const fokus = ueber, nb = fokus ? nachbarn.get(fokus) : null, q = fold(suchtext.trim());
      const passt = k => !q || fold(k.name).indexOf(q) >= 0;
      // Gezeichnet wird gebündelt (je Farbe ein Pfad) – hält auch 1.000 Punkte flüssig.
      const linien = (liste, alpha, farbe) => {
        if (!liste.length) return;
        g.globalAlpha = alpha; g.strokeStyle = farbe; g.beginPath();
        for (const l of liste) { g.moveTo(l.s.x, l.s.y); g.lineTo(l.t.x, l.t.y); }
        g.stroke();
      };
      g.lineWidth = 1 / ansicht.s;
      if (fokus) {
        linien(L.filter(l => l.s !== fokus && l.t !== fokus), 0.06, farben.leise);
        linien(L.filter(l => l.s === fokus || l.t === fokus), 0.9, farben.notiz);
      } else linien(L, q ? 0.1 : 0.3, farben.leise);
      const offen = new Set(S.tabs.map(t => t.typ === "notiz" ? "n:" + t.ziel : t.typ === "dok" ? "d:" + t.ziel : ""));
      const eimer = new Map(), ringe = [];
      for (const k of K) {
        const sichtbar = (!fokus || k === fokus || nb.has(k)) && passt(k);
        const schluessel = k.typ + "|" + (sichtbar ? 1 : 0.15);
        if (!eimer.has(schluessel)) eimer.set(schluessel, []);
        eimer.get(schluessel).push(k);
        if (offen.has(k.id) || (q && passt(k))) ringe.push(k);
      }
      for (const [schluessel, liste] of eimer) {
        const [typ, alpha] = schluessel.split("|");
        g.globalAlpha = Number(alpha); g.beginPath();
        for (const k of liste) { const r = radius(k); g.moveTo(k.x + r, k.y); g.arc(k.x, k.y, r, 0, Math.PI * 2); }
        if (typ === "fehlt") { g.lineWidth = 1.3 / ansicht.s; g.strokeStyle = farben.leise; g.stroke(); g.lineWidth = 1 / ansicht.s; }
        else { g.fillStyle = farben[typ] || farben.leise; g.fill(); }
      }
      if (ringe.length) {
        g.globalAlpha = 1; g.lineWidth = 1.5 / ansicht.s; g.strokeStyle = farben.text; g.beginPath();
        for (const k of ringe) { const r = radius(k) + 3 / ansicht.s; g.moveTo(k.x + r, k.y); g.arc(k.x, k.y, r, 0, Math.PI * 2); }
        g.stroke(); g.lineWidth = 1 / ansicht.s;
      }
      const schrift = 12 / ansicht.s, grundAlpha = Math.max(0, Math.min(1, (ansicht.s - 0.55) / 0.4));
      g.font = `${schrift}px system-ui, -apple-system, "Segoe UI", sans-serif`;
      g.textAlign = "center"; g.textBaseline = "top";
      g.lineJoin = "round";
      for (const k of K) {
        const wichtig = k === fokus || (nb && nb.has(k)) || (q && passt(k)) || k.grad >= 8;
        let a = wichtig ? 1 : grundAlpha;
        if (fokus && !wichtig) a = 0;
        if (q && !passt(k)) a = 0;
        if (a <= 0.02) continue;
        g.globalAlpha = a;
        const text = k.name.length > 40 ? k.name.slice(0, 38) + "…" : k.name, y = k.y + radius(k) + 3 / ansicht.s;
        g.lineWidth = 3 / ansicht.s; g.strokeStyle = farben.grund; g.strokeText(text, k.x, y);
        g.fillStyle = farben.text; g.fillText(text, k.x, y);
      }
      g.globalAlpha = 1;
    }
    function einpassen() {
      if (!K.length) return;
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (const k of K) { x0 = Math.min(x0, k.x); y0 = Math.min(y0, k.y); x1 = Math.max(x1, k.x); y1 = Math.max(y1, k.y); }
      const frei = rechtsFrei ? rechtsFrei() : 0, nutzbar = Math.max(200, breite - frei);
      const s = Math.min(2, Math.max(0.05, Math.min(nutzbar / (x1 - x0 + 120), hoehe / (y1 - y0 + 120))));
      ansicht = { s, x: -((x0 + x1) / 2) * s - frei / 2, y: -((y0 + y1) / 2) * s };
      zeichnen();
    }
    function zoomen(px, py, faktor) {
      const w = welt(px, py), s = Math.max(0.05, Math.min(6, ansicht.s * faktor));
      ansicht = { s, x: px - breite / 2 - w.x * s, y: py - hoehe / 2 - w.y * s };
      selbstBewegt = true; einpassenNoch = false;
      zeichnen();
    }
    function punktOeffnen(k) {
      if (k.typ === "notiz") oeffnen("notiz", k.pfad, { neuerTab: true });
      else if (k.typ === "dok") oeffnen("dok", k.dok, { neuerTab: true });
      else if (k.typ === "fehlt") linkFolgen(k.name, "", true);
    }
    const pos = e => { const r = canvas.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
    canvas.addEventListener("pointerdown", e => {
      canvas.setPointerCapture(e.pointerId);
      const p = pos(e);
      zeiger.set(e.pointerId, p);
      if (zeiger.size === 2) {
        const [a, b] = Array.from(zeiger.values());
        if (zug && zug.art === "punkt") zug.k.fest = false;
        zug = { art: "kneifen", d0: Math.hypot(a.x - b.x, a.y - b.y) || 1, s0: ansicht.s };
        return;
      }
      const k = finde(p.x, p.y);
      zug = k ? { art: "punkt", k, x0: p.x, y0: p.y, bewegt: false } : { art: "flaeche", x0: p.x, y0: p.y, ax: ansicht.x, ay: ansicht.y, bewegt: false };
      if (k) { k.fest = true; k.fx = k.x; k.fy = k.y; }
      canvas.classList.add("zieht");
    });
    canvas.addEventListener("pointermove", e => {
      const p = pos(e);
      if (zeiger.has(e.pointerId)) zeiger.set(e.pointerId, p);
      if (zug && zug.art === "kneifen" && zeiger.size === 2) {
        const [a, b] = Array.from(zeiger.values());
        const d = Math.hypot(a.x - b.x, a.y - b.y);
        zoomen((a.x + b.x) / 2, (a.y + b.y) / 2, (zug.s0 * d / zug.d0) / ansicht.s);
        return;
      }
      if (zug) {
        const dx = p.x - zug.x0, dy = p.y - zug.y0;
        if (Math.hypot(dx, dy) > 4) zug.bewegt = true;
        if (!zug.bewegt) return;
        if (zug.art === "punkt") { const w = welt(p.x, p.y); zug.k.fx = w.x; zug.k.fy = w.y; starten(0.25); }
        else { ansicht.x = zug.ax + dx; ansicht.y = zug.ay + dy; selbstBewegt = true; einpassenNoch = false; zeichnen(); }
        return;
      }
      const k = finde(p.x, p.y);
      if (k !== ueber) {
        ueber = k;
        canvas.classList.toggle("ueber", !!k);
        canvas.title = k ? k.name + (k.typ === "dok" && k.datum ? ` · ${datumDe(k.datum)} · ${k.absender}` : "") : "";
        zeichnen();
      }
    });
    const loslassen = e => {
      zeiger.delete(e.pointerId);
      canvas.classList.remove("zieht");
      if (!zug) return;
      if (zug.art === "punkt") {
        zug.k.fest = false;
        if (!zug.bewegt && e.type === "pointerup") { const k = zug.k; zug = null; punktOeffnen(k); return; }
      }
      if (zug.art !== "kneifen" || zeiger.size === 0) zug = null;
    };
    canvas.addEventListener("pointerup", loslassen);
    canvas.addEventListener("pointercancel", loslassen);
    canvas.addEventListener("pointerleave", () => { if (!zug && ueber) { ueber = null; zeichnen(); } });
    canvas.addEventListener("wheel", e => { e.preventDefault(); const p = pos(e); zoomen(p.x, p.y, Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0015))); }, { passive: false });
    return {
      laden, einpassen,
      suchen(t) { suchtext = t; zeichnen(); },
      neuAnordnen() { for (const k of K) { graphLage.delete(k.id); k.x = (Math.random() - 0.5) * 400; k.y = (Math.random() - 0.5) * 400; } selbstBewegt = false; einpassenNoch = true; starten(1); },
      stopp() {
        aus = true;
        if (raf) cancelAnimationFrame(raf);
        beobachter.disconnect();
        for (const k of K) graphLage.set(k.id, { x: k.x, y: k.y });
      },
    };
  }

  // ── Tastatur, Bereiche, Höhe ─────────────────────────────────────────
  document.addEventListener("keydown", e => {
    const mod = e.metaKey || e.ctrlKey, taste = (e.key || "").toLowerCase();
    if (DIALOG.open && e.key !== "Escape") return;
    if (mod && !e.shiftKey && !e.altKey && taste === "s") {
      e.preventDefault();
      const t = aktiverTab();
      if (t && t.typ === "notiz") speichern(t);
    } else if (mod && !e.shiftKey && !e.altKey && taste === "o") { e.preventDefault(); schnellOeffnen(); }
    else if (mod && !e.shiftKey && !e.altKey && taste === "e") {
      const t = aktiverTab();
      if (t && t.typ === "notiz") { e.preventDefault(); modusSetzen(t, t.modus === "lesen" ? "bearbeiten" : "lesen"); }
    } else if (mod && e.shiftKey && taste === "f") { e.preventDefault(); reiter("suche"); if (istSchmal()) bereich("links"); SUCHFELD.focus(); SUCHFELD.select(); }
    else if (e.altKey && !mod && e.code === "KeyN") { e.preventDefault(); neueNotiz(""); }
    else if (e.key === "Escape") { menueZu(); }
  });
  function bereich(b) { NZ.dataset.bereich = b; }
  NZ.querySelectorAll(".nz-umschalter [data-bereich]").forEach(b => b.addEventListener("click", () => bereich(b.dataset.bereich)));
  function hoeheSetzen() {
    const leiste = document.querySelector(".leiste");
    const oben = istSchmal() && leiste ? leiste.getBoundingClientRect().height : 0;
    NZ.style.setProperty("--nz-hoehe", Math.max(320, window.innerHeight - oben) + "px");
  }
  function alleSpeichern(keepalive) { for (const t of S.tabs) if (t.dirty) speichern(t, { keepalive }); }
  window.addEventListener("beforeunload", e => {
    if (S.tabs.some(t => t.dirty)) { alleSpeichern(true); e.preventDefault(); e.returnValue = ""; }
  });
  document.addEventListener("visibilitychange", () => { if (document.hidden) alleSpeichern(true); });

  // Änderungen von außen (Finder, anderes Gerät) übernehmen
  setInterval(async () => {
    if (document.hidden) return;
    const t = aktiverTab();
    if (!t || t.typ !== "notiz" || !t.geladen || t.speichert) return;
    try {
      const j = await api("/api/notizen/notiz?nur_stand=1&pfad=" + enc(t.ziel));
      if (aktiverTab() !== t) return;
      if (j.stand === null) { if (!t.weg) { t.weg = true; statusZeigen(t); } }
      else if (j.stand !== t.stand && !t.dirty && !t.speichert) await neuLaden(t);
    } catch (e) { /* NAS kurz weg – nächster Versuch */ }
  }, 5000);
  setInterval(() => {
    if (document.hidden) return;
    Promise.all([baumLaden(), namenLaden()]).catch(() => {});
  }, 30000);

  // ── Start ────────────────────────────────────────────────────────────
  async function start() {
    hoeheSetzen();
    if (lokal.lesen("rechts-aus", false)) NZ.classList.add("ohne-rechts");
    try { await nachAenderung(); }
    catch (e) { BAUM.textContent = ""; BAUM.append(el("div", { klasse: "meldung fehler", text: e.message })); }
    const da = x => x.typ === "graph" || x.typ === "frage" || (x.typ === "notiz" && S.namen.notizen.some(n => n.pfad === x.ziel))
      || (x.typ === "datei" && S.namen.anhaenge.includes(x.ziel)) || (x.typ === "dok" && S.I && S.I.dokId[x.ziel]);
    S.tabs = (lokal.lesen("tabs", []) || []).filter(x => x && typeof x === "object" && da(x)).slice(0, 15).map(x => neuerTab(x.typ, x.ziel));
    S.aktiv = S.tabs.length ? Math.max(0, Math.min(Number(lokal.lesen("aktiv", 0)) || 0, S.tabs.length - 1)) : -1;
    if (location.hash === "#graph" && !S.tabs.some(t => t.typ === "graph")) { S.tabs.push(neuerTab("graph", "graph")); S.aktiv = S.tabs.length - 1; }
    if (location.hash === "#fragen") {
      if (!S.tabs.some(t => t.typ === "frage")) S.tabs.push(neuerTab("frage", "frage"));
      S.aktiv = S.tabs.findIndex(t => t.typ === "frage");
    }
    tabsMerken(); tabsZeigen(); ansichtZeigen();
    if (istSchmal() && !S.tabs.length) bereich("links");
  }
  start();
  // #fragen / #graph auch, wenn die Seite schon offen ist (Link aus einer Notiz, Lesezeichen)
  window.addEventListener("hashchange", () => {
    if (location.hash === "#fragen") oeffnen("frage", "frage", { neuerTab: true });
    else if (location.hash === "#graph") oeffnen("graph", "graph", { neuerTab: true });
  });
})();
