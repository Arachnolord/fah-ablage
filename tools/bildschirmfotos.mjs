// ============================================================================
// Erdacht und programmiert von Fabian Hammer.
// (c) 2026 Fabian Hammer - Alle Rechte vorbehalten. Geistiges Eigentum.
// ============================================================================
// Bildschirmfotos für docs/screenshots/ (README „So sieht es aus“) – und dabei eine Bedienprobe der Oberfläche.
//
//   node tools/bildschirmfotos.mjs              Fotos neu machen (nach jeder sichtbaren Änderung)
//   node tools/bildschirmfotos.mjs --nur-probe  nur bedienen und prüfen, keine Fotos schreiben
//
// Nie die echte Ablage: tools/demo_instanz.py baut eine Wegwerf-Instanz mit ERFUNDENEN Briefen an „Max Mustermann,
// Musterstadt“ und erfundenen Notizen, ohne Arbeiter und ohne KI, auf 127.0.0.1 und einem freien Port.
// Python: ABLAGE_PYTHON (Vorgabe ~/.cache/fah-ablage-venv/bin/python, venv mit app/requirements.txt).
// Browser: Chromium headless aus dem Playwright-Zwischenspeicher (sonst ABLAGE_CHROME), gedrosselt mit taskpolicy -b,
// immer mit --use-mock-keychain. Bedient wird über das DevTools-Protokoll (Node ≥ 22 hat WebSocket eingebaut).

import { spawn } from 'node:child_process';
import { existsSync, readdirSync } from 'node:fs';
import { mkdtemp, writeFile, rm } from 'node:fs/promises';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HIER = path.dirname(fileURLToPath(import.meta.url));
const ZIEL = path.join(HIER, '..', 'docs', 'screenshots');
const NUR_PROBE = process.argv.includes('--nur-probe');
const BREITE = 1440, HOEHE = 900, SKALA = 1;
const PYTHON = process.env.ABLAGE_PYTHON || path.join(os.homedir(), '.cache', 'fah-ablage-venv', 'bin', 'python');
const warte = ms => new Promise(r => setTimeout(r, ms));
let fehler = 0;
const pruefe = (ok, was) => { console.log((ok ? '  ✔ ' : '  ✖ ') + was); if (!ok) fehler++; };

const freierPort = () => new Promise((ok, nein) => {
  const s = net.createServer(); s.on('error', nein);
  s.listen(0, '127.0.0.1', () => { const { port } = s.address(); s.close(() => ok(port)); });
});

async function demoStarten(basis, port) {
  if (!existsSync(PYTHON)) throw new Error(`Kein Python mit den App-Paketen: ${PYTHON} (ABLAGE_PYTHON setzen)`);
  const kind = spawn('/usr/sbin/taskpolicy', ['-b', PYTHON, path.join(HIER, 'demo_instanz.py'), basis, String(port)],
    { stdio: ['ignore', 'pipe', 'pipe'] });
  let log = '';
  kind.stderr.on('data', d => { log += d; });
  await new Promise((ok, nein) => {
    const zeit = setTimeout(() => nein(new Error('Demo-Instanz meldet sich nicht\n' + log)), 60_000);
    kind.stdout.on('data', d => { if (String(d).includes('bereit')) { clearTimeout(zeit); ok(); } });
    kind.on('exit', c => nein(new Error('Demo-Instanz beendet: ' + c + '\n' + log)));
  });
  for (let i = 0; i < 50; i++) {                       // uvicorn lauscht kurz nach „bereit“
    try { if ((await fetch(`http://127.0.0.1:${port}/anmelden`)).ok) break; } catch { /* gleich */ }
    await warte(200);
  }
  return { ende: async () => { kind.kill('SIGTERM'); await new Promise(r => { kind.once('exit', r); setTimeout(r, 3000); }); }, log: () => log };
}

// ---------------------------------------------------------------------------------------------------------------
// Browser (Chromium headless über das DevTools-Protokoll)

