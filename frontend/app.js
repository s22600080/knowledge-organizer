"use strict";
// 모든 서버 데이터는 textContent / DOM API 로만 화면에 넣는다(innerHTML 미사용 → XSS 차단).
const SESSION = { token: document.querySelector('meta[name="ko-session"]').content };
const state = {
  vaultId: "vault-main", view: "vault", connected: true,
  queueQuery: "", queueFilter: "all", queueJobs: [],
  jobId: null, results: [], sel: null, // sel: 선택된 결과 객체(서버 값)
  dirty: false, approveKey: null, busy: false, pollTimer: null, draft: { text: "", title: "", folder: "" }, log: "", edit: false,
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
/* 문제가 생겼을 때 살펴볼 마지막 응답. 설정 화면의 "기술 기록"에서만 보인다. */
function side(obj) { state.log = typeof obj === "string" ? obj : JSON.stringify(obj, null, 2); }
async function sha256Hex(str) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(str));
  return Array.from(new Uint8Array(buf)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

class ApiError extends Error { constructor(status, code, message, detail) { super(message); this.status = status; this.code = code; this.detail = detail; } }

async function refreshSession() {
  const r = await fetch("/api/session/refresh");
  if (!r.ok) throw new Error("화면을 새로 고쳐 주세요.");
  SESSION.token = (await r.json()).token;
}

async function api(url, opts = {}, retried = false) {
  const headers = { "X-Session-Token": SESSION.token, ...(opts.headers || {}) };
  if (opts.body && !(opts.body instanceof FormData) && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
  let res;
  try { res = await fetch(url, { ...opts, headers }); }
  catch (e) { setConn(false); throw new ApiError(0, "NETWORK", "앱이 꺼져 있어요. start.bat을 다시 켜 주세요."); }
  setConn(true);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const d = data.detail || {};
    const code = typeof d === "object" ? d.code : "ERROR";
    if (!retried && res.status === 401 && (code === "SESSION_EXPIRED" || code === "UNAUTHORIZED_SESSION")) {
      await refreshSession();           // 세션 만료 → 같은 출처 검증 후 갱신, 원 요청 1회 재시도
      return api(url, opts, true);
    }
    const msg = (typeof d === "object" ? d.message : null) || (Array.isArray(data.detail) ? "넣은 값을 다시 확인해 주세요." : "잠시 문제가 생겼어요.");
    throw new ApiError(res.status, code, PLAIN[code] || msg, d);
  }
  return data;
}
function setConn(ok) { state.connected = ok; $("connBanner").style.display = ok ? "none" : "block"; }
const post = (url, body, headers) => api(url, { method: "POST", body: JSON.stringify(body ?? {}), headers });

// ---------------------------------------------------------------- 쉬운 말
const PLAIN = {
  EMPTY_TEXT: "정리할 글을 넣어 주세요.", EMPTY_CONTENT: "노트가 비어 있어요.", EMPTY_FILE: "빈 파일이에요.", BINARY_FILE: "글로 된 파일(.txt)만 읽을 수 있어요.", UNSUPPORTED_FILE_TYPE: ".txt 파일만 읽을 수 있어요.",
  ENCODING_ERROR: "글자를 읽지 못했어요. 메모장에서 'UTF-8'로 다시 저장해 주세요.", FILE_TOO_LARGE: "파일이 너무 커요. 5MB까지 돼요.", TEXT_TOO_LONG: "글이 너무 길어요. 20만 자까지 돼요. 나눠서 넣어 주세요.", TEXT_TOO_LARGE: "글이 너무 길어요. 나눠서 넣어 주세요.",
  PATH_OCCUPIED: "그 폴더에 같은 이름의 노트가 이미 있어요. 기존 노트는 그대로예요. 이름을 바꿔 주세요.", PATH_BUSY: "이 노트를 저장하는 중이에요. 잠시 뒤에 다시 눌러 주세요.", IO_ERROR: "파일을 쓰지 못했어요. 기존 노트는 그대로예요. 다시 눌러 주세요.", IO_ERROR_AFTER_COMMIT: "노트는 만들어졌는데 마무리가 덜 됐어요. 설정의 '끝나지 않은 저장'을 확인해 주세요.",
  BUDGET_EXCEEDED: "이번 달에 정해 둔 AI 사용량을 다 썼어요.", INVALID_HOST: "이 주소로는 열 수 없어요.", REVISION_CONFLICT: "다른 창에서 먼저 고쳤어요. 새로 불러왔으니 확인해 주세요.",
};
const RESULT = { GENERATED: ["고칠 곳이 있어요", "warn"], EDITED: ["고칠 곳이 있어요", "warn"], REVIEW_REQUIRED: ["확인해 주세요", "warn"], APPROVED: ["저장 준비", "good"], SAVING: ["저장하는 중", ""], SAVED: ["저장했어요", "good"], REJECTED: ["버렸어요", ""], DEFERRED: ["나중에 보기", ""], CONFLICT: ["이름이 겹쳐요", "bad"], SAVE_FAILED: ["저장하지 못했어요", "bad"], NEEDS_REANALYSIS: ["다시 정리해야 해요", "warn"], NEEDS_RECOVERY: ["확인이 필요해요", "bad"] };
const JOB = { UPLOADED: "차례를 기다려요", ANALYZING: "정리하는 중", AWAITING_APPROVAL: "확인해 주세요", SAVING: "저장하는 중", COMPLETED: "저장했어요", FAILED: "정리하지 못했어요", CANCELLED: "그만뒀어요", REJECTED: "버렸어요", ON_HOLD: "나중에 보기", NEEDS_RECOVERY: "확인이 필요해요" };
const STAGE = { "Content Understanding": "글을 읽고 있어요", Classification: "어울리는 폴더를 찾고 있어요", Retrieval: "비슷한 노트가 있는지 보고 있어요", Structuring: "노트 모양으로 다듬고 있어요", Validation: "마지막으로 확인하고 있어요" };
const CHECK = { PATH_VALID: "노트 이름을 쓸 수 있어요", PATH_NOT_BLOCKED: "보호된 폴더가 아니에요", VAULT_EXISTS: "보관함이 있어요", INSIDE_VAULT_NO_SYMLINK: "보관함 안에 저장돼요", PARENT_FOLDER_EXISTS: "폴더가 있어요", PARENT_WRITABLE: "폴더에 쓸 수 있어요", TARGET_FREE: "같은 이름의 노트가 없어요" };
const CHECK_FAIL = { PATH_VALID: "이 이름은 쓸 수 없어요. 다른 이름으로 바꿔 주세요", PATH_NOT_BLOCKED: "보호된 폴더예요. 다른 폴더를 골라 주세요", VAULT_EXISTS: "보관함을 찾을 수 없어요", INSIDE_VAULT_NO_SYMLINK: "보관함 밖을 가리키는 폴더예요", PARENT_FOLDER_EXISTS: "폴더가 없어요. 폴더를 골라 주세요", PARENT_WRITABLE: "폴더에 쓸 수 없어요", TARGET_FREE: "같은 이름의 노트가 이미 있어요. 이름을 바꿔 주세요" };
const ERR = { YAML_MISSING: "노트 정보가 지워졌어요. '처음 정리로 되돌리기'를 눌러 주세요.", YAML_MISSING_TITLE: "노트 정보의 제목이 비었어요.", YAML_MISSING_KO_ID: "노트 정보가 지워졌어요.", PATH_NOT_MARKDOWN: "노트 이름을 확인해 주세요.", PATH_BLOCKED: "보호된 폴더에는 만들 수 없어요. 다른 폴더를 골라 주세요.", CONTENT_TOO_LARGE: "노트가 너무 길어요." };
const plainError = (t) => { const code = String(t).split(":")[0].trim(); return ERR[code] || PLAIN[code] || String(t).replace(/^[A-Z_]+:\s*/, ""); };
const when = (t) => { const d = new Date(t); return d.toDateString() === new Date().toDateString() ? d.toLocaleTimeString("ko-KR", { hour: "numeric", minute: "2-digit" }) : d.toLocaleDateString("ko-KR", { month: "long", day: "numeric" }); };

// ---------------------------------------------------------------- 화면 이동
const VIEWS = [["input", "새 노트"], ["queue", "정리한 것"], ["vault", "보관함"], ["history", "설정"]];
function renderNav() {
  const nav = $("nav"); nav.replaceChildren(); const at = { review: "queue", recovery: "history" }[state.view] || state.view;
  for (const [id, label] of VIEWS) nav.append(h("button", { type: "button", class: at === id ? "active" : "", "aria-current": at === id ? "page" : null, onclick: () => go(id) }, h("span", { class: "nav-icon " + id, "aria-hidden": "true" }), label));
}
function go(view) { state.view = view; renderNav(); $("viewLabel").textContent = ({ input: "새 노트", queue: "정리한 것", vault: "보관함", history: "설정", review: "노트 검토", recovery: "안전하게 마무리" })[view] || "노트 정리함"; const fn = { vault: viewVault, input: viewInput, queue: viewQueue, review: viewReview, recovery: viewRecovery, history: viewHistory }[view]; stopPoll(); fn(); if ($("main").focus) $("main").focus({ preventScroll: true }); }
function stopPoll() { if (state.pollTimer) { clearInterval(state.pollTimer); state.pollTimer = null; } }
function eyebrow(text) { return h("p", { class: "eyebrow" }, text); }
function inputGuide() {
  return h("aside", { class: "guide", "aria-label": "노트 정리 순서" },
    h("h2", {}, "흩어진 생각이 노트가 되기까지"),
    h("ol", {},
      h("li", {}, h("strong", {}, "자료 넣기"), h("p", {}, "필기, 회의록, 읽은 글. 정리하고 싶은 원문을 넣어 주세요.")),
      h("li", {}, h("strong", {}, "초안 확인하기"), h("p", {}, "노트의 내용과 저장할 폴더를 살펴보고 자유롭게 고쳐요.")),
      h("li", {}, h("strong", {}, "내 승인으로 저장"), h("p", {}, "직접 저장을 눌러야 보관함에 새 마크다운 파일이 생겨요."))),
    h("div", { class: "guide-note" }, h("b", {}, "기존 노트는 건드리지 않아요."), h("br"), "같은 이름이 있으면 멈춰요. 덮어쓰거나 폴더를 새로 만들지 않아요."));
}
function msgBox(id) { return h("span", { id, class: "muted", role: "status" }); }
function setMsg(id, text, kind) { const el = $(id); if (!el) return; el.textContent = text; el.className = kind === "err" ? "err" : kind === "ok" ? "ok" : "muted"; }

async function refreshHealth() {
  try {
    const hl = await api("/api/system/health"); state.health = hl;
    const lost = hl.vault && hl.vault.status !== "CONNECTED";
    $("healthStatus").textContent = !hl.vault ? "보관함을 골라 주세요" : lost ? `보관함을 찾을 수 없어요: ${hl.vault.name}` : `보관함: ${hl.vault.name}`;
    if (hl.vault) state.vaultId = hl.vault.vault_id;
    const rb = $("recoveryBanner"); rb.style.display = hl.pending_recovery > 0 ? "block" : "none";
    if (hl.pending_recovery > 0) rb.replaceChildren(`저장하다 멈춘 노트가 ${hl.pending_recovery}개 있어요. `, h("button", { type: "button", class: "secondary", onclick: () => go("recovery") }, "확인하기"));
  } catch (e) { $("healthStatus").textContent = ""; }
}

// ---------------------------------------------------------------- 보관함
async function viewVault() {
  $("main").replaceChildren(eyebrow("VAULT / 보관함 연결"), h("h1", {}, "노트를 넣을 보관함"), h("p", { class: "muted" }, "옵시디언 보관함(Vault) 폴더를 골라요. 폴더 이름과 노트 제목만 읽고, 있던 노트는 고치거나 지우지 않아요."),
    h("div", { class: "card" }, h("div", { class: "panel-heading" }, h("span", {}, "보관함 연결"), h("span", {}, "READ ONLY SCAN")), h("div", { id: "vFound" }),
      h("details", { id: "vMore" }, h("summary", {}, "폴더 주소를 직접 넣기"),
        h("div", { class: "two" }, h("label", {}, "이름", h("input", { id: "vName", type: "text", placeholder: "예: 내 노트" })), h("label", {}, "폴더 주소", h("input", { id: "vPath", type: "text", placeholder: "예: D:\\Obsidian\\내 노트" }))),
        h("div", { class: "row" }, h("button", { type: "button", class: "primary", onclick: connectVault }, "이 폴더 쓰기"))),
      h("div", { class: "row" }, msgBox("vMsg"))),
    h("div", { id: "vInfo" }));
  await refreshHealth(); const v = state.health && state.health.vault;
  if (v) { $("vName").value = v.name; if (v.status === "CONNECTED") loadVaultDetails(); }
  findVaults(v);
}
// 옵시디언에서 열어 본 보관함을 버튼으로 보여 준다. 못 찾으면 주소를 직접 넣는다.
async function findVaults(now) {
  let found = []; try { found = (await api("/api/vaults/candidates")).candidates || []; } catch (e) { side(e.message); }
  const box = $("vFound"); if (!box) return;
  if (!found.length) { $("vMore").setAttribute("open", ""); box.replaceChildren(h("p", {}, now ? "다른 보관함으로 바꾸려면 폴더 주소를 넣어 주세요." : "이 컴퓨터에서 옵시디언 보관함을 찾지 못했어요. 폴더 주소를 넣어 주세요. 일반 폴더도 돼요.")); return; }
  box.replaceChildren(h("h2", {}, now ? "다른 보관함으로 바꾸기" : "이 컴퓨터에서 찾은 보관함"), h("div", { class: "row" }, ...found.map((v) => h("button", { type: "button", class: now ? "secondary" : "primary", title: v.path, onclick: () => { $("vName").value = v.name; $("vPath").value = v.path; connectVault(); } }, v.name))));
}
async function connectVault() {
  const name = $("vName").value.trim(), root = $("vPath").value.trim(); if (!root) return setMsg("vMsg", "폴더 주소를 넣어 주세요.", "err");
  try {
    setMsg("vMsg", "폴더를 읽고 있어요…");
    const r = await post("/api/vaults/connect", { vault_id: state.vaultId, name: name || root.split(/[\\/]/).filter(Boolean).pop(), root_path: root }); side(r);
    if (r.status !== "CONNECTED") return setMsg("vMsg", "이 폴더를 열 수 없어요. 주소를 다시 확인해 주세요.", "err");
    setMsg("vMsg", r.app_inside_vault ? "연결했어요. 이 앱이 보관함 안에 들어 있어요. 앱 폴더를 보관함 밖으로 옮기는 게 좋아요." : `연결했어요. 폴더 ${r.folder_count}개, 노트 ${r.document_count}개를 찾았어요.`, "ok");
    await refreshHealth(); loadVaultDetails();
  } catch (e) { setMsg("vMsg", e.message, "err"); }
}
async function rescan() { try { setMsg("vMsg", "폴더를 다시 읽고 있어요…"); const r = await post(`/api/vaults/${encodeURIComponent(state.vaultId)}/scan`); side(r); setMsg("vMsg", `다시 읽었어요. 노트 ${r.document_count}개예요.`, "ok"); loadVaultDetails(); refreshHealth(); } catch (e) { setMsg("vMsg", e.message, "err"); } }
async function disconnectVault() { if (!confirm("보관함 연결을 끊을까요? 노트는 그대로 있어요. 다시 연결할 때까지 새 노트를 저장할 수 없어요.")) return; try { await post("/api/vaults/disconnect?vault_id=" + encodeURIComponent(state.vaultId)); await refreshHealth(); go("vault"); } catch (e) { setMsg("vMsg", e.message, "err"); } }
async function loadVaultDetails() {
  try {
    const st = await api(`/api/vaults/${encodeURIComponent(state.vaultId)}/status`), f = await api(`/api/folders?vault_id=${encodeURIComponent(state.vaultId)}`); const box = $("vInfo"); if (!box) return;
    const t = h("table", {}, h("tr", {}, h("th", {}, "폴더"), h("th", {}, "노트"))); for (const x of f.folders) t.append(h("tr", {}, h("td", {}, x.path + (x.ai_excluded ? " (AI에 보내지 않음)" : "")), h("td", {}, x.doc_count + "개")));
    box.replaceChildren(h("div", { class: "card" }, h("h2", {}, "폴더"), f.folders.length ? t : h("p", {}, "보관함에 폴더가 없어요. 노트를 넣을 폴더를 옵시디언에서 하나 만든 다음 '다시 읽기'를 눌러 주세요."),
      h("div", { class: "row" }, h("button", { type: "button", class: "primary", onclick: () => go("input") }, "새 노트 만들기"), h("button", { type: "button", class: "secondary", onclick: rescan }, "다시 읽기"), h("button", { type: "button", class: "secondary", onclick: disconnectVault }, "연결 끊기")),
      st.warnings.length ? h("details", {}, h("summary", {}, `읽다가 알게 된 것 ${st.warnings.length}개`), st.warnings.map((x) => h("div", { class: "muted" }, (x.path ? x.path + ": " : "") + (x.detail || x.code)))) : null));
  } catch (e) { /* 연결 전이면 무시 */ }
}

// ---------------------------------------------------------------- 새 노트
async function viewInput() {
  const d = state.draft, ai = state.health && state.health.generator_mode === "LLM";
  $("main").replaceChildren(eyebrow("CAPTURE / 새 노트"), h("h1", {}, "어떤 글을 노트로 정리할까요?"), h("p", { class: "muted" }, "강의 필기, 회의 기록, 읽은 글을 그대로 붙여 넣으세요. 확인하기 전에는 보관함에 아무것도 만들지 않아요."),
    h("div", { class: "input-layout" }, h("div", { class: "card" },
      h("div", { class: "panel-heading" }, h("span", {}, "원문 작성"), h("span", {}, "PLAIN TEXT → MARKDOWN")), h("label", {}, "정리할 글", h("textarea", { id: "rawText", placeholder: "여기에 붙여 넣거나, 메모장 파일(.txt)을 끌어다 놓으세요.", oninput: (e) => { d.text = e.target.value; } })),
      h("div", { class: "two" }, h("label", {}, "제목 (안 적으면 첫 줄로 정해요)", h("input", { id: "titleHint", type: "text", oninput: (e) => { d.title = e.target.value; } })), h("label", {}, "넣을 폴더", h("select", { id: "folderSel", onchange: (e) => { d.folder = e.target.value; } }, h("option", { value: "" }, "알아서 골라 주세요")))),
      h("div", { class: "row" }, h("button", { type: "button", class: "primary", onclick: submitPaste }, "정리하기"), h("label", { class: "file" }, "메모장 파일 열기", h("input", { id: "txtFile", type: "file", accept: ".txt,text/plain", onchange: submitTxt })), msgBox("inMsg")),
      h("p", { class: "muted privacy-line", style: "margin:16px 0 0" }, ai ? "AI가 정리해요. 넣은 글과 폴더 이름, 노트 제목이 Anthropic으로 가요. 있던 노트의 내용은 보내지 않아요." : "이 컴퓨터 안에서만 정리해요. 중요한 문장을 추리고 폴더를 골라 주는 정도예요.")), inputGuide()));
  $("rawText").value = d.text; $("titleHint").value = d.title;
  const area = $("rawText"); for (const [n, on] of [["dragover", true], ["dragleave", false], ["drop", false]]) area.addEventListener(n, (e) => { e.preventDefault(); area.classList[on ? "add" : "remove"]("drop"); if (n === "drop" && e.dataTransfer.files[0]) sendFile(e.dataTransfer.files[0]); });
  try {
    const f = await api(`/api/folders?vault_id=${encodeURIComponent(state.vaultId)}`); const sel = $("folderSel"); if (!sel) return;
    for (const x of f.folders) sel.append(h("option", { value: x.folder_id }, x.path)); sel.value = d.folder;
    if (!f.folders.length) throw new Error("none");
  } catch (e) { const m = $("inMsg"); if (m) m.replaceChildren("먼저 노트를 넣을 보관함을 골라 주세요. ", h("button", { type: "button", class: "secondary", onclick: () => go("vault") }, "보관함 고르기")); }
}
async function startJob(sourceInfo) {
  const job = await post("/api/jobs", { source_id: sourceInfo.source_id, vault_id: state.vaultId, title_hint: $("titleHint").value.trim() || null, target_folder_id: $("folderSel").value || null });
  state.draft = { text: "", title: "", folder: state.draft.folder }; state.jobId = job.job_id; state.sel = null; go("review");
}
async function submitPaste() {
  const raw = $("rawText").value; if (!raw.trim()) return setMsg("inMsg", "정리할 글을 넣어 주세요.", "err");
  try { setMsg("inMsg", "넣는 중이에요…"); await startJob(await post("/api/sources", { vault_id: state.vaultId, input_type: "PASTE", raw_text: raw })); } catch (e) { setMsg("inMsg", e.message, "err"); }
}
function submitTxt() { const f = $("txtFile").files && $("txtFile").files[0]; if (f) sendFile(f); }
async function sendFile(f) {
  try { setMsg("inMsg", "파일을 읽고 있어요…"); const fd = new FormData(); fd.append("vault_id", state.vaultId); fd.append("file", f); if (!$("titleHint").value.trim()) $("titleHint").value = f.name.replace(/\.txt$/i, ""); await startJob(await api("/api/sources/upload-txt", { method: "POST", body: fd })); }
  catch (e) { setMsg("inMsg", e.message, "err"); }
}

// ---------------------------------------------------------------- 정리한 것 목록
async function viewQueue() {
  $("main").replaceChildren(eyebrow("LIBRARY / 정리한 노트"), h("h1", {}, "정리한 것"), h("p", { class: "muted" }, "확인하고 저장해야 보관함에 노트가 생겨요."), h("div", { class: "catalog-tools" },
      h("label", {}, "카드 찾기", h("input", { id: "queueSearch", type: "search", placeholder: "노트 제목으로 찾기", value: state.queueQuery, oninput: (e) => { state.queueQuery = e.target.value; renderQueue(); } })),
      h("label", {}, "분류", h("select", { id: "queueFilter", onchange: (e) => { state.queueFilter = e.target.value; renderQueue(); } }, h("option", { value: "all" }, "모든 카드"), h("option", { value: "AWAITING_APPROVAL" }, "확인할 카드"), h("option", { value: "COMPLETED" }, "저장한 카드"), h("option", { value: "ON_HOLD" }, "나중에 볼 카드")))),
    h("div", { class: "card" }, h("div", { class: "panel-heading" }, h("span", {}, "나의 노트 카드"), h("span", {}, "LIBRARY CATALOG")), h("p", { id: "queueCount", role: "status" }), h("div", { id: "queueList" }, "불러오는 중이에요…")));
  $("queueFilter").value = state.queueFilter;
  await loadQueue(); state.pollTimer = setInterval(loadQueue, 2000);
}
async function loadQueue() {
  try {
    const { jobs } = await api("/api/jobs?limit=30"); const el = $("queueList"); if (!el || state.view !== "queue") return stopPoll();
    await Promise.all(jobs.map(async (j) => { if (state.names[j.job_id]) return state.names[j.job_id]; if (["UPLOADED", "ANALYZING"].includes(j.status)) return null; try { const r = (await api(`/api/jobs/${encodeURIComponent(j.job_id)}/results`)).results[0]; return r ? (state.names[j.job_id] = splitPath(r.proposed_path)[1]) : null; } catch (e) { return null; } }));
    if (state.view !== "queue") return;
    state.queueJobs = jobs; renderQueue();
  } catch (e) { /* 다음에 다시 불러온다 */ }
}
function renderQueue() {
  const el = $("queueList"); if (!el || state.view !== "queue") return;
  const q = state.queueQuery.trim().toLocaleLowerCase("ko-KR");
  const jobs = state.queueJobs.filter((j) => (state.queueFilter === "all" || j.status === state.queueFilter) && (state.names[j.job_id] || j.title_hint || "새 노트").toLocaleLowerCase("ko-KR").includes(q));
  $("queueCount").textContent = `최근 ${state.queueJobs.length}개 중 ${jobs.length}개의 카드`;
  el.replaceChildren(...(jobs.length ? jobs.map((j) => h("div", { class: "item" }, h("div", {}, h("b", {}, state.names[j.job_id] || j.title_hint || "새 노트"), h("span", { class: "tag " + (j.status === "FAILED" ? "bad" : j.status === "COMPLETED" ? "good" : j.status === "AWAITING_APPROVAL" ? "warn" : "") }, JOB[j.status] || j.status), h("span", { class: "muted" }, " · " + when(j.created_at))),
      ["FAILED", "CANCELLED"].includes(j.status) ? h("button", { type: "button", class: "secondary", onclick: () => jobAct(j.job_id, "retry") }, "다시 정리하기") : h("button", { type: "button", class: j.status === "AWAITING_APPROVAL" ? "primary" : "secondary", onclick: () => openJob(j.job_id) }, j.status === "AWAITING_APPROVAL" ? "확인하기" : "보기"))) : [h("div", { class: "empty-state" }, h("span", { class: "empty-symbol", "aria-hidden": "true" }, "+"), h("h2", {}, state.queueJobs.length ? "맞는 카드가 없어요" : "첫 노트를 기다리고 있어요"), h("p", {}, state.queueJobs.length ? "다른 제목으로 찾거나 분류를 바꿔 보세요. 최근 30개의 카드를 찾을 수 있어요." : "흩어진 글을 넣고 정리해 보세요. 초안을 확인한 뒤 저장할 수 있어요."), h("button", { type: "button", class: "primary", onclick: () => go("input") }, "첫 노트 만들기"))]));
}
state.names = {};
async function jobAct(id, act) { try { side(await post(`/api/jobs/${encodeURIComponent(id)}/${act}`)); if (act === "retry") openJob(id); else go("queue"); } catch (e) { alert(e.message); } }
function openJob(id) { state.jobId = id; state.sel = null; go("review"); }

// ---------------------------------------------------------------- 확인하고 저장하기
const splitPath = (p) => { const i = p.lastIndexOf("/"); return [i < 0 ? "" : p.slice(0, i), p.slice(i + 1).replace(/\.md$/i, "")]; };
const splitNote = (t) => { const m = /^---\r?\n[\s\S]*?\r?\n---\r?\n*/.exec(t || ""); return m ? [m[0], t.slice(m[0].length)] : ["", t || ""]; };
async function viewReview() {
  state.edit = false; $("main").replaceChildren(h("div", { id: "resList" }), h("div", { id: "editor" }));
  if (!state.jobId) return go("queue"); try { state.folders = (await api(`/api/folders?vault_id=${encodeURIComponent(state.vaultId)}`)).folders; } catch (e) { state.folders = []; } await loadResults();
}
async function loadResults(keepId) {
  try {
    const r = await api(`/api/jobs/${encodeURIComponent(state.jobId)}/results`); state.results = r.results || []; const el = $("resList"); if (!el) return;
    if (!state.results.length) { const j = await api(`/api/jobs/${encodeURIComponent(state.jobId)}`); waiting(el, j); if (["UPLOADED", "ANALYZING", "AWAITING_APPROVAL"].includes(j.status) && !state.pollTimer) state.pollTimer = setInterval(() => loadResults(), 900); if (!["UPLOADED", "ANALYZING", "AWAITING_APPROVAL"].includes(j.status)) stopPoll(); return; }
    stopPoll(); el.replaceChildren();
    if (state.results.length > 1) el.append(h("div", { class: "row" }, state.results.map((x) => h("button", { type: "button", class: "secondary", onclick: () => select(x.result_id) }, splitPath(x.proposed_path)[1]))));
    select(keepId || (state.sel && state.sel.result_id) || state.results[0].result_id);
  } catch (e) { const el = $("resList"); if (el) el.textContent = e.message; }
}
function waiting(el, j) {
  const run = ["UPLOADED", "ANALYZING", "AWAITING_APPROVAL"].includes(j.status);
  el.replaceChildren(h("h1", {}, run ? "정리하고 있어요" : JOB[j.status] || "정리하지 못했어요"), h("div", { class: "card" }, run ? h("div", { class: "bar" }, h("i", { style: `width:${Math.max(6, Number(j.progress) || 0)}%` })) : null,
    h("p", { role: "status" }, run ? STAGE[j.current_stage] || "차례를 기다리고 있어요" : PLAIN[j.error_code] || "넣은 글은 남아 있어요. 다시 해 보세요."),
    run ? h("button", { type: "button", class: "secondary", onclick: () => jobAct(state.jobId, "cancel") }, "그만두기") : h("button", { type: "button", class: "primary", onclick: () => jobAct(state.jobId, "retry") }, "다시 정리하기")));
}
function select(resultId) {
  const x = state.results.find((r) => r.result_id === resultId); if (!x) return;
  state.sel = x; state.dirty = false; state.approveKey = crypto.randomUUID(); renderEditor(); side(x);
}
function canEditStatus(s) { return !["SAVING", "SAVED", "REJECTED", "NEEDS_RECOVERY"].includes(s); }
/* 노트를 읽기 좋게 보여 준다. 글자는 모두 텍스트로만 넣는다. */
function preview(text) {
  const out = []; let list = null; const line = (t) => t.split(/(\*\*[^*]+\*\*|\[\[[^\]]+\]\])/).filter(Boolean).map((p) => p.startsWith("**") ? h("b", {}, p.slice(2, -2)) : p.startsWith("[[") ? h("u", {}, p.slice(2, -2).split("|").pop().replace(/^#/, "")) : p);
  for (const raw of text.split(/\r?\n/)) {
    const m = /^(\s*)([-*]|\d+[.)])\s+(.*)$/.exec(raw); if (m) { const kind = /\d/.test(m[2]) ? "ol" : "ul"; if (!list || list.kind !== kind) { list = { kind, el: h(kind, {}) }; out.push(list.el); } list.el.append(h("li", {}, line(m[3]))); continue; }
    list = null; const t = raw.trim(), hd = /^(#{1,4})\s+(.*)$/.exec(t); if (!t) continue;
    out.push(hd ? h("h" + Math.min(3, hd[1].length), {}, line(hd[2])) : t.startsWith(">") ? h("blockquote", {}, line(t.replace(/^>\s?/, ""))) : h("p", {}, line(t)));
  }
  return out;
}
function renderEditor() {
  const x = state.sel, ed = $("editor"); if (!x || !ed) return; const [dir, name] = splitPath(x.proposed_path), [, body] = splitNote(x.markdown_content), can = canEditStatus(x.status), [word, kind] = RESULT[x.status] || [x.status, ""];
  const folders = (state.folders || []).map((f) => f.path); if (dir && !folders.includes(dir)) folders.unshift(dir);
  const failed = (x.safety_checks || []).filter((c) => !c.ok), saved = x.status === "SAVED";
  ed.replaceChildren(eyebrow("REVIEW / 노트 검토"), h("h1", {}, saved ? "보관함에 저장했어요" : x.status === "REJECTED" ? "버린 노트예요" : "이대로 저장할까요?"), h("p", { class: "tag " + kind }, saved ? x.proposed_path : word),
    h("div", { class: "work" },
      h("div", { class: "page" }, h("div", { id: "paper" }, preview(body)), h("textarea", { id: "mdIn", "aria-label": "노트 내용", style: "display:none", oninput: markDirty })),
      h("div", { class: "card", style: "margin-top:0" },
        h("label", {}, "노트 이름", h("input", { id: "nameIn", type: "text", oninput: rename, disabled: !can })), h("label", { style: "margin-top:14px" }, "넣을 폴더", h("select", { id: "dirIn", onchange: rename, disabled: !can }, dir ? null : h("option", { value: "" }, "폴더를 골라 주세요"), folders.map((p) => h("option", { value: p }, p)))), h("input", { id: "pathIn", type: "hidden", value: x.proposed_path }),
        (x.validation_errors || []).map((w) => h("p", { class: "err", style: "margin:12px 0 0" }, plainError(w))), failed.map((c) => h("p", { class: "err", style: "margin:12px 0 0" }, CHECK_FAIL[c.name] || c.detail)),
        (x.similar_docs || []).length && !saved ? h("p", { class: "muted", style: "margin:12px 0 0" }, "비슷한 노트가 있어요: ", x.similar_docs.map((d) => `${d.title} (${d.path})`).join(", ")) : null,
        h("div", { class: "row" }, saved ? h("button", { type: "button", class: "primary", onclick: () => go("input") }, "새 노트 만들기") : null,
          h("button", { id: "btnApprove", type: "button", class: "primary", onclick: approve, style: saved || x.status === "REJECTED" ? "display:none" : "" }, "보관함에 저장"), can ? h("button", { id: "btnEdit", type: "button", class: "secondary", onclick: toggleEdit }, "내용 고치기") : null),
        can ? h("div", { class: "row" }, h("button", { id: "btnDefer", type: "button", class: "secondary", onclick: () => decide("defer") }, "나중에"), h("button", { id: "btnResume", type: "button", class: "secondary", onclick: resumeDeferred }, "다시 보기"), h("button", { id: "btnReject", type: "button", class: "danger", onclick: () => decide("reject") }, "버리기")) : null,
        h("p", { style: "margin:14px 0 0" }, msgBox("rvMsg")),
        (x.safety_checks || []).length && !saved ? h("details", {}, h("summary", {}, "저장하기 전에 확인한 것"), h("ul", { class: "checks" }, x.safety_checks.map((c) => h("li", { class: c.ok ? "" : "fail" }, (c.ok ? CHECK : CHECK_FAIL)[c.name] || c.name))), (x.validation_warnings || []).map((w) => h("p", { class: "muted" }, plainError(w)))) : null)));
  $("mdIn").value = body; $("nameIn").value = name; $("dirIn").value = dir; if (state.edit && can) { state.edit = false; toggleEdit(); } syncButtons();
}
function rename() { const d = $("dirIn").value, n = $("nameIn").value.trim().replace(/[\\/:*?"<>|#^[\]]/g, " ").replace(/\s+/g, " ").trim(); $("pathIn").value = (d ? d + "/" : "") + n + ".md"; markDirty(); }
function toggleEdit() { state.edit = !state.edit; const e = state.edit; $("mdIn").style.display = e ? "block" : "none"; $("paper").style.display = e ? "none" : "block"; if (!e) $("paper").replaceChildren(...preview($("mdIn").value)); $("btnEdit").textContent = e ? "고친 모습 보기" : "내용 고치기"; }
function markDirty() { state.dirty = true; state.approveKey = crypto.randomUUID(); setMsg("rvMsg", ""); syncButtons(); }
function syncButtons() {
  const x = state.sel; if (!x) return; const s = x.status, set = (id, dis) => { const b = $(id); if (b) b.disabled = !!dis; }, show = (id, on) => { const b = $(id); if (b) b.style.display = on ? "" : "none"; };
  set("btnApprove", state.busy || !state.connected || (!state.dirty && !["REVIEW_REQUIRED", "APPROVED", "SAVE_FAILED"].includes(s)) || (x.vault_status && x.vault_status !== "CONNECTED"));
  show("btnDefer", s === "REVIEW_REQUIRED"); show("btnResume", s === "DEFERRED"); set("btnDefer", state.busy); set("btnResume", state.busy); set("btnEdit", state.busy);
  set("btnReject", state.busy || !["GENERATED", "EDITED", "REVIEW_REQUIRED", "DEFERRED", "CONFLICT", "SAVE_FAILED", "NEEDS_REANALYSIS"].includes(s));
  const b = $("btnApprove"); if (b) b.textContent = s === "SAVE_FAILED" && !state.dirty ? "다시 저장하기" : "보관함에 저장";
}
async function guarded(fn) { if (state.busy) return; state.busy = true; syncButtons(); try { await fn(); } finally { state.busy = false; syncButtons(); } }
async function refreshSel() { await loadResults(state.sel.result_id); }
/* 고친 것이 있으면 새 판으로 남기고 서버의 확인을 받는다. 통과하면 true */
async function revise() {
  const x = state.sel, text = $("mdIn").value, whole = splitNote(text)[0] ? text : splitNote(x.markdown_content)[0] + text;
  const r = await post(`/api/results/${encodeURIComponent(x.result_id)}/revisions`, { base_revision_id: x.current_revision_id, proposed_path: $("pathIn").value.trim(), markdown_content: whole }); side(r); state.dirty = false; await refreshSel(); return r.validation_status !== "FAILED";
}
async function saveRevision() { await guarded(async () => { try { const ok = await revise(); setMsg("rvMsg", ok ? "고친 것을 남겼어요." : "고칠 곳이 있어요.", ok ? "ok" : "err"); } catch (e) { setMsg("rvMsg", e.message, "err"); if (e.code === "REVISION_CONFLICT") await refreshSel(); } }); }
async function approve() {
  await guarded(async () => {
    try {
      if (!$("nameIn").value.trim()) return setMsg("rvMsg", "노트 이름을 적어 주세요.", "err");
      if (!$("dirIn").value && (state.folders || []).length) return setMsg("rvMsg", "넣을 폴더를 골라 주세요.", "err");
      if (state.dirty && !await revise()) return setMsg("rvMsg", "고칠 곳이 있어서 아직 저장하지 않았어요.", "err");
      const x = state.sel; if ((x.safety_checks || []).some((c) => !c.ok) && x.status === "CONFLICT") return setMsg("rvMsg", "위에 적힌 것을 먼저 고쳐 주세요.", "err");
      setMsg("rvMsg", "저장하고 있어요…"); const hash = await sha256Hex(x.markdown_content);
      const r = await post(`/api/results/${encodeURIComponent(x.result_id)}/approve`, { revision_id: x.current_revision_id, approved_path: x.proposed_path, client_content_hash: hash }, { "Idempotency-Key": state.approveKey });
      side(await api(`/api/operations/${encodeURIComponent(r.operation_id)}`)); delete state.names[state.jobId]; state.edit = false; await refreshSel(); refreshHealth();
    } catch (e) { side(e.detail || e.message); state.approveKey = crypto.randomUUID(); await refreshSel(); setMsg("rvMsg", e.message, "err"); refreshHealth(); }
  });
}
async function decide(kind) {
  if (kind === "reject" && !confirm("이 노트를 버릴까요? 되돌릴 수 없어요.")) return;
  await guarded(async () => { const x = state.sel; try { side(await post(`/api/results/${encodeURIComponent(x.result_id)}/${kind}`, { revision_id: x.current_revision_id, note: null })); go("queue"); } catch (e) { setMsg("rvMsg", e.message, "err"); } });
}
async function resumeDeferred() { await guarded(async () => { try { await post(`/api/results/${encodeURIComponent(state.sel.result_id)}/resume`); await refreshSel(); } catch (e) { setMsg("rvMsg", e.message, "err"); } }); }

// ---------------------------------------------------------------- 저장하다 멈춘 것
async function viewRecovery() {
  $("main").replaceChildren(eyebrow("RECOVERY / 안전하게 마무리"), h("h1", {}, "저장하다 멈춘 노트"), h("p", { class: "muted" }, "컴퓨터가 꺼지는 등으로 저장이 끝나지 않은 노트예요. 보관함의 노트는 지우거나 덮어쓰지 않아요."), h("div", { id: "recList" })); loadRecovery();
}
const REC_TEXT = {
  IDEMPOTENT_COMPLETE_DB: "노트는 제대로 만들어졌어요. 기록만 마무리하면 돼요.", RESUME_FROM_TEMP: "이어서 저장할 수 있어요.", CLEANUP_TEMP_AND_MARK_FAILED: "저장하던 파일이 깨졌어요. 치우고 다시 저장할 수 있게 할게요.",
  SAFE_RETRY: "저장을 시작하기 전에 멈췄어요. 다시 저장할 수 있게 할게요.", NEEDS_RECOVERY_HASH_MISMATCH: "같은 자리에 내용이 다른 노트가 있어요. 그 노트는 건드리지 않을게요. 옵시디언에서 직접 확인해 주세요.", NEEDS_RECOVERY_INVALID_PATH: "저장할 자리를 확인할 수 없어요.", NEEDS_RECOVERY_VAULT_UNAVAILABLE: "보관함을 찾을 수 없어요. 보관함을 다시 연결해 주세요.",
};
async function loadRecovery() {
  try {
    const d = await api("/api/system/recovery"), el = $("recList"); if (!el) return; el.replaceChildren(); if (!d.pending_count) el.append(h("div", { class: "card" }, "멈춘 것이 없어요."));
    for (const it of d.pending) el.append(h("div", { class: "card" }, h("h2", {}, it.target_path), h("p", {}, REC_TEXT[it.recommended_action] || it.recommended_action), h("div", { class: "row" }, h("button", { type: "button", class: "primary", onclick: () => runRecovery(it.operation_id, "AUTO_SAFE") }, "마무리하기"), it.recommended_action === "IDEMPOTENT_COMPLETE_DB" ? null : h("button", { type: "button", class: "danger", onclick: () => runRecovery(it.operation_id, "REJECT_ISOLATE") }, "저장하지 않고 치우기"))));
  } catch (e) { $("recList").textContent = e.message; }
}
async function runRecovery(op, action) { try { side(await post(`/api/system/recovery/${encodeURIComponent(op)}`, { action })); } catch (e) { alert(e.message); } loadRecovery(); refreshHealth(); }

// ---------------------------------------------------------------- 설정
async function viewHistory() {
  const hl = state.health || {}, ai = hl.generator_mode === "LLM";
  $("main").replaceChildren(eyebrow("PREFERENCES / 작업 환경"), h("h1", {}, "설정"),
    h("p", { class: "muted" }, "정리 방식과 백업, 저장 기록을 한곳에서 확인해요."),
    h("div", { class: "card" }, h("h2", {}, "정리하는 방법"), h("p", {}, ai ? "AI로 정리해요." : "이 컴퓨터 안에서만 정리해요. 넣은 글이 밖으로 나가지 않아요."), h("p", { id: "usage", class: "muted" })),
    h("div", { class: "card" }, h("h2", {}, "기록 백업"), h("p", { class: "muted" }, "넣은 글과 정리한 기록을 이 컴퓨터에 한 벌 더 둬요. 보관함의 노트는 옵시디언에서 따로 백업해 주세요."), h("div", { class: "row" }, h("button", { type: "button", class: "secondary", onclick: doBackup }, "지금 백업하기"), msgBox("bkMsg"))),
    h("div", { class: "card" }, h("h2", {}, "끝나지 않은 저장"), h("p", { class: "muted" }, hl.pending_recovery ? `${hl.pending_recovery}개 있어요.` : "없어요."), h("button", { type: "button", class: "secondary", onclick: () => go("recovery") }, "살펴보기")),
    h("div", { class: "card" }, h("h2", {}, "문제가 생겼을 때"), h("details", {}, h("summary", {}, "저장한 기록 자세히 보기"), h("div", { class: "row" }, ...[["approvals", "저장을 누른 기록"], ["operations", "파일을 만든 기록"], ["sources", "넣은 글"], ["transitions", "상태가 바뀐 기록"]].map(([k, t]) => h("button", { type: "button", class: "secondary", onclick: () => loadHist(k) }, t))), h("div", { id: "hist", style: "margin-top:12px;overflow-x:auto" })), h("details", {}, h("summary", {}, "기술 기록"), h("pre", { id: "sideLog" }, state.log || "없음"))));
  if (ai) try { const u = await api("/api/system/usage"); $("usage").textContent = `이번 달 사용량: ${u.month_tokens.toLocaleString()}토큰${u.limit ? " / " + u.limit.toLocaleString() : ""}`; } catch (e) { /* 안 보여 준다 */ }
}
async function doBackup() { try { setMsg("bkMsg", "백업하고 있어요…"); const r = await post("/api/system/backup"); setMsg("bkMsg", `백업했어요: ${r.backup_file}`, "ok"); } catch (e) { setMsg("bkMsg", e.message, "err"); } }
async function loadHist(kind) {
  try { const { items } = await api(`/api/history/${kind}?limit=100`), el = $("hist"); el.replaceChildren(); if (!items || !items.length) return el.append("아직 없어요."); const cols = Object.keys(items[0]), t = h("table", {}, h("tr", {}, cols.map((c) => h("th", {}, c)))); for (const it of items) t.append(h("tr", {}, cols.map((c) => h("td", {}, it[c] == null ? "" : String(it[c]))))); el.append(t); } catch (e) { $("hist").textContent = e.message; }
}

// ---------------------------------------------------------------- 시작: 보관함이 없으면 그것부터 고른다
renderNav(); setInterval(refreshHealth, 15000); refreshHealth().then(() => go(state.health && !state.health.vault ? "vault" : "input"));
