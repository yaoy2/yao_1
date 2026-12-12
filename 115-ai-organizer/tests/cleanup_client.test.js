"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const clientPath = require.resolve("../extension/cleanup/client.js");
const ROOT = "3500000000000000001";
const FOLDER = "3500000000000000002";
const FILE = "3500000000000000003";
const HASH = "ab".repeat(20);

// Every test starts with a new service-worker context and an offline request queue.
function setup(t, ...queue) {
  const calls = [];
  t.mock.method(globalThis, "fetch", async (url, options) => {
    calls.push({ url: new URL(url), ...options });
    const body = queue.shift();
    if (body instanceof Error || body === undefined) throw new Error("private network error");
    if (body instanceof Response) return body;
    return new Response(typeof body === "string" ? body : JSON.stringify(body));
  });
  delete require.cache[clientPath];
  require(clientPath);
  return { calls, ...globalThis.CleanupClient };
}

const page = (overrides = {}) => ({
  state: true, count: 1, cid: ROOT, offset: 0,
  path: [{ cid: "0", name: "根目录" }, { cid: ROOT, pid: 0, name: "云下载" }],
  data: [{ fid: FILE, cid: ROOT, n: "preview.png", s: 10240, sha: HASH }],
  ...overrides,
});

test("new cloud tasks preserve large IDs and discard unrelated data", async t => {
  const body = { state: true, data: { page: 1, page_count: "2", tasks: [
    { file_id: FILE, wp_path_id: ROOT, add_time: "1797000000", status: "2", file_category: "0",
      delete_file_id: FOLDER, url: "not stored" },
    { status: 1, add_time: 1797000000001 },
    { status: -1, file_id: "0", last_update: 1797000000, is_dir: false },
  ] } };
  const raw = JSON.stringify(body).replace('"' + FILE + '"', FILE).replace('"' + ROOT + '"', ROOT);
  const { calls, taskPage } = setup(t, raw);
  assert.deepEqual(await taskPage(1), { pageCount: 2, tasks: [
    { id: FILE, parentId: ROOT, addedAt: 1797000000000, status: 2, isDir: true },
    { id: "", parentId: "", addedAt: 1797000000001, status: 1, isDir: null },
    { id: "", parentId: "", addedAt: 0, status: -1, isDir: false },
  ] });
  assert.equal(calls[0].url.href, "https://clouddownload.115.com/web/");
  assert.deepEqual(Object.fromEntries(calls[0].body), { ac: "task_lists", page: "1" });
});

test("legacy task fallback is used consistently through a scan", async t => {
  const task = { status: 2, file_id: FILE, wp_path_id: FOLDER, file_category: 4, add_time: 1797000000 };
  const { calls, taskPage } = setup(t, "<html></html>",
    { state: 1, tasks: [task], page_count: 2, page: 1 },
    { state: true, tasks: [task], page_count: 2, page: 2 });
  const first = await taskPage(1);
  assert.equal(first.tasks[0].isDir, false);
  assert.deepEqual(await taskPage(2), first);
  assert.equal(calls.length, 3);
  assert.equal(calls[1].url.origin, "https://lixian.115.com");
  assert.equal(calls[2].url.searchParams.get("ac"), "task_lists");
  assert.equal(calls[2].body.get("page"), "2");
});

test("a bad page does not silently reset pagination or mix providers", async t => {
  const { calls, taskPage } = setup(t, { state: true, page_count: 0, tasks: [] },
    { state: true, tasks: [], page_count: 4, page: 1 });
  assert.deepEqual(await taskPage(1), { tasks: [], pageCount: 1 });
  await assert.rejects(taskPage(2), /任务页/);
  await assert.rejects(taskPage(0), /页码/);
  assert.equal(calls.length, 2);
});

test("list uses direct children and keeps large unquoted IDs, byte sizes and names exact", async t => {
  const name = 'a" 1234567890123456789 \\b.jpg';
  const raw = JSON.stringify(page({
    count: "5", offset: 2, data: [
      { pid: ROOT, cid: FOLDER, n: "sub" },
      { cid: ROOT, fid: FILE, n: name, s: "10000000000000001", sha: HASH },
      { cid: ROOT, fid: "5", n: "nohash.txt", s: 0 },
    ],
  })).replace(/"(\d{16,})"(?=[,}])/g, "$1");
  const { calls, listPage } = setup(t, raw);
  assert.deepEqual(await listPage(ROOT, 2, 3), {
    total: 5, path: [{ id: "0", name: "根目录" }, { id: ROOT, name: "云下载" }],
    items: [
      { id: FOLDER, parentId: ROOT, name: "sub", size: "0", sha1: "", isDir: true },
      { id: FILE, parentId: ROOT, name, size: "10000000000000001", sha1: HASH.toUpperCase(), isDir: false },
      { id: "5", parentId: ROOT, name: "nohash.txt", size: "0", sha1: "", isDir: false },
    ],
  });
  const { url, method, body } = calls[0];
  assert.equal(method, "GET");
  assert.equal(body, undefined);
  assert.equal(url.origin + url.pathname, "https://webapi.115.com/files");
  for (const [key, val] of Object.entries({ aid: 1, cid: ROOT, cur: 1, show_dir: 1, offset: 2, limit: 3, record_open_time: 0 })) {
    assert.equal(url.searchParams.get(key), String(val));
  }
});

