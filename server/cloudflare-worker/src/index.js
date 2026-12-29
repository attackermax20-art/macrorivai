/**
 * Macrorivai One-Time Access Code & Subscription License Server (Cloudflare Workers + D1).
 *
 * Security model:
 * - One-time atomic redemption bound to a single machine HWID (`WHERE code = ? AND status = 'unused'`).
 * - Responses are signed with an Ed25519 private key stored solely as a Cloudflare Worker secret.
 * - Admin routes & `/admin` dashboard require `Authorization: Bearer <ADMIN_SECRET>`.
 */

import { adminBugReports, pruneBugReports, receiveBugReport } from "./bug-reports.js";

const ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
const TRIAL_DURATION_SECONDS = 3 * 86400;
const SESSION_GAP_SECONDS = 120; // >=2m gap counts as a new usage session vs routine 20s heartbeat
const PLAY_BURST_SECONDS = 4;    // v1.2.12 verify_before_start() + immediate heartbeat fire 0-4s apart on Play
const PLAY_COOLDOWN_SECONDS = 5; // Dedupe back-to-back Play pings into +1 play_count
const ACTIVATE_LIMIT_WINDOW = 900; // 15m brute-force rate-limit window
const ACTIVATE_LIMIT_MAX_FAILS = 10; // Max invalid attempts per IP/HWID per window
const TRIAL_LIMIT_WINDOW = 3600; // 1h IP rate-limit window for creating new trials
const TRIAL_LIMIT_MAX_NEW = 10; // Max new trial claims per IP per hour
const ADMIN_HTML_HEADERS = {
  "Content-Type": "text/html; charset=utf-8",
  "Cache-Control": "no-store",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "no-referrer",
  "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'; base-uri 'self'",
};
let schemaPromise = null;

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
    },
  });
}

function canonicalJson(value) {
  if (value === null || typeof value !== "object") {
    return JSON.stringify(value);
  }
  if (Array.isArray(value)) {
    return "[" + value.map(canonicalJson).join(",") + "]";
  }
  const keys = Object.keys(value).sort();
  return "{" + keys.map((k) => JSON.stringify(k) + ":" + canonicalJson(value[k])).join(",") + "}";
}

async function timingSafeEqual(a, b) {
  const enc = new TextEncoder();
  const ha = new Uint8Array(await crypto.subtle.digest("SHA-256", enc.encode(String(a || ""))));
  const hb = new Uint8Array(await crypto.subtle.digest("SHA-256", enc.encode(String(b || ""))));
  let diff = 0;
  for (let i = 0; i < 32; i++) {
    diff |= ha[i] ^ hb[i];
  }
  return diff === 0;
}

function generateAccessCode() {
  const bytes = new Uint8Array(6);
  crypto.getRandomValues(bytes);
  let out = "";
  for (let i = 0; i < 6; i++) {
    out += ALPHABET[bytes[i] % ALPHABET.length];
  }
  return out;
}

function maskCode(code) {
  const clean = String(code || "").trim();
  if (clean.length <= 4) return clean;
  if (clean.length <= 7) return `${clean.slice(0, 2)}...${clean.slice(-2)}`;
  if (clean.length <= 12) return `${clean.slice(0, 5)}...${clean.slice(-2)}`;
  return `${clean.slice(0, 7)}...${clean.slice(-4)}`;
}

async function signPayload(payload, pkcs8Base64) {
  const raw = atob(String(pkcs8Base64 || "").trim());
  const der = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) {
    der[i] = raw.charCodeAt(i);
  }
  const key = await crypto.subtle.importKey("pkcs8", der, { name: "Ed25519" }, false, ["sign"]);
  const bytes = new TextEncoder().encode(canonicalJson(payload));
  const sigBuf = await crypto.subtle.sign("Ed25519", key, bytes);
  const sigBytes = new Uint8Array(sigBuf);
  let bin = "";
  for (let i = 0; i < sigBytes.length; i++) {
    bin += String.fromCharCode(sigBytes[i]);
  }
  return btoa(bin);
}

function buildEnvelopePayload(row, now, nonce) {
  return {
    v: 1,
    code_hint: maskCode(row.code),
    hwid: row.bound_hwid,
    plan: row.plan,
    expires_at: row.expires_at === null || row.expires_at === undefined ? null : Number(row.expires_at),
    max_bots: Number(row.max_bots || 0),
    issued_at: Number(row.activated_at || now),
    server_time: now,
    nonce: String(nonce),
  };
}

async function isAdminAuthorized(request, env) {
  const secret = String(env.ADMIN_SECRET || "");
  if (!secret) return false;
  const auth = request.headers.get("Authorization") || "";
  if (!auth.startsWith("Bearer ")) return false;
  return timingSafeEqual(auth.slice(7).trim(), secret);
}

async function readJson(request) {
  try {
    return await request.json();
  } catch {
    return null;
  }
}

function extractClientMeta(request, body) {
  const deviceLabel = String((body && body.device_label) || "").trim().slice(0, 80);
  const appVersion = String((body && body.app_version) || "").trim().slice(0, 24);
  const ip = String(request.headers.get("CF-Connecting-IP") || "").trim();
  const country = String((request.cf && request.cf.country) || "").trim();
  const clientIp = (country && ip) ? `${ip} (${country})` : (ip || country);
  return { deviceLabel, appVersion, clientIp: clientIp.slice(0, 80) };
}

async function ensureSchemaColumns(env) {
  if (!schemaPromise) {
    schemaPromise = (async () => {
      const info = await env.DB.prepare("PRAGMA table_info(licenses)").all();
      const existing = new Set((info.results || []).map((r) => r.name));
      for (const col of ["device_label", "client_ip", "app_version"]) {
        if (!existing.has(col)) {
          await env.DB.prepare(`ALTER TABLE licenses ADD COLUMN ${col} TEXT NOT NULL DEFAULT ''`).run();
        }
      }
      if (!existing.has("use_count")) {
        await env.DB.prepare("ALTER TABLE licenses ADD COLUMN use_count INTEGER NOT NULL DEFAULT 0").run();
        await env.DB.prepare("UPDATE licenses SET use_count = 1 WHERE use_count = 0 AND verify_count > 0").run();
      }
      if (!existing.has("play_count")) {
        await env.DB.prepare("ALTER TABLE licenses ADD COLUMN play_count INTEGER NOT NULL DEFAULT 0").run();
      }
      if (!existing.has("last_play_at")) {
        await env.DB.prepare("ALTER TABLE licenses ADD COLUMN last_play_at INTEGER").run();
      }
      await env.DB.prepare(
        `CREATE TABLE IF NOT EXISTS activate_limits (
           key TEXT PRIMARY KEY,
           fails INTEGER NOT NULL DEFAULT 0,
           reset_at INTEGER NOT NULL
         )`
      ).run();
      await env.DB.prepare(
        `CREATE TABLE IF NOT EXISTS license_usage_events (
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           code TEXT NOT NULL,
           event_type TEXT NOT NULL,
           created_at INTEGER NOT NULL,
           device_label TEXT NOT NULL DEFAULT '',
           client_ip TEXT NOT NULL DEFAULT '',
           app_version TEXT NOT NULL DEFAULT ''
         )`
      ).run();
      await env.DB.prepare(
        "CREATE INDEX IF NOT EXISTS idx_license_usage_code_time ON license_usage_events (code, created_at DESC)"
      ).run();
    })().catch((err) => {
      schemaPromise = null;
      throw err;
    });
  }
  return schemaPromise;
}

async function recordUsageEvent(env, code, eventType, meta, now) {
  await env.DB.prepare(
    `INSERT INTO license_usage_events (code, event_type, created_at, device_label, client_ip, app_version)
     VALUES (?, ?, ?, ?, ?, ?)`
  )
    .bind(code, eventType, now, meta.deviceLabel || "", meta.clientIp || "", meta.appVersion || "")
    .run();
}

async function touchLicenseActivity(env, row, meta, now, { detectPlay = false, event = "" } = {}) {
  const lastSeen = row.last_seen_at == null ? 0 : Number(row.last_seen_at);
  const lastPlay = row.last_play_at == null ? 0 : Number(row.last_play_at);
  let useInc = 0;
  let playInc = 0;
  if (event === "play") {
    playInc = 1;
    if (!lastSeen || (now - lastSeen) >= SESSION_GAP_SECONDS) useInc = 1;
  } else if (event === "startup") {
    useInc = 1;
  } else if (event !== "heartbeat") {
    if (!lastSeen || (now - lastSeen) >= SESSION_GAP_SECONDS) useInc = 1;
    if (detectPlay && lastSeen && (now - lastSeen) <= PLAY_BURST_SECONDS && (!lastPlay || (now - lastPlay) >= PLAY_COOLDOWN_SECONDS)) {
      playInc = 1;
    }
  }
  const nextLastPlay = playInc ? now : (row.last_play_at ?? null);
  await env.DB.prepare(
    `UPDATE licenses
     SET device_label = CASE WHEN ? != '' THEN ? ELSE device_label END,
         client_ip = CASE WHEN ? != '' THEN ? ELSE client_ip END,
         app_version = CASE WHEN ? != '' THEN ? ELSE app_version END,
         last_seen_at = ?,
         verify_count = verify_count + 1,
         use_count = use_count + ?,
         play_count = play_count + ?,
         last_play_at = ?
     WHERE code = ?`
  )
    .bind(meta.deviceLabel, meta.deviceLabel, meta.clientIp, meta.clientIp, meta.appVersion, meta.appVersion, now, useInc, playInc, nextLastPlay, row.code)
    .run();
  if (useInc > 0) {
    await recordUsageEvent(env, row.code, "use", meta, now);
  }
  if (playInc > 0) {
    await recordUsageEvent(env, row.code, "play", meta, now);
  }
}

async function activateRateKeys(request, hwid) {
  const ip = String(request.headers.get("CF-Connecting-IP") || "").trim();
  const keys = [`hwid:${hwid}`];
  if (ip) keys.push(`ip:${ip}`);
  return keys;
}

async function isActivateRateLimited(env, keys, now, maxFails = ACTIVATE_LIMIT_MAX_FAILS) {
  for (const k of keys) {
    const row = await env.DB.prepare("SELECT fails, reset_at FROM activate_limits WHERE key = ?").bind(k).first();
    if (row && Number(row.reset_at) > now && Number(row.fails) >= maxFails) {
      return Number(row.reset_at) - now;
    }
  }
  return 0;
}

async function recordActivateFail(env, keys, now, windowSeconds = ACTIVATE_LIMIT_WINDOW) {
  const nextReset = now + windowSeconds;
  for (const k of keys) {
    await env.DB.prepare(
      `INSERT INTO activate_limits (key, fails, reset_at) VALUES (?, 1, ?)
       ON CONFLICT(key) DO UPDATE SET
         fails = CASE WHEN reset_at <= ? THEN 1 ELSE fails + 1 END,
         reset_at = CASE WHEN reset_at <= ? THEN ? ELSE reset_at END`
    )
      .bind(k, nextReset, now, now, nextReset)
      .run();
  }
}

function ipRateKey(request, prefix) {
  const ip = String(request.headers.get("CF-Connecting-IP") || "").trim() || "unknown";
  return [`${prefix}:${ip}`];
}

