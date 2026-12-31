// Verwaltungsseite von Rollen & Rechte. Kein Build, keine fremden Bibliotheken.
const D = "rollen_rechte";
const KRITISCH = new Set(["cover", "lock", "alarm_control_panel", "valve", "siren", "update", "automation"]);
const NETZE = [
  ["lokal", "mdi:lan", "Gerätehaus-Netz", "Geräte im eigenen Netzwerk"],
  ["tailscale", "mdi:vpn", "Tailscale", "Geräte mit Tailscale-App"],
  ["internet", "mdi:web", "Internet (Funnel)", "Öffentliche Adresse, ohne Tailscale-App"],
];
const ZIELARTEN = [["area_id", "Bereich"], ["device_id", "Gerät"], ["label_id", "Label"], ["floor_id", "Etage"], ["entity_id", "Entität"]];
const LEER = { name: "", beschreibung: "", icon: "mdi:account-group", gruppe: null, modus: "test", benutzer: [], dashboards: {}, startseite: null, ziele: [], ausnahmen: {}, aktionen: [], aktionen_gesperrt: [], befehle: [], http: [], medien: [], seiten: [], netze: ["lokal", "tailscale", "internet"], glocke: true };

const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const icon = (i) => `<ha-icon icon="${esc(i || "mdi:view-dashboard")}"></ha-icon>`;
const zeit = (s) => {
  if (!s) return "noch nie";
  const d = (Date.now() / 1000 - s) / 60;
  if (d < 1) return "gerade eben";
  if (d < 60) return `vor ${Math.round(d)} min`;
  if (d < 1440) return `vor ${Math.round(d / 60)} h`;
  return new Date(s * 1000).toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit", year: "numeric" });
};
const mz = (n, eins, viele) => `${n} ${n === 1 ? eins : viele}`;

const STIL = `
:host{display:block;min-height:100vh;background:var(--primary-background-color);color:var(--primary-text-color);font-size:15px;line-height:1.45;
 /* Rand, den Statusleiste, Navigationsleiste und Aussparungen des Geräts verdecken. Home Assistant liefert die Werte, die Seite hält ihn selbst frei (handle_safe_area). */
 --rr-o:var(--safe-area-inset-top,0px);--rr-u:var(--safe-area-inset-bottom,0px);padding:0 var(--safe-area-content-inset-right,var(--safe-area-inset-right,0px)) 0 var(--safe-area-content-inset-left,var(--safe-area-inset-left,0px));
 --rr-rand:var(--divider-color,#ddd);--rr-karte:var(--card-background-color,#fff);--rr-akzent:var(--primary-color,#03a9f4);--rr-gut:var(--success-color,#2e7d32);--rr-warn:var(--warning-color,#e08600);--rr-schlecht:var(--error-color,#c62828);--rr-leise:var(--secondary-text-color,#666)}
*{box-sizing:border-box}
header{position:sticky;top:0;z-index:5;display:flex;align-items:center;gap:8px;min-height:calc(56px + var(--rr-o));padding:calc(4px + var(--rr-o)) 12px 4px;background:var(--app-header-background-color,var(--rr-akzent));color:var(--app-header-text-color,#fff);border-bottom:1px solid var(--rr-rand)}
header h1{font-size:20px;font-weight:400;margin:0;flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
main{max-width:1080px;margin:0 auto;padding:16px 16px calc(32px + var(--rr-u))}
button{font:inherit;color:inherit;background:none;border:0;cursor:pointer;min-height:44px;padding:0 14px;border-radius:10px;display:inline-flex;align-items:center;gap:8px;justify-content:center}
button:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible,summary:focus-visible{outline:2px solid var(--rr-akzent);outline-offset:2px}
button[disabled]{opacity:.45;cursor:default}
.voll{background:var(--rr-akzent);color:var(--text-primary-color,#fff);font-weight:500}
.rand{border:1px solid var(--rr-rand);background:var(--rr-karte)}
.rot{color:var(--rr-schlecht)}
.reihe{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.zwischen{justify-content:space-between}
nav{display:flex;gap:4px;border-bottom:1px solid var(--rr-rand);margin-bottom:16px;overflow-x:auto}
nav button{border-radius:10px 10px 0 0;color:var(--rr-leise);white-space:nowrap}
nav button[aria-selected=true]{color:var(--primary-text-color);box-shadow:inset 0 -3px var(--rr-akzent);font-weight:500}
section,.karte{background:var(--rr-karte);border:1px solid var(--rr-rand);border-radius:14px;padding:16px;margin-bottom:14px}
section h2{font-size:17px;font-weight:500;margin:0 0 4px}
.klein{font-size:13px;color:var(--rr-leise);margin:0}
.karte.rolle{display:flex;align-items:center;gap:6px;padding:0 10px 0 0}
.karte.rolle>.auf{flex:1;min-width:0;text-align:left;display:grid;grid-template-columns:auto 1fr auto;gap:4px 14px;align-items:start;justify-content:stretch;min-height:0;padding:16px;border-radius:14px}
.karte.rolle>.auf>ha-icon{color:var(--rr-akzent);--mdc-icon-size:28px;margin-top:2px}
.kop{flex:none;--mdc-icon-size:20px}
details.gruppe{border:0;margin:0 0 4px}details.gruppe:first-of-type{margin-top:0}
details.gruppe>summary{font-size:17px;padding:0 4px}
details.gruppe>summary .klein{font-weight:400}
.gz{grid-template-columns:minmax(0,1fr) auto}
.gz:first-of-type{border-top:0}
button[aria-pressed=true].rand{border-color:var(--rr-akzent);color:var(--rr-akzent)}
.titel{font-size:17px;font-weight:500}
.marke{display:inline-flex;align-items:center;gap:5px;font-size:13px;padding:2px 10px;border-radius:99px;border:1px solid var(--rr-rand);white-space:nowrap;--mdc-icon-size:16px}
.marke.gut{color:var(--rr-gut);border-color:currentColor}.marke.warn{color:var(--rr-warn);border-color:currentColor}.marke.schlecht{color:var(--rr-schlecht);border-color:currentColor}
.hinweis{display:flex;gap:10px;padding:10px 12px;border-radius:10px;border:1px solid var(--rr-rand);border-left:4px solid var(--rr-warn);margin-top:8px;align-items:center;flex-wrap:wrap}
.hinweis>span{flex:1 1 280px}.hinweis.schlecht{border-left-color:var(--rr-schlecht)}.hinweis.info{border-left-color:var(--rr-akzent)}
label.feld{display:block;margin-top:12px}label.feld>span{display:block;font-size:13px;color:var(--rr-leise);margin-bottom:4px}
input[type=text],input[type=search],select,textarea{font:inherit;color:inherit;width:100%;min-height:44px;padding:8px 12px;border:1px solid var(--rr-rand);border-radius:10px;background:var(--primary-background-color)}
textarea{min-height:84px;resize:vertical;font-family:ui-monospace,monospace;font-size:13px}
input[type=checkbox]{width:20px;height:20px;accent-color:var(--rr-akzent);flex:none;margin:0}
.wahl{display:flex;align-items:center;gap:12px;min-height:44px;padding:4px 0;cursor:pointer}
.wahl.aus{cursor:default;color:var(--rr-leise)}
.wahl b{font-weight:500}
.gitter{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:0 18px}
.dash{border-top:1px solid var(--rr-rand);padding:6px 0}
.reiter{display:flex;flex-wrap:wrap;gap:6px;padding:2px 0 8px 32px}
.chip{min-height:38px;padding:0 12px;border:1px solid var(--rr-rand);border-radius:99px;font-size:14px;--mdc-icon-size:18px}
.chip[aria-pressed=true]{background:var(--rr-akzent);color:var(--text-primary-color,#fff);border-color:var(--rr-akzent)}
.modus{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:10px;margin-top:10px}
.modus button{border:1px solid var(--rr-rand);padding:12px 14px;display:block;text-align:left;border-radius:12px}
.modus button[aria-pressed=true]{border:2px solid var(--rr-akzent);padding:11px 13px}
.zeile{display:grid;grid-template-columns:minmax(0,1fr) 220px;gap:4px 12px;align-items:center;border-top:1px solid var(--rr-rand);padding:8px 0}
.zeile code,.mono{font-family:ui-monospace,monospace;font-size:12.5px;color:var(--rr-leise);overflow-wrap:anywhere}
.zeile select{min-height:40px}
.zeile.geaendert select{border-color:var(--rr-akzent)}
details{border-top:1px solid var(--rr-rand)}details:first-of-type{margin-top:10px}
summary{min-height:44px;display:flex;align-items:center;gap:8px;cursor:pointer;font-weight:500;list-style:none}
summary::before{content:"›";display:inline-block;width:14px;font-size:20px;transition:transform .15s}details[open]>summary::before{transform:rotate(90deg)}
.leiste{position:sticky;bottom:0;z-index:6;background:var(--rr-karte);border-top:1px solid var(--rr-rand);padding:10px 16px calc(10px + var(--rr-u))}
.leiste>div{max-width:1080px;margin:0 auto}
.eintrag{border-top:1px solid var(--rr-rand);padding:10px 0;display:grid;grid-template-columns:minmax(0,1fr) auto;gap:2px 12px;align-items:center}
.eintrag:first-child,.dash:first-child{border-top:0}
.benutzer{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,1.6fr) auto;gap:4px 14px;align-items:center;border-top:1px solid var(--rr-rand);padding:10px 0}
.benutzer:first-child{border-top:0}
.leer{text-align:center;padding:36px 16px;color:var(--rr-leise)}
.toast{position:fixed;left:50%;bottom:calc(24px + var(--rr-u));transform:translateX(-50%);background:#323232;color:#fff;padding:12px 18px;border-radius:10px;z-index:9;max-width:92vw}
@media(max-width:640px){main{padding:12px 10px calc(24px + var(--rr-u))}.zeile{grid-template-columns:1fr}.benutzer{grid-template-columns:1fr}.reiter{padding-left:0}.karte.rolle>.auf{grid-template-columns:auto 1fr}.karte.rolle>.auf>.rechts{grid-column:2}.kop{padding:0 10px}.kop>span{display:none}}
@media(prefers-reduced-motion:reduce){*{transition:none!important}}
`;