function chromeFinden() {
  if (process.env.ABLAGE_CHROME) return { bin: process.env.ABLAGE_CHROME, args: ['--headless=new'] };
  const cache = path.join(os.homedir(), 'Library', 'Caches', 'ms-playwright');
  const ordner = existsSync(cache) ? readdirSync(cache).sort().reverse() : [];
  // Erst das volle Chromium (hat den PDF-Betrachter für die Dokumentansicht), sonst die Headless-Shell
  for (const d of ordner.filter(n => n.startsWith('chromium-'))) {
    const p = path.join(cache, d, 'chrome-mac-arm64', 'Google Chrome for Testing.app', 'Contents', 'MacOS', 'Google Chrome for Testing');
    if (existsSync(p)) return { bin: p, args: ['--headless=new'] };
  }
  for (const d of ordner.filter(n => n.startsWith('chromium_headless_shell-'))) {
    const p = path.join(cache, d, 'chrome-headless-shell-mac-arm64', 'chrome-headless-shell');
    if (existsSync(p)) return { bin: p, args: [] };
  }
  throw new Error('Kein Chromium gefunden – ABLAGE_CHROME=<Pfad zu einem Chrome> setzen');
}

async function browserStarten(profil) {
  const { bin, args } = chromeFinden();
  const kind = spawn('/usr/sbin/taskpolicy', ['-b', bin, ...args, '--use-mock-keychain', '--remote-debugging-port=0', `--user-data-dir=${profil}`,
    '--no-first-run', '--no-default-browser-check', '--hide-scrollbars', '--mute-audio', '--disable-gpu', '--lang=de-DE', 'about:blank'],
  { stdio: ['ignore', 'ignore', 'pipe'] });
  const adresse = await new Promise((ok, nein) => {
    let puffer = '';
    const zeit = setTimeout(() => nein(new Error('Chromium meldet sich nicht')), 20_000);
    kind.stderr.on('data', d => { puffer += d; const m = puffer.match(/DevTools listening on (ws:\/\/\S+)/); if (m) { clearTimeout(zeit); ok(m[1]); } });
    kind.on('exit', c => nein(new Error('Chromium beendet: ' + c)));
  });
  const ws = new WebSocket(adresse);
  await new Promise((ok, nein) => { ws.onopen = ok; ws.onerror = nein; });
  let n = 0; const offen = new Map();
  ws.onmessage = m => { const d = JSON.parse(m.data); if (d.id && offen.has(d.id)) { const p = offen.get(d.id); offen.delete(d.id); d.error ? p.nein(new Error(d.error.message)) : p.ok(d.result); } };
  const senden = (method, params = {}, sessionId) => { const id = ++n; ws.send(JSON.stringify({ id, method, params, sessionId })); return new Promise((ok, nein) => offen.set(id, { ok, nein })); };
  const { targetId } = await senden('Target.createTarget', { url: 'about:blank' });
  const { sessionId } = await senden('Target.attachToTarget', { targetId, flatten: true });
  const s = (method, params) => senden(method, params, sessionId);
  await s('Page.enable'); await s('Runtime.enable');
  await s('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'dark' }] });   // wie die bisherigen Bilder
  const seite = {
    s,
    async js(ausdruck) {
      const r = await s('Runtime.evaluate', { expression: ausdruck, awaitPromise: true, returnByValue: true });
      if (r.exceptionDetails) throw new Error('JS: ' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
      return r.result.value;
    },
    async bis(ausdruck, was, ms = 15_000) {
      const ende = Date.now() + ms;
      for (;;) {
        if (await seite.js(ausdruck).catch(() => false)) return true;
        if (Date.now() > ende) {
          const stand = await seite.js("location.pathname + ' | ' + (document.querySelector('main')?.innerText || '').replace(/\\s+/g, ' ').slice(0, 240)").catch(e => e.message);
          throw new Error('Zeitüberschreitung: ' + was + '\n  Seite: ' + stand);
        }
        await warte(100);
      }
    },
    async groesse(w, h = HOEHE, mobil = false) {
      await s('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: mobil ? 2 : SKALA, mobile: mobil });
      await warte(150);
    },
    async gehe(url, bereit, was, ms) { await s('Page.navigate', { url }); await seite.bis(`document.readyState === 'complete' && (${bereit})`, was, ms); await warte(400); },
    async klick(sel, was) {
      const ok = await seite.js(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); if (!e) return false; e.click(); return true; })()`);
      pruefe(ok, was);
      await warte(300);
    },
    async foto(name) {
      if (NUR_PROBE) return;
      await seite.js('document.activeElement && document.activeElement.blur && document.activeElement.blur(), true');
      await warte(300);
      const { data } = await s('Page.captureScreenshot', { format: 'png' });
      await writeFile(path.join(ZIEL, name), Buffer.from(data, 'base64'));
      console.log('  📷 docs/screenshots/' + name);
    },
  };
  return { seite, ende: async () => { try { ws.close(); } catch { /* weg */ } kind.kill('SIGTERM'); await new Promise(r => { kind.once('exit', r); setTimeout(r, 3000); }); } };
}

const UEBERLAUF = 'document.documentElement.scrollWidth > window.innerWidth + 1';
// Werkzeugleiste links in den Notizen: wie viele Zeilen, wie breit die Knöpfe zusammen, wie viel Platz da ist
const WERKZEUGLEISTE = `(() => { const l = document.querySelector('.nz-werkzeuge'), k = [...l.querySelectorAll('.nz-wz')];
  const st = getComputedStyle(l), lueke = parseFloat(st.columnGap) || 0;
  return { zeilen: new Set(k.map(b => b.offsetTop)).size, einzeln: k.map(b => Math.round(b.getBoundingClientRect().width)).join('+'),
    breite: Math.round(k.reduce((s, b) => s + b.getBoundingClientRect().width, 0) + lueke * (k.length - 1)),
    platz: Math.round(l.clientWidth - parseFloat(st.paddingLeft) - parseFloat(st.paddingRight)) }; })()`;

// ---------------------------------------------------------------------------------------------------------------
// Ablauf

async function hauptlauf() {
  const basis = await mkdtemp(path.join(os.tmpdir(), 'fah-ablage-demo-'));
  const profil = await mkdtemp(path.join(os.tmpdir(), 'fah-ablage-chrome-'));
  const port = await freierPort();
  const url = `http://127.0.0.1:${port}`;
  let demo, browser;
  try {
    console.log('→ Demo-Instanz (erfundene Daten) in ' + basis);
    demo = await demoStarten(basis, port);
    browser = await browserStarten(profil);
    const p = browser.seite;
    await p.groesse(BREITE);

    console.log('→ Anmelden');
    await p.gehe(url + '/anmelden', "document.querySelector('input[name=benutzer]')", 'Anmeldeseite');
    await p.js(`document.querySelector('input[name=benutzer]').value = 'max';
      document.querySelector('input[name=passwort]').value = 'demo-passwort';
      document.querySelector('input[name=passwort]').form.requestSubmit(); true`);
    await p.bis("location.pathname === '/' && document.readyState === 'complete'", 'Übersicht nach Anmeldung');
    pruefe(true, 'Anmeldung über das Formular');

    console.log('→ Übersicht');
    await p.bis("document.body.innerText.includes('abgelegt')", 'Kacheln der Übersicht');
    await p.bis("Array.from(document.querySelectorAll('main img')).every(i => i.complete && i.naturalWidth > 0)", 'Vorschauen der Übersicht geladen', 60_000);
    pruefe(await p.js("document.body.innerText.includes('Beitragsbescheid')"), 'zuletzt abgelegte Dokumente sichtbar');
    pruefe(await p.js("!!document.querySelector('a.kachel[href=\"/notizen#fragen\"]')"), 'Kachel „Fragen an die KI“ auf der Übersicht');
    pruefe(!(await p.js(UEBERLAUF)), 'kein waagrechter Überlauf (breit)');
    await p.foto('1-uebersicht.png');

    console.log('→ Dokumente (Tabelle)');
    await p.gehe(url + '/dokumente', "document.querySelectorAll('table tbody tr').length > 0", 'Dokumententabelle');
    const zeilen = await p.js("document.querySelectorAll('table tbody tr').length");
    pruefe(zeilen >= 15, `Tabelle zeigt ${zeilen} Dokumente`);
    await p.foto('2-dokumente.png');

    console.log('→ Dokumente (Kacheln mit Vorschau)');
    await p.gehe(url + '/dokumente?ansicht=kacheln', "document.querySelectorAll('img').length > 3", 'Kachelansicht');
    await p.bis("Array.from(document.querySelectorAll('main img')).filter(i => i.complete && i.naturalWidth > 0).length >= 8", 'Vorschaubilder geladen', 60_000);
    pruefe(true, 'Vorschaubilder der PDFs geladen');
    await p.foto('3-kacheln.png');

    console.log('→ Ein Dokument');
    const dokLink = await p.js("(document.querySelector('a[href^=\"/dokument/\"]') || {}).href || ''");
    pruefe(!!dokLink, 'Link auf ein Dokument gefunden');
    await p.gehe(dokLink, "document.querySelector('form') && document.body.innerText.includes('Absender')", 'Dokumentansicht');
    pruefe(await p.js("!!document.querySelector('iframe.vorschau-rahmen')"), 'PDF in der Dokumentansicht eingebettet');
    await warte(2500);                                  // PDF-Betrachter im Rahmen baut sich auf
    await p.foto('4-dokument.png');

    console.log('→ Absender');
    await p.gehe(url + '/absender', "document.body.innerText.includes('Musterfirma')", 'Absenderliste');
    await p.foto('5-absender.png');

    console.log('→ Unsicher');
    const dokIds = "new Set(Array.from(document.querySelectorAll('main a[href^=\\'/dokument/\\']')).map(a => a.getAttribute('href').split('?')[0])).size";
    await p.gehe(url + '/dokumente?unsicher=1', `${dokIds} > 0`, 'nur unsichere');
    pruefe((await p.js(dokIds)) === 2, 'zwei unsichere Dokumente');

    console.log('→ Notizen: Notiz lesen');
    await p.gehe(url + '/notizen', "document.querySelectorAll('#nz-baum .nz-zeile').length > 3", 'Notizen-Baum');
    await p.klick('#nz-baum .nz-zeile[data-pfad="Steuer 2026.md"]', 'Notiz „Steuer 2026“ im Baum angeklickt');
    await p.bis("document.querySelector('#nz-ansicht')?.innerText.includes('Belege')", 'Notiz im Lesemodus');
    pruefe(await p.js("document.querySelector('#nz-ansicht').innerText.includes('Einkommensteuerbescheid 2025')"), 'Link auf ein Dokument wird mit Titel gezeigt');
    pruefe(await p.js("(document.querySelector('#nz-rechts')?.innerText || '').includes('Willkommen')"), 'Rückverweis von „Willkommen“ rechts');
    pruefe(!(await p.js(UEBERLAUF)), 'kein waagrechter Überlauf (breit)');
    const wz = await p.js(WERKZEUGLEISTE);
    pruefe(wz.zeilen === 1, `Werkzeugleiste der Notizen in einer Zeile (${wz.zeilen} Zeilen, Knöpfe ${wz.einzeln} = ${wz.breite} von ${wz.platz} px)`);
    await p.foto('7-notizen.png');

    console.log('→ Notizen: Bearbeiten');
    await p.klick('#nz-ansicht button[data-modus="bearbeiten"]', 'auf „Bearbeiten“ umgeschaltet');
    await p.bis("!!document.querySelector('#nz-ansicht textarea, #nz-ansicht [contenteditable=true]')", 'Editor offen');
    await p.foto('8-notiz-bearbeiten.png');
    await p.klick('#nz-ansicht button[data-modus="lesen"]', 'zurück auf „Lesen“');

    console.log('→ Notizen: Graph');
    await p.klick('.nz-wz[data-aktion="graph"]', 'Graph geöffnet');
    await p.bis("!!document.querySelector('#nz-ansicht canvas')", 'Graph-Zeichenfläche');
    await warte(4000);                                  // Anordnung kommt zur Ruhe
    await p.foto('9-graph.png');

    console.log('→ Notizen: Fragen an die KI (Schein-KI der Demo)');
    await p.klick('.nz-wz[data-aktion="fragen"]', 'Tab „Fragen“ über den Knopf geöffnet');
    await p.bis("!!document.querySelector('#nz-ansicht .nz-frage-feld')", 'Fragefeld');
    await p.klick('#nz-rechts [data-beispiel]', 'Beispielfrage rechts übernommen');
    pruefe((await p.js("document.querySelector('.nz-frage-feld').value")).includes('Nachzahlung'), 'Beispiel steht im Fragefeld');
    await p.js("document.querySelector('.nz-frage-form').requestSubmit(), true");
    await p.bis("/Antwort (vom GPU-PC|der KI auf dem NAS) nach/.test(document.querySelector('.nz-frage-status')?.innerText || '')", 'Antwort fertig', 30_000);
    const quellen = await p.js("document.querySelectorAll('.nz-frage-quellen li').length");
    pruefe(quellen >= 2, `${quellen} Quellen unter der Antwort`);
    pruefe(await p.js("document.querySelectorAll('.nz-frage-antwort a.nz-link.dok').length >= 2"), '[Q…] in der Antwort sind Links auf das Dokument');
    pruefe(await p.js("document.querySelector('.nz-frage-antwort strong')?.innerText.includes('112,30')"), 'Markdown der Antwort dargestellt');
    pruefe(await p.js("!document.querySelector('.nz-frage-form button').disabled"), 'Fragen-Knopf nach der Antwort wieder frei');
    pruefe(!(await p.js(UEBERLAUF)), 'kein waagrechter Überlauf (breit)');
    await p.foto('10-fragen.png');
    await p.klick('.nz-frage-antwort a.nz-link.dok', 'Quelle aus der Antwort angeklickt');
    await p.bis("document.querySelector('#nz-tabs [aria-selected=true]')?.innerText.includes('Nebenkostenabrechnung')", 'Dokument-Tab der Quelle');
    pruefe(await p.js("document.querySelectorAll('#nz-tabs .nz-tab').length >= 3"), 'Fragen-Tab bleibt offen, Quelle öffnet daneben');

    console.log('→ Handy (390 px)');
    await p.groesse(390, 844, true);
    await p.gehe(url + '/', "document.body.innerText.includes('abgelegt')", 'Übersicht schmal');
    pruefe(!(await p.js(UEBERLAUF)), 'Übersicht ohne waagrechten Überlauf (schmal)');
    await p.foto('6-handy.png');
    await p.gehe(url + '/notizen', "document.querySelectorAll('#nz-baum .nz-zeile').length > 3", 'Notizen schmal');
    pruefe(!(await p.js(UEBERLAUF)), 'Notizen ohne waagrechten Überlauf (schmal)');
    await p.klick('.nz-umschalter [data-bereich="links"]', 'schmal: „Dateien“ angetippt');
    const wzs = await p.js(WERKZEUGLEISTE);
    pruefe(wzs.zeilen === 1, `Werkzeugleiste schmal in einer Zeile (${wzs.zeilen} Zeilen, Knöpfe ${wzs.einzeln} = ${wzs.breite} von ${wzs.platz} px)`);
    await p.klick('.nz-umschalter [data-bereich="mitte"]', 'schmal: zurück zur Notiz');
    await p.gehe(url + '/', "!!document.querySelector('a.kachel[href=\"/notizen#fragen\"]')", 'Übersicht schmal');
    await p.klick('a.kachel[href="/notizen#fragen"]', 'Kachel „Fragen an die KI“ angetippt');
    await p.bis("location.pathname === '/notizen' && !!document.querySelector('#nz-ansicht .nz-frage-feld')", 'Fragen schmal über die Kachel');
    await warte(400);
    pruefe(!(await p.js(UEBERLAUF)), 'Fragen ohne waagrechten Überlauf (schmal)');
    await p.foto('11-fragen-handy.png');
  } finally {
    if (browser) await browser.ende();
    if (demo) await demo.ende();
    await rm(basis, { recursive: true, force: true });
    await rm(profil, { recursive: true, force: true });
  }
  console.log(fehler ? `✖ ${fehler} Prüfung(en) fehlgeschlagen` : '✔ alles bedient und geprüft');
  process.exitCode = fehler ? 1 : 0;
}

hauptlauf().catch(e => { console.error('✖ ' + e.message); process.exitCode = 1; });
