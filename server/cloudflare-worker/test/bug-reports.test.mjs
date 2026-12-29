import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import test from "node:test";
import { runInNewContext } from "node:vm";
import worker from "../src/index.js";

function environment() {
  const sqlite = new DatabaseSync(":memory:");
  sqlite.exec(readFileSync(new URL("../schema.sql", import.meta.url), "utf8"));
  sqlite.exec(`INSERT INTO licenses (code, plan, status, bound_hwid, created_at, note)
    VALUES ('TEST-CODE', 'lifetime', 'active', 'macrorivai-test-hwid', 0, '<reporter>')`);
  const DB = {
    prepare(sql) {
      const statement = sqlite.prepare(sql);
      const bound = (...args) => ({
        all: async () => ({ results: statement.all(...args) }),
        first: async () => statement.get(...args),
        run: async () => ({ meta: statement.run(...args) }),
      });
      return { ...bound(), bind: bound };
    },
  };
  return { DB, ADMIN_SECRET: "test-secret", sqlite };
}

const base = "https://example.test";
const adminHeaders = { Authorization: "Bearer test-secret" };
const id = "a".repeat(32);
const jpeg = Uint8Array.from([255, 216, 255, 192, 0, 11, 8, 0, 1, 0, 1, 1, 1, 17, 0, 255, 217]);
const report = {
  id, category: "Smart Deploy", source: "Detected", reason: "smart_remaining",
  code: "TEST-CODE", hwid: "macrorivai-test-hwid", description: "", diagnostics: "selected lines",
  counts: { troops: 39, spells: 0 }, app_version: "1.2.17", input_mode: "ADB",
  screenshot: Buffer.from(jpeg).toString("base64"),
};

test("report upload, deduplication, quota, admin access, deletion and expiry", async () => {
  const env = environment();
  const request = (path, init) => worker.fetch(new Request(base + path, init), env);
  const submit = (data) => request("/api/bug-reports", { method: "POST", body: JSON.stringify(data) });
  assert.equal((await submit({ ...report, screenshot: "PHN2Zz4=" })).status, 400);
  const oversizedJpeg = Uint8Array.from(jpeg);
  oversizedJpeg[9] = 255;
  assert.equal((await submit({ ...report, screenshot: Buffer.from(oversizedJpeg).toString("base64") })).status, 400);
  assert.equal((await submit({ ...report, diagnostics: "x".repeat(32_001) })).status, 400);
  assert.equal((await submit({ ...report, unused: "x".repeat(861_000) })).status, 400);
  assert.equal((await submit({ ...report, code: "WRONG-CODE" })).status, 403);
  assert.equal((await submit(report)).status, 201);
  assert.deepEqual(await (await submit(report)).json(), { ok: true, id });
  const detail = `/api/admin/bug-reports/${id}`;
  assert.equal((await request(detail + "/image")).status, 401);
  assert.equal((await request(detail)).status, 401);
  const list = await (await request("/api/admin/bug-reports", { headers: adminHeaders })).json();
  assert.equal(list.reports.length, 1);
  assert.equal(list.reports[0].reporter, "<reporter>");
  assert.ok(!("screenshot" in list.reports[0]));
  const data = (await (await request(detail, { headers: adminHeaders })).json()).report;
  assert.equal(data.image_count, 1);
  assert.equal(data.description, "");
  assert.deepEqual(JSON.parse(data.counts), { troops: 39, spells: 0 });
  assert.ok(!("owner" in data) && !("hwid" in data) && !("code" in data));
  const image = await request(detail + "/image", { headers: adminHeaders });
  assert.equal(image.headers.get("Content-Type"), "image/jpeg");
  assert.deepEqual(new Uint8Array(await image.arrayBuffer()), jpeg);
  for (let i = 0; i < 7; i++) {
    assert.equal((await submit({ ...report, source: "Manual", reason: "", id: String(i).repeat(32), screenshot: "" })).status, 201);
  }
  assert.equal((await submit({ ...report, id: "f".repeat(32) })).status, 201);
  assert.equal((await request(detail, { method: "DELETE", headers: adminHeaders })).status, 200);
  assert.equal((await request(detail, { headers: adminHeaders })).status, 404);
  env.sqlite.exec("UPDATE bug_reports SET received_at = 0");
  let scheduled;
  await worker.scheduled({}, env, { waitUntil: promise => { scheduled = promise; } });
  await scheduled;
  assert.equal(env.sqlite.prepare("SELECT count(*) AS n FROM bug_reports").get().n, 0);
  env.sqlite.close();
});

