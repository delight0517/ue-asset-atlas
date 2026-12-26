export const CCTV_SLOT_COUNT = 4;
export const CCTV_ACTIVE_WINDOW_MS = 20_000;
export const CCTV_IDLE_GRACE_MS = 60_000;

function extractSlotSessionId(entry) {
  if (!entry) return "";
  if (typeof entry === "string") return entry.trim();
  if (typeof entry === "object" && typeof entry.session_id === "string") {
    return entry.session_id.trim();
  }
  return "";
}

export function resolveIdleTiming(session, nowMs = Date.now(), options = {}) {
  const activeWindowMs = Number.isFinite(options.activeWindowMs)
    ? Math.max(0, Number(options.activeWindowMs))
    : CCTV_ACTIVE_WINDOW_MS;
  const idleGraceMs = Number.isFinite(options.idleGraceMs)
    ? Math.max(0, Number(options.idleGraceMs))
    : CCTV_IDLE_GRACE_MS;

  if (Boolean(session?.active)) {
    return {
      active: true,
      idleSinceMs: null,
      idleElapsedMs: 0,
      graceRemainingMs: idleGraceMs,
      eligible: true,
    };
  }

  let idleSinceMs = null;
  if (Number.isFinite(session?.idle_since) && Number(session.idle_since) > 0) {
    idleSinceMs = Number(session.idle_since) * 1000;
  } else if (Number.isFinite(session?.idle_elapsed_sec) && Number(session.idle_elapsed_sec) >= 0) {
    idleSinceMs = nowMs - Number(session.idle_elapsed_sec) * 1000;
  } else if (Number.isFinite(session?.activity_mtime) && Number(session.activity_mtime) > 0) {
    idleSinceMs = Number(session.activity_mtime) * 1000 + activeWindowMs;
  } else if (Number.isFinite(options.prevIdleSinceMs)) {
    idleSinceMs = Number(options.prevIdleSinceMs);
  } else {
    idleSinceMs = nowMs;
  }

  const idleElapsedMs = Math.max(0, nowMs - idleSinceMs);
  const graceRemainingMs = Math.max(0, idleGraceMs - idleElapsedMs);
  return {
    active: false,
    idleSinceMs,
    idleElapsedMs,
    graceRemainingMs,
    eligible: idleElapsedMs <= idleGraceMs,
  };
}

export function resolveCctvSlots(sessions, prevSlots = [], nowMs = Date.now(), options = {}) {
  const maxSlots = Number.isInteger(options.maxSlots) && options.maxSlots > 0
    ? options.maxSlots
    : CCTV_SLOT_COUNT;
  const activeWindowMs = Number.isFinite(options.activeWindowMs)
    ? Math.max(0, Number(options.activeWindowMs))
    : CCTV_ACTIVE_WINDOW_MS;
  const idleGraceMs = Number.isFinite(options.idleGraceMs)
    ? Math.max(0, Number(options.idleGraceMs))
    : CCTV_IDLE_GRACE_MS;
  const serverSlots = Array.isArray(options.serverSlots) ? options.serverSlots : null;
  const prevIdleMap = options.prevIdleMap instanceof Map ? options.prevIdleMap : null;

  const byId = new Map();
  const seenPrevIdle = new Map();
  if (prevIdleMap) {
    for (const [k, v] of prevIdleMap.entries()) {
      if (Number.isFinite(v)) seenPrevIdle.set(k, v);
    }
  }
  const normalizedPrev = Array.from({ length: maxSlots }, (_, idx) => {
    const raw = Array.isArray(prevSlots) ? prevSlots[idx] : null;
    const sid = extractSlotSessionId(raw);
    if (sid && raw && typeof raw === "object" && Number.isFinite(raw.idleSinceMs)) {
      seenPrevIdle.set(sid, Number(raw.idleSinceMs));
    }
    return sid;
  });

  if (serverSlots) {
    for (const entry of serverSlots) {
      const sid = extractSlotSessionId(entry);
      if (sid && typeof entry === "object" && !byId.has(sid)) {
        byId.set(sid, entry);
      }
    }
  }
  if (Array.isArray(sessions)) {
    for (const entry of sessions) {
      const sid = extractSlotSessionId(entry);
      if (sid) byId.set(sid, entry);
    }
  }

  const timingById = new Map();
  for (const [sid, sess] of byId.entries()) {
    const timing = resolveIdleTiming(sess, nowMs, {
      activeWindowMs,
      idleGraceMs,
      prevIdleSinceMs: seenPrevIdle.get(sid) ?? null,
    });
    timingById.set(sid, timing);
  }

  const slots = Array.from({ length: maxSlots }, () => null);
  const placed = new Set();

  // Pass 1: Keep pinned sessions in their exact slot indices while eligible.
  for (let idx = 0; idx < maxSlots; idx++) {
    const sid = normalizedPrev[idx];
    if (!sid || placed.has(sid) || !byId.has(sid)) continue;
    const timing = timingById.get(sid);
    if (!timing?.eligible) continue;
    slots[idx] = {
      ...byId.get(sid),
      slotIndex: idx,
      active: timing.active,
      idleSinceMs: timing.idleSinceMs,
      idleElapsedMs: timing.idleElapsedMs,
      graceRemainingMs: timing.graceRemainingMs,
    };
    placed.add(sid);
  }

  // Pass 2: Honor backend slot hints for newly introduced sessions when target slot is free.
  if (serverSlots) {
    for (let idx = 0; idx < maxSlots; idx++) {
      if (slots[idx] !== null) continue;
      const sid = extractSlotSessionId(serverSlots[idx]);
      if (!sid || placed.has(sid) || !byId.has(sid)) continue;
      const timing = timingById.get(sid);
      if (!timing?.eligible) continue;
      slots[idx] = {
        ...byId.get(sid),
        slotIndex: idx,
        active: timing.active,
        idleSinceMs: timing.idleSinceMs,
        idleElapsedMs: timing.idleElapsedMs,
        graceRemainingMs: timing.graceRemainingMs,
      };
      placed.add(sid);
    }
  }

  // Pass 3: Place any remaining eligible sessions into empty slots (or preempt longest-idle slot if LIVE).
  const incoming = [];
  for (const [sid, sess] of byId.entries()) {
    if (placed.has(sid)) continue;
    const timing = timingById.get(sid);
    if (timing?.eligible) {
      incoming.push({ sid, sess, timing });
    }
  }
  incoming.sort((a, b) => {
    const actDiff = (b.timing.active ? 1 : 0) - (a.timing.active ? 1 : 0);
    if (actDiff !== 0) return actDiff;
    const mtDiff = (Number(b.sess.activity_mtime) || 0) - (Number(a.sess.activity_mtime) || 0);
    if (mtDiff !== 0) return mtDiff;
    return a.sid.localeCompare(b.sid);
  });

  for (const { sid, sess, timing } of incoming) {
    let targetIdx = slots.findIndex((item) => item === null);
    if (targetIdx < 0 && timing.active) {
      let oldestIdleIdx = -1;
      let oldestIdleElapsed = -1;
      for (let idx = 0; idx < maxSlots; idx++) {
        const occ = slots[idx];
        if (occ && !occ.active && occ.idleElapsedMs > oldestIdleElapsed) {
          oldestIdleElapsed = occ.idleElapsedMs;
          oldestIdleIdx = idx;
        }
      }
      targetIdx = oldestIdleIdx;
    }
    if (targetIdx < 0) continue;
    slots[targetIdx] = {
      ...sess,
      slotIndex: targetIdx,
      active: timing.active,
      idleSinceMs: timing.idleSinceMs,
      idleElapsedMs: timing.idleElapsedMs,
      graceRemainingMs: timing.graceRemainingMs,
    };
    placed.add(sid);
  }

  return slots;
}

