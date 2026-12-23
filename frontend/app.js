"use strict";
// 모든 서버 데이터는 textContent / DOM API 로만 화면에 넣는다(innerHTML 미사용 → XSS 차단).
const SESSION = { token: document.querySelector('meta[name="ko-session"]').content };
const state = {
  vaultId: "vault-main", view: "vault", connected: true,
  jobId: null, results: [], sel: null, // sel: 선택된 결과 객체(서버 값)
  dirty: false, approveKey: null, busy: false, pollTimer: null,
};

// ---------------------------------------------------------------- 유틸
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") el.className = v;
    else if (k === "onclick") el.addEventListener("click", v);
    else if (k === "oninput") el.addEventListener("input", v);
    else if (k === "onchange") el.addEventListener("change", v);
    else if (v === true) el.setAttribute(k, "");
    else if (v !== false && v != null) el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
const $ = (id) => document.getElementById(id);
function tag(text, kind) { return h("span", { class: "tag " + (kind || "") }, text); }
function side(obj) { $("sideLog").textContent = typeof obj === "string" ? obj : JSON.stringify(obj, null, 2); }
async function sha256Hex(str) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(str));
  return Array.from(new Uint8Array(buf)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

class ApiError extends Error { constructor(status, code, message, detail) { super(message); this.status = status; this.code = code; this.detail = detail; } }

async function refreshSession() {
  const r = await fetch("/api/session/refresh");
  if (!r.ok) throw new Error("세션 갱신 실패");
  SESSION.token = (await r.json()).token;
}

async function api(url, opts = {}, retried = false) {
  const headers = { "X-Session-Token": SESSION.token, ...(opts.headers || {}) };
  if (opts.body && !(opts.body instanceof FormData) && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
  let res;
  try { res = await fetch(url, { ...opts, headers }); }
  catch (e) { setConn(false); throw new ApiError(0, "NETWORK", "로컬 서버에 연결할 수 없습니다."); }
  setConn(true);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const d = data.detail || {};
    const code = typeof d === "object" ? d.code : "ERROR";
    if (!retried && res.status === 401 && (code === "SESSION_EXPIRED" || code === "UNAUTHORIZED_SESSION")) {
      await refreshSession();           // 세션 만료 → 같은 출처 검증 후 갱신, 원 요청 1회 재시도
      return api(url, opts, true);
    }
    const msg = (typeof d === "object" ? d.message : null) || (Array.isArray(data.detail) ? "요청 형식이 올바르지 않습니다." : "오류");
    throw new ApiError(res.status, code, msg, d);
  }
  return data;
}
function setConn(ok) { state.connected = ok; $("connBanner").style.display = ok ? "none" : "block"; }
const post = (url, body, headers) => api(url, { method: "POST", body: JSON.stringify(body ?? {}), headers });

// ---------------------------------------------------------------- 내비게이션
const VIEWS = [["vault", "1. Vault 연결"], ["input", "2. 새 자료 입력"], ["queue", "3. 처리 큐"], ["review", "4. 검토 · 승인"], ["recovery", "5. 복구"], ["history", "6. 이력 · 설정"]];
function renderNav() {
  const nav = $("nav"); nav.replaceChildren();
  for (const [id, label] of VIEWS) nav.append(h("button", { class: state.view === id ? "active" : "", onclick: () => go(id) }, label));
}
function go(view) { state.view = view; renderNav(); const fn = { vault: viewVault, input: viewInput, queue: viewQueue, review: viewReview, recovery: viewRecovery, history: viewHistory }[view]; stopPoll(); fn(); }
function stopPoll() { if (state.pollTimer) { clearInterval(state.pollTimer); state.pollTimer = null; } }
function msgBox(id) { return h("span", { id, class: "muted" }); }
function setMsg(id, text, kind) { const el = $(id); if (!el) return; el.textContent = text; el.className = kind === "err" ? "err" : kind === "ok" ? "ok" : "muted"; }

// ---------------------------------------------------------------- 상태 표시
async function refreshHealth() {
  try {
    const hl = await api("/api/system/health");
    state.health = hl;
    const v = hl.vault ? `${hl.vault.name} (${hl.vault.status})` : "Vault 미연결";
    $("healthStatus").textContent = `서버: ${hl.status} · ${v}`;
    if (hl.vault) state.vaultId = hl.vault.vault_id;
    const mb = $("modeBanner");
    if (hl.generator_mode !== "LLM") { mb.style.display = "block"; mb.textContent = "LLM 미연동(규칙 기반 초안 모드): 폴더 추천과 구조화 품질이 낮습니다. API 키를 설정하면 AI 모드가 됩니다."; }
    else { mb.style.display = "block"; mb.textContent = `AI 모드: 이해·분류 ${hl.models.small} / 구조화 ${hl.models.strong}${hl.batch_mode ? " / Batch" : ""}. 기존 노트 본문은 AI 에 전송하지 않고, 제외 폴더는 제목도 보내지 않습니다.`; mb.className = "banner"; }
    const rb = $("recoveryBanner");
    if (hl.pending_recovery > 0) { rb.style.display = "block"; rb.textContent = `미완료 CREATE 저널 ${hl.pending_recovery}건: '5. 복구'에서 확인하세요.`; } else rb.style.display = "none";
  } catch (e) { $("healthStatus").textContent = "서버 연결 오류"; }
}

// ---------------------------------------------------------------- 1. Vault
async function viewVault() {
  const main = $("main"); main.replaceChildren(
    h("div", { class: "card" },
      h("h3", {}, "Vault 연결 및 읽기 전용 스캔"),
      h("p", { class: "muted" }, "스캔은 파일을 읽기만 합니다. 'Digital Self' 폴더와 .obsidian 등 시스템 폴더는 인덱싱하지 않습니다."),
      h("div", { id: "vFound" }),
      h("div", { class: "row" }, h("input", { id: "vName", type: "text", placeholder: "Vault 이름" }), h("input", { id: "vPath", type: "text", placeholder: "Vault 절대 경로 (예: D:\\Obsidian\\MyVault)" })),
      h("div", { class: "row" }, h("button", { class: "primary", onclick: connectVault }, "연결 및 스캔"), h("button", { class: "secondary", onclick: rescan }, "다시 인덱싱(읽기 전용)"), h("button", { class: "secondary", onclick: disconnectVault }, "연결 해제"), msgBox("vMsg"))),
    h("div", { class: "card" }, h("h4", {}, "스캔 경고"), h("div", { id: "vWarn", class: "muted" }, "-")),
    h("div", { class: "card" }, h("h4", {}, "폴더"), h("div", { id: "vFolders", class: "muted" }, "-")));
  await refreshHealth();
  if (state.health && state.health.vault) { $("vName").value = state.health.vault.name; loadVaultDetails(); }
  else findVaults();
}
// 옵시디언에서 열어 본 보관함을 버튼으로 보여 준다. 못 찾으면 경로를 직접 입력한다.
async function findVaults() {
  try {
    const found = (await api("/api/vaults/candidates")).candidates || [];
    if (!found.length) return;
    $("vFound").replaceChildren(h("p", {}, "이 컴퓨터에서 찾은 옵시디언 보관함이에요. 쓸 것을 누르세요."),
      h("div", { class: "row" }, ...found.map((v) => h("button", { class: "primary", title: v.path, onclick: () => { $("vName").value = v.name; $("vPath").value = v.path; connectVault(); } }, v.name))));
  } catch (e) { side({ error: e.message }); }
}
async function connectVault() {
  const name = $("vName").value.trim(), root = $("vPath").value.trim();
  if (!name || !root) return setMsg("vMsg", "이름과 경로를 모두 입력하세요.", "err");
  try {
    setMsg("vMsg", "스캔 중...");
    const r = await post("/api/vaults/connect", { vault_id: state.vaultId, name, root_path: root });
    side(r);
    if (r.status !== "CONNECTED") return setMsg("vMsg", `연결 실패: ${r.status}`, "err");
    setMsg("vMsg", `완료: 폴더 ${r.folder_count}, 문서 ${r.document_count}, 누락 ${r.missing_count}, 경고 ${r.warning_count}` + (r.app_inside_vault ? " — 주의: 앱 폴더가 Vault 안에 있습니다(스캔에서는 제외됨). Vault 밖으로 옮기는 것을 권장합니다." : ""), "ok");
    await refreshHealth(); loadVaultDetails();
  } catch (e) { setMsg("vMsg", e.message, "err"); }
}
async function rescan() { try { const r = await post(`/api/vaults/${encodeURIComponent(state.vaultId)}/scan`); side(r); setMsg("vMsg", `재인덱싱 완료: 문서 ${r.document_count}, 누락 ${r.missing_count}`, "ok"); loadVaultDetails(); refreshHealth(); } catch (e) { setMsg("vMsg", e.message, "err"); } }
async function disconnectVault() { if (!confirm("연결을 해제하면 저장이 차단됩니다. 계속할까요?")) return; try { await post("/api/vaults/disconnect?vault_id=" + encodeURIComponent(state.vaultId)); setMsg("vMsg", "연결 해제됨", "ok"); refreshHealth(); } catch (e) { setMsg("vMsg", e.message, "err"); } }
async function loadVaultDetails() {
  try {
    const st = await api(`/api/vaults/${encodeURIComponent(state.vaultId)}/status`);
    const w = $("vWarn"); if (!w) return; w.replaceChildren();
    if (!st.warnings.length) w.append("없음");
    for (const x of st.warnings) w.append(h("div", {}, tag(x.code, "warn"), x.path ? x.path + " — " : "", x.detail || ""));
    const f = await api(`/api/folders?vault_id=${encodeURIComponent(state.vaultId)}`);
    const fe = $("vFolders"); fe.replaceChildren();
    const t = h("table", {}, h("tr", {}, h("th", {}, "폴더"), h("th", {}, "문서"), h("th", {}, "AI")));
    for (const x of f.folders) t.append(h("tr", {}, h("td", {}, x.path), h("td", {}, x.doc_count), h("td", {}, x.ai_excluded ? tag("AI 제외", "warn") : "")));
    fe.append(f.folders.length ? t : "폴더 없음");
  } catch (e) { /* 연결 전이면 무시 */ }
}

// ---------------------------------------------------------------- 2. 입력
async function viewInput() {
  $("main").replaceChildren(h("div", { class: "card" },
    h("h3", {}, "TXT 업로드 또는 붙여넣기"),
    h("p", { class: "muted" }, "새 폴더는 만들지 않습니다. 기존 폴더 중에서 고르거나, 비워두면 AI 가 추천합니다."),
    h("div", { class: "row" }, h("select", { id: "folderSel" }, h("option", { value: "" }, "(AI 가 추천 / 선택 안 함)"))),
    h("div", { class: "row" }, h("input", { id: "titleHint", type: "text", placeholder: "문서 제목 (선택)" })),
    h("div", { class: "row" }, h("input", { id: "txtFile", type: "file", accept: ".txt,text/plain" }), h("button", { class: "secondary", onclick: submitTxt }, "TXT 업로드 후 분석 시작")),
    h("div", { class: "row" }, h("textarea", { id: "rawText", placeholder: "정리할 원본 텍스트를 붙여넣으세요…" })),
    h("div", { class: "row" }, h("button", { class: "primary", onclick: submitPaste }, "원본 저장 및 분석 시작"), msgBox("inMsg")),
    h("p", { class: "muted" }, "입력 한도: 본문 200,000자 / 파일 5MB. TXT 는 UTF-8, 한국어 Windows 메모장(CP949)도 지원합니다. 같은 내용을 다시 넣으면 기존 원본을 재사용하고 새 분석 작업만 만듭니다.")));
  try {
    const f = await api(`/api/folders?vault_id=${encodeURIComponent(state.vaultId)}`);
    for (const x of f.folders) $("folderSel").append(h("option", { value: x.folder_id }, `${x.path} (문서 ${x.doc_count}${x.ai_excluded ? ", AI 제외" : ""})`));
  } catch (e) { setMsg("inMsg", "폴더 목록을 불러오지 못했습니다. 먼저 Vault 를 연결하세요.", "err"); }
}
async function startJob(sourceInfo) {
  if (sourceInfo.is_duplicate) setMsg("inMsg", `같은 내용의 원본이 이미 있습니다(기존 작업 ${sourceInfo.existing_job_ids.length}건). 기존 원본을 재사용해 새 분석을 시작합니다.`);
  const job = await post("/api/jobs", { source_id: sourceInfo.source_id, vault_id: state.vaultId, title_hint: $("titleHint").value.trim() || null, target_folder_id: $("folderSel").value || null });
  state.jobId = job.job_id; go("queue");
}
async function submitPaste() {
  const raw = $("rawText").value; if (!raw.trim()) return setMsg("inMsg", "본문을 입력하세요.", "err");
  try { setMsg("inMsg", "저장 중..."); await startJob(await post("/api/sources", { vault_id: state.vaultId, input_type: "PASTE", raw_text: raw })); }
  catch (e) { setMsg("inMsg", e.message, "err"); }
}
async function submitTxt() {
  const f = $("txtFile").files && $("txtFile").files[0]; if (!f) return setMsg("inMsg", ".txt 파일을 선택하세요.", "err");
  try { const fd = new FormData(); fd.append("vault_id", state.vaultId); fd.append("file", f);
    const src = await api("/api/sources/upload-txt", { method: "POST", body: fd }); setMsg("inMsg", `인코딩 감지: ${src.encoding}`); await startJob(src); }
  catch (e) { setMsg("inMsg", e.message, "err"); }
}

// ---------------------------------------------------------------- 3. 큐
async function viewQueue() {
  $("main").replaceChildren(h("div", { class: "card" }, h("h3", {}, "처리 큐"), h("p", { class: "muted" }, "진행률은 서버가 기록한 실제 단계입니다. 시간으로 추정하지 않습니다."),
    state.health && state.health.batch_mode ? h("div", { class: "row" }, h("button", { class: "primary", onclick: runBatch }, "대기 중인 작업 일괄 분석(Batch)"), h("span", { class: "muted" }, "Batch 는 결과가 수 분~수 시간 걸릴 수 있습니다.")) : null, h("div", { id: "queueList" }, "불러오는 중...")));
  await loadQueue(); state.pollTimer = setInterval(loadQueue, 1500);
}
async function loadQueue() {
  try {
    const { jobs } = await api("/api/jobs?limit=30"); const el = $("queueList"); if (!el) return stopPoll(); el.replaceChildren();
    if (!jobs.length) el.append("작업 없음");
    for (const j of jobs) {
      const kind = j.status === "FAILED" ? "bad" : (j.status === "COMPLETED" ? "good" : "");
      el.append(h("div", { class: "item" + (j.job_id === state.jobId ? " sel" : "") },
        h("div", {}, tag(j.status, kind), j.current_stage || "-", ` · ${j.progress}% · `, new Date(j.created_at).toLocaleString()),
        j.error_code ? h("div", { class: "err" }, `오류: ${j.error_code}`) : null,
        h("div", { class: "row" },
          h("button", { class: "secondary", onclick: () => openJob(j.job_id) }, "결과 보기"),
          ["UPLOADED", "ANALYZING"].includes(j.status) ? h("button", { class: "secondary", onclick: () => jobAct(j.job_id, "cancel") }, "취소") : null,
          ["FAILED", "CANCELLED"].includes(j.status) ? h("button", { class: "secondary", onclick: () => jobAct(j.job_id, "retry") }, "재시도") : null)));
    }
  } catch (e) { /* 다음 폴링에서 재시도 */ }
}
async function runBatch() { try { side(await post("/api/jobs/run-batch")); loadQueue(); } catch (e) { side(e.message); alert(e.message); } }
async function jobAct(id, act) { try { side(await post(`/api/jobs/${encodeURIComponent(id)}/${act}`)); loadQueue(); } catch (e) { side(e.message); alert(e.message); } }
async function openJob(id) { state.jobId = id; state.sel = null; go("review"); }

// ---------------------------------------------------------------- 4. 검토
async function viewReview() {
  $("main").replaceChildren(h("div", { class: "card" }, h("h3", {}, "검토 · 편집 · 승인"), h("div", { id: "resList" }, state.jobId ? "불러오는 중..." : "처리 큐에서 작업을 선택하세요.")), h("div", { id: "editor" }));
  if (state.jobId) await loadResults();
}
async function loadResults(keepId) {
  try {
    const r = await api(`/api/jobs/${encodeURIComponent(state.jobId)}/results`); state.results = r.results;
    const el = $("resList"); el.replaceChildren();
    if (!r.results.length) { const j = await api(`/api/jobs/${encodeURIComponent(state.jobId)}`); el.append(`아직 결과가 없습니다. 작업 상태: ${j.status}${j.error_code ? " (" + j.error_code + ")" : ""}`); return; }
    for (const x of r.results) el.append(h("div", { class: "item" + (state.sel && state.sel.result_id === x.result_id ? " sel" : ""), onclick: () => select(x.result_id) },
      tag(x.status, x.status === "SAVED" ? "good" : (["CONFLICT", "NEEDS_RECOVERY", "SAVE_FAILED"].includes(x.status) ? "bad" : "")), tag("검증 " + (x.validation_status || "-"), x.validation_status === "FAILED" ? "bad" : ""), x.proposed_path));
    const pick = keepId || (state.sel && state.sel.result_id) || r.results[0].result_id; select(pick);
  } catch (e) { $("resList").textContent = e.message; }
}
function select(resultId) {
  const x = state.results.find((r) => r.result_id === resultId); if (!x) return;
  state.sel = x; state.dirty = false; state.approveKey = crypto.randomUUID(); renderEditor(); side(x);
  document.querySelectorAll("#resList .item").forEach((n) => n.classList.remove("sel"));
}
function canEditStatus(s) { return !["SAVING", "SAVED", "REJECTED", "NEEDS_RECOVERY"].includes(s); }
function renderEditor() {
  const x = state.sel; const ed = $("editor"); ed.replaceChildren(); if (!x) return;
  const checks = (x.safety_checks || []).map((c) => h("li", { class: c.ok ? "" : "fail" }, c.name + (c.detail ? " — " + c.detail : "")));
  const warnings = (x.validation_warnings || []).map((w) => h("div", { class: "muted" }, tag("경고", "warn"), w));
  const errors = (x.validation_errors || []).map((w) => h("div", { class: "err" }, "✘ " + w));
  const similar = (x.similar_docs || []).map((d) => h("div", { class: "muted" }, tag("유사 문서", "warn"), `${d.title} (${d.path})  — 기존 문서는 변경되지 않습니다`));
  ed.append(h("div", { class: "card" },
    h("div", {}, tag("결과 " + x.status), tag("리비전 v" + x.revision_no + " · " + x.author_type), x.confidence ? tag("분류 신뢰도 " + x.confidence) : null),
    h("div", { class: "row" }, h("input", { id: "pathIn", type: "text", value: x.proposed_path, oninput: markDirty }), h("span", { class: "muted" }, "저장될 경로(Vault 기준)")),
    h("div", { class: "row" }, h("textarea", { id: "mdIn", oninput: markDirty })),
    errors, warnings, similar,
    h("h4", { style: "margin-top:12px" }, "안전 검사 (승인 시 서버가 다시 확인합니다)"),
    h("ul", { class: "checks" }, checks.length ? checks : h("li", {}, "검사 대상 상태가 아닙니다")),
    h("div", { class: "muted" }, x.safety_checked_at ? "검사 시각: " + new Date(x.safety_checked_at).toLocaleTimeString() : ""),
    h("div", { class: "row" },
      h("button", { id: "btnSave", class: "secondary", onclick: saveRevision }, "새 리비전 저장(검증)"),
      h("button", { id: "btnApprove", class: "primary", onclick: approve }, "승인하고 새 파일 만들기"),
      h("button", { id: "btnDefer", class: "secondary", onclick: () => decide("defer") }, "보류"),
      h("button", { id: "btnResume", class: "secondary", onclick: resumeDeferred }, "보류 해제"),
      h("button", { id: "btnReject", class: "danger", onclick: () => decide("reject") }, "거절"),
      msgBox("rvMsg"))));
  $("mdIn").value = x.markdown_content || ""; syncButtons();
}
function markDirty() { state.dirty = true; state.approveKey = crypto.randomUUID(); setMsg("rvMsg", "편집됨 — '새 리비전 저장'으로 검증을 통과해야 승인할 수 있습니다."); syncButtons(); }
function syncButtons() {
  const x = state.sel; if (!x) return; const s = x.status;
  const set = (id, dis) => { const b = $(id); if (b) b.disabled = !!dis; };
  set("btnSave", !canEditStatus(s) || state.busy);
  set("btnApprove", state.busy || state.dirty || !state.connected || !["REVIEW_REQUIRED", "APPROVED", "SAVE_FAILED"].includes(s) || (s === "REVIEW_REQUIRED" && x.vault_status && x.vault_status !== "CONNECTED"));
  set("btnDefer", state.busy || s !== "REVIEW_REQUIRED");
  set("btnResume", state.busy || s !== "DEFERRED");
  set("btnReject", state.busy || !["GENERATED", "EDITED", "REVIEW_REQUIRED", "DEFERRED", "CONFLICT", "SAVE_FAILED", "NEEDS_REANALYSIS"].includes(s));
  const rb = $("btnApprove"); if (rb) rb.textContent = s === "SAVE_FAILED" ? "저장 다시 시도" : "승인하고 새 파일 만들기";
}
async function guarded(fn) { if (state.busy) return; state.busy = true; syncButtons(); try { await fn(); } finally { state.busy = false; syncButtons(); } }
async function refreshSel() { await loadResults(state.sel.result_id); }
async function saveRevision() {
  await guarded(async () => {
    const x = state.sel;
    try {
      const r = await post(`/api/results/${encodeURIComponent(x.result_id)}/revisions`, { base_revision_id: x.current_revision_id, proposed_path: $("pathIn").value.trim(), markdown_content: $("mdIn").value });
      side(r); state.dirty = false; await refreshSel();
      setMsg("rvMsg", r.validation_status === "FAILED" ? "검증 실패 — 수정 후 다시 저장하세요." : "새 리비전 저장 및 검증 통과", r.validation_status === "FAILED" ? "err" : "ok");
    } catch (e) { setMsg("rvMsg", e.message, "err"); if (e.code === "REVISION_CONFLICT") await refreshSel(); }
  });
}
async function approve() {
  await guarded(async () => {
    const x = state.sel; if (state.dirty) return setMsg("rvMsg", "먼저 새 리비전을 저장하세요.", "err");
    if (!confirm(`다음 경로에 새 파일을 만듭니다. 기존 파일은 덮어쓰지 않습니다.\n\n${x.proposed_path}`)) return;
    try {
      const hash = await sha256Hex(x.markdown_content);
      const r = await post(`/api/results/${encodeURIComponent(x.result_id)}/approve`, { revision_id: x.current_revision_id, approved_path: x.proposed_path, client_content_hash: hash }, { "Idempotency-Key": state.approveKey });
      const op = await api(`/api/operations/${encodeURIComponent(r.operation_id)}`); side(op);
      setMsg("rvMsg", `저장 완료: ${r.target_path}` + (r.replayed ? " (이미 처리된 요청)" : ""), "ok"); await refreshSel(); refreshHealth();
    } catch (e) {
      setMsg("rvMsg", `${e.code || ""} ${e.message}`, "err"); side(e.detail || e.message);
      state.approveKey = crypto.randomUUID(); await refreshSel(); refreshHealth();
    }
  });
}
async function decide(kind) {
  await guarded(async () => {
    const x = state.sel; const note = kind === "reject" ? (prompt("거절 사유(선택)") || null) : null;
    if (kind === "reject" && !confirm("이 결과를 거절합니다. 되돌릴 수 없습니다.")) return;
    try { side(await post(`/api/results/${encodeURIComponent(x.result_id)}/${kind}`, { revision_id: x.current_revision_id, note })); setMsg("rvMsg", kind === "reject" ? "거절됨" : "보류됨", "ok"); await refreshSel(); }
    catch (e) { setMsg("rvMsg", e.message, "err"); }
  });
}
async function resumeDeferred() { await guarded(async () => { try { await post(`/api/results/${encodeURIComponent(state.sel.result_id)}/resume`); await refreshSel(); setMsg("rvMsg", "보류 해제됨", "ok"); } catch (e) { setMsg("rvMsg", e.message, "err"); } }); }

// ---------------------------------------------------------------- 5. 복구
async function viewRecovery() {
  $("main").replaceChildren(h("div", { class: "card" }, h("h3", {}, "미완료 CREATE 저널"),
    h("p", { class: "muted" }, "최종 파일은 어떤 경우에도 삭제·덮어쓰지 않습니다. 정리되는 것은 이 프로그램이 만든 임시 파일(.tmp_ko_*)뿐입니다."),
    h("button", { class: "secondary", onclick: loadRecovery }, "새로고침"), h("div", { id: "recList", style: "margin-top:12px" })));
  loadRecovery();
}
const REC_TEXT = {
  IDEMPOTENT_COMPLETE_DB: "파일이 이미 정확히 만들어져 있습니다. 인덱스만 맞추면 완료됩니다(안전).",
  RESUME_FROM_TEMP: "임시 파일이 온전합니다. 이어서 저장할 수 있습니다.",
  CLEANUP_TEMP_AND_MARK_FAILED: "임시 파일이 손상되었습니다. 정리하고 '저장 실패'로 돌려 다시 시도할 수 있게 합니다.",
  SAFE_RETRY: "저장 시작 전에 중단되었습니다. 파일은 만들어지지 않았습니다. 다시 시도할 수 있게 합니다.",
  NEEDS_RECOVERY_HASH_MISMATCH: "대상 경로에 내용이 다른 파일이 있습니다. 자동으로 건드리지 않습니다. 결과를 거절·격리하거나 직접 확인하세요.",
  NEEDS_RECOVERY_INVALID_PATH: "경로를 확인할 수 없습니다.", NEEDS_RECOVERY_VAULT_UNAVAILABLE: "Vault 를 찾을 수 없습니다. 연결을 확인하세요.",
};
async function loadRecovery() {
  try {
    const d = await api("/api/system/recovery"); const el = $("recList"); el.replaceChildren();
    if (!d.pending_count) el.append("미완료 저널이 없습니다.");
    for (const it of d.pending) el.append(h("div", { class: "card" },
      h("div", {}, h("strong", {}, it.target_path), " ", tag(it.journal_status), tag("결과 " + it.result_status)),
      h("div", { class: "muted" }, `최종 파일: ${it.target_exists ? "있음" : "없음"} · 임시 파일: ${it.temp_exists ? "있음" : "없음"}`),
      h("div", {}, REC_TEXT[it.recommended_action] || it.recommended_action),
      h("div", { class: "row" },
        h("button", { class: "primary", onclick: () => runRecovery(it.operation_id, "AUTO_SAFE") }, "권장 조치 실행"),
        it.recommended_action === "IDEMPOTENT_COMPLETE_DB" ? null : h("button", { class: "danger", onclick: () => runRecovery(it.operation_id, "REJECT_ISOLATE") }, "임시 파일 정리 + 결과 거절"))));
  } catch (e) { $("recList").textContent = e.message; }
}
async function runRecovery(op, action) { try { side(await post(`/api/system/recovery/${encodeURIComponent(op)}`, { action })); } catch (e) { side(e.message); alert(e.message); } loadRecovery(); refreshHealth(); }

// ---------------------------------------------------------------- 6. 이력 · 설정
async function viewHistory() {
  $("main").replaceChildren(
    h("div", { class: "card" }, h("h3", {}, "사용량 · 백업"), h("div", { id: "usage", class: "muted" }, "-"),
      h("div", { class: "row" }, h("button", { class: "secondary", onclick: doBackup }, "SQLite 백업 만들기"), msgBox("bkMsg"))),
    h("div", { class: "card" }, h("h3", {}, "이력"), h("div", { class: "row" }, ...["transitions", "approvals", "operations", "sources"].map((k) => h("button", { class: "secondary", onclick: () => loadHist(k) }, k))), h("div", { id: "hist", style: "margin-top:10px" })));
  try { const u = await api("/api/system/usage"); $("usage").textContent = `이번 달 토큰: ${u.month_tokens.toLocaleString()}${u.limit ? " / " + u.limit.toLocaleString() : " (한도 없음)"} — ${u.note}`; } catch (e) { /* ignore */ }
}
async function doBackup() { try { const r = await post("/api/system/backup"); setMsg("bkMsg", `백업 완료: ${r.backup_file} (무결성 ${r.integrity})`, "ok"); } catch (e) { setMsg("bkMsg", e.message, "err"); } }
async function loadHist(kind) {
  try { const { items } = await api(`/api/history/${kind}?limit=100`); const el = $("hist"); el.replaceChildren();
    if (!items.length) return el.append("기록 없음");
    const cols = Object.keys(items[0]); const t = h("table", {}, h("tr", {}, cols.map((c) => h("th", {}, c))));
    for (const it of items) t.append(h("tr", {}, cols.map((c) => h("td", {}, it[c] == null ? "" : String(it[c])))));
    el.append(t);
  } catch (e) { $("hist").textContent = e.message; }
}

// ---------------------------------------------------------------- 시작
renderNav(); refreshHealth(); setInterval(refreshHealth, 15000); go("vault");