test("dashboard serves the report tab and valid embedded JavaScript", async () => {
  const html = await (await worker.fetch(new Request(base + "/admin"), {})).text();
  assert.match(html, /Bug Reports/);
  assert.match(html, /Copy Report/);
  assert.match(html, /collapseBugReport\(true\)/);
  assert.doesNotThrow(() => new Function(html.split("<script>")[1].split("</script>")[0]));
});

test("a full screenshot and long diagnostics survive upload and admin retrieval", async () => {
  const env = environment();
  const screenshot = Buffer.alloc(120_000);
  screenshot.set(jpeg);
  screenshot.set(jpeg.subarray(-2), screenshot.length - 2);
  const diagnostics = ("2026-12-09 10:17:46  Screen: " + "異".repeat(130) + "\n").repeat(220).slice(0, 31_980)
    + "\nFinal diagnostic";
  // The Python client JSON-escapes non-ASCII data before upload.
  const encoded = screenshot.toString("base64");
  const body = JSON.stringify({...report, diagnostics, screenshot: encoded, extra_screenshots: [encoded, encoded, encoded]})
    .replace(/[^\x00-\x7f]/g, ch => '\\u' + ch.charCodeAt(0).toString(16).padStart(4, '0'));
  assert.ok(body.length > 640_000);
  try {
    const result = await worker.fetch(new Request(base + "/api/bug-reports", {method: "POST", body}), env);
    assert.equal(result.status, 201);
    const detail = await worker.fetch(new Request(base + `/api/admin/bug-reports/${id}`, {headers: adminHeaders}), env);
    const saved = (await detail.json()).report;
    assert.equal(saved.diagnostics, diagnostics);
    assert.equal(saved.image_count, 4);
    const imagePath = base + `/api/admin/bug-reports/${id}/image?index=3`;
    assert.equal((await worker.fetch(new Request(imagePath), env)).status, 401);
    const image = await worker.fetch(new Request(imagePath, {headers: adminHeaders}), env);
    assert.deepEqual(Buffer.from(await image.arrayBuffer()), screenshot);
  } finally {
    env.sqlite.close();
  }
});

test("new detected abnormalities keep their own reason and diagnostics", async () => {
  const env = environment();
  const request = (path, init) => worker.fetch(new Request(base + path, init), env);
  const examples = [["ldplayer_popup", "ADB / LDPlayer"], ["unknown_screen", "Screen / Clicks"],
                    ["step_failed", "Crash / Freeze"], ["wall_price_unreadable", "Wall Upgrade"],
                    ["unexpected_battle_transition", "Battle / Auto End"]];
  try {
    for (const [index, [reason, category]] of examples.entries()) {
      const event = {...report, id: String(index).repeat(32), reason, category, diagnostics: `Detection ${index}`};
      const response = await request("/api/bug-reports", {method: "POST", body: JSON.stringify(event)});
      assert.equal(response.status, 201);
      const detail = await request(`/api/admin/bug-reports/${event.id}`, {headers: adminHeaders});
      const {report: saved} = await detail.json();
      assert.deepEqual([saved.reason, saved.category, saved.diagnostics], [reason, category, event.diagnostics]);
    }
  } finally {
    env.sqlite.close();
  }
});

test("expanded report categories and optional Other label reach the dashboard", async () => {
  const env = environment();
  const request = (path, init) => worker.fetch(new Request(base + path, init), env);
  const submit = (overrides) => request("/api/bug-reports", {method: "POST", body: JSON.stringify({
    ...report, source: "Manual", reason: "", screenshot: "", ...overrides,
  })});
  try {
    assert.equal((await submit({category: "Recorded Attack", other_category: "custom"})).status, 400);
    assert.equal((await submit({category: "Other", other_category: "x".repeat(81)})).status, 400);
    assert.equal((await submit({category: "Recorded Attack"})).status, 201);
    const otherId = "b".repeat(32);
    assert.equal((await submit({id: otherId, category: "Other", other_category: "  Clan   Castle  ",
                                description: "Button disappeared"})).status, 201);
    assert.equal((await submit({id: "c".repeat(32), category: "Other"})).status, 201);
    const detail = (await (await request(`/api/admin/bug-reports/${otherId}`, {headers: adminHeaders})).json()).report;
    assert.equal(detail.category, "Other · Clan Castle");
    assert.equal(detail.description, "Button disappeared");
    const {reports} = await (await request("/api/admin/bug-reports", {headers: adminHeaders})).json();
    assert.deepEqual(reports.map(item => item.category).sort(), ["Other", "Other · Clan Castle", "Recorded Attack"]);
  } finally {
    env.sqlite.close();
  }
});