test("dir-style chain, typed item and empty folder are recognized", async t => {
  const { listPage } = setup(t, page({
    path: undefined, dir: [{ file_id: ROOT, parent_id: "0", file_name: "云下载" }],
    data: [{ fid: FILE, pid: ROOT, fn: "test", fc: 1, fs: "31", sha1: HASH }],
  }), page({ count: 0, data: null }), page({ cid: 0, path: [], count: 0, data: [] }));
  const first = await listPage(ROOT);
  assert.deepEqual(first.path.map(x => x.id), ["0", ROOT]);
  assert.equal(first.items[0].sha1, HASH.toUpperCase());
  assert.equal((await listPage(ROOT)).items.length, 0);
  assert.equal((await listPage("0")).path[0].id, "0");
});

test("mixed, incomplete or inconsistent file lists stop before use", async t => {
  const invalid = [
    { path: undefined }, { path: [] }, { path: [{ cid: 0 }] }, { cid: 0 },
    { path: [{ cid: ROOT, pid: FILE, name: "elsewhere" }] },
    { path: [{ cid: "0" }, { cid: ROOT, pid: FOLDER, name: "a" }] },
    { offset: 10 }, { count: null }, { count: 0 }, { count: 3, data: [] },
    { count: 2, data: [page().data[0], page().data[0]] },
    { data: [{ cid: FILE, fid: FOLDER, n: "a", s: 1 }] },
    { data: [{ cid: ROOT, fid: FILE, n: "a", fc: 0, s: 1 }] },
    { data: [{ cid: FOLDER, pid: ROOT, n: "a", sha: HASH }] },
    { data: [{ cid: FOLDER, pid: FOLDER, n: "a" }] },
    { data: [{ cid: ROOT, fid: FILE, n: "a" }] },
    { data: [{ ...page().data[0], aid: "7" }] },
  ];
  const { calls, listPage } = setup(t, ...invalid.map(page));
  for (const _ of invalid) await assert.rejects(listPage(ROOT));
  assert.equal(calls.length, invalid.length);
});

test("only a single item is moved, with keep-both on collision and no redirects", async t => {
  const { calls, mkdir, move } = setup(t, { state: true, cid: FOLDER }, { state: true });
  assert.equal(await mkdir(ROOT, "隔离区 & 记录"), FOLDER);
  await move(FILE, FOLDER);
  assert.deepEqual(calls.map(x => x.url.pathname), ["/files/add", "/files/move"]);
  for (const call of calls) {
    assert.equal(call.url.origin, "https://webapi.115.com");
    assert.equal(call.method, "POST");
    assert.equal(call.credentials, "include");
    assert.equal(call.redirect, "error");
  }
  assert.deepEqual(Object.fromEntries(calls[0].body), { pid: ROOT, cname: "隔离区 & 记录" });
  assert.deepEqual(Object.fromEntries(calls[1].body), {
    fid: FILE, pid: FOLDER, conflict_policy: JSON.stringify({ [FILE]: { action: "keep_both" } }),
  });
});

test("bad move targets, unsafe numeric IDs and invalid directories make no request", async t => {
  const { calls, listPage, mkdir, move } = setup(t);
  await assert.rejects(listPage(Number(ROOT)));
  await assert.rejects(mkdir("0", "x"));
  await assert.rejects(mkdir(ROOT, "../x"));
  for (const ref of ["", "0", "1,2", ["1"], FILE, Number(ROOT), "https://example.invalid"]) {
    await assert.rejects(move(FILE, ref));
  }
  assert.equal(calls.length, 0);
});

test("failed writes are never retried and errors do not expose server or network details", async t => {
  const { calls, move, mkdir, taskPage } = setup(t,
    new Error("private"), { state: false, error: "private" }, {}, { state: true },
    { state: false, errno: 990001, msg: "private" });
  await assert.rejects(move(FILE, FOLDER), /未收到 115/);
  await assert.rejects(move(FILE, FOLDER), /未确认操作成功/);
  await assert.rejects(move(FILE, FOLDER));
  await assert.rejects(mkdir(ROOT, "x"));
  await assert.rejects(taskPage(1), { login: true, message: "请在当前浏览器登录 115" });
  assert.equal(calls.length, 5);
});