async function handleActivate(request, env) {
  if (!env.ED25519_PRIVATE_KEY) {
    return json({ ok: false, error: "server_misconfigured", message: "Signing key not configured." }, 500);
  }
  const body = await readJson(request);
  if (!body) {
    return json({ ok: false, error: "bad_request", message: "Invalid JSON body." }, 400);
  }
  const code = String(body.code || "").trim().toUpperCase();
  const hwid = String(body.hwid || "").trim();
  const nonce = String(body.nonce || "").trim();
  if (!code || hwid.length < 16 || nonce.length < 8) {
    return json({ ok: false, error: "bad_request", message: "Missing code, HWID, or nonce." }, 400);
  }

  await ensureSchemaColumns(env);
  const meta = extractClientMeta(request, body);
  const now = Math.floor(Date.now() / 1000);
  const rateKeys = await activateRateKeys(request, hwid);
  const retryAfter = await isActivateRateLimited(env, rateKeys, now);
  if (retryAfter > 0) {
    const mins = Math.max(1, Math.ceil(retryAfter / 60));
    return json(
      { ok: false, error: "rate_limited", message: `Too many invalid code attempts. Try again in ${mins} minute(s).` },
      429
    );
  }
  const row = await env.DB.prepare("SELECT * FROM licenses WHERE code = ?").bind(code).first();
  if (!row) {
    await recordActivateFail(env, rateKeys, now);
    return json({ ok: false, error: "invalid_code", message: "Invalid access code." }, 404);
  }
  if (row.status === "revoked") {
    return json({ ok: false, error: "revoked", message: "This access code has been revoked." }, 403);
  }

  let activeRow = row;
  if (row.status === "unused") {
    const expiresAt = row.duration_seconds == null ? null : now + Number(row.duration_seconds);
    const upd = await env.DB.prepare(
      `UPDATE licenses
       SET status = 'active', bound_hwid = ?,
           device_label = CASE WHEN ? != '' THEN ? ELSE device_label END,
           client_ip = CASE WHEN ? != '' THEN ? ELSE client_ip END,
           app_version = CASE WHEN ? != '' THEN ? ELSE app_version END,
           activated_at = ?, expires_at = ?, last_seen_at = ?, verify_count = verify_count + 1, use_count = use_count + 1
       WHERE code = ? AND status = 'unused'`
    )
      .bind(hwid, meta.deviceLabel, meta.deviceLabel, meta.clientIp, meta.clientIp, meta.appVersion, meta.appVersion, now, expiresAt, now, code)
      .run();
    if (!upd.meta || upd.meta.changes !== 1) {
      return json({ ok: false, error: "already_used", message: "Access code was just claimed on another PC." }, 409);
    }
    await recordUsageEvent(env, code, "use", meta, now);
    activeRow = {
      ...row,
      status: "active",
      bound_hwid: hwid,
      activated_at: now,
      expires_at: expiresAt,
    };
  } else if (row.status === "active") {
    if (row.bound_hwid !== hwid) {
      return json({ ok: false, error: "already_used", message: "Access code is already bound to another PC." }, 403);
    }
    if (row.expires_at !== null && now >= Number(row.expires_at)) {
      return json({ ok: false, error: "expired", message: "This access code has expired." }, 403);
    }
    await touchLicenseActivity(env, row, meta, now);
  } else {
    return json({ ok: false, error: "invalid_status", message: "License is not active." }, 403);
  }

  const payload = buildEnvelopePayload(activeRow, now, nonce);
  const signature = await signPayload(payload, env.ED25519_PRIVATE_KEY);
  return json({ ok: true, payload, signature });
}

async function handleVerify(request, env) {
  if (!env.ED25519_PRIVATE_KEY) {
    return json({ ok: false, error: "server_misconfigured", message: "Signing key not configured." }, 500);
  }
  const body = await readJson(request);
  if (!body) {
    return json({ ok: false, error: "bad_request", message: "Invalid JSON body." }, 400);
  }
  const code = String(body.code || "").trim().toUpperCase();
  const hwid = String(body.hwid || "").trim();
  const nonce = String(body.nonce || "").trim();
  if (!code || hwid.length < 16 || nonce.length < 8) {
    return json({ ok: false, error: "bad_request", message: "Missing code, HWID, or nonce." }, 400);
  }

  await ensureSchemaColumns(env);
  const meta = extractClientMeta(request, body);
  const now = Math.floor(Date.now() / 1000);
  const row = await env.DB.prepare("SELECT * FROM licenses WHERE code = ?").bind(code).first();
  if (!row) {
    return json({ ok: false, error: "invalid_code", message: "License no longer exists." }, 404);
  }
  if (row.status === "revoked") {
    return json({ ok: false, error: "revoked", message: "Access code has been revoked." }, 403);
  }
  if (row.status !== "active" || row.bound_hwid !== hwid) {
    return json({ ok: false, error: "hwid_mismatch", message: "Access code is not bound to this PC." }, 403);
  }
  if (row.expires_at !== null && now >= Number(row.expires_at)) {
    return json({ ok: false, error: "expired", message: "Access code has expired." }, 403);
  }

  const event = String(body.event || "").trim().toLowerCase();
  await touchLicenseActivity(env, row, meta, now, { detectPlay: true, event });

  const payload = buildEnvelopePayload(row, now, nonce);
  const signature = await signPayload(payload, env.ED25519_PRIVATE_KEY);
  return json({ ok: true, payload, signature });
}

function generateTrialCode() {
  const bytes = new Uint8Array(8);
  crypto.getRandomValues(bytes);
  let out = "";
  for (let i = 0; i < 8; i++) {
    if (i > 0 && i % 4 === 0) out += "-";
    out += ALPHABET[bytes[i] % ALPHABET.length];
  }
  return `MR-TRY-${out}`;
}

async function ensureTrialsTable(env) {
  await env.DB.prepare(
    `CREATE TABLE IF NOT EXISTS trials (
       hwid TEXT PRIMARY KEY,
       code TEXT NOT NULL,
       started_at INTEGER NOT NULL,
       expires_at INTEGER NOT NULL
     )`
  ).run();
}

async function handleTrial(request, env) {
  if (!env.ED25519_PRIVATE_KEY) {
    return json({ ok: false, error: "server_misconfigured", message: "Signing key not configured." }, 500);
  }
  const body = await readJson(request);
  if (!body) {
    return json({ ok: false, error: "bad_request", message: "Invalid JSON body." }, 400);
  }
  const hwid = String(body.hwid || "").trim();
  const nonce = String(body.nonce || "").trim();
  if (hwid.length < 16 || nonce.length < 8) {
    return json({ ok: false, error: "bad_request", message: "Missing HWID or nonce." }, 400);
  }

  await ensureSchemaColumns(env);
  const meta = extractClientMeta(request, body);
  const now = Math.floor(Date.now() / 1000);
  const trialRateKeys = ipRateKey(request, "trial-ip");
  const trialRetryAfter = await isActivateRateLimited(env, trialRateKeys, now, TRIAL_LIMIT_MAX_NEW);
  if (trialRetryAfter > 0) {
    const mins = Math.max(1, Math.ceil(trialRetryAfter / 60));
    return json(
      { ok: false, error: "rate_limited", message: `Too many trial requests from this network. Try again in ${mins} minute(s).` },
      429
    );
  }
  const expiresAt = now + TRIAL_DURATION_SECONDS;
  const trialCode = generateTrialCode();

  const runTrialBatch = () =>
    env.DB.batch([
      env.DB.prepare(
        `INSERT OR IGNORE INTO trials (hwid, code, started_at, expires_at)
         VALUES (?, ?, ?, ?)`
      ).bind(hwid, trialCode, now, expiresAt),
      env.DB.prepare(
        `INSERT OR IGNORE INTO licenses (code, plan, duration_seconds, max_bots, note, status, bound_hwid, device_label, client_ip, app_version, activated_at, expires_at, last_seen_at, verify_count, use_count, created_at)
         SELECT ?, 'trial', ?, 0, '3-Day Free Trial', 'active', ?, ?, ?, ?, ?, ?, ?, 1, 1, ?
         WHERE EXISTS (SELECT 1 FROM trials WHERE hwid = ? AND code = ?)`
      ).bind(
        trialCode, TRIAL_DURATION_SECONDS, hwid, meta.deviceLabel, meta.clientIp, meta.appVersion,
        now, expiresAt, now, now, hwid, trialCode
      ),
    ]);

  let batchRes;
  try {
    batchRes = await runTrialBatch();
  } catch (err) {
    if (!String(err).toLowerCase().includes("no such table")) throw err;
    await ensureTrialsTable(env);
    batchRes = await runTrialBatch();
  }
  const claim = batchRes[0];

  let activeRow;
  if (claim.meta && claim.meta.changes === 1) {
    await recordActivateFail(env, trialRateKeys, now, TRIAL_LIMIT_WINDOW);
    activeRow = {
      code: trialCode,
      plan: "trial",
      max_bots: 0,
      bound_hwid: hwid,
      activated_at: now,
      expires_at: expiresAt,
    };
  } else {
    const trial = await env.DB.prepare("SELECT * FROM trials WHERE hwid = ?").bind(hwid).first();
    const row = trial
      ? await env.DB.prepare("SELECT * FROM licenses WHERE code = ?").bind(trial.code).first()
      : null;
    if (
      row &&
      row.status === "active" &&
      row.bound_hwid === hwid &&
      row.expires_at !== null &&
      now < Number(row.expires_at)
    ) {
      await touchLicenseActivity(env, row, meta, now);
      activeRow = row;
    } else {
      return json(
        {
          ok: false,
          error: "trial_used",
          message: "3-Day Free Trial has already been used on this PC. Please enter an access code.",
        },
        403
      );
    }
  }

  const payload = buildEnvelopePayload(activeRow, now, nonce);
  const signature = await signPayload(payload, env.ED25519_PRIVATE_KEY);
  return json({ ok: true, code: activeRow.code, payload, signature });
}

async function handleTrialStatus(request, env) {
  const body = await readJson(request);
  const hwid = String((body && body.hwid) || "").trim();
  if (hwid.length < 16) {
    return json({ ok: false, error: "bad_request" }, 400);
  }
  await ensureTrialsTable(env);
  const used = await env.DB.prepare("SELECT 1 FROM trials WHERE hwid = ? LIMIT 1").bind(hwid).first();
  if (used) {
    return json({ ok: true, available: false });
  }
  const active = await env.DB.prepare("SELECT 1 FROM licenses WHERE bound_hwid = ? AND status = 'active' LIMIT 1")
    .bind(hwid)
    .first();
  return json({ ok: true, available: !active });
}

async function handleRefresh(request, env) {
  if (!env.ED25519_PRIVATE_KEY) {
    return json({ ok: false, error: "server_misconfigured", message: "Signing key not configured." }, 500);
  }
  const body = await readJson(request);
  if (!body) {
    return json({ ok: false, error: "bad_request", message: "Invalid JSON body." }, 400);
  }
  const hwid = String(body.hwid || "").trim();
  const nonce = String(body.nonce || "").trim();
  if (hwid.length < 16 || nonce.length < 8) {
    return json({ ok: false, error: "bad_request", message: "Missing HWID or nonce." }, 400);
  }

  await ensureSchemaColumns(env);
  const meta = extractClientMeta(request, body);
  const now = Math.floor(Date.now() / 1000);
  const row = await env.DB.prepare(
    `SELECT * FROM licenses
     WHERE bound_hwid = ? AND status = 'active' AND (expires_at IS NULL OR expires_at > ?)
     ORDER BY (expires_at IS NULL) DESC, expires_at DESC
     LIMIT 1`
  )
    .bind(hwid, now)
    .first();

  if (row) {
    await touchLicenseActivity(env, row, meta, now);
    const payload = buildEnvelopePayload(row, now, nonce);
    const signature = await signPayload(payload, env.ED25519_PRIVATE_KEY);
    return json({ ok: true, code: row.code, payload, signature });
  }

  await ensureTrialsTable(env);
  const used = await env.DB.prepare("SELECT 1 FROM trials WHERE hwid = ? LIMIT 1").bind(hwid).first();
  if (!used) {
    return json(
      {
        ok: false,
        error: "trial_available",
        trial_available: true,
        message: "3-Day Free Trial is available on this PC.",
      },
      404
    );
  }
  return json(
    {
      ok: false,
      error: "no_active_license",
      trial_available: false,
      message: "No active access code found for this PC yet.",
    },
    404
  );
}