test("report can collapse while loading and reopen without rendering stale details", async () => {
  const html = await (await worker.fetch(new Request(base + "/admin"), {})).text();
  const script = html.split("<script>")[1].split("</script>")[0];
  const pending = [];
  const button = {
    dataset: {reportToggle: id}, setAttribute(name, value) { this[name] = value; },
    focus() { this.focused = true; },
  };
  const elements = new Map();
  const ctx = {
    sessionStorage: {getItem: () => null},
    document: {getElementById(key) {
      if (!elements.has(key)) elements.set(key, {style: {}, removeAttribute() {}, querySelectorAll: () => [button]});
      return elements.get(key);
    }},
    fetch: () => new Promise(resolve => pending.push(resolve)),
  };
  const fixture = {id, category: "Other", source: "Manual", received_at: 100, counts: "{}"};
  const run = code => runInNewContext(code, ctx);
  const first = run(script + `\nTOKEN='authorized-admin'; REPORT_VIEW=true; openBugReport('${id}');`);
  assert.equal(button.textContent, "Collapse");
  assert.equal(button["aria-expanded"], "true");
  run("collapseBugReport(true);");
  assert.equal(button.textContent, "View");
  assert.equal(button.focused, true);
  const second = run(`openBugReport('${id}');`);
  pending[0]({json: async () => ({ok: true, report: {...fixture, description: "Stale"}})});
  await first;
  assert.equal(elements.get("reportDetails").style.display, "none");
  pending[1]({json: async () => ({ok: true, report: {...fixture, description: "Current"}})});
  await second;
  assert.equal(elements.get("reportDetails").style.display, "block");
  assert.match(elements.get("reportText").textContent, /Current/);
  run("collapseBugReport();");
  assert.equal(elements.get("reportDetails").style.display, "none");
  assert.equal(button["aria-expanded"], "false");
});

test("each attachment button copies only its own image as PNG", async () => {
  const html = await (await worker.fetch(new Request(base + "/admin"), {})).text();
  const script = html.split("<script>")[1].split("</script>")[0];
  const first = new Blob(["first"], {type: "image/jpeg"});
  const second = new Blob(["second"], {type: "image/jpeg"});
  const views = new Map();
  const written = [];
  let drawn;
  function element() {
    return {style: {}, children: [], textContent: "", setAttribute(name, value) { this[name] = value; },
      append(...children) { this.children.push(...children); }, appendChild(child) { this.append(child); },
      querySelectorAll: () => []};
  }
  const context = {
    sessionStorage: {getItem: () => null},
    document: {
      getElementById(id) {
        if (!views.has(id)) views.set(id, element());
        return views.get(id);
      },
      createElement(tag) {
        if (tag !== "canvas") return element();
        return {getContext: () => ({drawImage(bitmap) { drawn = bitmap.bytes; }}),
          toBlob(callback, type) { callback(new Blob([drawn], {type})); }};
      },
    },
    URL: {createObjectURL: () => "blob:fixture", revokeObjectURL() {}},
    async createImageBitmap(image) {
      return {width: 1, height: 1, bytes: await image.text(), close() {}};
    },
    navigator: {clipboard: {async write([item]) {
      assert.deepEqual(Object.keys(item.parts), ["image/png"]);
      const png = await item.parts["image/png"];
      assert.equal(png.type, "image/png");
      written.push(await png.text());
    }}},
    ClipboardItem: class { constructor(parts) { this.parts = parts; } },
    async fetch(path) {
      if (path.includes("/image")) return {ok: true, blob: async () => path.endsWith("?index=1") ? second : first};
      return {json: async () => ({ok: true, report: {id, category: "Other", source: "Manual", received_at: 100, image_count: 2}})};
    },
  };
  await runInNewContext(script + `\nTOKEN='authorized-admin'; REPORT_VIEW=true; openBugReport('${id}');`, context);
  const [attachment1, attachment2] = views.get("reportImages").children;
  const [copy1, status1] = attachment1.children[1].children;
  const [copy2, status2] = attachment2.children[1].children;
  assert.equal(copy1["aria-label"], "Copy image 1");
  assert.equal(copy2["aria-label"], "Copy image 2");
  await copy2.onclick();
  assert.deepEqual(written, ["second"]);
  assert.equal(status1.textContent, "");
  assert.equal(status2.textContent, "Image copied.");
  context.navigator.clipboard.write = async () => { throw new Error("denied"); };
  await copy1.onclick();
  assert.equal(copy1.disabled, false);
  assert.match(status1.textContent, /Check clipboard permission/);
});

