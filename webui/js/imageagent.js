// imageagent.js — Image Agent 独立页逻辑（vanilla ESM，不依赖主界面模块）。
// 鉴权与主界面一致：localStorage gantry-token → X-Gantry-Token 头。
const IA_I18N = {
  zh: {
    "phase": "Phase 1 · 本地引擎", "back": "返回控制台", "projects": "图像项目",
    "upload": "上传新图片", "pname": "项目名（可选）", "create": "创建项目",
    "noproj": "上传图片创建项目，或从左侧选择项目", "side": "并排", "overlay": "叠加滑块",
    "diff": "差异图", "ops": "操作（在当前版本上执行）", "run": "执行并保存新版本",
    "versions": "版本", "history": "操作历史", "export": "导出", "fmt": "格式",
    "exportbtn": "导出当前版本", "source": "原图", "current": "当前",
    "uploading": "正在创建项目…", "created": "项目已创建", "running": "正在执行 {op}…",
    "done": "完成：已保存 {v}", "failed": "失败", "no_versions": "（无操作记录）",
    "need_select": "请先选择一个项目", "select_op": "请选择操作", "empty_ops": "（暂无操作）",
    "bad_params": "参数不合法", "exported": "已导出 {f}",
    "ai": "AI 编辑（Phase 2）", "aitask": "用自然语言描述修改要求",
    "aitaskph": "例如：裁出中间标志，放大到 200 宽，去掉白底",
    "aiplan": "分析并生成计划", "aistatus": "计划状态", "aiapprove": "批准执行",
    "aireject": "拒绝", "aiplanning": "正在分析并生成计划…",
    "aiplanned": "计划已生成，请审阅后批准或拒绝", "aiapproved": "已批准，执行完成",
    "airejected": "已拒绝该计划", "ainoplan": "（还没有计划）",
    "ainote": "说明", "aireason": "原因",
  },
  tw: {
    "phase": "Phase 1 · 本地引擎", "back": "返回控制台", "projects": "圖像專案",
    "upload": "上傳新圖片", "pname": "專案名（可選）", "create": "建立專案",
    "noproj": "上傳圖片建立專案，或從左側選擇專案", "side": "並排", "overlay": "疊加滑桿",
    "diff": "差異圖", "ops": "操作（在目前版本上執行）", "run": "執行並儲存新版本",
    "versions": "版本", "history": "操作歷史", "export": "匯出", "fmt": "格式",
    "exportbtn": "匯出目前版本", "source": "原圖", "current": "目前",
    "uploading": "正在建立專案…", "created": "專案已建立", "running": "正在執行 {op}…",
    "done": "完成：已儲存 {v}", "failed": "失敗", "no_versions": "（無操作記錄）",
    "need_select": "請先選擇一個專案", "select_op": "請選擇操作", "empty_ops": "（暫無操作）",
    "bad_params": "參數不合法", "exported": "已匯出 {f}",
    "ai": "AI 編輯（Phase 2）", "aitask": "用自然語言描述修改要求",
    "aitaskph": "例如：裁出中間標誌，放大到 200 寬，去掉白底",
    "aiplan": "分析並生成計畫", "aistatus": "計畫狀態", "aiapprove": "批准執行",
    "aireject": "拒絕", "aiplanning": "正在分析並生成計畫…",
    "aiplanned": "計畫已生成，請審閱後批准或拒絕", "aiapproved": "已批准，執行完成",
    "airejected": "已拒絕該計畫", "ainoplan": "（還沒有計畫）",
    "ainote": "說明", "aireason": "原因",
  },
  en: {
    "phase": "Phase 1 · local engine", "back": "Back to console", "projects": "Projects",
    "upload": "Upload image", "pname": "Project name (optional)", "create": "Create project",
    "noproj": "Upload an image to create a project, or pick one on the left",
    "side": "Side by side", "overlay": "Overlay slider", "diff": "Diff",
    "ops": "Operations (run on current version)", "run": "Run & save new version",
    "versions": "Versions", "history": "Operation history", "export": "Export",
    "fmt": "Format", "exportbtn": "Export current version", "source": "Original",
    "current": "Current", "uploading": "Creating project…", "created": "Project created",
    "running": "Running {op}…", "done": "Done: saved {v}", "failed": "Failed",
    "no_versions": "(no operations)", "need_select": "Pick a project first",
    "select_op": "Pick an operation", "empty_ops": "(none)", "bad_params": "Invalid parameters",
    "exported": "Exported {f}",
    "ai": "AI edit (Phase 2)", "aitask": "Describe the edit in natural language",
    "aitaskph": "e.g. crop the central logo, resize to 200 wide, remove white bg",
    "aiplan": "Analyze & plan", "aistatus": "Plan status", "aiapprove": "Approve & run",
    "aireject": "Reject", "aiplanning": "Analyzing and planning…",
    "aiplanned": "Plan ready — review, then approve or reject",
    "aiapproved": "Approved and executed", "airejected": "Plan rejected",
    "ainoplan": "(no plan yet)", "ainote": "note", "aireason": "reason",
  },
};
let LANG = "zh";
try {
  const l = localStorage.getItem("gantry-lang") || "";
  LANG = (l === "en" || l === "tw") ? l : "zh";
} catch (e) { /* private mode */ }
function tr(k, vars) {
  let s = (IA_I18N[LANG] && IA_I18N[LANG][k]) || IA_I18N.zh[k] || k;
  if (vars) Object.keys(vars).forEach(v => { s = s.replace("{" + v + "}", vars[v]); });
  return s;
}

