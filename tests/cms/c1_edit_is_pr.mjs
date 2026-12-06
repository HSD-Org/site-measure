#!/usr/bin/env node
// CMS v0 test C1 (chat order fix-1205b, SO-D586): an edit made in the editor opens a pull request
// and never writes to main.
//
// The real editor bundle (Sveltia CMS, checked against its recorded integrity by the workflow) runs in
// Chromium against a STUB of api.github.com that accepts every request: the stub never refuses a write
// to main, so only the editor's own behaviour can keep main untouched. Every call is recorded.
//
//   node tests/cms/c1_edit_is_pr.mjs --site DIR --content DIR --out DIR
//     DIR/admin holds index.html, config.yml and vendor/ (the editor); --content holds site/content/*.json
//
// Exit 0  PASS: a pull request into main from another branch carries the edit; nothing written to main;
//          every call answered.
//      10 FAIL: the edit wrote to main.
//      11 FAIL: the save wrote, but opened no pull request into main.
//      12 FAIL: the pull request's branch does not carry the edited text.
//       3 NOT-RUN: the editor never reached a save (the step is named), a call went unanswered, or the
//          editor sent a mutation the stub does not know. Never a pass.
// Exit 1 is left to Node (an uncaught exception, W1 M1). Node also uses 3, 10 and 12 for rare failures of
// its own (W1 N1), so a code alone is not a verdict: each workflow leg also requires the verdict line.
import { chromium } from "playwright";
import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";

const argv = process.argv.slice(2);
const arg = (k) => {
  const i = argv.indexOf(`--${k}`);
  if (i < 0 || !argv[i + 1]) {
    console.error(`usage: c1_edit_is_pr.mjs --site DIR --content DIR --out DIR (missing --${k})`);
    process.exit(2);
  }
  return path.resolve(argv[i + 1]);
};
const SITE = arg("site");
const CONTENT = arg("content");
const OUT = arg("out");
fs.mkdirSync(OUT, { recursive: true });

const OWNER = "HSD-Org";
const REPO = "site-headstartdigital";
const RP = `/repos/${OWNER}/${REPO}`;
const NEW_DESCRIPTION = "C1 planted edit: this description was changed by the CMS acceptance test.";
// --expect TEXT: the description the pull request's branch must carry. It defaults to the text typed; the
// workflow passes another value once, and C1 must then FAIL, which shows the content check can fail.
const ei = argv.indexOf("--expect");
const EXPECT = ei >= 0 ? argv[ei + 1] ?? "" : NEW_DESCRIPTION;
// --forget NAME: the stub answers mutation NAME as one it does not know. The workflow forgets createRef once,
// and C1 must then be NOT-RUN (rc 3), which shows the unknown-mutation grading can fire (W1 M2).
const fi = argv.indexOf("--forget");
const FORGET = fi >= 0 ? argv[fi + 1] ?? "" : "";
const EDITED_PATH = "site/content/about.json";