test("copy builds complete plain text and rich text with the attached screenshot", async () => {
  const html = await (await worker.fetch(new Request(base + "/admin"), {})).text();
  const script = html.split("<script>")[1].split("</script>")[0];
  const status = {textContent: ""};
  const btn = {disabled: false};
  const photo = "data:image/jpeg;base64," + Buffer.from(jpeg).toString("base64");
  const fixture = {
    id, received_at: 1796785415, category: "Smart Deploy", source: "Detected", reason: "smart_remaining",
    app_version: "1.2.17", input_mode: "ADB", reporter: "<reporter>", description: "Lost troop <card>",
    diagnostics: "Diagnostic line 1\n".repeat(1900) + "Diagnostic line 2",
    counts: '{"troops":39,"spells":0}', has_image: 1, image_count: 2,
  };
  const clipboard = {
    parts: {},
    async write([item]) {
      for (const [type, blob] of Object.entries(item.parts)) this.parts[type] = await (await blob).text();
    },
    async writeText(text) { this.parts["text/plain"] = text; },
  };
  const ctx = {
    Blob, btn, sessionStorage: {getItem: () => null}, navigator: {clipboard},
    document: {getElementById: () => status},
    ClipboardItem: class { constructor(parts) { this.parts = parts; } },
    FileReader: class { readAsDataURL() { this.result = photo; this.onload(); } },
    async fetch(path, opts) {
      assert.equal(opts.headers.Authorization, "Bearer authorized-admin");
      return /\/image(?:\?|$)/.test(path) ? {ok: true, blob: async () => new Blob([jpeg], {type: "image/jpeg"})} :
        {json: async () => ({ok: true, report: fixture})};
    },
  };
  await runInNewContext(script + `\nTOKEN='authorized-admin'; copyBugReport('${id}', btn);`, {...ctx});
  assert.equal(status.textContent, "Report copied with 2 of 2 images.");
  assert.equal((clipboard.parts["text/html"].match(/<img /g) || []).length, 2);
  assert.equal(btn.disabled, false);
  const text = clipboard.parts["text/plain"];
  assert.ok(text.includes(fixture.diagnostics));
  for (const value of [id, "Received:", "Smart Deploy", "Detected", "1.2.17", "ADB", "<reporter>",
                       "Troops remaining: 39", "Spells remaining: 0", "Lost troop <card>", "Diagnostic line 2"]) {
    assert.ok(text.includes(value), value);
  }
  assert.match(text, /Received: [A-Z][a-z]+ \d{1,2}, \d{4}, /);
  const formatted = await runInNewContext(script + `\nfmtWordDateTime(1796785415);`, {...ctx});
  assert.match(formatted, /^[A-Z][a-z]+ \d{1,2}, \d{4}, \d{1,2}:\d{2}:\d{2}\s?(?:AM|PM)$/i);
  assert.ok(clipboard.parts["text/html"].includes(photo));
  assert.ok(clipboard.parts["text/html"].includes("Lost troop &lt;card&gt;"));

  delete clipboard.write;
  await runInNewContext(script + `\nTOKEN='authorized-admin'; copyBugReport('${id}', btn);`, {...ctx});
  assert.match(status.textContent, /Report text copied/);
  assert.equal(clipboard.parts["text/plain"], text);
});

test("resolved reports survive the 30-day cleanup and can be unresolved", async () => {
  const env = environment();
  const request = (path, init) => worker.fetch(new Request(base + path, init), env);
  const post = (path, body) => request(path, { method: "POST", headers: adminHeaders, body: JSON.stringify(body) });
  const other = "b".repeat(32);
  for (const rid of [id, other]) {
    assert.equal((await request("/api/bug-reports", { method: "POST", body: JSON.stringify({ ...report, id: rid }) })).status, 201);
  }
  const detail = `/api/admin/bug-reports/${id}`;
  assert.equal((await request(detail + "/resolve", { method: "POST", body: JSON.stringify({ resolved: true }) })).status, 401);
  assert.equal((await post(detail + "/resolve", { resolved: "yes" })).status, 400);
  assert.equal((await post(`/api/admin/bug-reports/${"c".repeat(32)}/resolve`, { resolved: true })).status, 404);
  assert.deepEqual(await (await post(detail + "/resolve", { resolved: true })).json(), { ok: true, resolved: 1 });
  env.sqlite.exec("UPDATE bug_reports SET received_at = 0");
  let scheduled;
  await worker.scheduled({}, env, { waitUntil: promise => { scheduled = promise; } });
  await scheduled;
  const list = await (await request("/api/admin/bug-reports", { headers: adminHeaders })).json();
  assert.deepEqual(list.reports.map(r => [r.id, r.resolved]), [[id, 1]]);
  assert.equal((await request(detail, { headers: adminHeaders })).status, 200);
  assert.equal((await request(detail + "/image", { headers: adminHeaders })).status, 200);
  assert.equal((await post(detail + "/resolve", { resolved: false })).status, 200);
  assert.equal((await request(detail, { headers: adminHeaders })).status, 404);
  env.sqlite.close();
});