class RollenRechteSeite extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._tab = "rollen";
    this._entwurf = null;
    this._bedarf = null;
    this._labels = [];
    this._zu = new Set();
    this.shadowRoot.addEventListener("click", (e) => this._klick(e));
    this.shadowRoot.addEventListener("change", (e) => this._aenderung(e));
    this.shadowRoot.addEventListener("input", (e) => this._eingabe(e));
    this.shadowRoot.addEventListener("keydown", (e) => this._taste(e));
  }

  set hass(h) {
    const erst = !this._hass;
    this._hass = h;
    const m = this.shadowRoot.querySelector("ha-menu-button");
    if (m) m.hass = h;
    if (erst) this._start();
  }
  set narrow(n) { this._narrow = n; this._menue(); }

  connectedCallback() { if (this._hass && !this._abo) this._abonnieren(); }
  disconnectedCallback() { if (this._abo) { this._abo.then((u) => u()).catch(() => {}); this._abo = null; } }

  _ws(typ, daten = {}) { return this._hass.callWS({ type: `${D}/${typ}`, ...daten }); }

  async _start() {
    this._abonnieren();
    this._hass.callWS({ type: "config/label_registry/list" }).then((l) => { this._labels = l; }).catch(() => {});
    await this._laden();
  }
  _abonnieren() {
    this._abo = this._hass.connection.subscribeMessage(() => {
      clearTimeout(this._warte);
      this._warte = setTimeout(() => { if (!this._entwurf && !(this._verwalten && this._tab === "rollen")) this._laden(); }, 700);
    }, { type: `${D}/abonnieren` });
    this._abo.catch(() => { this._abo = null; });
  }
  async _laden() {
    try { this._d = await this._ws("uebersicht"); this._fehler = null; }
    catch (e) { this._fehler = e.message || String(e); }
    if (!this._entwurf) this._zeichnen();
  }

  _menue() {
    const m = this.shadowRoot.querySelector("ha-menu-button");
    if (m) { m.hass = this._hass; m.narrow = this._narrow; }
  }
  _name(eid) { return this._hass.states[eid]?.attributes?.friendly_name || ""; }
  _rolle(id) { return this._d.rollen.find((r) => r.id === id); }
  _toast(text) {
    this.shadowRoot.querySelector(".toast")?.remove();
    const t = document.createElement("div");
    t.className = "toast"; t.setAttribute("role", "status"); t.textContent = text;
    this.shadowRoot.append(t);
    this._toastLage(t);
    setTimeout(() => t.remove(), 5000);
  }
  // Über der Knopfleiste anzeigen, auch wenn sie auf dem Handy zweizeilig ist, damit die Meldung keine Knöpfe verdeckt.
  _toastLage(t) {
    const l = this.shadowRoot.querySelector(".leiste");
    t.style.bottom = l ? `${l.offsetHeight + 12}px` : "";
  }

  // ---- Zeichnen ----------------------------------------------------------------

  _zeichnen() {
    const oben = `<style>${STIL}</style><header><ha-menu-button></ha-menu-button><h1>${this._entwurf ? esc(this._entwurf.id ? "Rolle bearbeiten" : this._kopie ? "Rolle kopieren" : "Neue Rolle") : "Rollen & Rechte"}</h1></header>`;
    const gruppen = [...this.shadowRoot.querySelectorAll("details[data-g]")];
    if (gruppen.length) this._zu = new Set(gruppen.filter((g) => !g.open).map((g) => g.dataset.g));
    let inhalt;
    if (this._fehler) inhalt = `<div class="hinweis schlecht"><span>Die Seite ließ sich nicht laden: ${esc(this._fehler)}</span><button class="rand" data-a="neuladen">Erneut laden</button></div>`;
    else if (!this._d) inhalt = `<p class="leer">Wird geladen …</p>`;
    else if (this._entwurf) inhalt = this._bearbeiten();
    else inhalt = this._status() + this._tabs() + { rollen: () => this._rollen(), benutzer: () => this._benutzer(), protokoll: () => this._protokoll() }[this._tab]();
    // Eine Meldung soll das Neuzeichnen überstehen, sonst ist sie nach dem Speichern sofort wieder weg.
    const meldung = this.shadowRoot.querySelector(".toast");
    this.shadowRoot.innerHTML = `${oben}<main>${inhalt}</main>${this._entwurf ? this._leiste() : ""}`;
    if (meldung) { this.shadowRoot.append(meldung); this._toastLage(meldung); }
    this._menue();
    this._halbe();
    if (this._entwurf) this._zeigeBedarf();
  }

  _status() {
    const p = this._d.probleme;
    if (p.length) return `<div class="hinweis schlecht" style="margin:0 0 14px">${icon("mdi:shield-alert")}<span><b>Schutz unvollständig.</b> ${esc(p.join(". "))}. Die Gruppenrechte von HA gelten weiter. Bitte die Integration aktualisieren.</span></div>`;
    if (this._d.ungeprueft) return `<div class="hinweis" style="margin:0 0 14px"><span>Geprüft ist diese Version mit HA ${esc(this._d.geprueft_mit)}, hier läuft ${esc(this._d.ungeprueft)}. Der Selbsttest ist in Ordnung. Bitte im Probelauf gegenprüfen.</span></div>`;
    return "";
  }
  _tabs() {
    const offen = this._d.protokoll.length;
    return `<nav role="tablist">${[["rollen", "Rollen"], ["benutzer", "Benutzer"], ["protokoll", `Protokoll${offen ? ` (${offen})` : ""}`]].map(([k, t]) => `<button role="tab" aria-selected="${this._tab === k}" data-a="tab" data-w="${k}">${t}</button>`).join("")}</nav>`;
  }

  _rollen() {
    const r = this._d.rollen, gruppen = this._d.gruppen || [];
    const kopf = `<div class="reihe zwischen" style="margin-bottom:12px"><p class="klein">${this._d.stand ? `Dashboards zuletzt ausgelesen ${zeit(this._d.stand)}` : ""}</p><div class="reihe"><button class="rand" data-a="auslesen">${icon("mdi:refresh")}Neu auslesen</button><button class="rand" data-a="gruppen" aria-pressed="${!!this._verwalten}">${icon("mdi:folder-cog-outline")}Gruppen</button><button class="voll" data-a="neu">${icon("mdi:plus")}Neue Rolle</button></div></div>`;
    const verwalten = this._verwalten ? this._gruppenVerwalten() : "";
    if (!r.length) return kopf + verwalten + `<div class="karte leer"><p class="titel">Noch keine Rolle</p><p>Lege eine Rolle an, wähle Dashboards oder einzelne Reiter und ordne Tablets zu. Welche Entitäten, Aktionen und Vorlagen dafür nötig sind, wird automatisch ermittelt. Jede neue Rolle startet im Probelauf und sperrt noch nichts.</p></div>`;
    const karte = (x) => {
      const namen = x.benutzer.map((b) => this._d.benutzer.find((u) => u.id === b)?.name).filter(Boolean);
      const dash = Object.entries(x.dashboards).map(([p, a]) => { const d = this._d.dashboards.find((y) => y.pfad === p); return `${d?.titel || p}${a === true ? "" : ` (${a.length} von ${d?.reiter.length ?? "?"} Reitern)`}`; });
      const z = x.zahlen;
      return `<div class="karte rolle"><button class="auf" data-a="oeffnen" data-w="${esc(x.id)}">${icon(x.icon)}<div><div class="titel">${esc(x.name)}</div><p class="klein">${esc(namen.join(", ") || "Noch niemand zugeordnet")}</p><p class="klein">${esc(dash.join(" · ") || "Keine Dashboards")}</p><p class="klein">${z.bedienen} bedienen · ${z.lesen} nur sehen · ${mz(z.aktionen, "Aktion", "Aktionen")}</p></div><div class="rechts reihe">${z.hinweise ? `<span class="marke warn">${icon("mdi:alert-circle-outline")}${mz(z.hinweise, "Hinweis", "Hinweise")}</span>` : ""}${this._modusMarke(x.modus)}</div></button><button class="rand kop" data-a="kopieren" data-w="${esc(x.id)}" title="Als neue Rolle kopieren, ohne die Benutzer" aria-label="Rolle „${esc(x.name)}“ kopieren">${icon("mdi:content-copy")}<span>Kopieren</span></button></div>`;
    };
    const nachName = (a, b) => a.name.localeCompare(b.name, "de", { numeric: true, sensitivity: "base" });
    const bekannt = new Set(gruppen.map((g) => g.id));
    const teile = gruppen.map((g) => [g.id, g.name, r.filter((x) => x.gruppe === g.id)]);
    const ohne = r.filter((x) => !bekannt.has(x.gruppe));
    if (ohne.length) teile.push(["", "Ohne Gruppe", ohne]);
    const karten = !gruppen.length ? [...r].sort(nachName).map(karte).join("") : teile.map(([id, name, l]) => {
      const probe = l.filter((x) => x.modus !== "aktiv").length;
      return `<details class="gruppe" data-g="${esc(id)}" ${this._zu.has(id) ? "" : "open"}><summary>${esc(name)} <span class="klein">${mz(l.length, "Rolle", "Rollen")}${probe ? ` · ${probe} im Probelauf` : ""}</span></summary>${l.length ? [...l].sort(nachName).map(karte).join("") : `<p class="klein" style="padding:0 4px 12px">Noch keine Rolle in dieser Gruppe. Die Gruppe wählst du beim Bearbeiten einer Rolle.</p>`}</details>`;
    }).join("");
    const aktiv = r.some((x) => x.modus === "aktiv");
    const verlauf = this._d.aenderungen.length ? `<section><h2>Automatische Änderungen</h2><p class="klein">Entstanden, weil sich ein Dashboard, eine Karte oder eine Rolle geändert hat.</p>${this._d.aenderungen.slice(0, 8).map((a) => `<div class="eintrag"><div><b>${esc(a.rolle)}</b> <span class="klein">${zeit(a.zeit)}</span>${a.dazu.length ? `<div class="mono">+ ${esc(a.dazu.slice(0, 12).join(", "))}${a.dazu.length > 12 ? " …" : ""}</div>` : ""}${a.weg.length ? `<div class="mono">− ${esc(a.weg.slice(0, 12).join(", "))}${a.weg.length > 12 ? " …" : ""}</div>` : ""}</div></div>`).join("")}</section>` : "";
    return kopf + verwalten + karten + (aktiv ? `<div class="hinweis info" style="margin-bottom:14px"><span><b>Notausgang:</b> Klemmt im Einsatz etwas, schaltet dieser Knopf alle Rollen in den Probelauf. Danach wird nichts mehr gesperrt.</span><button class="rand" data-a="notaus">Alle in den Probelauf</button></div>` : "") + verlauf;
  }
  _gruppenVerwalten() {
    const gruppen = this._d.gruppen || [];
    const zeilen = gruppen.map((g) => {
      const n = this._d.rollen.filter((x) => x.gruppe === g.id).length;
      return `<div class="zeile gz"><input type="text" data-f="gruppenname" data-w="${esc(g.id)}" value="${esc(g.name)}" maxlength="60" aria-label="Name der Gruppe „${esc(g.name)}“"><div class="reihe" style="flex-wrap:nowrap"><span class="klein" style="white-space:nowrap">${mz(n, "Rolle", "Rollen")}</span><button class="rot" data-a="gruppeweg" data-w="${esc(g.id)}" aria-label="Gruppe „${esc(g.name)}“ löschen">${icon("mdi:delete-outline")}Löschen</button></div></div>`;
    }).join("");
    return `<section data-teil="gruppen"><h2>Gruppen</h2><p class="klein">Gruppen gliedern nur diese Liste und ändern keine Rechte. Zum Umbenennen den Namen überschreiben. Welche Gruppe eine Rolle hat, wählst du beim Bearbeiten der Rolle.</p>${zeilen || `<p class="klein" style="margin-top:10px">Noch keine Gruppe. Ohne Gruppen stehen alle Rollen in einer Liste.</p>`}<div class="reihe" style="margin-top:12px"><input type="text" data-f="gruppeneu" data-enter="gruppeneu" maxlength="60" aria-label="Name der neuen Gruppe" placeholder="Neue Gruppe" style="flex:1 1 200px;width:auto"><button class="rand" data-a="gruppeneu">${icon("mdi:plus")}Hinzufügen</button><button class="voll" data-a="gruppen">Fertig</button></div></section>`;
  }
  _modusMarke(m) { return m === "aktiv" ? `<span class="marke gut">${icon("mdi:shield-check")}Aktiv</span>` : `<span class="marke">${icon("mdi:eye-outline")}Probelauf</span>`; }

  _benutzer() {
    const ohne = this._d.benutzer.filter((b) => b.einschraenkbar && !b.rollen.length && b.aktiv && !b.gesperrt);
    const zeilen = this._d.benutzer.map((b) => {
      const rollen = b.rollen.map((id) => { const r = this._rolle(id); return `<span class="marke ${r.modus === "aktiv" ? "gut" : ""}">${esc(r.name)}${r.modus === "aktiv" ? "" : " · Probelauf"}</span>`; }).join("");
      const art = b.besitzer ? `<span class="marke">Besitzer</span>` : b.admin ? `<span class="marke">Administrator</span>` : !rollen ? `<span class="marke warn">Keine Rolle, voller Zugriff</span>` : "";
      return `<div class="benutzer"><div><b>${esc(b.name)}</b><p class="klein">Zuletzt aktiv ${zeit(b.zuletzt)}${b.aktiv ? "" : " · in HA deaktiviert"}</p></div><div class="reihe">${b.gesperrt ? `<span class="marke schlecht">${icon("mdi:lock")}Gesperrt</span>` : ""}${art}${rollen}</div>${b.einschraenkbar ? `<button class="rand ${b.gesperrt ? "" : "rot"}" data-a="${b.gesperrt ? "entsperren" : "sperren"}" data-w="${esc(b.id)}">${icon(b.gesperrt ? "mdi:lock-open-variant" : "mdi:lock")}${b.gesperrt ? "Entsperren" : "Sperren"}</button>` : "<span></span>"}</div>`;
    }).join("");
    return `${ohne.length ? `<div class="hinweis" style="margin-bottom:14px"><span>${mz(ohne.length, "Konto hat", "Konten haben")} keine Rolle und damit vollen Zugriff auf alle Entitäten: ${esc(ohne.map((b) => b.name).join(", "))}</span></div>` : ""}<section>${zeilen}</section><p class="klein">Sperren trennt offene Verbindungen sofort und lehnt alles ab. Die Companion-App darf weiter ihren Standort melden, damit sich ein verlorenes Tablet orten lässt. Nach dem Entsperren ist keine neue Anmeldung nötig.</p>`;
  }

  _protokoll() {
    const p = this._d.protokoll;
    if (!p.length) return `<div class="karte leer"><p class="titel">Nichts abgelehnt</p><p>Hier erscheint, was eine Rolle verhindert hat, im Probelauf auch das, was sie verhindern würde.</p></div>`;
    return `<div class="reihe zwischen" style="margin-bottom:12px"><p class="klein">Seit dem letzten Neustart, neueste zuerst</p><button class="rand" data-a="leeren">${icon("mdi:delete-sweep-outline")}Leeren</button></div><section>${p.map((e, i) => {
      const v = e.vorschlag && e.rollen.length;
      return `<div class="eintrag"><div><div class="reihe"><span class="marke ${e.gesperrt ? "schlecht" : ""}">${e.gesperrt ? "Gesperrt" : "Probelauf"}</span><b>${esc(e.benutzer)}</b><span class="klein">${zeit(e.zeit)} · ${esc({ lokal: "Gerätehaus-Netz", tailscale: "Tailscale", internet: "Internet" }[e.netz])}${e.anzahl > 1 ? ` · ${e.anzahl}-mal` : ""}</span></div><div>${esc(e.grund)}</div><div class="mono">${esc(e.was)}${e.detail ? ` · ${esc(e.detail.slice(0, 160))}` : ""}</div></div>${v ? `<button class="rand" data-a="erlauben" data-w="${i}">Erlauben</button>` : ""}</div>`;
    }).join("")}</section>`;
  }

  // ---- Bearbeiten ------------------------------------------------------------------

  _bearbeiten() {
    const e = this._entwurf;
    const benutzer = this._d.benutzer.map((b) => {
      const andere = b.rollen.filter((r) => r !== e.id).map((r) => this._rolle(r).name);
      return `<label class="wahl ${b.einschraenkbar ? "" : "aus"}"><input type="checkbox" data-f="benutzer" value="${esc(b.id)}" ${e.benutzer.includes(b.id) ? "checked" : ""} ${b.einschraenkbar ? "" : "disabled"}><span><b>${esc(b.name)}</b>${!b.einschraenkbar ? `<br><span class="klein">${b.besitzer ? "Besitzer" : "Administrator"}, nicht einschränkbar</span>` : andere.length ? `<br><span class="klein">auch in ${esc(andere.join(", "))}</span>` : ""}</span></label>`;
    }).join("");
    const dash = this._d.dashboards.map((d) => {
      const w = e.dashboards[d.pfad];
      const an = (k) => w === true || (Array.isArray(w) && w.includes(k));
      return `<div class="dash"><label class="wahl"><input type="checkbox" data-f="dashboard" value="${esc(d.pfad)}" ${w ? "checked" : ""}>${icon(d.icon)}<span><b>${esc(d.titel)}</b>${d.nur_admin ? ` <span class="klein">· in HA nur für Administratoren</span>` : ""}${d.automatisch ? ` <span class="klein">· stellt HA selbst zusammen</span>` : ""}</span></label>${d.reiter.length > 1 ? `<div class="reiter">${d.reiter.map((r) => `<button class="chip" data-a="reiter" data-d="${esc(d.pfad)}" data-w="${esc(r.schluessel)}" aria-pressed="${an(r.schluessel)}">${r.icon ? icon(r.icon) : ""}${esc(r.titel)}</button>`).join("")}</div>` : ""}</div>`;
    }).join("");
    const liste = (f, titel, hilfe, bsp) => `<label class="feld"><span>${titel}</span><textarea data-f="liste" data-n="${f}" placeholder="${esc(bsp)}" spellcheck="false">${esc(e[f].join("\n"))}</textarea><p class="klein">${hilfe}</p></label>`;
    const gruppen = this._d.gruppen || [];
    return `${this._kopie ? `<div class="hinweis info" style="margin:0 0 14px">${icon("mdi:content-copy")}<span><b>Kopie von „${esc(this._kopie)}“.</b> Alles ist übernommen, auch Probelauf oder Aktiv, nur die Benutzer nicht. Bitte den Namen anpassen und die Benutzer auswählen. Angelegt wird die Rolle erst mit „Speichern“.</span></div>` : ""}
<section><h2>Rolle</h2>
<label class="feld"><span>Name</span><input type="text" data-f="text" data-n="name" value="${esc(e.name)}" maxlength="80" placeholder="z. B. Fahrzeuge"></label>
<label class="feld"><span>Beschreibung</span><input type="text" data-f="text" data-n="beschreibung" value="${esc(e.beschreibung)}" maxlength="500"></label>
${gruppen.length ? `<label class="feld"><span>Gruppe</span><select data-f="gruppe"><option value="">Ohne Gruppe</option>${gruppen.map((g) => `<option value="${esc(g.id)}" ${e.gruppe === g.id ? "selected" : ""}>${esc(g.name)}</option>`).join("")}</select></label>` : ""}
<div class="modus">
<button data-a="modus" data-w="test" aria-pressed="${e.modus === "test"}"><b>Probelauf</b><p class="klein">Sperrt nichts. Im Protokoll steht, was gesperrt würde.</p></button>
<button data-a="modus" data-w="aktiv" aria-pressed="${e.modus === "aktiv"}"><b>Aktiv</b><p class="klein">Alles außerhalb dieser Rolle ist gesperrt, egal über welchen Weg.</p></button></div></section>
<section><h2>Benutzer und Tablets</h2><p class="klein">Jedes Tablet meldet sich mit einem eigenen Konto an. Wer mehrere Rollen hat, darf alles, was eine davon erlaubt.</p><div class="gitter">${benutzer}</div></section>
<section><h2>Dashboards und Reiter</h2><p class="klein">Was dafür nötig ist, wird aus Karten, Kartenskripten und HA-Skripten ausgelesen und bei Änderungen angepasst.</p>${dash}
<label class="feld"><span>Startseite</span><select data-f="startseite">${this._startseiten()}</select></label></section>
<section><h2>Geräte und Funktionen</h2><p class="klein">Zusätzlich zu den Dashboards. Bei Bereich, Gerät und Label zählen auch Entitäten, die später dazukommen.</p>
<div data-teil="ziele">${this._ziele()}</div>
<div class="reihe" style="margin-top:10px"><select data-f="zielart" aria-label="Art" style="width:auto">${ZIELARTEN.map(([k, t]) => `<option value="${k}" ${this._zielart === k ? "selected" : ""}>${t}</option>`).join("")}</select><input type="text" list="rr-auswahl" data-f="zielname" aria-label="Name" placeholder="Name eingeben" style="flex:1 1 200px;width:auto"><datalist id="rr-auswahl">${this._auswahl()}</datalist><select data-f="zielrecht" aria-label="Recht" style="width:auto"><option value="lesen">Nur sehen</option><option value="bedienen">Bedienen</option></select><button class="rand" data-a="ziel">${icon("mdi:plus")}Hinzufügen</button></div></section>
<section><h2>Zugangsweg</h2><p class="klein">Von wo aus diese Rolle auf HA zugreifen darf.</p>${NETZE.map(([k, i, t, h]) => `<label class="wahl"><input type="checkbox" data-f="netz" value="${k}" ${e.netze.includes(k) ? "checked" : ""}>${icon(i)}<span><b>${t}</b><br><span class="klein">${h}</span></span></label>`).join("")}</section>
<section style="padding:4px 16px"><details style="border:0;margin:0"><summary>Erweitert</summary>
<label class="wahl"><input type="checkbox" data-f="glocke" ${e.glocke ? "checked" : ""}><span><b>Benachrichtigungen (Glocke) anzeigen</b></span></label>
${this._d.seiten.length ? `<p class="klein" style="margin-top:8px">Weitere Seiten in der Seitenleiste</p><div class="gitter">${this._d.seiten.map((s) => `<label class="wahl"><input type="checkbox" data-f="seite" value="${esc(s.pfad)}" ${e.seiten.includes(s.pfad) ? "checked" : ""}><span>${esc(this._seitentitel(s))}</span></label>`).join("")}</div>` : ""}
${liste("aktionen", "Zusätzliche Aktionen", "Eine je Zeile, mit beliebigen Daten erlaubt.", "script.beispiel")}
${liste("aktionen_gesperrt", "Gesperrte Aktionen", "Gelten auch dann, wenn ein Dashboard sie braucht.", "cover.open_cover")}
${liste("medien", "Medienordner", "Vollständige Adresse des Ordners.", "media-source://media_source/local/ordner")}
${liste("befehle", "WebSocket-Befehle", "Nur nötig, wenn das Protokoll einen Befehl nennt.", "")}
${liste("http", "HTTP-Adressen", "Nur nötig, wenn das Protokoll eine Adresse nennt.", "/api/…")}
</details></section>
<section data-teil="bedarf"><h2>Ermittelte Rechte</h2><p class="klein">Wird ausgelesen …</p></section>`;
  }
  _seitentitel(s) { return this._hass.localize?.(`panel.${s.titel}`) || s.titel; }
  _startseiten() {
    const e = this._entwurf;
    return `<option value="">Erstes Dashboard der Rolle</option>` + Object.keys(e.dashboards).map((p) => `<option value="${esc(p)}" ${e.startseite === p ? "selected" : ""}>${esc(this._d.dashboards.find((d) => d.pfad === p)?.titel || p)}</option>`).join("");
  }
  _leiste() {
    return `<div class="leiste"><div class="reihe zwischen">${this._entwurf.id ? `<div class="reihe"><button class="rot" data-a="loeschen">Rolle löschen</button><button class="rand" data-a="kopieren" title="Als neue Rolle kopieren, ohne die Benutzer">${icon("mdi:content-copy")}Kopieren</button></div>` : "<span></span>"}<div class="reihe"><button class="rand" data-a="zurueck">Abbrechen</button><button class="voll" data-a="speichern">Speichern</button></div></div></div>`;
  }
  _zielname(z) {
    const h = this._hass;
    return { area_id: () => h.areas?.[z.id]?.name, device_id: () => h.devices?.[z.id]?.name_by_user || h.devices?.[z.id]?.name, floor_id: () => h.floors?.[z.id]?.name, label_id: () => this._labels.find((l) => l.label_id === z.id)?.name, entity_id: () => this._name(z.id) }[z.art]?.() || z.id;
  }
  _ziele() {
    return this._entwurf.ziele.map((z, i) => `<div class="zeile"><div><b>${esc(this._zielname(z))}</b><br><span class="klein">${ZIELARTEN.find(([k]) => k === z.art)[1]}</span></div><div class="reihe" style="flex-wrap:nowrap"><select data-f="zielrechtvon" data-w="${i}" aria-label="Recht"><option value="lesen" ${z.recht === "lesen" ? "selected" : ""}>Nur sehen</option><option value="bedienen" ${z.recht === "bedienen" ? "selected" : ""}>Bedienen</option></select><button data-a="zielweg" data-w="${i}" aria-label="Entfernen" style="padding:0 8px">${icon("mdi:close")}</button></div></div>`).join("");
  }
  _optionen() {
    const h = this._hass;
    switch (this._zielart || "area_id") {
      case "area_id": return Object.values(h.areas || {}).map((a) => [a.area_id, a.name]);
      case "floor_id": return Object.values(h.floors || {}).map((a) => [a.floor_id, a.name]);
      case "label_id": return this._labels.map((l) => [l.label_id, l.name]);
      case "device_id": return Object.values(h.devices || {}).map((g) => [g.id, g.name_by_user || g.name || g.id]);
      default: return Object.keys(h.states).map((k) => [k, k]);
    }
  }
  _auswahl() { return this._optionen().sort((a, b) => a[1].localeCompare(b[1], "de")).map(([, n]) => `<option value="${esc(n)}"></option>`).join(""); }

  _halbe() {
    for (const c of this.shadowRoot.querySelectorAll('input[data-f="dashboard"]')) c.indeterminate = Array.isArray(this._entwurf?.dashboards[c.value]);
  }

  async _zeigeBedarf(sofort) {
    const nr = (this._nr = (this._nr || 0) + 1);
    clearTimeout(this._bw);
    this._bw = setTimeout(async () => {
      let b;
      try { b = await this._ws("vorschau", { daten: this._daten() }); } catch (e) { b = { fehler: e.message }; }
      if (nr !== this._nr || !this._entwurf) return;
      this._bedarf = b;
      this._bedarfZeichnen();
    }, sofort ? 0 : 350);
  }
  _bedarfZeichnen() {
    const ort = this.shadowRoot.querySelector('[data-teil="bedarf"]');
    if (!ort) return;
    const b = this._bedarf;
    if (b.fehler) { ort.innerHTML = `<h2>Ermittelte Rechte</h2><div class="hinweis schlecht"><span>${esc(b.fehler)}</span></div>`; return; }
    const offen = new Set([...ort.querySelectorAll("details[open]")].map((d) => d.dataset.k));
    const aus = this._entwurf.ausnahmen;
    const alle = { ...b.entitaeten };
    for (const [k, r] of Object.entries(aus)) if (!alle[k]) alle[k] = { recht: r, gruende: ["Von Hand gesperrt"] };
    const ein = Object.entries(alle).sort((x, y) => (this._name(x[0]) || x[0]).localeCompare(this._name(y[0]) || y[0], "de"));
    const zeile = ([id, w]) => {
      const k = KRITISCH.has(id.split(".")[0]) && w.recht === "bedienen";
      const h = b.hintergrund[id];
      return `<div class="zeile ${aus[id] ? "geaendert" : ""}"><div><b>${esc(this._name(id) || id)}</b> ${k ? `<span class="marke warn">${icon("mdi:alert")}kritisch</span>` : ""}${w.fehlt ? `<span class="marke">gibt es nicht</span>` : ""}<br><code>${esc(id)}</code><p class="klein">${esc(w.gruende.slice(0, 2).join(" · "))}</p>${h?.aktionen.length ? `<p class="klein">Löst im Hintergrund aus: ${esc(h.aktionen.slice(0, 6).join(", "))}${h.aktionen.length > 6 ? " …" : ""}</p>` : ""}</div><select data-f="ausnahme" data-w="${esc(id)}" aria-label="Recht für ${esc(id)}"><option value="">Automatisch${aus[id] ? "" : `: ${w.recht === "bedienen" ? "bedienen" : "sehen"}`}</option><option value="bedienen" ${aus[id] === "bedienen" ? "selected" : ""}>Bedienen</option><option value="lesen" ${aus[id] === "lesen" ? "selected" : ""}>Nur sehen</option><option value="sperren" ${aus[id] === "sperren" ? "selected" : ""}>Sperren</option></select></div>`;
    };
    const gruppe = (k, titel, l) => (l.length ? `<details data-k="${k}" ${offen.has(k) || (k === "kritisch") ? "open" : ""}><summary>${titel} (${l.length})</summary>${l.map(zeile).join("")}</details>` : "");
    const kritisch = ein.filter(([id, w]) => w.recht === "bedienen" && KRITISCH.has(id.split(".")[0]));
    const bedienen = ein.filter(([id, w]) => w.recht === "bedienen" && !KRITISCH.has(id.split(".")[0]) && !id.startsWith("script."));
    const skripte = ein.filter(([id, w]) => w.recht === "bedienen" && id.startsWith("script."));
    const lesen = ein.filter(([, w]) => w.recht === "lesen");
    const gesperrt = ein.filter(([, w]) => w.recht === "sperren");
    const ohne = !ein.length;
    const versteckt = b.ausgeblendet || [];
    ort.innerHTML = `<h2>Ermittelte Rechte</h2><p class="klein">Alles, was hier nicht steht, ist für diese Rolle gesperrt. Was ein Skript im Hintergrund auslöst, darf der Benutzer nicht selbst bedienen.</p>
${b.hinweise.map((h, i) => `<div class="hinweis"><span>${esc(h.text)}</span>${h.art === "verweis" ? `<button class="rand" data-a="mitfreigeben" data-w="${i}">Mit freigeben</button>` : ""}</div>`).join("")}
${gruppe("kritisch", "Tore, Schlösser und andere kritische Funktionen", kritisch)}${gruppe("bedienen", "Bedienen", bedienen)}${gruppe("skripte", "Skripte ausführen", skripte)}${gruppe("lesen", "Nur sehen", lesen)}${gruppe("gesperrt", "Von Hand gesperrt", gesperrt)}${versteckt.length ? `<details data-k="versteckt" ${offen.has("versteckt") ? "open" : ""}><summary>Für diese Benutzer ausgeblendete Karten (${versteckt.length})</summary><p class="klein">Das Dashboard zeigt diese Karten den Benutzern der Rolle nicht an. Sie zählen deshalb nicht mit.</p>${versteckt.map((t) => `<div class="zeile" style="grid-template-columns:1fr"><span>${esc(t)}</span></div>`).join("")}</details>` : ""}
${ohne ? `<p class="leer">Noch nichts ausgewählt</p>` : ""}`;
  }

  _daten() { const { id, zahlen, ...d } = this._entwurf; return d; }

  // ---- Bedienung ---------------------------------------------------------------------

  _oeffnen(rolle, kopie) {
    const e = JSON.parse(JSON.stringify(rolle ? { ...LEER, ...rolle } : LEER));
    this._kopie = null;
    if (kopie) {
      // Eine Kopie ist eine neue Rolle: ohne Kennung und ohne Benutzer.
      this._kopie = kopie;
      delete e.id;
      delete e.zahlen;
      e.benutzer = [];
      e.name = this._freierName(kopie);
    }
    this._entwurf = e;
    this._ur = JSON.stringify(e);
    this._zielart = "area_id";
    this._zeichnen();
    window.scrollTo(0, 0);
  }

  _freierName(name) {
    const da = new Set(this._d.rollen.map((r) => r.name.toLowerCase()));
    for (let i = 1; ; i++) {
      const zusatz = ` (Kopie${i > 1 ? ` ${i}` : ""})`;
      const n = name.slice(0, 80 - zusatz.length) + zusatz;
      if (!da.has(n.toLowerCase())) return n;
    }
  }

  _taste(ev) {
    const z = ev.target;
    if (ev.key !== "Enter" || !z.dataset) return;
    if (z.dataset.enter) { ev.preventDefault(); this.shadowRoot.querySelector(`button[data-a="${z.dataset.enter}"]`)?.click(); }
    else if (z.dataset.f === "gruppenname") z.blur();
  }

  async _gruppeUmbenennen(z) {
    const g = (this._d.gruppen || []).find((x) => x.id === z.dataset.w);
    const name = z.value.trim();
    if (!g || name === g.name) { if (g) z.value = g.name; return; }
    if (await this._tun(() => this._ws("gruppe_speichern", { gruppe: g.id, name }), `Gruppe heißt jetzt „${name}“`)) await this._laden();
    else z.value = g.name;
  }

  _eingabe(ev) {
    const z = ev.target, e = this._entwurf;
    if (!e) return;
    if (z.dataset.f === "text") e[z.dataset.n] = z.value;
    if (z.dataset.f === "liste") { e[z.dataset.n] = z.value.split("\n").map((x) => x.trim()).filter(Boolean); this._zeigeBedarf(); }
  }

  _aenderung(ev) {
    const z = ev.target, e = this._entwurf, f = z.dataset.f;
    if (f === "gruppenname") { this._gruppeUmbenennen(z); return; }
    if (!e || !f) return;
    if (f === "gruppe") e.gruppe = z.value || null;
    const menge = (liste, w, an) => (an ? [...new Set([...liste, w])] : liste.filter((x) => x !== w));
    if (f === "benutzer") { e.benutzer = menge(e.benutzer, z.value, z.checked); this._zeigeBedarf(); }
    if (f === "netz") e.netze = menge(e.netze, z.value, z.checked);
    if (f === "seite") e.seiten = menge(e.seiten, z.value, z.checked);
    if (f === "glocke") e.glocke = z.checked;
    if (f === "startseite") e.startseite = z.value || null;
    if (f === "zielrechtvon") { e.ziele[+z.dataset.w].recht = z.value; this._zeigeBedarf(); }
    if (f === "dashboard") {
      if (z.checked) e.dashboards[z.value] = true; else delete e.dashboards[z.value];
      this._dashboardsNeu();
    }
    if (f === "zielart") { this._zielart = z.value; this.shadowRoot.getElementById("rr-auswahl").innerHTML = this._auswahl(); this.shadowRoot.querySelector('[data-f="zielname"]').value = ""; }
    if (f === "ausnahme") { if (z.value) e.ausnahmen[z.dataset.w] = z.value; else delete e.ausnahmen[z.dataset.w]; this._zeigeBedarf(true); }
  }

  _dashboardsNeu() {
    const e = this._entwurf;
    for (const c of this.shadowRoot.querySelectorAll('input[data-f="dashboard"]')) c.checked = !!e.dashboards[c.value];
    for (const c of this.shadowRoot.querySelectorAll('[data-a="reiter"]')) { const w = e.dashboards[c.dataset.d]; c.setAttribute("aria-pressed", w === true || (Array.isArray(w) && w.includes(c.dataset.w))); }
    if (e.startseite && !e.dashboards[e.startseite]) e.startseite = null;
    this.shadowRoot.querySelector('[data-f="startseite"]').innerHTML = this._startseiten();
    this._halbe();
    this._zeigeBedarf();
  }
  _reiter(pfad, reiter, an) {
    const e = this._entwurf, d = this._d.dashboards.find((x) => x.pfad === pfad);
    const alle = d.reiter.map((r) => r.schluessel);
    let l = e.dashboards[pfad] === true ? alle : e.dashboards[pfad] || [];
    l = an ? [...l, reiter] : l.filter((x) => x !== reiter);
    l = alle.filter((x) => l.includes(x));
    // Alle Reiter einzeln gewählt heißt nicht „ganzes Dashboard“: neue Reiter kommen dann nicht von selbst dazu.
    if (l.length) e.dashboards[pfad] = l; else delete e.dashboards[pfad];
    this._dashboardsNeu();
  }

  async _tun(arbeit, erfolg) {
    try { await arbeit(); if (erfolg) this._toast(erfolg); return true; }
    catch (e) { this._toast(e.message || String(e)); return false; }
  }

  async _klick(ev) {
    const k = ev.target.closest("[data-a]");
    if (!k || k.disabled) return;
    const w = k.dataset.w, e = this._entwurf;
    switch (k.dataset.a) {
      case "tab": this._tab = w; this._zeichnen(); break;
      case "neuladen": await this._laden(); break;
      case "neu": this._oeffnen(null); break;
      case "oeffnen": this._oeffnen(this._rolle(w)); break;
      case "zurueck": this._entwurf = null; this._kopie = null; await this._laden(); break;
      case "kopieren": {
        // Aus der Liste zählt der gespeicherte Stand, beim Bearbeiten das, was gerade zu sehen ist.
        const quelle = w ? this._rolle(w) : e;
        if (!quelle) break;
        const name = w ? quelle.name : this._rolle(e.id)?.name || e.name;
        if (!w && JSON.stringify(e) !== this._ur && !confirm(`Die noch nicht gespeicherten Änderungen gehen in die Kopie über. „${name}“ selbst bleibt, wie sie gespeichert ist. Fortfahren?`)) break;
        this._oeffnen(quelle, name);
        break;
      }
      case "gruppen":
        this._verwalten = !this._verwalten;
        if (this._verwalten) this._zeichnen(); else await this._laden();
        break;
      case "gruppeneu": {
        const feld = this.shadowRoot.querySelector('[data-f="gruppeneu"]');
        const name = feld.value.trim();
        if (!name) { this._toast("Bitte erst einen Namen eingeben"); feld.focus(); break; }
        if (await this._tun(() => this._ws("gruppe_speichern", { name }), `Gruppe „${name}“ angelegt`)) await this._laden();
        break;
      }
      case "gruppeweg": {
        const g = (this._d.gruppen || []).find((x) => x.id === w);
        if (!g) break;
        const n = this._d.rollen.filter((x) => x.gruppe === g.id).length;
        const folge = !n ? "" : n === 1 ? " Die Rolle darin bleibt bestehen und steht danach unter „Ohne Gruppe“." : ` Die ${n} Rollen darin bleiben bestehen und stehen danach unter „Ohne Gruppe“.`;
        if (confirm(`Gruppe „${g.name}“ löschen?${folge}`) && await this._tun(() => this._ws("gruppe_loeschen", { gruppe: g.id }), "Gruppe gelöscht")) await this._laden();
        break;
      }
      case "modus":
        e.modus = w;
        for (const b of this.shadowRoot.querySelectorAll('[data-a="modus"]')) b.setAttribute("aria-pressed", b.dataset.w === w);
        break;
      case "reiter": this._reiter(k.dataset.d, w, k.getAttribute("aria-pressed") !== "true"); break;
      case "mitfreigeben": {
        const h = this._bedarf.hinweise[+w];
        if (h.reiter) this._reiter(h.dashboard, h.reiter, true); else { e.dashboards[h.dashboard] = true; this._dashboardsNeu(); }
        break;
      }
      case "ziel": {
        const feld = this.shadowRoot.querySelector('[data-f="zielname"]');
        const t = feld.value.trim().toLowerCase();
        const o = this._optionen().find(([id, n]) => n.toLowerCase() === t || id.toLowerCase() === t);
        if (!o) { this._toast(t ? "Dazu gibt es keinen Eintrag" : "Bitte erst einen Namen eingeben"); break; }
        const art = this._zielart || "area_id";
        if (!e.ziele.some((z) => z.art === art && z.id === o[0])) e.ziele.push({ art, id: o[0], recht: this.shadowRoot.querySelector('[data-f="zielrecht"]').value });
        feld.value = "";
        this.shadowRoot.querySelector('[data-teil="ziele"]').innerHTML = this._ziele();
        this._zeigeBedarf();
        break;
      }
      case "zielweg": e.ziele.splice(+w, 1); this.shadowRoot.querySelector('[data-teil="ziele"]').innerHTML = this._ziele(); this._zeigeBedarf(); break;
      case "speichern": {
        if (this._kopie && !e.benutzer.length && !confirm("Der Kopie ist noch kein Benutzer zugeordnet. Trotzdem speichern?")) break;
        k.disabled = true;
        const gut = await this._tun(() => this._ws("rolle_speichern", { rolle: e.id || null, daten: this._daten() }), e.modus === "aktiv" ? "Gespeichert. Die Rolle ist aktiv." : "Gespeichert. Die Rolle läuft zur Probe.");
        k.disabled = false;
        if (gut) { this._entwurf = null; this._kopie = null; await this._laden(); }
        break;
      }
      case "loeschen":
        if (confirm(`Rolle „${e.name}“ löschen? Die zugeordneten Benutzer haben danach wieder ihre Rechte von vorher.`) && await this._tun(() => this._ws("rolle_loeschen", { rolle: e.id }), "Rolle gelöscht")) { this._entwurf = null; await this._laden(); }
        break;
      case "auslesen": k.disabled = true; await this._tun(() => this._ws("neu_ermitteln"), "Dashboards neu ausgelesen"); await this._laden(); break;
      case "notaus":
        if (confirm("Alle Rollen in den Probelauf schalten? Danach wird nichts mehr gesperrt, bis du die Rollen wieder aktivierst.")) { await this._tun(() => this._ws("alle_in_probelauf"), "Alle Rollen laufen zur Probe"); await this._laden(); }
        break;
      case "sperren": {
        const b = this._d.benutzer.find((x) => x.id === w);
        if (confirm(`„${b.name}“ jetzt sperren? Offene Verbindungen enden sofort.`)) { await this._tun(() => this._ws("benutzer_sperren", { benutzer: w, sperren: true }), `„${b.name}“ ist gesperrt`); await this._laden(); }
        break;
      }
      case "entsperren": await this._tun(() => this._ws("benutzer_sperren", { benutzer: w, sperren: false }), "Sperre aufgehoben"); await this._laden(); break;
      case "leeren": await this._tun(() => this._ws("protokoll_leeren")); await this._laden(); break;
      case "erlauben": {
        const p = this._d.protokoll[+w], r = this._rolle(p.rollen[0]), v = p.vorschlag;
        if (!r) break;
        const was = v.feld === "ausnahmen" ? `${v.werte.join(", ")} ${v.recht === "bedienen" ? "bedienen" : "sehen"}` : v.werte.join(", ");
        if (!confirm(`Der Rolle „${r.name}“ erlauben: ${was}?`)) break;
        const daten = v.feld === "ausnahmen" ? { ausnahmen: { ...r.ausnahmen, ...Object.fromEntries(v.werte.map((x) => [x, v.recht])) } } : { [v.feld]: [...new Set([...r[v.feld], ...v.werte])] };
        await this._tun(() => this._ws("rolle_speichern", { rolle: r.id, daten }), `In „${r.name}“ freigegeben`);
        await this._laden();
        break;
      }
    }
  }
}
if (!customElements.get("rollen-rechte-seite")) customElements.define("rollen-rechte-seite", RollenRechteSeite);
