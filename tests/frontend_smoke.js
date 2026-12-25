// node tests/frontend_smoke.js  — 최소 DOM 시뮬레이터로 app.js 를 실행해 ReferenceError/TypeError 를 잡는다.
const fs = require("fs"), path = require("path"), vm = require("vm");
class El {
  constructor(tag) { this.nodeType = 1; this.tagName = tag; this.children = []; this.attrs = {}; this.style = {}; this.className = ""; this.listeners = {}; this._text = ""; this.value = ""; this.disabled = false; this.files = []; this.classList = { remove() {}, add() {} }; }
  setAttribute(k, v) { this.attrs[k] = v; if (k === "value") this.value = v; if (k === "id") ids[v] = this; }
  append(...k) { for (const x of k) this.children.push(x); }
  replaceChildren(...k) { this.children = k; }
  addEventListener(t, f) { this.listeners[t] = f; }
  set textContent(v) { this._text = String(v); this.children = []; } get textContent() { return this._text + this.children.map((c) => (c.textContent ?? String(c))).join(""); }
  querySelectorAll() { return []; }
}
const ids = {};
const doc = {
  createElement: (t) => new El(t), createTextNode: (t) => ({ nodeType: 3, textContent: String(t) }),
  getElementById: (id) => ids[id] || (ids[id] = new El("x")),
  querySelector: (sel) => sel.includes("ko-session") ? { content: "TOKEN" } : null,
  querySelectorAll: () => [],
};
for (const id of ["healthStatus", "modeBanner", "recoveryBanner", "connBanner", "nav", "main", "sideLog"]) ids[id] = new El("div");
const calls = [];
const results = [{ result_id: "r1", job_id: "j1", status: "REVIEW_REQUIRED", validation_status: "PASSED", validation_errors: [], validation_warnings: ["W<script>alert(1)</script>"], similar_docs: [{ title: "<img src=x onerror=alert(1)>", path: "a/b.md" }], proposed_path: "강의/<b>x</b>.md", markdown_content: "---\ntitle: x\n---\n본문", current_revision_id: "v1", revision_no: 1, author_type: "AI", safety_checks: [{ name: "PATH_VALID", ok: true, detail: "" }, { name: "TARGET_FREE", ok: false, detail: "점유" }], vault_status: "CONNECTED", confidence: "low" }];
async function fetch(url, opts = {}) {
  calls.push([opts.method || "GET", url, opts.headers || {}]);
  const body = (o, status = 200) => ({ ok: status < 400, status, json: async () => o });
  if (url.startsWith("/api/system/health")) return body({ status: "ok", generator_mode: "HEURISTIC_NO_LLM", vault: { vault_id: "vault-main", name: "V", status: "CONNECTED" }, pending_recovery: 1 });
  if (url.startsWith("/api/folders")) return body({ folders: [{ folder_id: "f1", path: "강의", doc_count: 2, ai_excluded: 0 }] });
  if (url.includes("/status")) return body({ warnings: [{ code: "ID_CONFLICT", path: null, detail: "<b>x</b>" }] });
  if (url.startsWith("/api/jobs?")) return body({ jobs: [{ job_id: "j1", status: "AWAITING_APPROVAL", current_stage: "Validation", progress: 100, created_at: new Date().toISOString() }] });
  if (url.endsWith("/results")) return body({ results });
  if (url.includes("/approve")) { if (!opts.headers["Idempotency-Key"]) return body({ detail: { code: "MISSING_IDEMPOTENCY_KEY", message: "no key" } }, 400); return body({ operation_id: "op1", target_path: "강의/x.md", status: "SAVED" }); }
  if (url.startsWith("/api/operations")) return body({ operation: {}, logs: [] });
  if (url.startsWith("/api/system/recovery")) return body({ pending_count: 1, pending: [{ operation_id: "o", target_path: "<i>p</i>", journal_status: "FILE_COMMITTED", result_status: "SAVING", recommended_action: "IDEMPOTENT_COMPLETE_DB", target_exists: true, temp_exists: false }] });
  if (url.startsWith("/api/session/refresh")) return body({ token: "NEW" });
  if (url.startsWith("/api/system/usage")) return body({ month_tokens: 5, limit: 0, note: "n" });
  return body({});
}
const ctx = { document: doc, fetch, crypto: { randomUUID: () => "uuid-" + Math.random(), subtle: require("crypto").webcrypto.subtle }, console, setInterval: () => 1, clearInterval() {}, confirm: () => true, prompt: () => null, alert() {}, TextEncoder, Uint8Array, FormData: class {}, Date, JSON, Promise, Error, String, Array, Object };
vm.createContext(ctx);
const src = fs.readFileSync(path.join(__dirname, "..", "frontend", "app.js"), "utf8");
vm.runInContext(src + "\n;this.__t = { go, state, approve, saveRevision, h, viewReview, loadResults, select, api };", ctx);
const t = ctx.__t;
(async () => {
  const wait = () => new Promise((r) => setTimeout(r, 20));
  for (const v of ["vault", "input", "queue", "recovery", "history"]) { t.go(v); await wait(); }
  t.state.jobId = "j1"; t.go("review"); await wait(); await wait();
  // 데이터가 HTML 로 해석되지 않고 텍스트 노드로만 들어가는지: 모든 El 트리에서 '<' 가 들어간 텍스트가 element 로 파싱되지 않았음을 확인
  const walk = (n, f) => { f(n); (n.children || []).forEach((c) => walk(c, f)); };
  let sawRaw = false; walk(ids.editor, (n) => { if (n.tagName === "script" || n.tagName === "img" || n.tagName === "b") throw new Error("서버 문자열이 요소로 만들어짐: " + n.tagName); if (n.textContent && String(n.textContent).includes("<img src=x")) sawRaw = true; });
  if (!sawRaw) throw new Error("유사 문서 문자열이 텍스트로 표시되지 않음");
  if (t.state.sel.result_id !== "r1") throw new Error("결과 선택 실패");
  ids.mdIn.value = "---\ntitle: x\n---\n본문"; ids.pathIn.value = "강의/<b>x</b>.md"; ids.nameIn.value = "<b>x</b>"; ids.dirIn.value = "강의";
  await t.approve(); await wait();
  const ap = calls.filter((c) => c[1].includes("/approve"));
  if (!ap.length || !ap[0][2]["Idempotency-Key"]) throw new Error("승인 요청에 Idempotency-Key 없음");
  if (!calls.every((c) => c[1].startsWith("/api/session/refresh") || c[2]["X-Session-Token"])) throw new Error("세션 토큰 누락 요청 존재");
  console.log("frontend smoke OK:", calls.length, "requests");
})().catch((e) => { console.error("FAIL", e); process.exit(1); });