async function handleAdminUsage(env, code) {
  await ensureSchemaColumns(env);
  const cleanCode = String(code || "").trim().toUpperCase();
  const row = await env.DB.prepare(
    `SELECT code, plan, status, note, device_label, client_ip, app_version, activated_at, expires_at,
            last_seen_at, verify_count, use_count, play_count, last_play_at, created_at
     FROM licenses WHERE code = ?`
  ).bind(cleanCode).first();
  if (!row) return json({ ok: false, error: "Code not found" }, 404);
  const { results } = await env.DB.prepare(
    `SELECT id, event_type, created_at, device_label, client_ip, app_version
     FROM license_usage_events
     WHERE code = ?
     ORDER BY created_at DESC, id DESC
     LIMIT 300`
  ).bind(cleanCode).all();
  return json({ ok: true, license: row, events: results || [] });
}

async function handleAdminList(env) {
  await ensureSchemaColumns(env);
  const { results } = await env.DB.prepare(
    `SELECT code, plan, duration_seconds, max_bots, note, status, bound_hwid, device_label, client_ip, app_version, activated_at, expires_at, last_seen_at, verify_count, use_count, play_count, last_play_at, created_at
     FROM licenses
     ORDER BY COALESCE(last_seen_at, created_at) DESC
     LIMIT 500`
  ).all();
  return json({ ok: true, server_time: Math.floor(Date.now() / 1000), codes: results || [] });
}

function parseFinitePositive(raw) {
  if (raw === null || raw === undefined || String(raw).trim() === "") return null;
  const n = Number(raw);
  return Number.isFinite(n) && n > 0 ? n : NaN;
}

function resolveDurationSeconds(plan, body) {
  const lifetime = Boolean(body.lifetime) || String(plan || "").toLowerCase() === "lifetime";
  if (lifetime) return null;
  const dur = parseFinitePositive(body.duration_seconds);
  if (dur !== null) {
    return Number.isNaN(dur) ? NaN : Math.max(60, Math.round(dur));
  }
  const hrs = parseFinitePositive(body.hours);
  if (hrs !== null) {
    return Number.isNaN(hrs) ? NaN : Math.max(60, Math.round(hrs * 3600));
  }
  const days = parseFinitePositive(body.days);
  if (days !== null) {
    return Number.isNaN(days) ? NaN : Math.max(60, Math.round(days * 86400));
  }
  const defaults = { "1d": 86400, "3d": 259200, "weekly": 604800, "monthly": 2592000 };
  return defaults[String(plan || "").toLowerCase()] || 604800;
}

function normalizeCustomCode(raw) {
  const cleaned = String(raw || "").trim().toUpperCase();
  if (!cleaned) return "";
  if (!/^[A-Z0-9-]{4,40}$/.test(cleaned)) {
    return null;
  }
  return cleaned;
}

async function handleAdminCreate(request, env) {
  const body = await readJson(request);
  if (!body) return json({ ok: false, error: "Invalid JSON" }, 400);

  const plan = String(body.plan || "weekly").trim().slice(0, 32) || "weekly";
  const rawCount = body.count == null || String(body.count).trim() === "" ? 1 : Number(body.count);
  const rawMaxBots = body.max_bots == null || String(body.max_bots).trim() === "" ? 0 : Number(body.max_bots);
  if (!Number.isFinite(rawCount) || rawCount < 1 || !Number.isFinite(rawMaxBots) || rawMaxBots < 0) {
    return json({ ok: false, error: "Invalid count or max_bots value." }, 400);
  }
  const count = Math.max(1, Math.min(50, Math.round(rawCount)));
  const maxBots = Math.max(0, Math.round(rawMaxBots));
  const note = String(body.note || "").slice(0, 120);
  const durationSeconds = resolveDurationSeconds(plan, body);
  if (Number.isNaN(durationSeconds)) {
    return json({ ok: false, error: "Invalid duration value." }, 400);
  }

  let customCode = "";
  if (body.custom_code != null && String(body.custom_code).trim() !== "") {
    if (count !== 1) {
      return json({ ok: false, error: "Custom code can only be used with Qty = 1." }, 400);
    }
    customCode = normalizeCustomCode(body.custom_code);
    if (customCode === null) {
      return json({ ok: false, error: "Code must be 4-40 chars (A-Z, 0-9, hyphen)." }, 400);
    }
    const dup = await env.DB.prepare("SELECT 1 FROM licenses WHERE code = ?").bind(customCode).first();
    if (dup) {
      return json({ ok: false, error: "Code already exists." }, 409);
    }
  }

  const now = Math.floor(Date.now() / 1000);
  const created = [];
  for (let i = 0; i < count; i++) {
    let code = customCode || generateAccessCode();
    if (!customCode) {
      for (let attempt = 0; attempt < 5; attempt++) {
        const exists = await env.DB.prepare("SELECT 1 FROM licenses WHERE code = ?").bind(code).first();
        if (!exists) break;
        code = generateAccessCode();
      }
    }
    await env.DB.prepare(
      `INSERT INTO licenses (code, plan, duration_seconds, max_bots, note, status, created_at)
       VALUES (?, ?, ?, ?, ?, 'unused', ?)`
    )
      .bind(code, plan, durationSeconds, maxBots, note, now)
      .run();
    created.push({ code, plan, duration_seconds: durationSeconds, max_bots: maxBots, note, status: "unused" });
  }
  return json({ ok: true, created });
}

async function handleAdminAction(request, env) {
  const body = await readJson(request);
  if (!body) return json({ ok: false, error: "Invalid JSON" }, 400);

  const action = String(body.action || "").trim();
  const code = String(body.code || "").trim().toUpperCase();
  if (!code) return json({ ok: false, error: "Missing code" }, 400);

  const now = Math.floor(Date.now() / 1000);
  if (action === "edit") {
    const row = await env.DB.prepare("SELECT * FROM licenses WHERE code = ?").bind(code).first();
    if (!row) return json({ ok: false, error: "Code not found" }, 404);

    let targetCode = code;
    if (body.new_code != null && String(body.new_code).trim() !== "") {
      const normalized = normalizeCustomCode(body.new_code);
      if (normalized === null) {
        return json({ ok: false, error: "Code must be 4-40 chars (A-Z, 0-9, hyphen)." }, 400);
      }
      if (normalized !== code) {
        const dup = await env.DB.prepare("SELECT 1 FROM licenses WHERE code = ?").bind(normalized).first();
        if (dup) {
          return json({ ok: false, error: "Code already exists." }, 409);
        }
        targetCode = normalized;
      }
    }

    const nextPlan = String(body.plan != null ? body.plan : row.plan).trim().slice(0, 32) || row.plan;
    const nextDurationSeconds = resolveDurationSeconds(nextPlan, body);
    if (Number.isNaN(nextDurationSeconds)) {
      return json({ ok: false, error: "Invalid duration value." }, 400);
    }
    let nextExpiresAt = null;
    if (nextDurationSeconds !== null && row.bound_hwid) {
      if (body.from_now || row.activated_at == null) {
        nextExpiresAt = now + nextDurationSeconds;
      } else {
        nextExpiresAt = Number(row.activated_at) + nextDurationSeconds;
      }
    }

    const rawNextMaxBots = body.max_bots != null && String(body.max_bots).trim() !== ""
      ? Number(body.max_bots)
      : Number(row.max_bots ?? 0);
    if (!Number.isFinite(rawNextMaxBots) || rawNextMaxBots < 0) {
      return json({ ok: false, error: "Invalid max_bots value." }, 400);
    }
    const nextMaxBots = Math.max(0, Math.round(rawNextMaxBots));
    const nextNote = String(body.note ?? row.note ?? "").slice(0, 120);

    await env.DB.prepare(
      `UPDATE licenses
       SET code = ?, plan = ?, duration_seconds = ?, expires_at = ?, max_bots = ?, note = ?
       WHERE code = ?`
    )
      .bind(targetCode, nextPlan, nextDurationSeconds, nextExpiresAt, nextMaxBots, nextNote, code)
      .run();
    return json({ ok: true, code: targetCode });
  }
  if (action === "revoke") {
    await env.DB.prepare("UPDATE licenses SET status = 'revoked' WHERE code = ?").bind(code).run();
    return json({ ok: true });
  }
  if (action === "reactivate") {
    await env.DB.prepare(
      "UPDATE licenses SET status = CASE WHEN bound_hwid IS NULL THEN 'unused' ELSE 'active' END WHERE code = ?"
    )
      .bind(code)
      .run();
    return json({ ok: true });
  }
  if (action === "reset_hwid") {
    await env.DB.prepare("UPDATE licenses SET status = 'unused', bound_hwid = NULL, device_label = '', client_ip = '', app_version = '', activated_at = NULL, expires_at = NULL, last_seen_at = NULL, verify_count = 0, use_count = 0, play_count = 0, last_play_at = NULL WHERE code = ?")
      .bind(code)
      .run();
    return json({ ok: true });
  }
  if (action === "extend") {
    const rawDays = body.days == null || String(body.days).trim() === "" ? 1 : Number(body.days);
    if (!Number.isFinite(rawDays) || rawDays <= 0) {
      return json({ ok: false, error: "Invalid extend days value." }, 400);
    }
    const addSec = Math.max(3600, Math.round(rawDays * 86400));
    const row = await env.DB.prepare("SELECT expires_at, duration_seconds FROM licenses WHERE code = ?").bind(code).first();
    if (!row) return json({ ok: false, error: "Code not found" }, 404);
    const base = row.expires_at ? Math.max(now, Number(row.expires_at)) : now;
    await env.DB.prepare("UPDATE licenses SET expires_at = ?, duration_seconds = COALESCE(duration_seconds, 0) + ? WHERE code = ?")
      .bind(base + addSec, addSec, code)
      .run();
    return json({ ok: true });
  }
  if (action === "delete") {
    await env.DB.prepare("DELETE FROM license_usage_events WHERE code = ?").bind(code).run();
    await env.DB.prepare("DELETE FROM licenses WHERE code = ?").bind(code).run();
    return json({ ok: true });
  }
  if (action === "reset_trial") {
    await ensureTrialsTable(env);
    await env.DB.prepare("DELETE FROM license_usage_events WHERE code = ?").bind(code).run();
    await env.DB.prepare("DELETE FROM trials WHERE code = ?").bind(code).run();
    await env.DB.prepare("DELETE FROM licenses WHERE code = ?").bind(code).run();
    return json({ ok: true });
  }
  return json({ ok: false, error: "Unknown action" }, 400);
}

