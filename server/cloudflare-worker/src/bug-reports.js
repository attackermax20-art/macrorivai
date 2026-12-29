const CATEGORIES = new Set([
  "Smart Deploy", "Recorded Attack", "Loot Search", "Battle / Auto End",
  "Wall Upgrade", "Stop / Shutdown", "ADB / LDPlayer", "Screen / Clicks",
  "Settings / Presets", "Install / Update", "Login / License", "Crash / Freeze", "Other",
]);
const REASONS = new Set([
  "smart_no_cards", "smart_remaining", "smart_error", "macro_stopped",
  "ldplayer_popup", "unknown_screen", "step_failed", "wall_price_unreadable",
  "unexpected_battle_transition",
]);
const MAX_OTHER_CATEGORY = 80;
// Four base64 screenshots and JSON-escaped diagnostics fit in the same request.
const MAX_BODY = 860_000;
const MAX_DIAGNOSTICS = 32_000;
const MAX_IMAGE = 120_000;
const MAX_ATTACHMENTS = 4;
const RETAIN_SECONDS = 30 * 86400;
const ID = /^[a-f0-9]{32}$/;

function failure(json, status, error) {
  return json({ ok: false, error }, status);
}

async function readBoundedJson(request) {
  if (!request.body || Number(request.headers.get("Content-Length")) > MAX_BODY) return null;
  const reader = request.body.getReader();
  const chunks = [];
  let total = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > MAX_BODY) {
        await reader.cancel();
        return null;
      }
      chunks.push(value);
    }
    const bytes = new Uint8Array(total);
    let offset = 0;
    for (const chunk of chunks) {
      bytes.set(chunk, offset);
      offset += chunk.byteLength;
    }
    return JSON.parse(new TextDecoder().decode(bytes));
  } catch {
    return null;
  } finally {
    reader.releaseLock();
  }
}

function jpegBytes(value) {
  if (typeof value !== "string" || value.length > Math.ceil(MAX_IMAGE / 3) * 4) return null;
  try {
    const bytes = Uint8Array.from(atob(value), c => c.charCodeAt(0));
    if (bytes.length > MAX_IMAGE || bytes.length < 4 || bytes[0] !== 255 || bytes[1] !== 216 ||
        bytes[2] !== 255 || bytes.at(-2) !== 255 || bytes.at(-1) !== 217) return null;
    for (let offset = 2; offset + 8 < bytes.length;) {
      if (bytes[offset++] !== 255) return null;
      while (bytes[offset] === 255) offset++;
      const marker = bytes[offset++];
      const length = bytes[offset] * 256 + bytes[offset + 1];
      if (length < 2 || offset + length > bytes.length) return null;
      if ([0xc0, 0xc1, 0xc2].includes(marker)) {
        if (length < 8) return null;
        const height = bytes[offset + 3] * 256 + bytes[offset + 4];
        const width = bytes[offset + 5] * 256 + bytes[offset + 6];
        return width > 0 && height > 0 && width <= 960 && height <= 540 ? bytes : null;
      }
      offset += length;
    }
    return null;
  } catch {
    return null;
  }
}

export async function receiveBugReport(request, env, json) {
  const b = await readBoundedJson(request);
  if (!b || typeof b.id !== "string" || !ID.test(b.id) || !CATEGORIES.has(b.category) ||
      (b.other_category !== undefined && (typeof b.other_category !== "string" || b.other_category.length > MAX_OTHER_CATEGORY ||
        (b.category !== "Other" && b.other_category !== ""))) ||
      !["Manual", "Detected"].includes(b.source) ||
      (b.source === "Detected" ? !REASONS.has(b.reason) : b.reason !== "") ||
      typeof b.code !== "string" || !b.code || b.code.length > 80 ||
      typeof b.hwid !== "string" || b.hwid.length < 16 || b.hwid.length > 128 ||
      typeof b.description !== "string" || b.description.length > 1000 ||
      typeof b.diagnostics !== "string" || b.diagnostics.length > MAX_DIAGNOSTICS ||
      typeof b.app_version !== "string" || b.app_version.length > 24 ||
      !["ADB", "Screen + Mouse"].includes(b.input_mode) || typeof b.screenshot !== "string" ||
      (b.screenshot && !jpegBytes(b.screenshot)) ||
      (b.extra_screenshots !== undefined && (!Array.isArray(b.extra_screenshots) ||
        b.extra_screenshots.length > MAX_ATTACHMENTS - 1 ||
        (b.extra_screenshots.length && (!b.screenshot || !b.extra_screenshots.every(jpegBytes)))))) {
    return failure(json, 400, "invalid_report");
  }
  const now = Math.floor(Date.now() / 1000);
  const code = b.code.trim().toUpperCase();
  const license = await env.DB.prepare(`SELECT note FROM licenses
    WHERE code = ? AND bound_hwid = ? AND status = 'active' AND (expires_at IS NULL OR expires_at > ?)`)
    .bind(code, b.hwid, now).first();
  if (!license) return failure(json, 403, "active_license_required");

  const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(JSON.stringify([code, b.hwid])));
  const owner = Array.from(new Uint8Array(hash), n => n.toString(16).padStart(2, "0")).join("");
  const existing = await env.DB.prepare("SELECT owner FROM bug_reports WHERE id = ?").bind(b.id).first();
  if (existing) return existing.owner === owner ? json({ ok: true, id: b.id }) : failure(json, 409, "id_in_use");

  const counts = {};
  if (b.reason === "smart_remaining") {
    for (const key of ["troops", "spells"]) {
      if (Number.isInteger(b.counts?.[key]) && b.counts[key] >= 0 && b.counts[key] <= 9999) counts[key] = b.counts[key];
    }
  }
  const other = b.other_category?.trim().replace(/\s+/g, " ");
  const category = other ? `Other · ${other}` : b.category;
  const screenshots = b.extra_screenshots?.length ? JSON.stringify([b.screenshot, ...b.extra_screenshots]) : b.screenshot;
  const response = await env.DB.prepare(`INSERT OR IGNORE INTO bug_reports
    (id, owner, received_at, category, source, reason, description, app_version, input_mode, counts, diagnostics, screenshot, reporter)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`)
    .bind(b.id, owner, now, category, b.source, b.reason, b.description, b.app_version, b.input_mode,
      JSON.stringify(counts), b.diagnostics, screenshots, String(license.note || "").slice(0, 80)).run();
  if (!response.meta?.changes) {
    const found = await env.DB.prepare("SELECT owner FROM bug_reports WHERE id = ?").bind(b.id).first();
    if (found?.owner === owner) return json({ ok: true, id: b.id });
    return failure(json, 409, "id_in_use");
  }
  return json({ ok: true, id: b.id }, 201);
}