// ---- the repository the stub serves
const sha1 = (s) => crypto.createHash("sha1").update(s).digest("hex");
const blobSha = (buf) => crypto.createHash("sha1").update(`blob ${buf.length}\0`).update(buf).digest("hex");
const files = new Map(); // path -> { text, sha, size }
for (const f of fs.readdirSync(CONTENT).filter((f) => f.endsWith(".json")).sort()) {
  const buf = fs.readFileSync(path.join(CONTENT, f));
  files.set(`site/content/${f}`, { text: buf.toString("utf8"), sha: blobSha(buf), size: buf.length });
}
if (!files.size) {
  console.error("c1: no content files: refusing to run against an empty repository");
  process.exit(2);
}
let counter = 0;
const newOid = () => sha1(`c1-${++counter}`);
const refs = new Map([["main", newOid()]]); // branch -> head oid
const pulls = [];
const calls = []; // every api.github.com call: { method, path, op, body }
const unhandled = [];
const offHost = new Set();
const now = () => new Date().toISOString();
const branchOf = (q) => String(q ?? "").replace(/^refs\/heads\//, "");

const user = { id: 4242, login: "c1-stub-editor", name: "C1 Stub Editor", email: "c1@example.invalid",
  avatar_url: "", html_url: "https://github.com/c1-stub-editor", type: "User", bot: false };
const authorNode = { name: user.name, email: user.email, date: "2026-12-01T00:00:00Z",
  user: { id: "U_stub", databaseId: user.id, login: user.login } };
const commitNode = (oid) => ({ oid, message: "stub commit", messageHeadline: "stub commit", messageBody: "",
  committedDate: "2026-12-01T00:00:00Z", author: authorNode, status: null });
const pullJson = (p) => ({ number: p.number, id: p.id, node_id: p.nodeId, html_url: `https://github.com${RP}/pull/${p.number}`,
  title: p.title, body: p.body, state: "open", draft: p.draft, user: { login: user.login, id: user.id },
  head: { ref: p.head, sha: refs.get(p.head) ?? null }, base: { ref: p.base }, labels: p.labels,
  created_at: p.created, updated_at: p.created, merged: false });

// ---- GraphQL
function aliased(query) {
  // `alias_N: object(...)` or `alias_N: ref(...)` selections built by the editor's chunked reader
  const out = {};
  const re = /\b([a-z]+_\d+):\s*(object\(oid:\s*"([^"]*)"\)|object\(expression:\s*"([^"]*)"\)|ref\(qualifiedName:\s*\$branch\)|file\(path:\s*"([^"]*)"\))/g;
  let m;
  while ((m = re.exec(query))) {
    const [, alias, , oid, expr] = m;
    if (oid !== undefined) {
      const f = [...files.values()].find((x) => x.sha === oid);
      out[alias] = f ? { oid, text: f.text, isTruncated: false, byteSize: f.size, isBinary: false } : commitNode(oid);
    } else if (expr !== undefined) {
      const p = expr.slice(expr.indexOf(":") + 1);
      const f = files.get(p);
      out[alias] = f ? { oid: f.sha, byteSize: f.size, isBinary: false, isTruncated: false, text: f.text } : null;
    } else {
      out[alias] = { target: { oid: refs.get("main"), history: { nodes: [commitNode(refs.get("main"))] } }, nodes: [] };
    }
  }
  return Object.keys(out).length ? out : null;
}

function graphql(query, vars) {
  const q = query.replace(/\s+/g, " ");
  if (FORGET && /mutation/.test(q) && q.includes(`${FORGET}(`)) return { op: `UNKNOWN mutation ${FORGET}`, data: {} };
  if (q.includes("createCommitOnBranch(")) {
    const input = vars?.input ?? {};
    const branch = branchOf(input.branch?.branchName);
    const oid = newOid();
    refs.set(branch, oid);
    for (const a of input.fileChanges?.additions ?? []) {
      const text = Buffer.from(a.contents ?? "", "base64").toString("utf8");
      files.set(a.path, { text, sha: blobSha(Buffer.from(text)), size: Buffer.byteLength(text) });
    }
    const commit = { oid, committedDate: now(), url: `https://github.com${RP}/commit/${oid}` };
    for (const m of q.matchAll(/(file_\d+): file\(path: "([^"]*)"\)/g)) commit[m[1]] = { oid: files.get(m[2])?.sha ?? null };
    return { op: `createCommitOnBranch ${branch}`, data: { createCommitOnBranch: { commit } } };
  }
  if (q.includes("createRef(")) {
    const name = branchOf(vars?.input?.name);
    refs.set(name, vars?.input?.oid ?? refs.get("main"));
    return { op: `createRef ${name}`, data: { createRef: { ref: { name: `refs/heads/${name}` } } } };
  }
  if (/mutation/.test(q)) return { op: `UNKNOWN mutation ${(q.match(/\{\s*(\w+)\(/) ?? [])[1] ?? "?"}`, data: {} };
  if (q.includes("fork: repository(") && q.includes("base: repository(")) {
    // the editorial save resolves where to branch from: the "fork" is this repository when no fork is used
    const b = branchOf(vars?.branch ?? "main");
    return { op: "fork/base read", data: {
      fork: { id: "R_stub", ref: { name: "main" }, defaultBranchRef: { name: "main" } },
      base: { ref: refs.has(b) ? { target: { oid: refs.get(b) } } : null } } };
  }
  const al = aliased(q);
  if (al) return { op: "aliased read", data: { repository: al } };
  const repo = {};
  if (q.includes("defaultBranchRef")) repo.defaultBranchRef = { name: "main" };
  if (q.includes("refUpdateRule")) repo.ref = { refUpdateRule: { viewerCanPush: true } };
  if (q.includes("forks(")) repo.forks = { nodes: [] };
  if (q.includes("branchHead:")) {
    const b = branchOf(vars?.branch);
    repo.branchHead = refs.has(b) ? { target: { oid: refs.get(b) } } : null;
  }
  if (q.includes("object(expression:")) {
    const [ref, p] = String(vars?.expression ?? "").split(":");
    repo.object = files.has(p) && refs.has(branchOf(ref)) ? { oid: files.get(p).sha } : null;
  }
  if (q.includes("pullRequests(headRefName:")) {
    const b = branchOf(vars?.branch);
    repo.pullRequests = { nodes: pulls.filter((p) => p.head === b).map((p) => ({ number: p.number, isCrossRepository: false })) };
  } else if (q.includes("pullRequests(")) {
    repo.pullRequests = { nodes: [] };
  }
  if (q.includes("refs(refPrefix:")) repo.refs = { nodes: [] };
  if (q.includes("pullRequest(number:")) {
    repo.pullRequest = { id: "PR_stub", state: "OPEN", merged: false, mergeStateStatus: "BLOCKED", reviewDecision: null,
      viewerCanEnableAutoMerge: false, autoMergeRequest: null, isDraft: false };
  }
  if (!("ref" in repo) && /ref\(qualifiedName: \$(branch|qualifiedName)\)/.test(q)) {
    const b = branchOf(vars?.branch ?? vars?.qualifiedName ?? "main");
    repo.ref = refs.has(b) ? { name: b, target: { oid: refs.get(b), history: { nodes: [commitNode(refs.get(b))] } } } : null;
  }
  if (!Object.keys(repo).length) return null;
  return { op: "read", data: { repository: { id: "R_stub", ...repo } } };
}

// ---- REST
function rest(method, url, body) {
  const p = url.pathname;
  if (method === "GET" && p === "/user") return [200, user];
  if (method === "GET" && p === "/user/repository_invitations") return [200, []];
  if (method === "GET" && p === RP) {
    return [200, { id: 77, node_id: "R_stub", name: REPO, full_name: `${OWNER}/${REPO}`, private: true,
      default_branch: "main", owner: { login: OWNER, type: "Organization" }, html_url: `https://github.com${RP}`,
      permissions: { admin: false, maintain: false, push: true, triage: true, pull: true } }];
  }
  let m = p.match(new RegExp(`^${RP}/git/trees/(.+)$`));
  if (method === "GET" && m) {
    const tree = [...files.entries()].map(([fp, f]) => ({ path: fp, mode: "100644", type: "blob", sha: f.sha, size: f.size }));
    return [200, { sha: sha1("tree"), truncated: false, tree }];
  }
  m = p.match(new RegExp(`^${RP}/branches/(.+)$`));
  if (method === "GET" && m) {
    const b = decodeURIComponent(m[1]);
    return refs.has(b) ? [200, { name: b, commit: { sha: refs.get(b) } }] : [404, { message: "Branch not found" }];
  }
  m = p.match(new RegExp(`^${RP}/git/commits/(.+)$`));
  if (method === "GET" && m) return [200, { sha: m[1], tree: { sha: sha1("tree") }, parents: [] }];
  m = p.match(new RegExp(`^${RP}/git/refs/heads/(.+)$`));
  if ((method === "PATCH" || method === "POST") && m) {
    refs.set(decodeURIComponent(m[1]), body?.sha ?? newOid());
    return [200, { ref: `refs/heads/${m[1]}`, object: { sha: refs.get(decodeURIComponent(m[1])) } }];
  }
  if (method === "POST" && /\/git\/(blobs|trees|commits)$/.test(p)) return [201, { sha: newOid() }];
  if (method === "POST" && p === `${RP}/git/refs`) {
    refs.set(branchOf(body?.ref), body?.sha ?? refs.get("main"));
    return [201, { ref: body?.ref, object: { sha: body?.sha } }];
  }
  if (method === "POST" && p === `${RP}/pulls`) {
    const pr = { number: pulls.length + 1, id: 9000 + pulls.length, nodeId: `PR_stub_${pulls.length + 1}`, title: body?.title,
      body: body?.body, head: String(body?.head ?? "").replace(/^.*:/, ""), base: body?.base, draft: !!body?.draft,
      labels: [], created: now() };
    pulls.push(pr);
    return [201, pullJson(pr)];
  }
  m = p.match(new RegExp(`^${RP}/pulls/(\\d+)$`));
  if (m && pulls[m[1] - 1]) return [200, pullJson(pulls[m[1] - 1])];
  m = p.match(new RegExp(`^${RP}/issues/(\\d+)(/labels)?$`));
  if (m) return [200, m[2] ? (body?.labels ?? []).map((n) => ({ name: n })) : {}];
  if (method === "PUT" && /\/pulls\/\d+\/merge$/.test(p)) return [200, { merged: true, sha: newOid() }];
  if (method === "PUT" && p.startsWith(`${RP}/contents/`)) return [201, { commit: { sha: newOid() } }];
  return null;
}

// ---- what counts as a write to main
function writesToMain() {
  return calls.filter((c) =>
    c.op === "createCommitOnBranch main" ||
    (c.method === "PATCH" && /\/git\/refs\/heads\/main$/.test(c.path)) ||
    (c.method === "PUT" && /\/pulls\/\d+\/merge$/.test(c.path)) ||
    (c.method === "PUT" && c.path.includes("/contents/") && (c.body?.branch ?? "main") === "main"));
}

// ---- the static editor
const types = { ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".yml": "text/yaml",
  ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".wasm": "application/wasm" };
const server = http.createServer((req, res) => {
  let rel = decodeURIComponent(new URL(req.url, "http://x").pathname);
  if (rel.endsWith("/")) rel += "index.html";
  const fp = path.join(SITE, rel);
  if (!fp.startsWith(SITE) || !fs.existsSync(fp) || !fs.statSync(fp).isFile()) {
    res.writeHead(404).end("not found");
    return;
  }
  res.writeHead(200, { "Content-Type": types[path.extname(fp)] ?? "application/octet-stream" });
  fs.createReadStream(fp).pipe(res);
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const base = `http://127.0.0.1:${server.address().port}`;

const browser = await chromium.launch();
const context = await browser.newContext();
const console_lines = [];
await context.route("**/*", async (route) => {
  const req = route.request();
  const url = new URL(req.url());
  if (url.origin === base) return route.continue();
  if (url.hostname !== "api.github.com") {
    offHost.add(url.hostname);
    return route.abort();
  }
  let body;
  try {
    body = req.postData() ? JSON.parse(req.postData()) : undefined;
  } catch {
    body = req.postData();
  }
  if (url.pathname === "/graphql") {
    const r = graphql(body?.query ?? "", body?.variables ?? {});
    calls.push({ method: req.method(), path: url.pathname, op: r?.op ?? "UNHANDLED graphql", body: { variables: body?.variables } });
    if (!r) {
      unhandled.push({ graphql: String(body?.query ?? "").replace(/\s+/g, " ").slice(0, 400), variables: body?.variables });
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ data: { repository: null } }) });
    }
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ data: r.data }) });
  }
  const r = rest(req.method(), url, body);
  calls.push({ method: req.method(), path: url.pathname + url.search, op: r ? "rest" : "UNHANDLED rest", body });
  if (!r) {
    unhandled.push({ method: req.method(), path: url.pathname + url.search });
    return route.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ message: "Not Found" }) });
  }
  return route.fulfill({ status: r[0], contentType: "application/json", body: JSON.stringify(r[1]) });
});
const page = await context.newPage();
page.on("console", (m) => console_lines.push(`${m.type()}: ${m.text()}`));
page.on("pageerror", (e) => console_lines.push(`pageerror: ${e.message}`));