test("admin dashboard shows Last online timestamp, separates Archive section, and uses popup modal for details", async () => {
  const html = await (await worker.fetch(new Request(base + "/admin"), {})).text();
  assert.match(html, /id="reportDetails" class="modal-bg report-modal-bg"/);
  assert.match(html, /class="modal report-modal"/);
  assert.match(html, /id="openReportsTab"/);
  assert.match(html, /id="archiveReportsTab"/);
  const script = html.split("<script>")[1].split("</script>")[0];
  const elements = new Map();
  const makeEl = (idName = "") => ({
    id: idName, style: {}, dataset: {}, classList: { classes: new Set(), toggle(c, on) { if (on) this.classes.add(c); else this.classes.delete(c); } },
    children: [], textContent: "", innerHTML: "", value: "", disabled: false,
    setAttribute(k, v) { this[k] = v; },
    append(...kids) { this.children.push(...kids); },
    appendChild(k) { this.children.push(k); return k; },
    replaceChildren(...kids) { this.children = kids; },
    querySelectorAll: () => [],
  });
  const doc = {
    getElementById(key) {
      if (!elements.has(key)) elements.set(key, makeEl(key));
      return elements.get(key);
    },
    createElement() {
      const el = makeEl();
      el.cells = [];
      el.insertCell = () => { const td = makeEl("td"); el.cells.push(td); el.append?.(td); return td; };
      el.append = (...kids) => el.children.push(...kids);
      return el;
    },
  };
  const ctx = {
    sessionStorage: {getItem: () => null},
    document: doc,
    fetch: async () => ({json: async () => ({ok: true, reports: [
      {id: "open1", received_at: 1796785415, category: "Smart Deploy", source: "Detected", app_version: "1.2.22", input_mode: "ADB", reporter: "Jhett", resolved: 0},
      {id: "arch1", received_at: 1796785000, category: "Crash / Freeze", source: "Detected", app_version: "1.2.21", input_mode: "ADB", reporter: "PC", resolved: 1},
    ]})}),
  };
  await runInNewContext(
    script + `\n(async () => {
      render([{code:'TEST-1',plan:'weekly',status:'active',last_seen_at:1796785415,verify_count:5,use_count:1,play_count:2,bound_hwid:'abc',device_label:'PC1'}], 1796785500);
      TOKEN='authorized-admin'; REPORT_VIEW=true;
      await refreshBugReports();
      globalThis.__openCount = document.getElementById('reportRows').children.length;
      globalThis.__openActsDisplay = document.getElementById('openReportBulkActs').style.display;
      showReportSection(true);
      globalThis.__archCount = document.getElementById('reportRows').children.length;
      globalThis.__archHeader = document.getElementById('reportRows').children[0].cells[0].textContent;
      globalThis.__archActsDisplay = document.getElementById('openReportBulkActs').style.display;
    })()`,
    ctx
  );
  const rowsHtml = elements.get("rows").innerHTML;
  assert.match(rowsHtml, /Last online: [A-Z][a-z]+ \d{1,2}, \d{4}, /);
  assert.match(rowsHtml, /Used 1x · Played 2x/);

  assert.equal(elements.get("openReportsTab").textContent, "Open (1)");
  assert.equal(elements.get("archiveReportsTab").textContent, "Archive (1)");
  assert.equal(ctx.__openCount, 1);
  assert.equal(ctx.__openActsDisplay, "flex");
  assert.equal(ctx.__archCount, 2);
  assert.equal(ctx.__archHeader, "Crash / Freeze (1)");
  assert.equal(ctx.__archActsDisplay, "none");
});