async function iaApi(path, opts = {}) {
  const o = Object.assign({}, opts);
  o.headers = Object.assign({}, o.headers || {});
  try { const tk = localStorage.getItem("gantry-token"); if (tk) o.headers["X-Gantry-Token"] = tk; } catch (e) {}
  o.headers["X-Gantry-Lang"] = LANG;
  const r = await fetch("/v1/plugins/image-agent/api/" + path, o);
  let body = null;
  try { body = await r.json(); } catch (e) { /* 非 JSON */ }
  if (!r.ok) {
    const detail = body && body.detail ? body.detail : ("HTTP " + r.status);
    throw Object.assign(new Error(String(detail)), { status: r.status, detail });
  }
  return body;
}

let toastTimer = null;
function iaToast(msg, isErr) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.className = "toast" + (isErr ? " err" : "");
  el.style.display = "block";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.style.display = "none"; }, 4000);
}

const iaState = {
  projects: [], current: null, detail: null,
  viewVersion: null,   // 显示为「当前」的版本号（null=最新）
  mode: "side",
};

const $ = id => document.getElementById(id);

/* ── 项目列表 ── */
async function loadProjects(selectId) {
  const d = await iaApi("projects");
  iaState.projects = d.projects || [];
  const box = $("projList");
  box.innerHTML = "";
  iaState.projects.forEach(m => {
    const el = document.createElement("div");
    el.className = "item" + (iaState.current === m.id ? " sel" : "");
    el.innerHTML = `<div class="t">${iaEsc(m.name || m.id)}</div>
      <div class="m">${iaEsc(m.id)} · ${iaEsc(m.current_version)} · ${new Date((m.created || "").replace(" ", "T")).toLocaleString()}</div>`;
    el.onclick = () => selectProject(m.id);
    box.appendChild(el);
  });
  if (selectId) { const p = iaState.projects.find(x => x.id === selectId); if (p) await selectProject(p.id, true); }
}

async function selectProject(id, keepView) {
  iaState.current = id;
  if (!keepView) iaState.viewVersion = null;
  try {
    iaState.detail = (await iaApi("project-detail?id=" + encodeURIComponent(id))).project;
  } catch (e) { iaToast(tr("failed") + ": " + e.detail, true); return; }
  renderDetail();
  await loadProjects();
  await refreshPlan();
  await draw();
}

function renderDetail() {
  const d = iaState.detail || {};
  const cur = iaState.viewVersion || d.current_version || "v001";
  const list = $("verList");
  list.innerHTML = "";
  (d.version_files || []).slice().reverse().forEach(v => {
    const base = v.replace(/\.png$/, "");
    const li = document.createElement("li");
    li.className = base === cur ? "sel" : "";
    li.innerHTML = `<span class="badge">${base}</span><span>${base === "v001" ? tr("source") : tr("current")}</span>`;
    li.onclick = () => { iaState.viewVersion = base; renderDetail(); draw(); };
    list.appendChild(li);
  });
  const hist = $("histList");
  hist.innerHTML = "";
  const ops = (d.operations || []).filter(o => o.status !== "pending");
  if (!ops.length) { hist.innerHTML = `<li class="m">${tr("empty_ops")}</li>`; return; }
  ops.slice().reverse().forEach(o => {
    const li = document.createElement("li");
    li.className = o.status === "failed" ? "fail" : "ok";
    li.textContent = `${o.op} ${o.input_version}→${(o.result && o.result.version) || "✗"}`;
    hist.appendChild(li);
  });
}