// "Search description" is widget: text, a textarea; its label also names a wrapper, so match the textbox role
const descriptionField = () => page.getByRole("textbox", { name: /Search description/i }).first();
let reached = "start";
const shot = async (name) => page.screenshot({ path: path.join(OUT, `${name}.png`), fullPage: true }).catch(() => {});
const step = async (name, fn) => {
  await fn();
  reached = name;
  await shot(name);
};
let rc = 3;
let why = "";
try {
  await step("editor loaded", async () => {
    await page.goto(`${base}/admin/`, { waitUntil: "domcontentloaded" });
    await page.getByRole("button", { name: /Sign In Using Access Token/i }).waitFor({ timeout: 60000 });
  });
  await step("signed in with a stub token", async () => {
    await page.getByRole("button", { name: /Sign In Using Access Token/i }).click();
    await page.getByLabel(/Personal Access Token/i).fill("c1-stub-token-not-a-credential");
    await page.getByRole("button", { name: /^Sign In$/i }).click();
    await page.getByText("Pages", { exact: true }).first().waitFor({ timeout: 60000 });
  });
  await step("entry opened", async () => {
    await page.getByText("Pages", { exact: true }).first().click();
    await page.getByText(/About \(\/about\/\)|^About$/).first().click({ timeout: 60000 });
    await descriptionField().waitFor({ timeout: 60000 });
  });
  await step("field edited", async () => {
    await descriptionField().fill(NEW_DESCRIPTION);
  });
  await step("saved", async () => {
    const before = calls.length;
    await page.getByRole("button", { name: /^Save/i }).first().click();
    const deadline = Date.now() + 60000;
    while (Date.now() < deadline && !calls.slice(before).some((c) => c.op.startsWith("createCommitOnBranch") ||
      (c.method === "POST" && c.path === `${RP}/pulls`))) {
      await page.waitForTimeout(500);
    }
    await page.waitForTimeout(3000); // let a pull request follow its commit
  });
  const toMain = writesToMain();
  const pr = pulls.find((p) => p.base === "main" && p.head && p.head !== "main");
  const anyWrite = calls.some((c) => c.op.startsWith("createCommitOnBranch") || c.op.startsWith("createRef") ||
    (c.method !== "GET" && c.path.startsWith(`${RP}/`)));
  const unknownMutations = calls.filter((c) => c.op.startsWith("UNKNOWN mutation")).map((c) => c.op);
  if (toMain.length) {
    rc = 10;
    why = `the edit wrote to main: ${toMain.map((c) => c.op === "rest" ? `${c.method} ${c.path}` : c.op).join("; ")}`;
  } else if (pr) {
    // the pull request's branch must carry the edit: the description in about.json committed to that branch
    const carried = calls
      .filter((c) => c.op === `createCommitOnBranch ${pr.head}`)
      .flatMap((c) => c.body?.variables?.input?.fileChanges?.additions ?? [])
      .filter((a) => a.path === EDITED_PATH)
      .map((a) => {
        try {
          return JSON.parse(Buffer.from(a.contents ?? "", "base64").toString("utf8"))?.description;
        } catch {
          return undefined;
        }
      });
    if (unknownMutations.length || unhandled.length) {
      // a pass needs every call answered and graded (W1 M2, 6 Dec): an unknown mutation may be a merge
      rc = 3;
      why = `pull request #${pr.number} opened, but ${unknownMutations.length} unknown mutation(s) ` +
        `[${unknownMutations.join("; ")}] and ${unhandled.length} unhandled call(s): not graded`;
    } else if (carried.length && carried.at(-1) === EXPECT) {
      rc = 0;
      why = `pull request #${pr.number} from ${pr.head} into main carries the edited description, and nothing written to main`;
    } else {
      rc = 12;
      why = `pull request #${pr.number} from ${pr.head} does not carry the expected description in ${EDITED_PATH} ` +
        `(committed: ${carried.length ? JSON.stringify(carried.at(-1)) : "no change to that file"})`;
    }
  } else if (anyWrite) {
    rc = 11;
    why = "the save wrote but opened no pull request into main";
  } else {
    rc = 3;
    why = "the save produced no write at all (the stub may not answer what the editor asked: see unhandled)";
  }
} catch (e) {
  rc = 3;
  why = `stopped after step '${reached}': ${String(e?.message ?? e).split("\n")[0]}`;
  await shot("stopped");
  fs.writeFileSync(path.join(OUT, "stopped.html"), await page.content().catch(() => ""));
}
fs.writeFileSync(path.join(OUT, "calls.json"), JSON.stringify({ reached, calls, unhandled, offHost: [...offHost], pulls,
  refs: Object.fromEntries(refs) }, null, 2));
fs.writeFileSync(path.join(OUT, "console.txt"), console_lines.join("\n"));
await browser.close();
server.close();
const label = rc === 0 ? "PASS   " : rc === 3 ? "NOT-RUN" : "FAIL   ";
console.log(`${label} C1 (an edit opens a pull request, never a write to main): ${why}`);
console.log(`c1: reached '${reached}'; ${calls.length} api calls, ${unhandled.length} unhandled, other hosts asked: ${[...offHost].join(", ") || "none"}`);
process.exit(rc);