export class CctvSlotTracker {
  constructor(options = {}) {
    this.maxSlots = Number.isInteger(options.maxSlots) && options.maxSlots > 0
      ? options.maxSlots
      : CCTV_SLOT_COUNT;
    this.activeWindowMs = Number.isFinite(options.activeWindowMs)
      ? Math.max(0, Number(options.activeWindowMs))
      : CCTV_ACTIVE_WINDOW_MS;
    this.idleGraceMs = Number.isFinite(options.idleGraceMs)
      ? Math.max(0, Number(options.idleGraceMs))
      : CCTV_IDLE_GRACE_MS;
    this.slots = Array.from({ length: this.maxSlots }, () => null);
    this.idleSinceById = new Map();
    this.lastSessions = [];
    this.lastServerSlots = null;
  }

  update(payloadOrSessions, nowMs = Date.now()) {
    const isArray = Array.isArray(payloadOrSessions);
    const sessions = isArray
      ? payloadOrSessions
      : (Array.isArray(payloadOrSessions?.sessions) ? payloadOrSessions.sessions : []);
    const serverSlots = !isArray && Array.isArray(payloadOrSessions?.cctv_slots)
      ? payloadOrSessions.cctv_slots
      : null;

    this.lastSessions = sessions;
    this.lastServerSlots = serverSlots;
    return this._compute(sessions, serverSlots, nowMs);
  }

  tick(nowMs = Date.now()) {
    return this._compute(this.lastSessions, this.lastServerSlots, nowMs);
  }

  _compute(sessions, serverSlots, nowMs) {
    const nextSlots = resolveCctvSlots(sessions, this.slots, nowMs, {
      maxSlots: this.maxSlots,
      activeWindowMs: this.activeWindowMs,
      idleGraceMs: this.idleGraceMs,
      serverSlots,
      prevIdleMap: this.idleSinceById,
    });
    const activeIds = new Set();
    for (const slot of nextSlots) {
      if (!slot) continue;
      activeIds.add(slot.session_id);
      if (slot.active) {
        this.idleSinceById.delete(slot.session_id);
      } else if (Number.isFinite(slot.idleSinceMs)) {
        this.idleSinceById.set(slot.session_id, slot.idleSinceMs);
      }
    }
    for (const sid of Array.from(this.idleSinceById.keys())) {
      if (!activeIds.has(sid)) {
        this.idleSinceById.delete(sid);
      }
    }
    this.slots = nextSlots;
    return nextSlots;
  }

  getSlots() {
    return this.slots.slice();
  }

  reset() {
    this.slots = Array.from({ length: this.maxSlots }, () => null);
    this.idleSinceById.clear();
    this.lastSessions = [];
    this.lastServerSlots = null;
  }
}