/* ── 上传（JSON base64，与主界面 composer 附件同一先例；服务端无 multipart 依赖） ── */
$("uploadBtn").onclick = async () => {
  const f = $("fileIn").files && $("fileIn").files[0];
  if (!f) { iaToast(tr("need_select"), true); return; }
  iaToast(tr("uploading"));
  try {
    const dataUrl = await new Promise((res, rej) => {
      const rd = new FileReader();
      rd.onload = () => res(rd.result);
      rd.onerror = () => rej(new Error("read failed"));
      rd.readAsDataURL(f);
    });
    const b64 = String(dataUrl).split(",")[1] || "";
    const r = await iaApi("projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: $("projName").value || "", filename: f.name, data_b64: b64 }),
    });
    $("fileIn").value = "";
    iaToast(tr("created"));
    await loadProjects(r.project.id);
  } catch (e) { iaToast(tr("failed") + ": " + (e.detail || e.message), true); }
};

/* ── 操作面板 ── */
const PARAM_PANELS = { crop: "cropP", resize: "rsP", remove_bg: "bgP" };
$("opSel").onchange = () => {
  Object.values(PARAM_PANELS).forEach(id => { $(id).style.display = "none"; });
  $(PARAM_PANELS[$("opSel").value]).style.display = "";
};
$("runOp").onclick = async () => {
  if (!iaState.current) { iaToast(tr("need_select"), true); return; }
  const op = $("opSel").value;
  let params;
  try {
    if (op === "crop") params = { x: +$("cX").value, y: +$("cY").value, width: +$("cW").value, height: +$("cH").value };
    else if (op === "resize") params = { width: +$("rW").value, height: +$("rH").value };
    else params = { method: $("bgM").value, tolerance: +$("bgT").value };
  } catch (e) { iaToast(tr("bad_params"), true); return; }
  iaToast(tr("running", { op }));
  try {
    const r = await iaApi("project-op", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: iaState.current, op, params }),
    });
    iaState.viewVersion = null;
    iaToast(tr("done", { v: r.operation.result.version }));
    iaState.detail = (await iaApi("project-detail?id=" + encodeURIComponent(iaState.current))).project;
    renderDetail();
    await draw();
  } catch (e) { iaToast(tr("failed") + ": " + (e.detail || e.message), true); }
};

/* ── 导出 ── */
$("exportBtn").onclick = async () => {
  if (!iaState.current) { iaToast(tr("need_select"), true); return; }
  const cur = iaState.viewVersion || (iaState.detail && iaState.detail.current_version) || "v001";
  const fmt = $("expFmt").value;
  try {
    const r = await iaApi("project-export", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: iaState.current, version: cur, fmt }),
    });
    const link = $("expLink");
    link.href = "/v1/plugins/image-agent/api/project?id=" + encodeURIComponent(iaState.current)
      + "&which=export:" + encodeURIComponent(r.export.filename);
    link.download = r.export.filename;
    link.click();
    iaToast(tr("exported", { f: r.export.filename }));
  } catch (e) { iaToast(tr("failed") + ": " + (e.detail || e.message), true); }
};

/* ── Konva 画布 ── */
let stage = null;
async function loadImg(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error("HTTP " + r.status);
  const blob = await r.blob();
  const objectUrl = URL.createObjectURL(blob);
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve({ img, objectUrl });
    img.onerror = () => reject(new Error("图片加载失败"));
    img.src = objectUrl;
  });
}

function iaEsc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }

async function draw() {
  const box = $("canvasBox");
  box.querySelectorAll("canvas").forEach(c => c.remove());
  if (!iaState.current) { box.innerHTML = `<div class="hint">${iaEsc(tr("noproj"))}</div>`; stage = null; return; }
  const cur = iaState.viewVersion || iaState.detail.current_version;
  const srcUrl = "/v1/plugins/image-agent/api/project?id=" + encodeURIComponent(iaState.current) + "&which=source&t=" + Date.now();
  const curUrl = "/v1/plugins/image-agent/api/project?id=" + encodeURIComponent(iaState.current) + "&which=" + cur + "&t=" + Date.now();
  let src, curImg;
  try {
    [src, curImg] = await Promise.all([loadImg(srcUrl), loadImg(curUrl)]);
  } catch (e) { iaToast(tr("failed") + ": " + e.message, true); return; }
  const W = box.clientWidth || 700;
  const H = Math.max(300, box.clientHeight || 380);
  stage = new Konva.Stage({ container: box, width: W, height: H });
  const layer = new Konva.Layer();
  stage.add(layer);

  const scaleTo = (img, w, h) => Math.min(w / img.width, h / img.height, 3);
  const fit = (img, w, h, dx) => {
    const s = scaleTo(img, w, h);
    const node = new Konva.Image({
      image: img, x: dx + (w - img.width * s) / 2, y: (h - img.height * s) / 2,
      width: img.width * s, height: img.height * s,
    });
    return node;
  };

  if (iaState.mode === "side") {
    const halfW = W / 2;
    const s = Math.min(scaleTo(src.img, halfW, H), scaleTo(curImg.img, halfW, H));
    const place = (img, dx) => new Konva.Image({
      image: img, x: dx + (halfW - img.width * s) / 2, y: (H - img.height * s) / 2,
      width: img.width * s, height: img.height * s,
    });
    layer.add(place(src.img, 0));
    layer.add(place(curImg.img, halfW));
    const lbl = (t, dx) => new Konva.Text({
      text: t, x: dx + 10, y: 8, fontSize: 12,
      fill: getComputedStyle(document.body).getPropertyValue("--ink").trim() || "#191c20",
    });
    layer.add(lbl(tr("source"), 0));
    layer.add(lbl(tr("current") + " " + cur, halfW));
    const div = new Konva.Line({ points: [halfW, 0, halfW, H], stroke: "#888", dash: [4, 4] });
    layer.add(div);
  } else if (iaState.mode === "overlay") {
    const s = Math.min(scaleTo(curImg.img, W, H), scaleTo(src.img, W, H));
    const mk = (img, clipX, clipW) => new Konva.Image({
      image: img, x: (W - img.width * s) / 2, y: (H - img.height * s) / 2,
      width: img.width * s, height: img.height * s,
      clipX, clipY: 0, clipWidth: clipW || img.width * s, clipHeight: img.height * s,
    });
    const curNode = mk(curImg.img, 0, null);
    const srcNode = mk(src.img, 0, W / 2);
    layer.add(curNode);
    layer.add(srcNode);
    const line = new Konva.Line({ points: [W / 2, 0, W / 2, H], stroke: "#fff", strokeWidth: 2 });
    const handle = new Konva.Rect({
      x: W / 2 - 8, y: H / 2 - 18, width: 16, height: 36, cornerRadius: 6,
      fill: "#fff", stroke: "#888", draggable: true,
    });
    const update = () => {
      const x = Math.max(0, Math.min(W, handle.x() + 8));
      srcNode.clipWidth(x);
      line.points([x, 0, x, H]);
    };
    handle.on("dragmove", update);
    handle.on("dragend", update);
    layer.add(line);
    layer.add(handle);
    const lbl = new Konva.Text({ text: tr("overlay") + "：左=" + tr("source") + " 右=" + tr("current") + " " + cur, x: 10, y: 8, fontSize: 12, fill: "#fff" });
    layer.add(lbl);
  } else {
    // 差异图：像素级 absdiff（先降采样到 ≤800px 保速度）
    const s = Math.min(scaleTo(src.img, W, H), scaleTo(curImg.img, W, H));
    const cvs = document.createElement("canvas");
    const size = Math.max(src.img.width, curImg.img.width);
    const ds = Math.min(1, 800 / size);
    cvs.width = Math.max(1, Math.round(Math.min(src.img.width, curImg.img.width) * ds));
    cvs.height = Math.max(1, Math.round(Math.min(src.img.height, curImg.img.height) * ds));
    const ctx = cvs.getContext("2d");
    ctx.drawImage(src.img, 0, 0, cvs.width, cvs.height);
    const a = ctx.getImageData(0, 0, cvs.width, cvs.height).data;
    ctx.drawImage(curImg.img, 0, 0, cvs.width, cvs.height);
    const b = ctx.getImageData(0, 0, cvs.width, cvs.height).data;
    const out = ctx.createImageData(cvs.width, cvs.height);
    for (let i = 0; i < a.length; i += 4) {
      const d = (Math.abs(a[i] - b[i]) + Math.abs(a[i + 1] - b[i + 1]) + Math.abs(a[i + 2] - b[i + 2])) / 3;
      out.data[i] = d; out.data[i + 1] = d * 0.4; out.data[i + 2] = d * 0.2; out.data[i + 3] = 255;
    }
    ctx.putImageData(out, 0, 0);
    const diffImg = new Konva.Image({
      image: cvs, x: (W - cvs.width * s) / 2, y: (H - cvs.height * s) / 2,
      width: cvs.width * s, height: cvs.height * s,
    });
    layer.add(diffImg);
  }
  layer.draw();
}

