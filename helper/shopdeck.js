// SnapSTL Helper on ShopDeck (2.5, SnapSTL 0.33): shipping labels, in the person's own signed-in Chrome.
//
// It runs on pro.shopdeck.com and only works when SnapSTL has a label job (Print → Completed → Print label).
// It never signs in: on a login page it tells SnapSTL, which waits for a person to sign in and press Continue.
// SnapSTL decides every step; this page only reports what it sees and does what SnapSTL answers:
//   find the order (Print list, else Expired AWB; Single or Clubbed tab) → report it (SnapSTL compares the
//   clubbed id, sub-orders, SKUs with the report) → Regenerate (expired) → change the courier (first one
//   offered from Settings' list; Save → Yes, Change; the AWB must change) → wait (SnapSTL's time) → find again
//   and report (AWB and courier must still match) → press Label (the PDF goes to Downloads; SnapSTL checks it).
// Anything unexpected stops the job with the reason; nothing is retried by itself.
// 2.7 (SnapSTL 0.36.2): Regenerate's "Re-Generate AWB" box is confirmed (SnapSTL checks its words first), then
// the order is looked for in Print again after SnapSTL's wait. A label PDF with an old AWB: the order is found
// in Pack (Single / Clubbed), SnapSTL checks the AWB there, and the label is downloaded from Pack (Print ▾ → label).
// An order found in Pack not on Bluedart Air: Logistic is opened; Bluedart Air offered → changed (Yes,Change sends it
// back to Print, then the usual Print flow), else the panel is closed unsaved and the label printed on its courier.
// 2.7.3 (SnapSTL 0.43.2): before Save, the panel's address boxes are read; a box with an error (Street/Area "At least
// 20 characters required") or Save greyed out → SnapSTL is told and the panel closed unsaved (no Save, no wait).
// After a person confirmed a longer Street/Area in SnapSTL, exactly that text is typed in (SnapSTL checks it).
// ShopDeck's "Error From ClickPost while reassigning logistic partner" after Yes,Change → SnapSTL is told (refused)
// and picks the next courier; no new AWB in time → SnapSTL is told (no_awb) and looks at the order again.
(() => {
  if (window.top !== window) return;

  const PRINT = "/orders/process-orders/non-dispatched";
  const EXPIRED = "/orders/process-orders/expired-awb";
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const bg = (type, data = {}) => chrome.runtime.sendMessage({ type, ...data });
  const txt = (e) => ((e && (e.innerText || e.textContent)) || "").trim();
  const shown = (e) => !!(e && e.offsetParent !== null);
  const buttons = (label) => [...document.querySelectorAll("button")].filter((b) => shown(b) && txt(b) === label);
  const buttonStarting = (p) => [...document.querySelectorAll("button")].find((b) => shown(b) && txt(b).startsWith(p));
  const leaves = (root) => [...root.querySelectorAll("*")].filter((e) => e.childElementCount === 0 && shown(e));
  const courierKey = (s) => (s || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
  async function until(fn, ms, every = 250) {
    const end = Date.now() + ms;
    while (Date.now() < end) {
      try { const v = fn(); if (v) return v; } catch { /* page still changing */ }
      await sleep(every);
    }
    return null;
  }
  const onLoginPage = () => /\/login/i.test(location.pathname) || /Recent Logins/.test(document.body.innerText || "");
  const onOrders = () => location.pathname.startsWith("/orders/process-orders") &&
    /Process Orders/.test(document.body.innerText || "");

  // ---------- reading the list ----------
  // The search shows one order (Single) or one clubbed group: read the results area under the table header.
  function readResults(where, tab) {
    const t = document.body.innerText || "";
    const seen = { where, tab, count: "0", club: "", sub: "", ids: [], skus: [], awb: "", partner: "" };
    const i = t.search(/Orders\s+\d+\s+Product/);
    if (i < 0) return seen;
    const r = t.slice(i);
    seen.count = (r.match(/^Orders\s+(\d+)/) || [])[1] || "0";
    seen.club = (r.match(/Clubbed Orders\s+ID:\s*(NC[A-Z0-9]+)/) || [])[1] || "";
    seen.sub = (r.match(/Sub-Orders\s+(\d+)/) || [])[1] || "";
    seen.ids = [...new Set(r.match(/\bNS[0-9A-F]{16}\b/g) || [])];
    seen.skus = (r.match(/SKU ID:\s*\S+/g) || []).map((s) => s.replace(/SKU ID:\s*/, ""));
    const awbs = [...new Set((r.match(/AWB:\s*\d+/g) || []).map((s) => s.replace(/\D/g, "")))];
    seen.awb = awbs.length === 1 ? awbs[0] : "";
    const partners = [...new Set((r.match(/Partner:\s*[^\n]+/g) || []).map((s) => s.replace(/Partner:\s*/, "").trim()))];
    seen.partner = partners.length === 1 ? partners[0] : partners.join(" / ");
    return seen;
  }

  // ---------- moving around the Process Orders page ----------
  async function openList(where) {  // "print" / "pack" (Non-Dispatched Orders) or "expired"
    const path = where === "expired" ? EXPIRED : PRINT;
    if (location.pathname !== path) {
      const label = where === "expired" ? "Expired AWB Orders (" : "Non-Dispatched Orders (";
      const tabEl = [...document.querySelectorAll("span,div,a")].find((e) => e.childElementCount === 0 && txt(e).startsWith(label));
      if (!tabEl) throw new Error(`Can't find the "${label.trim()}" tab — the ShopDeck page may have changed`);
      tabEl.click();
      if (!(await until(() => location.pathname === path, 15000))) throw new Error(`ShopDeck didn't open ${label.trim()}`);
      await sleep(2000);
    }
    if (where !== "expired") {
      const p = buttons(where === "pack" ? "Pack" : "Print")[0];
      if (!p) throw new Error(`Can't find the ${where === "pack" ? "Pack" : "Print"} button (Print / Pack / Handover)`);
      p.click();
      await sleep(where === "pack" ? 1500 : 800);
    }
  }

  async function chooseTab(tab) {  // "Single" or "Clubbed"
    const b = buttonStarting(`${tab} (`);
    if (!b) throw new Error(`Can't find the ${tab} tab`);
    b.click();
    await sleep(1500);
  }

  const noResult = () => /No result found/i.test(document.body.innerText || "");
  const showsId = (id) => {  // the order (or clubbed ID) in the results under the table header
    const t = document.body.innerText || "";
    const i = t.search(/Orders\s+\d+\s+Product/);
    return i >= 0 && t.slice(i).includes(id);
  };

  const headCount = () => {  // "Orders NN Product": how many orders the list shows
    const m = (document.body.innerText || "").match(/Orders\s+(\d+)\s+Product/);
    return m ? Number(m[1]) : -1;
  };

  const setNative = (input, value) => {
    const proto = input instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value").set.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  };

  async function search(id) {
    const input = await until(() => document.querySelector('input[placeholder="Enter Value"]'), 10000);
    if (!input) throw new Error("Can't find the search box");
    // the search field must be "Order Id" (Expired AWB starts on "Expired AWB")
    const toggles = [...document.querySelectorAll("[role=combobox]")];
    const field = toggles.find((c) => /InputSearch/.test(String(c.parentElement && c.parentElement.className))) || toggles[0];
    if (!field) throw new Error("Can't find the search field picker");
    if (txt(field) !== "Order Id") {
      field.click();
      const opt = await until(() => [...document.querySelectorAll("[role=option]")].find((o) => txt(o) === "Order Id"), 5000);
      if (!opt) throw new Error('Can\'t choose "Order Id" in the search field');
      opt.click();
      await sleep(500);
      if (txt(field) !== "Order Id") throw new Error('The search field didn\'t change to "Order Id"');
    }
    const enter = (v) => {
      input.focus();
      setNative(input, "");
      setNative(input, v);
      for (const type of ["keydown", "keypress", "keyup"]) {
        input.dispatchEvent(new KeyboardEvent(type, { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true }));
      }
    };
    // 2.6: "not in this list" only on ShopDeck's own "No result found" for THIS search. A list that already says
    // so looks the same after a search that finds nothing, so show the whole list first.
    let empty = false;
    if (noResult()) {
      enter("");
      empty = !(await until(() => !noResult(), 6000));  // still nothing: this list is empty
    }
    // the order counts as found only once the list narrowed to it (a full list may show it too)
    const full = headCount();
    const hit = () => showsId(id) && (headCount() <= 1 || (full > 0 && headCount() < full));
    enter(id);
    if (empty) {
      await sleep(2500);
      if (hit()) { await sleep(800); return "found"; }
      if (noResult()) return "none";
    } else {
      const ans = await until(() => (hit() ? "found" : noResult() ? "none" : null), 20000, 200);
      if (ans) {
        await sleep(800);  // let the result settle, then read it again
        if (hit()) return "found";
        if (noResult()) return "none";
      }
    }
    throw new Error("ShopDeck's search didn't answer (neither the order nor No result found) — keep the ShopDeck tab in front");
  }

  async function find(job) {
    const tab = job.clubbed ? "Clubbed" : "Single";
    const why = [];
    for (const where of ["print", "expired", "pack"]) {
      await openList(where);
      await chooseTab(tab);
      if ((await search(job.search)) === "found") return readResults(where, tab.toLowerCase());
      why.push(`${{ print: "Print", expired: "Expired AWB", pack: "Pack" }[where]}: No result found`);
    }
    return { where: "none", why: why.join("; ") };
  }

  async function findPack(job) {  // 2.7: after Label was pressed the order sits in Pack
    const tab = job.clubbed ? "Clubbed" : "Single";
    await openList("pack");
    await chooseTab(tab);
    if ((await search(job.search)) === "found") return readResults("pack", tab.toLowerCase());
    return { where: "none", why: "Pack: No result found" };
  }

  // ---------- actions (each only after SnapSTL said so) ----------
  async function regenerate(job) {
    const b = buttons("Regenerate");
    if (b.length !== 1) throw new Error(`Expected one Regenerate button, found ${b.length}`);
    const ok = await bg("sd_step", { job_id: job.id, step: "regenerating" });
    if (!ok || ok.do !== "go") return;
    b[0].click();
    // 2.7: ShopDeck asks "Re-Generate AWB — New AWB for this order will be created" [Cancel] [Confirm]
    const yes = await until(() => buttons("Confirm")[0] || buttons("Yes")[0], 10000);
    if (yes) {
      const box = dialogOf(yes);
      const c = await bg("sd_step", { job_id: job.id, step: "confirming",
        data: { text: txt(box).slice(0, 400), button: txt(yes) } });
      if (!c || c.do !== "go") return;  // SnapSTL stopped the job (not the box it knows)
      yes.click();
      if (!(await until(() => !box.isConnected || !shown(yes), 15000))) {
        throw new Error("The Re-Generate AWB box didn't close after Confirm — check the order on ShopDeck by hand");
      }
      const r = await bg("sd_step", { job_id: job.id, step: "regenerated" });
      if (r && r.wait_until) await sleep(Math.max(0, (r.wait_until - r.now) * 1000) + 300);
      return;  // the next look is in Print (SnapSTL: found_again)
    }
    const end = Date.now() + (job.regenerate_timeout_s || 180) * 1000;
    while (Date.now() < end) {
      await sleep(8000);
      if (buttons("Yes").length || buttons("Confirm").length) {
        throw new Error("Regenerate asked for a confirmation SnapSTL doesn't know — finish it by hand on ShopDeck");
      }
      if ((await search(job.search)) === "none") {  // gone from Expired AWB (ShopDeck said No result found)
        await bg("sd_step", { job_id: job.id, step: "regenerated" });
        return;
      }
    }
    throw new Error("Regenerate didn't finish in time — the order is still in Expired AWB (regenerate it by hand)");
  }

  function dialogOf(btn) {  // the box around a dialog's button (role=dialog / a modal), else a few levels up
    const d = btn.closest('[role=dialog],[role=alertdialog],[aria-modal=true],[class*=modal i],[class*=dialog i]');
    if (d) return d;
    let e = btn;
    for (let i = 0; i < 4 && e.parentElement; i++) e = e.parentElement;
    return e;
  }

  function drawer() {
    const h = leaves(document.body).find((e) => txt(e) === "Edit Logistics");
    if (!h) return null;
    let d = h;
    for (let i = 0; i < 12 && d; i++) {
      d = d.parentElement;
      if (d && /Available delivery partner/.test(txt(d)) && buttons("Save").some((b) => d.contains(b))) return d;
    }
    return null;
  }

  function offered(d) {
    // courier cards after the "Available delivery partner" heading (the "Current" card comes before it)
    const all = leaves(d);
    const h = all.findIndex((e) => txt(e) === "Available delivery partner");
    if (h < 0) return [];
    return all.slice(h + 1).filter((e) => /^[A-Z0-9]+(?:_[A-Z0-9]+)*$/.test(txt(e)) && txt(e).length > 3);
  }

  async function openLogistics() {  // the Edit Logistics panel with every courier shown → [panel, more()]
    const b = buttons("Logistic");
    if (b.length !== 1) throw new Error(`Expected one Logistic button, found ${b.length}`);
    b[0].click();
    const d = await until(drawer, 10000);
    if (!d) throw new Error("The Edit Logistics panel didn't open");
    // 2.5.1: Show more is a button with an icon inside (not a leaf); Bluedart is often only behind it
    await until(() => offered(d).length, 8000);
    const more = () => [...d.querySelectorAll("button")].find((x) => shown(x) &&
      (x.dataset.sdEvent === "showMoreShippingPartner" || /^show more$/i.test(txt(x))));
    for (let i = 0; i < 3 && more(); i++) {
      more().click();
      await until(() => !more(), 5000);
    }
    if (more()) throw new Error("Show more didn't open in the Edit Logistics panel — couriers may be hidden");
    await sleep(800);
    return [d, more];
  }

  // ---------- 2.7.3: the address boxes in Edit Logistics ----------
  const ERR = /required|at least|invalid|enter a valid|must be|not allowed/i;
  function addressFields(d) {  // [{label, value, error, input}] — every text box in the panel
    const ins = [...d.querySelectorAll("input,textarea")]
      .filter((i) => shown(i) && !/^(radio|checkbox|hidden|button|submit)$/i.test(i.type || ""));
    const inside = (e) => [...e.querySelectorAll("input,textarea")].filter((i) => ins.includes(i)).length;
    return ins.map((input) => {
      let box = input;  // the biggest box around this input holding no other input: its label and error
      while (box.parentElement && box.parentElement !== d && inside(box.parentElement) === 1) box = box.parentElement;
      const words = leaves(box).map(txt).filter((t) => t && !/^\*+$/.test(t));
      const error = words.find((t) => ERR.test(t) && t.length < 120) || "";
      const label = words.find((t) => t !== error && t !== "+91" && t !== input.value) ||
        input.getAttribute("aria-label") || input.name || "";
      const value = input.value || (input.disabled || input.readOnly ? input.placeholder || "" : "");
      return { label: label.replace(/\*+$/, "").trim(), value, error, input };
    });
  }

  async function fillStreet(job, d) {  // the Street/Area a person confirmed in SnapSTL, typed in exactly
    if (!job.street_fix) return true;
    const f = addressFields(d).find((x) => /street|area|colony|locality/i.test(x.label));
    if (!f) throw new Error("Can't find the Street/Area box in the Edit Logistics panel");
    f.input.focus();
    setNative(f.input, job.street_fix);
    f.input.dispatchEvent(new Event("blur", { bubbles: true }));
    f.input.dispatchEvent(new FocusEvent("focusout", { bubbles: true }));
    await sleep(800);
    const now = addressFields(d).find((x) => x.input === f.input);
    const r = await bg("sd_step", { job_id: job.id, step: "filled",
      data: { street: f.input.value, error: (now && now.error) || "" } });
    return !!(r && r.do === "go");
  }

  // ShopDeck's red error box after Yes,Change (seen 2026-11-29): "Error From ClickPost while reassigning logistic
  // partner: Error: Courier partner response is unprocessable Reference Number: NS…"
  const REFUSED = /ClickPost|reassign\w* logistic partner|unprocessable/i;
  const refusals = () => leaves(document.body).filter((e) => REFUSED.test(txt(e)));
  function newRefusal(before) {
    const e = refusals().find((x) => !before.has(x));
    if (!e) return "";
    let box = e;  // the whole message, not one line of it
    for (let i = 0; i < 3 && box.parentElement && txt(box.parentElement).length < 400; i++) box = box.parentElement;
    return txt(box).replace(/\s+/g, " ").slice(0, 300);
  }

  async function addressStop(job, d, save) {  // true: ShopDeck won't save — told SnapSTL, panel closed unsaved
    await sleep(300);
    const fields = addressFields(d).map(({ input, ...f }) => f);
    const off = !!save.disabled || save.getAttribute("aria-disabled") === "true";
    if (!off && !fields.some((f) => f.error)) return false;
    await bg("sd_step", { job_id: job.id, step: "address", data: { fields, save_disabled: off } });
    location.reload();
    return true;
  }

  async function logistic(job, tab) {
    const [d, more] = await openLogistics();
    const cards = offered(d);
    let pick = null;
    for (const c of job.couriers) {
      pick = cards.find((e) => courierKey(txt(e)) === courierKey(c));
      if (pick) break;
    }
    if (!pick) {
      const gone = (job.refused || []).length ? `; refused for this label: ${job.refused.join(", ")}` : "";
      throw new Error(`None of the couriers in Settings is offered (ShopDeck offers: ${cards.map(txt).join(", ") || "none"}${gone})`);
    }
    const courier = txt(pick);
    const ok = await bg("sd_step", { job_id: job.id, step: "saving", data: { courier, offered: cards.map(txt), more_hidden: !!more() } });
    if (!ok || ok.do !== "go") return;
    if (!(await fillStreet(job, d))) return;
    pick.click();
    await sleep(600);
    const save = [...d.querySelectorAll("button")].find((x) => shown(x) && txt(x) === "Save");
    if (!save) throw new Error("Can't find Save in the Edit Logistics panel");
    if (await addressStop(job, d, save)) return;
    const before = new Set(refusals());
    save.click();
    const yes = await until(() => buttons("Yes,Change")[0] || buttons("Yes, Change")[0] || newRefusal(before), 8000);
    if (yes && typeof yes !== "string") yes.click();
    // the card shows the new AWB once ShopDeck has it; ClickPost may refuse the courier instead
    const out = await until(() => {
      const err = newRefusal(before);
      if (err) return { err };
      if (drawer()) return null;
      const s = readResults("print", tab);
      return s.awb && s.awb !== job.old_awb ? { s } : null;
    }, 60000, 1000);
    if (!out || out.err) {
      await bg("sd_step", { job_id: job.id, step: out ? "refused" : "no_awb", data: { courier, message: out ? out.err : "" } });
      location.reload();  // SnapSTL looks at the order again / tries the next courier
      return;
    }
    const seen = out.s;
    await bg("sd_step", { job_id: job.id, step: "saved", data: { awb: seen.awb, courier: seen.partner || courier } });
  }

  async function pressLabel(job, tab) {
    const b = buttons("Label");
    if (b.length !== 1) throw new Error(`Expected one Label button, found ${b.length}`);
    const s = readResults("print", tab);  // nothing changed since SnapSTL's check?
    if (s.awb !== job.new_awb) throw new Error(`The AWB on the page is ${s.awb || "unreadable"}, expected ${job.new_awb}`);
    // ShopDeck opens the label in a new window; Chrome blocks it as a pop-up when the helper clicks
    const pop = await bg("sd_popups");
    if (!pop || !pop.ok) throw new Error(`Pop-ups for ShopDeck are blocked in Chrome (${(pop && pop.error) || "can't allow them"}) — allow them, then try again`);
    const ok = await bg("sd_step", { job_id: job.id, step: "pressing" });
    if (!ok || ok.do !== "go") return;
    b[0].click();
    await sleep(1500);
    await bg("sd_step", { job_id: job.id, step: "pressed" });
  }

  // 2.7: in Pack the row's Print ▾ opens a menu; the label is its one label option
  const LABEL_OPTION = /^(print\s+|download\s+)?(shipping\s+)?label$/i;
  function rowPrint() {  // the order row's Print ▾ (not the Print / Pack / Handover switch at the top)
    const lg = buttons("Logistic");
    if (lg.length !== 1) return null;
    let e = lg[0];
    for (let i = 0; i < 8 && e.parentElement; i++) {
      e = e.parentElement;
      const p = [...e.querySelectorAll("button")].filter((b) => shown(b) && txt(b) === "Print");
      if (p.length === 1 && !buttons("Pack").some((x) => e.contains(x))) return p[0];
      if (p.length > 1) return null;
    }
    return null;
  }

  async function packLabel(job, tab) {
    const s = readResults("pack", tab);
    if (s.awb !== job.new_awb) throw new Error(`The AWB in Pack is ${s.awb || "unreadable"}, expected ${job.new_awb}`);
    const pb = rowPrint();
    if (!pb) throw new Error("Can't find the order's Print ▾ button in Pack");
    // 2.7.1 (2.7.0 found "nothing opened": only a click was sent): the whole press (pointer-down … click), then a
    // second click, then hover; the menu's items are judged by their box on screen (pop-ups may be fixed)
    const seen = (e) => {
      const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
      return r.width > 0 && r.height > 0 && cs.visibility !== "hidden" && cs.display !== "none" && Number(cs.opacity || 1) > 0;
    };
    const onScreen = () => [...document.body.querySelectorAll("*")].filter((e) => e.childElementCount === 0 && txt(e) && seen(e));
    const before = new Set(onScreen());
    const press = (e) => {
      const o = { bubbles: true, cancelable: true, view: window, button: 0, buttons: 1 };
      e.dispatchEvent(new PointerEvent("pointerdown", { ...o, pointerType: "mouse" }));
      e.dispatchEvent(new MouseEvent("mousedown", o));
      e.dispatchEvent(new PointerEvent("pointerup", { ...o, pointerType: "mouse", buttons: 0 }));
      e.dispatchEvent(new MouseEvent("mouseup", { ...o, buttons: 0 }));
      e.dispatchEvent(new MouseEvent("click", { ...o, buttons: 0 }));
    };
    const fresh = () => { const f = onScreen().filter((e) => !before.has(e)); return f.length ? f : null; };
    press(pb);
    let opts = await until(fresh, 3000);
    if (!opts) {  // opened on pointer-down and closed again by the click: one more click opens it
      pb.click();
      opts = await until(fresh, 2000);
    }
    if (!opts) {  // a menu that opens on hover
      for (const t of ["pointerover", "pointerenter", "mouseover", "mouseenter"]) pb.dispatchEvent(new MouseEvent(t, { bubbles: true, view: window }));
      opts = await until(fresh, 3000);
    }
    const texts = [...new Set((opts || []).map(txt))].slice(0, 20);
    const hits = (opts || []).filter((e) => LABEL_OPTION.test(txt(e)));
    if (hits.length !== 1) {
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      throw new Error(`Expected one label option under Print ▾ in Pack, found ${hits.length} (menu: ${texts.join(" | ") || "nothing opened"})`);
    }
    const pop = await bg("sd_popups");
    if (!pop || !pop.ok) throw new Error(`Pop-ups for ShopDeck are blocked in Chrome (${(pop && pop.error) || "can't allow them"}) — allow them, then try again`);
    const ok = await bg("sd_step", { job_id: job.id, step: "pressing", data: { where: "pack", option: txt(hits[0]), menu: texts } });
    if (!ok || ok.do !== "go") return;
    hits[0].click();
    await sleep(1500);
    await bg("sd_step", { job_id: job.id, step: "pressed" });
  }

  async function packLogistic(job, tab) {  // not on Bluedart Air in Pack: SnapSTL decides change or keep
    const current = readResults("pack", tab).partner;
    const [d, more] = await openLogistics();
    const cards = offered(d);
    const ans = await bg("sd_step", { job_id: job.id, step: "pack_offered",
      data: { offered: cards.map(txt), more_hidden: !!more(), current } });
    if (!ans) return;
    if (ans.do === "keep") { location.reload(); return; }  // close the panel unsaved; the label comes next
    if (ans.do !== "change") return;
    if (!(await fillStreet(job, d))) return;
    const pick = cards.find((e) => courierKey(txt(e)) === courierKey(ans.courier));
    if (!pick) throw new Error(`${ans.courier} disappeared from the Edit Logistics panel`);
    pick.click();
    await sleep(600);
    const save = [...d.querySelectorAll("button")].find((x) => shown(x) && txt(x) === "Save");
    if (!save) throw new Error("Can't find Save in the Edit Logistics panel");
    if (await addressStop(job, d, save)) return;
    const before = new Set(refusals());
    save.click();
    const yes = await until(() => buttons("Yes,Change")[0] || buttons("Yes, Change")[0], 8000);
    if (!yes) throw new Error("ShopDeck didn't ask Yes,Change after Save in Pack — check the order by hand");
    yes.click();
    const fin = await until(() => newRefusal(before) || (!drawer() && !shown(yes) ? "ok" : null), 20000);
    if (fin && fin !== "ok") {
      await bg("sd_step", { job_id: job.id, step: "refused", data: { courier: ans.courier, message: fin } });
      location.reload();  // SnapSTL: the label on the courier the order has
      return;
    }
    if (!fin) throw new Error("The courier change in Pack didn't finish — check the order on ShopDeck by hand");
    const r = await bg("sd_step", { job_id: job.id, step: "pack_saved" });
    if (r && r.wait_until) await sleep(Math.max(0, (r.wait_until - r.now) * 1000) + 300);
  }

  // ---------- the loop ----------
  // 2.6: a heartbeat while a job is on, also while waiting — SnapSTL stops a job whose tab goes quiet
  // (Chrome slows background tabs to about once a minute and freezes them later).
  let current = null;
  const beat = () => { if (current) bg("sd_alive", { job_id: current, visible: document.visibilityState }).catch(() => {}); };
  setInterval(beat, 8000);
  document.addEventListener("visibilitychange", beat);
  let busy = false;
  async function tick() {
    if (busy) return;
    busy = true;
    let job = null;
    try {
      const r = await bg("sd_next");
      if (!r || r.error || !r.job) {  // nothing to do, another tab works, labels off, sign-in or PDF awaited
        if (!(r && (r.login || r.waiting))) current = null;
        return;
      }
      job = r.job;
      if (current !== job.id) { current = job.id; beat(); }
      if (onLoginPage()) { await bg("sd_login", { job_id: job.id }); return; }
      if (!location.pathname.startsWith("/orders/process-orders")) { location.assign(PRINT); return; }  // resumes after loading
      if (!(await until(onOrders, 20000))) { await bg("sd_login", { job_id: job.id }); return; }
      const tab = job.clubbed ? "clubbed" : "single";
      // 2.7: SnapSTL's wait after Regenerate / before Pack (the heartbeat keeps going meanwhile)
      if (["found_again", "pack", "moved"].includes(job.step) && job.wait_until && job.wait_until > job.now) {
        await sleep(Math.min(30, job.wait_until - job.now) * 1000 + 300);
        return;
      }
      if (["pack", "packlabel", "packlogistic"].includes(job.step)) {
        const seen = await findPack(job);
        const ans = await bg("sd_seen", { job_id: job.id, seen });
        if (!ans || ans.error && ans.do !== "stop") throw new Error((ans && ans.error) || "SnapSTL didn't answer");
        if (ans.do === "packlabel") await packLabel({ ...job, new_awb: job.new_awb || seen.awb }, tab);
        else if (ans.do === "packlogistic") await packLogistic(job, tab);
        return;
      }
      if (job.step === "regenerate") { await regenerate(job); return; }
      if (job.step === "logistic") { await logistic(job, tab); return; }
      if (job.step === "regenerating") {
        throw new Error("The page reloaded while regenerating — check the order on ShopDeck by hand");
      }
      // find / found_again / saving (reloaded mid-Save) / wait / label: find it and let SnapSTL compare
      const seen = await find(job);
      const ans = await bg("sd_seen", { job_id: job.id, seen });
      if (!ans || ans.error && ans.do !== "stop") throw new Error((ans && ans.error) || "SnapSTL didn't answer");
      if (ans.do === "regenerate") await regenerate({ ...job, step: "regenerate" });
      else if (ans.do === "logistic") await logistic({ ...job, old_awb: seen.awb }, tab);
      else if (ans.do === "wait") await sleep(Math.max(0, (ans.wait_until - ans.now) * 1000) + 500);
      else if (ans.do === "label") await pressLabel(job, tab);
      else if (ans.do === "packlabel") await packLabel({ ...job, new_awb: job.new_awb || seen.awb }, tab);  // found in Pack
      else if (ans.do === "packlogistic") await packLogistic(job, tab);
      // "stop": SnapSTL stopped the job and shows why
    } catch (e) {
      if (job) await bg("sd_fail", { job_id: job.id, error: String((e && e.message) || e) }).catch(() => {});
    } finally {
      busy = false;
    }
  }
  setTimeout(tick, 2500);
  setInterval(tick, 4000);
})();