let resolvedColumn = null;

// Existing databases were created before the `resolved` flag existed; add it once.
async function ensureResolvedColumn(env) {
  if (!resolvedColumn) {
    resolvedColumn = (async () => {
      const info = await env.DB.prepare("PRAGMA table_info(bug_reports)").all();
      if (!(info.results || []).some(col => col.name === "resolved")) {
        await env.DB.prepare("ALTER TABLE bug_reports ADD COLUMN resolved INTEGER NOT NULL DEFAULT 0").run();
      }
    })().catch(err => {
      resolvedColumn = null;
      throw err;
    });
  }
  return resolvedColumn;
}

export async function pruneBugReports(env) {
  await ensureResolvedColumn(env);
  await env.DB.prepare("DELETE FROM bug_reports WHERE received_at < ? AND resolved = 0")
    .bind(Math.floor(Date.now() / 1000) - RETAIN_SECONDS).run();
}

export async function adminBugReports(request, env, json, path) {
  await ensureResolvedColumn(env);
  const since = Math.floor(Date.now() / 1000) - RETAIN_SECONDS;
  if (request.method === "GET" && path === "/api/admin/bug-reports") {
    const rows = await env.DB.prepare(`SELECT id, received_at, category, source, reason, app_version,
      input_mode, reporter, resolved FROM bug_reports WHERE received_at >= ? OR resolved = 1
      ORDER BY received_at DESC LIMIT 100`)
      .bind(since).all();
    return json({ ok: true, reports: rows.results });
  }
  const [id, part, extra] = path.slice("/api/admin/bug-reports/".length).split("/");
  if (!ID.test(id) || extra !== undefined) return failure(json, 404, "not_found");
  if (request.method === "GET" && part === "image") {
    const index = new URL(request.url).searchParams.get("index") ?? "0";
    if (!/^[0-3]$/.test(index)) return failure(json, 404, "not_found");
    const row = await env.DB.prepare("SELECT screenshot FROM bug_reports WHERE id = ? AND (received_at >= ? OR resolved = 1)").bind(id, since).first();
    const saved = row?.screenshot ?? "";
    const images = saved.startsWith("[") ? JSON.parse(saved) : [saved];
    const bytes = jpegBytes(images[Number(index)]);
    return bytes ? new Response(bytes, { headers: {
      "Content-Type": "image/jpeg", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
    } }) : failure(json, 404, "not_found");
  }
  if (request.method === "POST" && part === "resolve") {
    let body = null;
    try { body = await request.json(); } catch { /* handled below */ }
    if (typeof body?.resolved !== "boolean") return failure(json, 400, "invalid_request");
    const result = await env.DB.prepare("UPDATE bug_reports SET resolved = ? WHERE id = ?")
      .bind(body.resolved ? 1 : 0, id).run();
    return result.meta?.changes ? json({ ok: true, resolved: body.resolved ? 1 : 0 }) : failure(json, 404, "not_found");
  }
  if (part !== undefined) return failure(json, 404, "not_found");
  if (request.method === "GET") {
    const report = await env.DB.prepare(`SELECT id, received_at, category, source, reason, description, app_version,
      input_mode, counts, diagnostics, reporter, resolved, length(screenshot) > 0 AS has_image,
      CASE WHEN substr(screenshot, 1, 1) = '[' THEN json_array_length(screenshot)
           ELSE length(screenshot) > 0 END AS image_count
      FROM bug_reports WHERE id = ? AND (received_at >= ? OR resolved = 1)`).bind(id, since).first();
    return report ? json({ ok: true, report }) : failure(json, 404, "not_found");
  }
  if (request.method === "DELETE") {
    await env.DB.prepare("DELETE FROM bug_reports WHERE id = ?").bind(id).run();
    return json({ ok: true });
  }
  return failure(json, 404, "not_found");
}