const ADMIN_HTML = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Macrorivai License Admin</title>
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1024 1024'%3E%3Ccircle cx='512' cy='512' r='480' fill='%2309090B'/%3E%3Cpolygon points='184,334 316,282 512,482 708,282 840,334 756,642 512,784 268,642' fill='%23FFFFFF'/%3E%3Cpolygon points='330,450 512,626 694,450 512,538' fill='%2309090B'/%3E%3C/svg%3E">
<style>
  * { box-sizing: border-box; }
  body { font-family: 'Segoe UI', system-ui, -apple-system, sans-serif; background: radial-gradient(circle at top left, #102229, #091013 55%); color: #e8f3f4; margin: 0; padding: 24px 28px; min-height: 100vh; }
  .wrap { max-width: 1400px; margin: 0 auto; }
  .topbar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 18px; }
  h1 { margin: 0 0 4px; color: #22d3d3; font-size: 23px; font-weight: 700; letter-spacing: -0.01em; }
  .sub { color: #87a1a5; margin: 0; font-size: 13px; }
  .card { background: rgba(17, 28, 33, 0.94); border: 1px solid #1e3139; border-radius: 12px; padding: 16px 18px; margin-bottom: 16px; box-shadow: 0 8px 24px rgba(0,0,0,0.28); }
  .row { display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end; }
  .field { display: flex; flex-direction: column; gap: 5px; }
  .field label { font-size: 11px; font-weight: 600; color: #87a1a5; text-transform: uppercase; letter-spacing: 0.04em; }
  input, select { background: #0b1317; color: #e8f3f4; border: 1px solid #284049; border-radius: 8px; padding: 8px 11px; font-size: 13px; outline: none; transition: border-color .15s; }
  input:focus, select:focus { border-color: #22d3d3; }
  button { background: #14b8b8; color: #052023; border: 0; border-radius: 7px; padding: 8px 14px; font-weight: 600; cursor: pointer; font-size: 12.5px; white-space: nowrap; transition: opacity .15s, background .15s; }
  button:hover { opacity: 0.92; }
  button.sec { background: #1c2d34; color: #d6e6e8; border: 1px solid #29404a; }
  button.red { background: rgba(185, 45, 45, 0.22); color: #ff9a9a; border: 1px solid rgba(220, 68, 68, 0.45); }
  button.red:hover { background: #b83232; color: #fff; }
  button.sm { padding: 4px 8px; font-size: 11.5px; border-radius: 6px; }
  .kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-bottom: 16px; }
  .kpi { background: rgba(17, 28, 33, 0.94); border: 1px solid #1e3139; border-radius: 10px; padding: 12px 14px; cursor: pointer; transition: border-color .15s, transform .1s; text-align: left; }
  .kpi:hover { border-color: #2d5561; transform: translateY(-1px); }
  .kpi.sel { border-color: #22d3d3; background: rgba(20, 184, 184, 0.09); }
  .kpi .k-lbl { font-size: 11px; color: #87a1a5; text-transform: uppercase; letter-spacing: 0.04em; }
  .kpi .k-val { font-size: 22px; font-weight: 700; color: #f0f9fa; margin-top: 2px; }
  .kpi.k-on .k-val { color: #5ef2a6; }
  .tbl-wrap { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  th, td { text-align: left; padding: 11px 10px; border-bottom: 1px solid #1a2a30; vertical-align: middle; }
  th { color: #87a1a5; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; white-space: nowrap; }
  tbody tr:hover { background: rgba(34, 211, 211, 0.035); }
  .code-cell { display: flex; align-items: center; gap: 7px; white-space: nowrap; }
  .acts { display: flex; flex-wrap: nowrap; gap: 5px; align-items: center; }
  .mono { font-family: Consolas, ui-monospace, monospace; }
  .badge { display: inline-flex; align-items: center; gap: 5px; padding: 2px 8px; border-radius: 99px; font-size: 11px; font-weight: 600; white-space: nowrap; }
  .unused { background: #1b3644; color: #7cd8f0; }
  .active { background: #153926; color: #6be09a; }
  .revoked { background: #42191e; color: #ff8e8e; }
  .expired { background: #3f3016; color: #f6c453; }
  .online { background: #104a30; color: #5ef2a6; }
  .plan-pill { background: #182930; color: #cde2e4; border: 1px solid #263d47; padding: 2px 8px; border-radius: 6px; font-size: 11.5px; font-weight: 600; white-space: nowrap; }
  .dot { width: 7px; height: 7px; border-radius: 50%; background: #4bf59e; box-shadow: 0 0 6px #4bf59e; display: inline-block; }
  .stats { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between; margin-bottom: 12px; }
  .subinfo { font-size: 11.5px; color: #87a1a5; margin-top: 3px; white-space: nowrap; }
  .exp-main { font-weight: 600; color: #e8f3f4; white-space: nowrap; }
  .exp-life { font-weight: 600; color: #5ef2a6; white-space: nowrap; }
  .err { color: #ff8e8e; font-size: 12px; margin-top: 8px; min-height: 16px; }
  .modal-bg { position: fixed; inset: 0; background: rgba(0,0,0,0.72); display: none; align-items: center; justify-content: center; z-index: 50; }
  .modal-bg.report-modal-bg { padding: 28px 16px; overflow-y: auto; z-index: 60; }
  .modal { background: #111c21; border: 1px solid #2a424b; border-radius: 12px; padding: 20px; width: 430px; max-width: 92vw; box-shadow: 0 18px 40px rgba(0,0,0,0.5); }
  .modal.report-modal { width: 920px; max-width: 94vw; max-height: 88vh; overflow-y: auto; margin: 18px auto; }
  .modal h2 { margin: 0 0 14px; font-size: 17px; color: #22d3d3; }
  .modal .field { margin-bottom: 11px; }
  .modal .field input, .modal .field select { width: 100%; }
  .chk { display: flex; align-items: center; gap: 8px; font-size: 12.5px; color: #c7d8da; margin: 6px 0 10px; }
</style>
</head>
<body>
<div class="wrap">
  <div class="topbar">
    <div>
      <h1>Macrorivai Access Code Admin</h1>
      <div class="sub">One-time HWID-locked licenses &amp; live client monitoring (Ed25519 signed)</div>
    </div>
    <div id="topControls" class="row" style="display:none;align-items:center">
      <label class="chk" style="margin:0;color:#9bb3b6"><input type="checkbox" id="autoRef" checked onchange="syncAutoRefresh()"> Auto-refresh (15s)</label>
      <button class="sec sm" onclick="refresh()">Refresh</button>
      <button class="sec sm" onclick="logout()">Sign Out</button>
    </div>
  </div>
  <div class="card row" id="authBox" style="max-width:460px">
    <div class="field" style="flex:1">
      <label for="secret">Admin Secret</label>
      <input id="secret" type="password" placeholder="Enter admin secret…" onkeydown="if(event.key==='Enter')login()">
    </div>
    <button onclick="login()">Connect</button>
    <span id="authMsg" class="sub" style="width:100%;color:#ff8e8e"></span>
  </div>
  <div id="panel" style="display:none">
    <div class="row" style="margin-bottom:12px">
      <button id="licensesView" type="button" onclick="showAdminView(false)">Access Codes</button>
      <button id="reportsView" type="button" class="sec" onclick="showAdminView(true)">Bug Reports</button>
    </div>
    <div id="reportsPanel" style="display:none">
      <div class="card">
        <div class="row" style="justify-content:space-between;align-items:center;margin-bottom:10px;gap:10px">
          <div class="row" style="gap:8px;align-items:center">
            <button id="openReportsTab" type="button" class="sm" onclick="showReportSection(false)">Open (0)</button>
            <button id="archiveReportsTab" type="button" class="sec sm" onclick="showReportSection(true)">Archive (0)</button>
            <div id="reportState" class="sub" role="status" style="margin-left:6px"></div>
          </div>
          <div id="openReportBulkActs" class="acts">
            <button id="copyAllReportsBtn" type="button" class="sec sm" onclick="copyAllBugReports(this)" disabled>Copy All Open Reports</button>
            <button id="zipAllReportsBtn" type="button" class="sec sm" onclick="downloadAllBugReportsZip(this)" disabled>Download All (.zip)</button>
            <button id="resolveAllReportsBtn" type="button" class="sec sm" onclick="resolveAllBugReports(this)" disabled>Mark All Resolved</button>
          </div>
        </div>
        <div id="reportCopyState" class="sub" role="status" style="margin:4px 0"></div>
        <div class="tbl-wrap"><table>
          <thead><tr><th>Received</th><th>Category</th><th>Type</th><th>Version</th><th>Mode</th><th>Reporter</th><th></th></tr></thead>
          <tbody id="reportRows"></tbody>
        </table></div>
      </div>
      <div id="reportDetails" class="modal-bg report-modal-bg" style="display:none" onclick="if(event.target===this)collapseBugReport(true)">
        <div class="modal report-modal">
          <div class="row" style="justify-content:space-between;align-items:center;margin-bottom:10px">
            <h2 id="reportTitle" style="margin:0"></h2>
            <button type="button" class="sec sm" onclick="collapseBugReport(true)">Close</button>
          </div>
          <pre id="reportText" style="white-space:pre-wrap;overflow-wrap:anywhere;background:#0b1317;border:1px solid #1e3139;border-radius:8px;padding:12px;margin:0 0 12px;max-height:46vh;overflow-y:auto"></pre>
          <div id="reportImages"></div>
          <div class="row" style="margin-top:12px;justify-content:space-between;align-items:center">
            <div class="acts">
              <button type="button" class="sec" onclick="copyBugReport(OPEN_REPORT, this)">Copy Report</button>
              <button id="modalResolveBtn" type="button" class="sec" onclick="toggleOpenReportResolved(this)" style="display:none">Resolved</button>
            </div>
            <button type="button" class="red" onclick="deleteBugReport()">Delete Report</button>
          </div>
        </div>
      </div>
    </div>
    <div id="licensesPanel">
    <div class="kpis" id="kpiRow"></div>
    <div class="card">
      <div class="row">
        <div class="field">
          <label for="preset">Plan</label>
          <select id="preset" onchange="syncPreset('preset','days')">
            <option value="1d">1 Day</option>
            <option value="3d">3 Days</option>
            <option value="weekly" selected>Weekly (7d)</option>
            <option value="monthly">Monthly (30d)</option>
            <option value="lifetime">Lifetime</option>
            <option value="custom">Custom Days</option>
          </select>
        </div>
        <div class="field">
          <label for="days">Days</label>
          <input id="days" type="number" value="7" min="0.1" step="0.5" style="width:76px">
        </div>
        <div class="field">
          <label for="count">Qty</label>
          <input id="count" type="number" value="1" min="1" max="50" style="width:66px">
        </div>
        <div class="field">
          <label for="maxBots">Max Bots</label>
          <input id="maxBots" type="number" value="0" min="0" style="width:82px" title="0 = unlimited">
        </div>
        <div class="field">
          <label for="customCode">Custom Code (opt)</label>
          <input id="customCode" placeholder="Auto XXXXXX" style="width:155px">
        </div>
        <div class="field" style="flex:1;min-width:190px">
          <label for="note">Customer / Note</label>
          <input id="note" placeholder="Customer name / label (optional)">
        </div>
        <button onclick="createCodes()">+ Generate Code(s)</button>
      </div>
      <div id="createErr" class="err" style="display:none"></div>
    </div>
    <div class="card">
      <div class="stats">
        <div id="filterInfo" class="sub">Showing all licenses</div>
        <input id="searchBox" placeholder="Search user, PC, code, IP, note…" style="min-width:280px" oninput="applyFilter()">
      </div>
      <div class="tbl-wrap">
        <table>
          <thead><tr><th>Code</th><th>Plan</th><th>Status &amp; Activity</th><th>Expires</th><th>User / PC</th><th>Note</th><th>Actions</th></tr></thead>
          <tbody id="rows"></tbody>
        </table>
      </div>
    </div>
    </div>
  </div>
</div>
<div class="modal-bg" id="editModal" onclick="if(event.target===this)closeEdit()">
  <div class="modal">
    <h2>Edit Access Code</h2>
    <div class="field">
      <label for="editCode">Access Code</label>
      <input id="editCode" class="mono">
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px">
      <div class="field">
        <label for="editPlan">Plan</label>
        <select id="editPlan" onchange="syncPreset('editPlan','editDays');updateEditFlags()">
          <option value="1d">1 Day</option>
          <option value="3d">3 Days</option>
          <option value="weekly">Weekly (7d)</option>
          <option value="monthly">Monthly (30d)</option>
          <option value="lifetime">Lifetime</option>
          <option value="custom">Custom Days</option>
        </select>
      </div>
      <div class="field">
        <label for="editDays">Days</label>
        <input id="editDays" type="number" min="0.1" step="0.5">
      </div>
    </div>
    <label class="chk" id="editFromNowWrap" style="display:none">
      <input type="checkbox" id="editFromNow">
      <span>Recalculate expiry starting from now (instead of activation time)</span>
    </label>
    <div style="display:grid;grid-template-columns:1fr 2fr;gap:10px">
      <div class="field">
        <label for="editMaxBots">Max Bots (0 = unli)</label>
        <input id="editMaxBots" type="number" min="0">
      </div>
      <div class="field">
        <label for="editNote">Customer / Note</label>
        <input id="editNote" placeholder="Customer / label">
      </div>
    </div>
    <div id="editWarn" class="sub" style="margin:2px 0 8px;display:none;color:#f6c453"></div>
    <div id="editErr" class="err" style="display:none"></div>
    <div class="row" style="justify-content:flex-end;margin-top:12px">
      <button class="sec" onclick="closeEdit()">Cancel</button>
      <button onclick="saveEdit()">Save Changes</button>
    </div>
  </div>
</div>
<div class="modal-bg report-modal-bg" id="usageModal" style="display:none" onclick="if(event.target===this)closeUsage()">
  <div class="modal report-modal">
    <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:12px">
      <div>
        <h2 style="margin:0">Usage Details · <span id="usageCode" class="mono"></span></h2>
        <div id="usageSub" class="sub" style="margin:4px 0 0"></div>
      </div>
      <button class="sec sm" onclick="closeUsage()">Close</button>
    </div>
    <div id="usageSummary" class="stats" style="margin-bottom:12px"></div>
    <div id="usageNote" class="sub" style="margin:0 0 10px;display:none"></div>
    <div style="font-size:12px;font-weight:700;color:#8bb4bd;text-transform:uppercase;letter-spacing:.4px;margin:8px 0 6px">Daily Breakdown (When Used & Played)</div>
    <div id="usageDaily" style="max-height:180px;overflow-y:auto;border:1px solid #1e353d;border-radius:8px;padding:8px 10px;margin-bottom:12px;background:#0b1316"></div>
    <div style="font-size:12px;font-weight:700;color:#8bb4bd;text-transform:uppercase;letter-spacing:.4px;margin:8px 0 6px">Recent Activity Log (Exact Timestamps)</div>
    <div id="usageEvents" style="max-height:240px;overflow-y:auto;border:1px solid #1e353d;border-radius:8px;background:#0b1316"></div>
  </div>
</div>
<script>
let TOKEN = sessionStorage.getItem('mr_admin') || '';
let CODES = [];
let LAST_NOW = 0;
let EDIT_IDX = -1;
let TAB = 'all';
let AUTO_TIMER = null;
let REPORT_VIEW = false;
let REPORT_ARCHIVE = false;
let ALL_REPORTS = [];
let OPEN_REPORT = '';
let OPEN_REPORT_RESOLVED = false;
let OPEN_REPORT_IDS = [];
let REPORT_IMAGES = [];
let REPORT_REQUEST = 0;
if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && OPEN_REPORT) collapseBugReport(true);
  });
}
if (TOKEN) { document.getElementById('secret').value = TOKEN; login(); }
function esc(v) {
  return String(v ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}
function syncPreset(selId, daysId) {
  const p = document.getElementById(selId).value;
  const d = document.getElementById(daysId);
  const map = {'1d': 1, '3d': 3, 'weekly': 7, 'monthly': 30, 'lifetime': 0};
  if (p in map) { d.value = map[p]; d.disabled = (p === 'lifetime'); } else { d.disabled = false; if (!Number(d.value)) d.value = 7; }
}
async function api(path, opts = {}) {
  const r = await fetch(path, { ...opts, headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + TOKEN, ...(opts.headers||{}) } });
  return r.json();
}
function syncAutoRefresh() {
  if (AUTO_TIMER) { clearInterval(AUTO_TIMER); AUTO_TIMER = null; }
  const chk = document.getElementById('autoRef');
  if (chk && chk.checked && TOKEN) {
    AUTO_TIMER = setInterval(refresh, 15000);
  }
}
async function login() {
  TOKEN = document.getElementById('secret').value.trim();
  const res = await api('/api/admin/codes');
  if (!res.ok) { document.getElementById('authMsg').textContent = 'Unauthorized password.'; return; }
  sessionStorage.setItem('mr_admin', TOKEN);
  document.getElementById('authMsg').textContent = '';
  document.getElementById('authBox').style.display = 'none';
  document.getElementById('panel').style.display = 'block';
  document.getElementById('topControls').style.display = 'flex';
  syncAutoRefresh();
  render(res.codes, res.server_time);
}
function logout() {
  TOKEN = '';
  sessionStorage.removeItem('mr_admin');
  if (AUTO_TIMER) { clearInterval(AUTO_TIMER); AUTO_TIMER = null; }
  document.getElementById('panel').style.display = 'none';
  document.getElementById('topControls').style.display = 'none';
  document.getElementById('secret').value = '';
  document.getElementById('authBox').style.display = 'flex';
  showAdminView(false);
  document.getElementById('reportRows').replaceChildren();
}
async function refresh() {
  if (!TOKEN) return;
  if (REPORT_VIEW) { await refreshBugReports(); return; }
  const res = await api('/api/admin/codes');
  if (res.ok) render(res.codes, res.server_time);
}
function clearBugDetails() {
  REPORT_REQUEST++;
  OPEN_REPORT = '';
  OPEN_REPORT_RESOLVED = false;
  for (const url of REPORT_IMAGES) URL.revokeObjectURL(url);
  REPORT_IMAGES = [];
  document.getElementById('reportImages').textContent = '';
  document.getElementById('reportText').textContent = '';
  document.getElementById('reportDetails').style.display = 'none';
  const modalResBtn = document.getElementById('modalResolveBtn');
  if (modalResBtn) modalResBtn.style.display = 'none';
  document.getElementById('reportCopyState').textContent = '';
  syncBugReportButtons();
}
function syncBugReportButtons() {
  for (const button of document.getElementById('reportRows').querySelectorAll('[data-report-toggle]')) {
    const expanded = button.dataset.reportToggle === OPEN_REPORT;
    button.textContent = expanded ? 'Collapse' : 'View';
    button.setAttribute('aria-expanded', String(expanded));
  }
}
function collapseBugReport(restoreFocus = false) {
  const id = OPEN_REPORT;
  clearBugDetails();
  if (restoreFocus) {
    const buttons = document.getElementById('reportRows').querySelectorAll('[data-report-toggle]');
    Array.from(buttons).find(button => button.dataset.reportToggle === id)?.focus();
  }
}
function showAdminView(reports) {
  REPORT_VIEW = reports;
  document.getElementById('reportsPanel').style.display = reports ? 'block' : 'none';
  document.getElementById('licensesPanel').style.display = reports ? 'none' : 'block';
  document.getElementById('licensesView').classList.toggle('sec', reports);
  document.getElementById('reportsView').classList.toggle('sec', !reports);
  if (!reports) clearBugDetails();
  if (TOKEN) refresh();
}
function fmtWordDateTime(tsSec) {
  if (!tsSec) return '—';
  const d = new Date(Number(tsSec) * 1000);
  if (Number.isNaN(d.getTime())) return '—';
  const datePart = d.toLocaleDateString('en-US', {month: 'long', day: 'numeric', year: 'numeric'});
  const timePart = d.toLocaleTimeString('en-US', {hour: 'numeric', minute: '2-digit', second: '2-digit'});
  return datePart + ', ' + timePart;
}
function showReportSection(archive) {
  REPORT_ARCHIVE = !!archive;
  const openTab = document.getElementById('openReportsTab');
  const archTab = document.getElementById('archiveReportsTab');
  if (openTab) openTab.classList.toggle('sec', REPORT_ARCHIVE);
  if (archTab) archTab.classList.toggle('sec', !REPORT_ARCHIVE);
  const bulkActs = document.getElementById('openReportBulkActs');
  if (bulkActs) bulkActs.style.display = REPORT_ARCHIVE ? 'none' : 'flex';
  renderBugReportsList();
}
function renderBugReportsList() {
  const state = document.getElementById('reportState');
  const built = ALL_REPORTS.map(report => {
    const tr = document.createElement('tr');
    for (const value of [fmtWordDateTime(report.received_at) + (report.resolved ? '  ✓ Resolved' : ''), report.category,
                         report.source, report.app_version, report.input_mode, report.reporter]) {
      const td = tr.insertCell(); td.textContent = value || '—';
    }
    if (report.resolved) tr.style.opacity = '0.78';
    const open = document.createElement('button');
    open.type = 'button'; open.className = 'sec sm'; open.textContent = 'View';
    open.dataset.reportToggle = report.id;
    open.setAttribute('aria-controls', 'reportDetails');
    open.onclick = () => OPEN_REPORT === report.id ? collapseBugReport() : openBugReport(report.id);
    const copy = document.createElement('button');
    copy.type = 'button'; copy.className = 'sec sm'; copy.textContent = 'Copy Report';
    copy.onclick = () => copyBugReport(report.id, copy);
    const resolve = document.createElement('button');
    resolve.type = 'button'; resolve.className = 'sec sm';
    resolve.textContent = report.resolved ? 'Unresolve' : 'Resolved';
    resolve.title = report.resolved ? 'Resolved reports are kept in Archive; click to move back to Open'
                                    : 'Archive this report; it will not be auto-deleted after 30 days';
    resolve.onclick = () => setBugReportResolved(report.id, !report.resolved, resolve);
    const actions = document.createElement('div');
    actions.className = 'acts';
    actions.append(open, copy, resolve);
    tr.insertCell().appendChild(actions);
    return {report, tr};
  });
  const headerRow = (text) => {
    const tr = document.createElement('tr');
    const td = tr.insertCell();
    td.colSpan = 7;
    td.textContent = text;
    td.style.cssText = 'font-weight:600;color:#22d3ee;padding-top:14px;border-top:1px solid #1f2937';
    return tr;
  };
  const open = built.filter(b => !b.report.resolved);
  const done = built.filter(b => b.report.resolved);
  OPEN_REPORT_IDS = open.map(b => b.report.id);
  const openTab = document.getElementById('openReportsTab');
  const archTab = document.getElementById('archiveReportsTab');
  if (openTab) { openTab.textContent = 'Open (' + open.length + ')'; openTab.classList.toggle('sec', REPORT_ARCHIVE); }
  if (archTab) { archTab.textContent = 'Archive (' + done.length + ')'; archTab.classList.toggle('sec', !REPORT_ARCHIVE); }
  const bulkActs = document.getElementById('openReportBulkActs');
  if (bulkActs) bulkActs.style.display = REPORT_ARCHIVE ? 'none' : 'flex';
  const copyAllBtn = document.getElementById('copyAllReportsBtn');
  if (copyAllBtn) copyAllBtn.disabled = !OPEN_REPORT_IDS.length;
  const zipAllBtn = document.getElementById('zipAllReportsBtn');
  if (zipAllBtn) zipAllBtn.disabled = !OPEN_REPORT_IDS.length;
  const resolveAllBtn = document.getElementById('resolveAllReportsBtn');
  if (resolveAllBtn) resolveAllBtn.disabled = !OPEN_REPORT_IDS.length;
  const rows = [];
  if (!REPORT_ARCHIVE) {
    if (open.length) rows.push(...open.map(b => b.tr));
    state.textContent = open.length ? 'Open reports are retained for 30 days' : 'No open bug reports.';
  } else {
    if (done.length) {
      const groups = new Map();
      for (const b of done) {
        const name = String(b.report.category || 'Other').split(' · ')[0];
        if (!groups.has(name)) groups.set(name, []);
        groups.get(name).push(b.tr);
      }
      for (const name of Array.from(groups.keys()).sort()) {
        rows.push(headerRow(name + ' (' + groups.get(name).length + ')'), ...groups.get(name));
      }
    }
    state.textContent = done.length ? 'Archived reports are kept permanently by category' : 'No archived bug reports yet.';
  }
  document.getElementById('reportRows').replaceChildren(...rows);
  syncBugReportButtons();
}
async function refreshBugReports() {
  const state = document.getElementById('reportState');
  try {
    const res = await api('/api/admin/bug-reports');
    if (!TOKEN || !REPORT_VIEW) return;
    if (!res.ok) throw new Error();
    ALL_REPORTS = res.reports || [];
    renderBugReportsList();
  } catch {
    state.textContent = 'Could not load bug reports. Try Refresh.';
  }
}
function crc32Bytes(bytes) {
  let c = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) {
    c ^= bytes[i];
    for (let k = 0; k < 8; k++) c = (c >>> 1) ^ (c & 1 ? 0xedb88320 : 0);
  }
  return (c ^ 0xffffffff) >>> 0;
}
function buildStoreZip(entries) {
  const enc = new TextEncoder();
  const locals = [];
  const centrals = [];
  let offset = 0;
  for (const {name, data} of entries) {
    const nameBytes = enc.encode(name);
    const bytes = data instanceof Uint8Array ? data : enc.encode(String(data));
    const crc = crc32Bytes(bytes);
    const lh = new Uint8Array(30 + nameBytes.length);
    const lv = new DataView(lh.buffer);
    lv.setUint32(0, 0x04034b50, true);
    lv.setUint16(4, 20, true);
    lv.setUint16(6, 0x0800, true);
    lv.setUint32(14, crc, true);
    lv.setUint32(18, bytes.length, true);
    lv.setUint32(22, bytes.length, true);
    lv.setUint16(26, nameBytes.length, true);
    lh.set(nameBytes, 30);
    const ch = new Uint8Array(46 + nameBytes.length);
    const cv = new DataView(ch.buffer);
    cv.setUint32(0, 0x02014b50, true);
    cv.setUint16(4, 20, true);
    cv.setUint16(6, 20, true);
    cv.setUint16(8, 0x0800, true);
    cv.setUint32(16, crc, true);
    cv.setUint32(20, bytes.length, true);
    cv.setUint32(24, bytes.length, true);
    cv.setUint16(28, nameBytes.length, true);
    cv.setUint32(42, offset, true);
    ch.set(nameBytes, 46);
    locals.push(lh, bytes);
    centrals.push(ch);
    offset += lh.length + bytes.length;
  }
  const cdSize = centrals.reduce((s, a) => s + a.length, 0);
  const eocd = new Uint8Array(22);
  const ev = new DataView(eocd.buffer);
  ev.setUint32(0, 0x06054b50, true);
  ev.setUint16(8, entries.length, true);
  ev.setUint16(10, entries.length, true);
  ev.setUint32(12, cdSize, true);
  ev.setUint32(16, offset, true);
  return new Blob([...locals, ...centrals, eocd], {type: 'application/zip'});
}
function oneByOnePromptHeader(count) {
  return [
    'Please fix all ' + count + ' open Macrorivai bug report(s) below **1 by 1** in order:',
    '1. Analyze and fix Report 1 first.',
    '2. Immediately after finishing that report, send an update explaining what happened (root cause, fix applied, and verification).',
    '3. Then proceed to the next report and repeat until all reports are done.',
    '4. After all reports are finished, provide a final summary of everything fixed and verified.',
  ].join('\\n');
}
async function copyAllBugReports(btn) {
  if (!TOKEN || !OPEN_REPORT_IDS.length) return;
  const token = TOKEN;
  const ids = OPEN_REPORT_IDS.slice();
  const status = document.getElementById('reportCopyState');
  status.textContent = 'Loading ' + ids.length + ' open report(s)…';
  btn.disabled = true;
  try {
    const reports = await Promise.all(ids.map(async id => {
      const res = await api('/api/admin/bug-reports/' + encodeURIComponent(id));
      if (!res.ok || TOKEN !== token) throw new Error();
      return res.report;
    }));
    const header = oneByOnePromptHeader(reports.length);
    const body = reports.map((r, i) => '=== REPORT ' + (i + 1) + ' OF ' + reports.length + ' ===\\n\\n' + formatBugReport(r)).join('\\n\\n\\n');
    await navigator.clipboard.writeText(header + '\\n\\n' + body);
    status.textContent = 'Copied ' + reports.length + ' open report(s) with 1-by-1 fix prompt.';
  } catch {
    if (TOKEN === token) status.textContent = 'Could not copy all reports. Check clipboard permission and try again.';
  } finally {
    btn.disabled = !OPEN_REPORT_IDS.length;
  }
}
async function downloadAllBugReportsZip(btn) {
  if (!TOKEN || !OPEN_REPORT_IDS.length) return;
  const token = TOKEN;
  const ids = OPEN_REPORT_IDS.slice();
  const status = document.getElementById('reportCopyState');
  status.textContent = 'Downloading ' + ids.length + ' open report(s) + images into ZIP…';
  btn.disabled = true;
  try {
    const entries = [];
    const sections = [];
    for (let i = 0; i < ids.length; i++) {
      const id = ids[i];
      const res = await api('/api/admin/bug-reports/' + encodeURIComponent(id));
      if (!res.ok || TOKEN !== token) throw new Error();
      const r = res.report;
      const folder = 'report_' + String(i + 1).padStart(2, '0') + '_' + id.slice(0, 8);
      const count = imageCount(r);
      const imagePaths = [];
      for (let idx = 0; idx < count; idx++) {
        try {
          const blob = await fetchReportImage(id, token, idx);
          if (TOKEN !== token) throw new Error();
          const imgName = folder + '/image_' + (idx + 1) + '.jpg';
          entries.push({name: imgName, data: new Uint8Array(await blob.arrayBuffer())});
          imagePaths.push(imgName);
        } catch { /* skip missing image */ }
      }
      const note = imagePaths.length ? 'Files in ZIP: ' + imagePaths.join(', ') : 'Available under View.';
      const txt = formatBugReport(r, note);
      entries.push({name: folder + '/report.txt', data: txt});
      sections.push('=== REPORT ' + (i + 1) + ' OF ' + ids.length + ' (' + folder + ') ===\\n\\n' + txt);
    }
    const master = oneByOnePromptHeader(ids.length) + '\\n\\n' + sections.join('\\n\\n\\n');
    entries.unshift({name: '00_PROMPT_1_BY_1.txt', data: master});
    const zipBlob = buildStoreZip(entries);
    const url = URL.createObjectURL(zipBlob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'macrorivai-open-reports-' + new Date().toISOString().slice(0, 10) + '.zip';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
    status.textContent = 'Downloaded ZIP with ' + ids.length + ' open report(s) and their images.';
  } catch {
    if (TOKEN === token) status.textContent = 'Could not download bug reports ZIP.';
  } finally {
    btn.disabled = !OPEN_REPORT_IDS.length;
  }
}
async function resolveAllBugReports(btn) {
  if (!TOKEN || !OPEN_REPORT_IDS.length) return;
  const ids = OPEN_REPORT_IDS.slice();
  if (!window.confirm('Mark all ' + ids.length + ' open report(s) as resolved?')) return;
  const token = TOKEN;
  const status = document.getElementById('reportCopyState');
  status.textContent = 'Marking ' + ids.length + ' report(s) as resolved…';
  btn.disabled = true;
  try {
    const results = await Promise.all(ids.map(id =>
      api('/api/admin/bug-reports/' + encodeURIComponent(id) + '/resolve',
          {method: 'POST', body: JSON.stringify({resolved: true})})
    ));
    if (TOKEN !== token) return;
    if (results.some(r => !r.ok)) throw new Error();
    await refreshBugReports();
    status.textContent = 'Marked ' + ids.length + ' report(s) as resolved.';
  } catch {
    if (TOKEN === token) status.textContent = 'Could not mark all reports as resolved.';
  } finally {
    btn.disabled = !OPEN_REPORT_IDS.length;
  }
}
async function setBugReportResolved(id, resolved, btn) {
  btn.disabled = true;
  try {
    const res = await api('/api/admin/bug-reports/' + encodeURIComponent(id) + '/resolve',
                          {method: 'POST', body: JSON.stringify({resolved})});
    if (!res.ok) throw new Error();
    await refreshBugReports();
  } catch {
    btn.disabled = false;
    document.getElementById('reportState').textContent = 'Could not update this report.';
  }
}
async function toggleOpenReportResolved(btn) {
  if (!OPEN_REPORT) return;
  const next = !OPEN_REPORT_RESOLVED;
  await setBugReportResolved(OPEN_REPORT, next, btn);
  if (OPEN_REPORT) collapseBugReport(false);
}
function imageCount(report) {
  return report.image_count ?? (report.has_image ? 1 : 0);
}
function formatBugReport(report, imageNote = 'Available under View.') {
  const counts = JSON.parse(report.counts || '{}');
  const reasons = {smart_no_cards: 'Could not read deployment bar', smart_remaining: 'Units remaining after retries',
                   smart_error: 'Smart Deploy stopped with an error', macro_stopped: 'Macro stopped unexpectedly',
                   ldplayer_popup: 'An LDPlayer popup stayed open over the game',
                   unknown_screen: 'The screen could not be recognized before recovery',
                   step_failed: 'A macro step encountered an error and entered recovery',
                   wall_price_unreadable: 'The wall price could not be read',
                   unexpected_battle_transition: 'An active battle appeared before matchmaking was complete'};
  const reason = Object.hasOwn(reasons, report.reason) ? reasons[report.reason] : '';
  return [
    'Macrorivai Bug Report',
    'Report ID: ' + report.id,
    'Received: ' + fmtWordDateTime(report.received_at),
    'Category: ' + report.category,
    'Type: ' + report.source,
    'App version: ' + (report.app_version || 'Unspecified'),
    'Mode: ' + report.input_mode,
    'Reporter: ' + (report.reporter || 'Unspecified'),
    reason ? 'Detected issue: ' + reason : '',
    Number.isInteger(counts.troops) ? 'Troops remaining: ' + counts.troops : '',
    Number.isInteger(counts.spells) ? 'Spells remaining: ' + counts.spells : '',
    'Explanation:\\n' + (report.description || 'No explanation provided.'),
    'Diagnostics:\\n' + (report.diagnostics || 'No diagnostics available.'),
    'Images: ' + (imageCount(report) ? imageCount(report) + ' attached. ' + imageNote : 'None attached.'),
  ].filter(Boolean).join('\\n\\n');
}
async function fetchReportImage(id, token, index) {
  const suffix = index ? '?index=' + index : '';
  const response = await fetch('/api/admin/bug-reports/' + encodeURIComponent(id) + '/image' + suffix,
                               {headers: {Authorization: 'Bearer ' + token}});
  if (!response.ok) throw new Error('Screenshot unavailable');
  return response.blob();
}
async function reportImagePng(image) {
  const bitmap = await createImageBitmap(image);
  try {
    const canvas = document.createElement('canvas');
    canvas.width = bitmap.width;
    canvas.height = bitmap.height;
    canvas.getContext('2d').drawImage(bitmap, 0, 0);
    return await new Promise((resolve, reject) => {
      canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error('Could not convert image')), 'image/png');
    });
  } finally {
    bitmap.close();
  }
}
async function copyReportImage(image, button, status) {
  if (!navigator.clipboard?.write || typeof ClipboardItem !== 'function') {
    status.textContent = 'Image copying is unavailable in this browser.';
    return;
  }
  button.disabled = true;
  status.textContent = 'Copying image…';
  const png = reportImagePng(image);
  try {
    // Request clipboard access during the click, while the PNG is prepared.
    await navigator.clipboard.write([new ClipboardItem({'image/png': png})]);
    status.textContent = 'Image copied.';
  } catch {
    await png.catch(() => {});
    status.textContent = 'Could not copy the image. Check clipboard permission and try again.';
  } finally {
    button.disabled = false;
  }
}
async function copyBugReport(id, btn) {
  if (!id || !TOKEN) return;
  const token = TOKEN;
  const status = document.getElementById('reportCopyState');
  status.textContent = 'Copying report…';
  btn.disabled = true;
  const details = api('/api/admin/bug-reports/' + encodeURIComponent(id)).then(res => {
    if (!res.ok || TOKEN !== token) throw new Error();
    return res.report;
  });
  try {
    if (navigator.clipboard?.write && typeof ClipboardItem === 'function') {
      // Start the clipboard write within the click gesture, then resolve the report and image.
      let copied = 0;
      const text = details.then(report => new Blob([formatBugReport(report)], {type: 'text/plain'}));
      const html = details.then(async report => {
        const images = await Promise.all(Array.from({length: imageCount(report)}, async (_, index) => {
          try {
            const image = await fetchReportImage(id, token, index);
            const data = await new Promise((resolve, reject) => {
              const reader = new FileReader();
              reader.onload = () => resolve(reader.result);
              reader.onerror = () => reject(reader.error);
              reader.readAsDataURL(image);
            });
            if (typeof data === 'string' && data.startsWith('data:image/jpeg;base64,')) {
              return '<p><img alt="Report image ' + (index + 1) + '" src="' + esc(data) + '"></p>';
            }
          } catch { /* The report text can still be copied. */ }
          return '';
        }));
        copied = images.filter(Boolean).length;
        if (TOKEN !== token) throw new Error();
        const body = formatBugReport(report, copied ? copied + ' included below.' : 'Available under View.');
        return new Blob(['<pre>' + esc(body) + '</pre>' + images.join('')], {type: 'text/html'});
      });
      try {
        await navigator.clipboard.write([new ClipboardItem({'text/plain': text, 'text/html': html})]);
        const report = await details;
        status.textContent = copied ? 'Report copied with ' + copied + ' of ' + imageCount(report) + ' images.' :
          imageCount(report) ? 'Report text copied. Images are available under View.' : 'Report copied.';
        return;
      } catch {
        await Promise.allSettled([text, html]);
      }
    }
    const report = await details;
    if (TOKEN !== token) throw new Error();
    await navigator.clipboard.writeText(formatBugReport(report));
    status.textContent = imageCount(report) ? 'Report text copied. Images are available under View.' : 'Report copied.';
  } catch {
    if (TOKEN === token) status.textContent = 'Could not copy the report. Check clipboard permission and try again.';
  } finally {
    btn.disabled = false;
  }
}
async function openBugReport(id) {
  clearBugDetails();
  OPEN_REPORT = id;
  syncBugReportButtons();
  const request = REPORT_REQUEST;
  const token = TOKEN;
  const state = document.getElementById('reportState');
  try {
    const res = await api('/api/admin/bug-reports/' + encodeURIComponent(id));
    if (!TOKEN || TOKEN !== token || !REPORT_VIEW || REPORT_REQUEST !== request) return;
    if (!res.ok) throw new Error();
    const r = res.report;
    OPEN_REPORT_RESOLVED = !!r.resolved;
    document.getElementById('reportTitle').textContent = r.category + ' · ' + r.source;
    document.getElementById('reportText').textContent = formatBugReport(r);
    const modalResBtn = document.getElementById('modalResolveBtn');
    if (modalResBtn) {
      modalResBtn.style.display = 'inline-block';
      modalResBtn.textContent = OPEN_REPORT_RESOLVED ? 'Unresolve' : 'Resolved';
      modalResBtn.disabled = false;
    }
    document.getElementById('reportDetails').style.display = 'block';
    const images = await Promise.allSettled(Array.from({length: imageCount(r)}, (_, i) => fetchReportImage(id, token, i)));
    if (images.length) {
      if (REPORT_REQUEST !== request || TOKEN !== token) return;
      images.forEach(({status, value}, index) => {
        if (status !== 'fulfilled') return;
        const preview = document.createElement('img');
        preview.alt = 'Report image ' + (index + 1);
        preview.style.cssText = 'display:block;max-width:100%;height:auto;margin:8px 0';
        preview.src = URL.createObjectURL(value);
        REPORT_IMAGES.push(preview.src);
        const attachment = document.createElement('div');
        attachment.style.marginBottom = '12px';
        const actions = document.createElement('div');
        actions.className = 'acts';
        const copy = document.createElement('button');
        copy.type = 'button';
        copy.className = 'sec sm';
        copy.textContent = 'Copy Image';
        copy.setAttribute('aria-label', 'Copy image ' + (index + 1));
        const feedback = document.createElement('span');
        feedback.className = 'sub';
        feedback.setAttribute('role', 'status');
        copy.onclick = () => copyReportImage(value, copy, feedback);
        actions.append(copy, feedback);
        attachment.append(preview, actions);
        document.getElementById('reportImages').appendChild(attachment);
      });
      if (images.some(image => image.status === 'rejected')) throw new Error();
    }
  } catch {
    if (REPORT_REQUEST === request) {
      if (document.getElementById('reportDetails').style.display === 'none') clearBugDetails();
      state.textContent = 'Could not load part of this report. Try opening it again.';
    }
  }
}
async function deleteBugReport() {
  const id = OPEN_REPORT;
  if (!id || !window.confirm('Permanently delete this bug report and screenshot?')) return;
  try {
    const res = await api('/api/admin/bug-reports/' + encodeURIComponent(id), {method: 'DELETE'});
    if (!res.ok) throw new Error();
    if (OPEN_REPORT === id) clearBugDetails();
    await refreshBugReports();
  } catch {
    document.getElementById('reportState').textContent = 'Could not delete this report.';
  }
}
async function createCodes() {
  const errEl = document.getElementById('createErr');
  errEl.style.display = 'none';
  const plan = document.getElementById('preset').value;
  const lifetime = plan === 'lifetime';
  const days = Number(document.getElementById('days').value || 7);
  const count = Number(document.getElementById('count').value || 1);
  const max_bots = Number(document.getElementById('maxBots').value || 0);
  const custom_code = document.getElementById('customCode').value.trim();
  const note = document.getElementById('note').value.trim();
  const res = await api('/api/admin/codes', { method: 'POST', body: JSON.stringify({ plan, lifetime, days, count, max_bots, custom_code, note }) });
  if (!res.ok) { errEl.textContent = res.error || 'Failed to generate code.'; errEl.style.display = 'block'; return; }
  document.getElementById('customCode').value = '';
  refresh();
}
async function act(action, code, extra = {}) {
  await api('/api/admin/action', { method: 'POST', body: JSON.stringify({ action, code, ...extra }) });
  refresh();
}
function copyCode(idx, btn) {
  const c = CODES[idx];
  if (!c) return;
  navigator.clipboard.writeText(c.code);
  const orig = btn.textContent;
  btn.textContent = 'Copied!';
  btn.style.background = '#15593c';
  btn.style.color = '#7ef7b8';
  setTimeout(() => { btn.textContent = orig; btn.style.background = ''; btn.style.color = ''; }, 1100);
}
function delCode(idx) {
  const c = CODES[idx];
  if (!c || !confirm('Delete access code ' + c.code + ' permanently?')) return;
  act('delete', c.code);
}
function setTab(next) {
  TAB = (TAB === next && next !== 'all') ? 'all' : next;
  render(CODES, LAST_NOW, true);
}
function updateEditFlags() {
  const c = CODES[EDIT_IDX];
  const isLife = document.getElementById('editPlan').value === 'lifetime';
  document.getElementById('editFromNowWrap').style.display = (c && c.bound_hwid && !isLife) ? 'flex' : 'none';
}
function openEdit(idx) {
  EDIT_IDX = idx;
  const c = CODES[idx];
  if (!c) return;
  document.getElementById('editErr').style.display = 'none';
  document.getElementById('editCode').value = c.code;
  const sel = document.getElementById('editPlan');
  const std = ['1d','3d','weekly','monthly','lifetime','custom'];
  sel.value = std.includes(String(c.plan).toLowerCase()) ? String(c.plan).toLowerCase() : 'custom';
  const daysVal = c.duration_seconds ? Number((c.duration_seconds / 86400).toFixed(2)) : (sel.value === 'lifetime' ? 0 : 7);
  document.getElementById('editDays').value = daysVal;
  document.getElementById('editDays').disabled = (sel.value === 'lifetime');
  document.getElementById('editMaxBots').value = Number(c.max_bots || 0);
  document.getElementById('editNote').value = c.note || '';
  document.getElementById('editFromNow').checked = false;
  const warn = document.getElementById('editWarn');
  if (c.bound_hwid) {
    warn.textContent = 'Note: This code is active on a PC. If you rename the code, re-enter the new code on that PC.';
    warn.style.display = 'block';
  } else {
    warn.style.display = 'none';
  }
  updateEditFlags();
  document.getElementById('editModal').style.display = 'flex';
}
function closeEdit() {
  document.getElementById('editModal').style.display = 'none';
  EDIT_IDX = -1;
}
async function saveEdit() {
  const c = CODES[EDIT_IDX];
  if (!c) return;
  const errEl = document.getElementById('editErr');
  errEl.style.display = 'none';
  const plan = document.getElementById('editPlan').value;
  const lifetime = plan === 'lifetime';
  const days = Number(document.getElementById('editDays').value || 0);
  if (!lifetime && (!days || days <= 0)) {
    errEl.textContent = 'Days must be greater than 0.';
    errEl.style.display = 'block';
    return;
  }
  const res = await api('/api/admin/action', {
    method: 'POST',
    body: JSON.stringify({
      action: 'edit',
      code: c.code,
      new_code: document.getElementById('editCode').value.trim(),
      plan,
      lifetime,
      days,
      from_now: document.getElementById('editFromNow').checked,
      max_bots: Number(document.getElementById('editMaxBots').value || 0),
      note: document.getElementById('editNote').value.trim()
    })
  });
  if (!res.ok) {
    errEl.textContent = res.error || 'Failed to update code.';
    errEl.style.display = 'block';
    return;
  }
  closeEdit();
  refresh();
}
function fmtLeft(sec) {
  if (sec <= 0) return 'Expired';
  const d = Math.floor(sec / 86400), h = Math.floor((sec % 86400) / 3600), m = Math.floor((sec % 3600) / 60);
  if (d > 0) return d + 'd ' + h + 'h left';
  if (h > 0) return h + 'h ' + m + 'm left';
  return Math.max(1, m) + 'm left';
}
function fmtExpiresCell(c, now) {
  if (c.expires_at) {
    const dt = fmtWordDateTime(c.expires_at);
    return '<div class="exp-main">' + esc(fmtLeft(c.expires_at - now)) + '</div><div class="subinfo">' + esc(dt) + '</div>';
  }
  if (c.duration_seconds != null) {
    return '<div class="exp-main">' + Number((c.duration_seconds / 86400).toFixed(2)) + 'd</div><div class="subinfo">Starts on redeem</div>';
  }
  return '<div class="exp-life">Lifetime</div><div class="subinfo">Never expires</div>';
}
function fmtAgo(ts, now) {
  if (!ts) return 'Never';
  const sec = Math.max(0, now - ts);
  if (sec < 3) return 'just now';
  if (sec < 60) return sec + 's ago';
  if (sec < 3600) return Math.floor(sec / 60) + 'm ago';
  if (sec < 86400) return Math.floor(sec / 3600) + 'h ago';
  return Math.floor(sec / 86400) + 'd ago';
}
function fmtUserCell(c) {
  if (!c.bound_hwid) return '<span class="subinfo">-</span>';
  const main = c.device_label ? esc(c.device_label) : '<span class="subinfo">Unknown PC</span>';
  const parts = [];
  if (c.app_version) parts.push('v' + esc(c.app_version));
  if (c.client_ip) parts.push(esc(c.client_ip));
  parts.push(esc(c.bound_hwid.slice(0, 12)) + '…');
  return '<div><strong>' + main + '</strong><div class="subinfo mono">' + parts.join(' · ') + '</div></div>';
}
function applyFilter() {
  render(CODES, LAST_NOW, true);
}
function render(codes, now, fromFilter = false) {
  if (!fromFilter) {
    CODES = codes || [];
    LAST_NOW = now || Math.floor(Date.now() / 1000);
  }
  const tNow = LAST_NOW || now;
  const q = String((document.getElementById('searchBox') || {}).value || '').trim().toLowerCase();
  let onlineN = 0, activeN = 0, trialN = 0, unusedN = 0;
  for (const c of CODES) {
    const exp = c.status === 'active' && c.expires_at && tNow >= c.expires_at;
    if (c.status === 'unused') unusedN++;
    else if (c.status === 'active' && !exp) {
      activeN++;
      if (c.plan === 'trial') trialN++;
      if (c.last_seen_at && (tNow - c.last_seen_at) <= 120) onlineN++;
    }
  }
  const kpiEl = document.getElementById('kpiRow');
  if (kpiEl) {
    const cards = [
      ['all', 'Total Codes', CODES.length, ''],
      ['online', 'Online Now', onlineN, 'k-on'],
      ['active', 'Active', activeN, ''],
      ['trial', 'Free Trials', trialN, ''],
      ['unused', 'Unused', unusedN, ''],
    ];
    kpiEl.innerHTML = cards.map(([id, lbl, val, cls]) =>
      \`<button type="button" class="kpi \${cls} \${TAB===id?'sel':''}" onclick="setTab('\${id}')"><div class="k-lbl">\${lbl}</div><div class="k-val">\${val}</div></button>\`
    ).join('');
  }
  const infoEl = document.getElementById('filterInfo');
  const labels = {all:'Showing all codes', online:'Filtered: Live heartbeat (last 2m)', active:'Filtered: Active licenses', trial:'Filtered: Free Trials', unused:'Filtered: Unused codes'};
  if (infoEl) infoEl.textContent = labels[TAB] || labels.all;
  const tb = document.getElementById('rows');
  tb.innerHTML = CODES.map((c, idx) => {
    const expired = c.status === 'active' && c.expires_at && tNow >= c.expires_at;
    const st = expired ? 'expired' : c.status;
    const isOnline = (st === 'active' && c.last_seen_at && (tNow - c.last_seen_at) <= 120);
    if (TAB === 'online' && !isOnline) return '';
    if (TAB === 'active' && st !== 'active') return '';
    if (TAB === 'trial' && !(st === 'active' && c.plan === 'trial')) return '';
    if (TAB === 'unused' && st !== 'unused') return '';
    if (q) {
      const hay = [c.code, c.plan, c.status, c.device_label, c.client_ip, c.app_version, c.bound_hwid, c.note].join(' ').toLowerCase();
      if (!hay.includes(q)) return '';
    }
    const uses = Number(c.use_count || 0) || (c.verify_count ? 1 : 0);
    const plays = Number(c.play_count || 0);
    const lastPlayTxt = c.last_play_at ? ' · Last play ' + fmtWordDateTime(c.last_play_at) : '';
    const seenTitle = c.verify_count ? ' title="' + esc(c.verify_count + ' total heartbeats' + lastPlayTxt) + '"' : '';
    const lastOnlineLine = c.last_seen_at
      ? '<div class="subinfo">Last online: ' + esc(fmtWordDateTime(c.last_seen_at)) + ' (' + esc(fmtAgo(c.last_seen_at, tNow)) + ')</div>'
      : '';
    const seenTxt = c.last_seen_at ? 'Used ' + uses + 'x · Played ' + plays + 'x' : 'Never used';
    return \`<tr>
      <td><div class="code-cell"><span class="mono">\${esc(c.code)}</span><button class="sec sm" onclick="copyCode(\${idx},this)">Copy</button></div></td>
      <td><span class="plan-pill">\${esc(c.plan)}\${c.max_bots ? ' · '+c.max_bots+' bot' : ''}</span></td>
      <td><div style="display:flex;align-items:center;gap:6px;white-space:nowrap"><span class="badge \${esc(st)}">\${esc(st)}</span>\${isOnline ? '<span class="badge online"><span class="dot"></span>Online</span>' : ''}</div>\${lastOnlineLine}<div class="subinfo"\${seenTitle}>\${seenTxt} · <a href="#" style="color:#22d3d3;text-decoration:none" onclick="openUsage(\${idx});return false">Details</a></div></td>
      <td>\${fmtExpiresCell(c, tNow)}</td>
      <td>\${fmtUserCell(c)}</td>
      <td>\${esc(c.note || '')}</td>
      <td><div class="acts">
        <button class="sec sm" onclick="openUsage(\${idx})">Details</button>
        <button class="sec sm" onclick="openEdit(\${idx})">Edit</button>
        \${c.status === 'revoked' ? \`<button class="sec sm" onclick="act('reactivate',CODES[\${idx}].code)">Unrevoke</button>\` : \`<button class="red sm" onclick="act('revoke',CODES[\${idx}].code)">Revoke</button>\`}
        <button class="sec sm" onclick="act('reset_hwid',CODES[\${idx}].code)">Reset PC</button>
        \${c.expires_at ? \`<button class="sec sm" onclick="act('extend',CODES[\${idx}].code,{days:7})">+7d</button>\` : ''}
        <button class="red sm" onclick="delCode(\${idx})">Delete</button>
      </div></td>
    </tr>\`;
  }).join('');
}

function closeUsage() {
  document.getElementById('usageModal').style.display = 'none';
}

async function openUsage(idx) {
  const c = CODES[idx];
  if (!c) return;
  document.getElementById('usageCode').textContent = c.code;
  document.getElementById('usageSub').textContent = (c.note ? c.note + ' · ' : '') + (c.device_label || c.bound_hwid || 'Not bound yet');
  document.getElementById('usageSummary').innerHTML = '';
  document.getElementById('usageNote').style.display = 'none';
  document.getElementById('usageDaily').innerHTML = '<div class="subinfo">Loading usage details...</div>';
  document.getElementById('usageEvents').innerHTML = '';
  document.getElementById('usageModal').style.display = 'flex';
  const res = await api('/api/admin/codes/' + encodeURIComponent(c.code) + '/usage');
  if (!res.ok) {
    document.getElementById('usageDaily').innerHTML = '<div class="err">' + esc(res.error || 'Failed to load usage details.') + '</div>';
    return;
  }
  const lic = res.license || c;
  const events = res.events || [];
  const totalUses = Number(lic.use_count || 0) || (lic.verify_count ? 1 : 0);
  const totalPlays = Number(lic.play_count || 0);
  document.getElementById('usageSummary').innerHTML =
    '<div class="stat"><div class="k">Total Used</div><div class="v">' + totalUses + 'x</div></div>' +
    '<div class="stat"><div class="k">Total Played</div><div class="v">' + totalPlays + 'x</div></div>' +
    '<div class="stat"><div class="k">Heartbeats</div><div class="v">' + Number(lic.verify_count || 0) + '</div></div>' +
    '<div class="stat"><div class="k">Last Online</div><div class="v" style="font-size:13px">' + esc(lic.last_seen_at ? fmtWordDateTime(lic.last_seen_at) : 'Never') + '</div></div>';
  if (events.length < totalUses) {
    const noteEl = document.getElementById('usageNote');
    noteEl.textContent = 'Note: Exact timestamps below are recorded starting from this update; earlier counts are included in the totals above.';
    noteEl.style.display = 'block';
  }
  const byDay = new Map();
  for (const ev of events) {
    const d = new Date(Number(ev.created_at) * 1000).toLocaleDateString('en-US', { month: 'long', day: 'numeric', year: 'numeric' });
    if (!byDay.has(d)) byDay.set(d, { uses: 0, plays: 0, lastAt: Number(ev.created_at) });
    const rec = byDay.get(d);
    if (ev.event_type === 'play') rec.plays += 1;
    else rec.uses += 1;
    if (Number(ev.created_at) > rec.lastAt) rec.lastAt = Number(ev.created_at);
  }
  document.getElementById('usageDaily').innerHTML = byDay.size
    ? Array.from(byDay.entries()).map(([day, rec]) =>
        '<div style="display:flex;justify-content:space-between;gap:12px;padding:4px 0;border-bottom:1px solid #16282f;font-size:12px">' +
        '<span style="color:#e6f3f6;font-weight:600">' + esc(day) + '</span>' +
        '<span style="color:#8bb4bd">Used ' + rec.uses + 'x · Played ' + rec.plays + 'x</span></div>'
      ).join('')
    : '<div class="subinfo">No timestamped sessions recorded yet.</div>';
  document.getElementById('usageEvents').innerHTML = events.length
    ? '<table style="width:100%;border-collapse:collapse;font-size:12px"><thead><tr>' +
      '<th style="text-align:left;padding:6px 10px;color:#8bb4bd;border-bottom:1px solid #1e353d">When</th>' +
      '<th style="text-align:left;padding:6px 10px;color:#8bb4bd;border-bottom:1px solid #1e353d">Event</th>' +
      '<th style="text-align:left;padding:6px 10px;color:#8bb4bd;border-bottom:1px solid #1e353d">Device / Version</th>' +
      '</tr></thead><tbody>' +
      events.map(ev =>
        '<tr><td style="padding:5px 10px;border-bottom:1px solid #16282f;color:#e6f3f6">' + esc(fmtWordDateTime(ev.created_at)) + '</td>' +
        '<td style="padding:5px 10px;border-bottom:1px solid #16282f"><span class="badge ' + (ev.event_type === 'play' ? 'active' : 'online') + '">' + (ev.event_type === 'play' ? 'Played' : 'Used') + '</span></td>' +
        '<td style="padding:5px 10px;border-bottom:1px solid #16282f;color:#8bb4bd">' + esc([ev.device_label, ev.app_version ? 'v' + ev.app_version : '', ev.client_ip].filter(Boolean).join(' · ')) + '</td></tr>'
      ).join('') + '</tbody></table>'
    : '<div class="subinfo" style="padding:10px">No activity log entries yet.</div>';
}
</script>
</body>
</html>`;

export default {
  async scheduled(_controller, env, ctx) {
    ctx.waitUntil(pruneBugReports(env));
  },
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "POST" && url.pathname === "/api/bug-reports") {
      return receiveBugReport(request, env, json);
    }
    if (request.method === "POST" && url.pathname === "/api/activate") {
      return handleActivate(request, env);
    }
    if (request.method === "POST" && url.pathname === "/api/verify") {
      return handleVerify(request, env);
    }
    if (request.method === "POST" && url.pathname === "/api/trial") {
      return handleTrial(request, env);
    }
    if (request.method === "POST" && url.pathname === "/api/trial/status") {
      return handleTrialStatus(request, env);
    }
    if (request.method === "POST" && url.pathname === "/api/refresh") {
      return handleRefresh(request, env);
    }
    if (request.method === "GET" && (url.pathname === "/admin" || url.pathname === "/admin/")) {
      return new Response(ADMIN_HTML, { headers: ADMIN_HTML_HEADERS });
    }
    if (url.pathname.startsWith("/api/admin/")) {
      await ensureSchemaColumns(env);
      const now = Math.floor(Date.now() / 1000);
      const adminKeys = ipRateKey(request, "admin-ip");
      const retryAfter = await isActivateRateLimited(env, adminKeys, now);
      if (retryAfter > 0) {
        const mins = Math.max(1, Math.ceil(retryAfter / 60));
        return json({ ok: false, error: "rate_limited", message: `Too many failed admin attempts. Try again in ${mins} minute(s).` }, 429);
      }
      if (!(await isAdminAuthorized(request, env))) {
        await recordActivateFail(env, adminKeys, now);
        return json({ ok: false, error: "unauthorized" }, 401);
      }
      if (url.pathname === "/api/admin/bug-reports" || url.pathname.startsWith("/api/admin/bug-reports/")) {
        return adminBugReports(request, env, json, url.pathname);
      }
      if (request.method === "GET" && url.pathname === "/api/admin/codes") {
        return handleAdminList(env);
      }
      if (request.method === "GET" && url.pathname.startsWith("/api/admin/codes/") && url.pathname.endsWith("/usage")) {
        const codePart = decodeURIComponent(url.pathname.slice("/api/admin/codes/".length, -"/usage".length));
        return handleAdminUsage(env, codePart);
      }
      if (request.method === "POST" && url.pathname === "/api/admin/codes") {
        return handleAdminCreate(request, env);
      }
      if (request.method === "POST" && url.pathname === "/api/admin/action") {
        return handleAdminAction(request, env);
      }
    }
    if (!url.pathname.startsWith("/api/") && env.ASSETS) {
      return env.ASSETS.fetch(request);
    }
    return json({ ok: false, error: "not_found" }, 404);
  },
};