$("modeSide").onclick = () => { iaState.mode = "side"; draw(); };
$("modeOver").onclick = () => { iaState.mode = "overlay"; draw(); };
$("showDiff").onclick = () => { iaState.mode = "diff"; draw(); };
window.addEventListener("resize", () => { if (stage) draw(); });

$("back").onclick = () => { location.href = "/ui/"; };

/* ── Phase 2：AI 编辑计划 ── */
function renderPlan(plan) {
  const box = $("aiPlanBox");
  if (!plan || !plan.plan_id) { box.style.display = "none"; return; }
  box.style.display = "";
  $("aiPlanStatus").textContent = plan.status || "";
  const decided = (plan.review && plan.review.decided_at) || "";
  $("aiPlanMeta").textContent =
    (plan.task_text || "").slice(0, 80) + (decided ? ` · ${decided}` : "");
  const list = $("aiStepList");
  list.innerHTML = "";
  (plan.steps || []).forEach(s => {
    const li = document.createElement("li");
    li.className = s.status === "failed" ? "fail" : (s.status === "done" ? "ok" : "");
    const params = s.op === "note" ? "" : " " + JSON.stringify(s.params || {});
    const reason = s.reason ? ` — ${s.reason}` : "";
    li.textContent = `${s.step_id} [${s.op}]${params}${reason}` +
      (s.op === "note" ? `（${tr("ainote")}）` : "");
    if (s.op === "note") li.style.fontStyle = "italic";
    list.appendChild(li);
  });
  const awaiting = plan.status === "awaiting_review";
  $("aiApprove").disabled = !awaiting;
  $("aiReject").disabled = !awaiting;
}

async function refreshPlan() {
  if (!iaState.current) return;
  try {
    const r = await iaApi("plan?id=" + encodeURIComponent(iaState.current));
    renderPlan(r.plan);
  } catch (e) { /* 无计划时静默 */ }
}

$("aiPlanBtn").onclick = async () => {
  if (!iaState.current) { iaToast(tr("need_select"), true); return; }
  const task = ($("aiTask").value || "").trim();
  if (!task) { iaToast(tr("aitask"), true); return; }
  iaToast(tr("aiplanning"));
  try {
    const r = await iaApi("plan", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: iaState.current, task }),
    });
    renderPlan(r.plan);
    iaToast(tr("aiplanned"));
  } catch (e) { iaToast(tr("failed") + ": " + (e.detail || e.message), true); }
};

$("aiApprove").onclick = async () => {
  if (!iaState.current) return;
  iaToast(tr("running", { op: "plan" }));
  try {
    const r = await iaApi("plan/approve", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: iaState.current }),
    });
    renderPlan(r.plan);
    iaToast(r.plan.status === "completed" ? tr("aiapproved")
                                           : tr("failed") + ": " + (r.plan.error || ""));
    await loadProjects(iaState.current);
  } catch (e) { iaToast(tr("failed") + ": " + (e.detail || e.message), true); }
};

$("aiReject").onclick = async () => {
  if (!iaState.current) return;
  try {
    const r = await iaApi("plan/reject", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: iaState.current }),
    });
    renderPlan(r.plan);
    iaToast(tr("airejected"));
  } catch (e) { iaToast(tr("failed") + ": " + (e.detail || e.message), true); }
};

/* ── 启动 ── */
(async function init() {
  document.querySelectorAll("[data-i]").forEach(el => { el.textContent = tr(el.dataset.i); });
  document.querySelectorAll("[data-i-ph]").forEach(el => { el.placeholder = tr(el.dataset.iPh); });
  try { await loadProjects(); } catch (e) { iaToast(tr("failed") + ": " + (e.detail || e.message), true); }
})();
