// Same-browser 115 requests. No page-supplied URLs, tokens or raw server errors.
(() => {
  "use strict";

  const FILES = "https://webapi.115.com/files";
  const TASKS = [
    "https://clouddownload.115.com/web/",
    "https://lixian.115.com/lixian/?ct=lixian&ac=task_lists",
  ];
  let preferred = 0;
  const record = value => value !== null && typeof value === "object" && !Array.isArray(value);
  const success = value => value === true || value === 1 || value === "1";

  function check(condition, message = "115 返回的文件信息不完整，请稍后重试") {
    if (!condition) throw new Error(message);
  }

  // JSON.parse would round an unquoted 19-digit file ID on older Chromium versions.
  // Match whole JSON strings first so embedded digits in names are left untouched.
  function decode(text) {
    try {
      return JSON.parse(text.replace(/"(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g,
        token => /^\d{16,}$/.test(token) ? '"' + token + '"' : token));
    } catch {
      throw new Error("115 未返回可识别的数据，请检查登录状态");
    }
  }

  async function request(url, form) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 18000);
    let response, text;
    try {
      response = await fetch(url, {
        method: form ? "POST" : "GET", credentials: "include", cache: "no-store",
        redirect: "error", signal: controller.signal,
        body: form ? new URLSearchParams(form) : undefined,
      });
      if (response.ok) text = await response.text();
    } catch {
      throw new Error("未收到 115 的完整响应，请检查网络和登录状态");
    } finally {
      clearTimeout(timer);
    }
    check(response.ok, "115 请求失败（HTTP " + response.status + "）");
    const data = decode(text);
    check(record(data));
    if (!success(data.state)) {
      if (String(data.errno ?? data.code) === "990001" || /登录|login/i.test(data.error || data.msg || "")) {
        throw Object.assign(new Error("请在当前浏览器登录 115"), { login: true });
      }
      throw new Error("115 未确认操作成功，请检查登录状态或稍后重试");
    }
    return data;
  }

  function decimal(n) {
    if (typeof n === "number" && Number.isSafeInteger(n) && n >= 0) return String(n);
    return typeof n === "string" && /^(0|[1-9]\d*)$/.test(n) ? n : "";
  }

  function id(value, allowRoot = false) {
    const result = decimal(value);
    check(result && (allowRoot || result !== "0"), "115 文件或目录 ID 无效");
    return result;
  }

  function count(value) {
    check(decimal(value) && Number.isSafeInteger(Number(value)), "115 分页信息无效");
    return Number(value);
  }

  function directoryFlag(item) {
    const category = decimal(item.file_category ?? item.fc);
    if (category) return category === "0";
    if (typeof item.is_dir === "boolean") return item.is_dir;
    if (["0", "1"].includes(decimal(item.is_dir))) return String(item.is_dir) === "1";
    return null;
  }

  function task(item) {
    check(record(item), "115 云下载任务格式异常");
    const stamp = decimal(item.add_time);
    const taskId = decimal(item.file_id);
    return {
      id: taskId === "0" ? "" : taskId,
      parentId: decimal(item.wp_path_id),
      addedAt: stamp.length === 10 ? Number(stamp) * 1000 : stamp.length === 13 ? Number(stamp) : 0,
      status: decimal(item.status) ? Number(item.status) : -1,
      isDir: directoryFlag(item),
    };
  }

  async function taskPage(page) {
    page = count(page);
    check(page > 0, "云下载页码必须大于零");
    for (let i = 0; i < TASKS.length; i++) {
      const index = (preferred + i) % TASKS.length;
      try {
        const data = await request(TASKS[index], index ? { page } : { ac: "task_lists", page });
        const body = Array.isArray(data.tasks) ? data : data.data;
        check(Array.isArray(body?.tasks), "115 云下载列表格式异常");
        if (body.page != null) check(count(body.page) === page, "115 返回了其他任务页");
        const pages = count(body.page_count ?? data.page_count);
        check(pages >= page || (!pages && page === 1 && !body.tasks.length), "115 任务页数发生变化");
        const tasks = body.tasks.map(task);
        preferred = index;
        return { tasks, pageCount: pages || 1 };
      } catch (error) {
        // Never mix pages from two different orderings during the same traversal.
        if (error.login || page !== 1 || i + 1 === TASKS.length) throw error;
      }
    }
  }

  function pathOf(data, folderId) {
    const chain = data.path ?? data.dir;
    const message = "无法核对当前 115 目录路径，已停止";
    check(Array.isArray(chain), message);
    if (data.cid != null) check(id(data.cid, true) === folderId, message);
    const path = [];
    const seen = new Set();
    for (const part of chain) {
      check(record(part), message);
      const partId = id(part.cid ?? part.file_id ?? part.id, true);
      const name = part.name ?? part.file_name ?? part.n ?? part.cname;
      const parent = part.pid ?? part.parent_id;
      if (!path.length && partId !== "0") {
        check(decimal(parent) === "0", message);
        path.push({ id: "0", name: "" });
      }
      check(!seen.has(partId), message);
      if (path.length) {
        check(partId !== "0" && typeof name === "string" && name, message);
        if (parent != null) check(id(parent, true) === path.at(-1).id, message);
      }
      seen.add(partId);
      path.push({ id: partId, name: typeof name === "string" ? name : "" });
    }
    if (!path.length && decimal(data.cid) === "0") path.push({ id: "0", name: "" });
    check(path.at(-1)?.id === folderId, message);
    return path;
  }

  function entry(row, folderId) {
    check(record(row));
    if (row.aid != null) check(decimal(row.aid) === "1");
    const name = row.n ?? row.fn ?? row.file_name;
    check(typeof name === "string" && name.length);
    const flag = directoryFlag(row);
    // The web list encodes (id, parent) as (cid, pid) for directories and
    // (fid, cid) for files. Don't guess the type from an absent SHA-1.
    let itemId, parentId, isDir;
    if (row.cid != null) {
      isDir = row.fid == null || row.fid === "" || decimal(row.fid) === "0";
      check(flag === null || flag === isDir);
      itemId = id(isDir ? row.cid : row.fid);
      parentId = id(isDir ? row.pid : row.cid, true);
    } else {
      check(flag !== null);
      isDir = flag;
      itemId = id(row.file_id ?? row.fid);
      parentId = id(row.parent_id ?? row.pid, true);
    }
    check(parentId === folderId && itemId !== parentId, "115 文件不在预期目录中");
    const hash = row.sha ?? row.sha1 ?? "";
    check(!isDir || !hash);
    const sha1 = typeof hash === "string" && /^[\da-f]{40}$/i.test(hash) ? hash.toUpperCase() : "";
    const size = isDir ? "0" : decimal(row.s ?? row.fs ?? row.file_size);
    check(size);
    return { id: itemId, parentId, name, sha1, size, isDir };
  }

  async function listPage(folderId, offset = 0, limit = 200) {
    folderId = id(folderId, true);
    offset = count(offset);
    limit = count(limit);
    check(limit >= 1 && limit <= 1150, "115 单页条数无效");
    const query = new URLSearchParams({
      aid: 1, cid: folderId, offset, limit, show_dir: 1, cur: 1,
      record_open_time: 0, natsort: 0, fc_mix: 0, o: "file_name", asc: 1, format: "json",
    });
    const data = await request(FILES + "?" + query);
    const path = pathOf(data, folderId);
    const total = count(data.count);
    if (data.offset != null) check(count(data.offset) === offset, "115 返回了其他目录页");
    const rows = data.data === null && !total ? [] : data.data;
    check(Array.isArray(rows) && rows.length <= limit && offset + rows.length <= total);
    check(rows.length || offset === total, "115 目录分页提前结束");
    const items = rows.map(row => entry(row, folderId));
    check(new Set(items.map(row => row.id)).size === items.length, "115 返回重复文件 ID");
    return { items, total, path };
  }

  async function mkdir(parentId, name) {
    parentId = id(parentId);
    check(typeof name === "string" && name.trim() && name.length <= 255 &&
      !/[<>"/\\\x00-\x1f]/.test(name) && ![".", ".."].includes(name.trim()), "新目录名称无效");
    const data = await request(FILES + "/add", { pid: parentId, cname: name });
    const created = id(data.cid ?? data.file_id ?? data.data?.cid ?? data.data?.file_id);
    check(created !== parentId && (data.pid == null || decimal(data.pid) === parentId));
    return created;
  }

  async function move(fileId, destinationId) {
    fileId = id(fileId);
    destinationId = id(destinationId);
    check(fileId !== destinationId, "不能移入自身");
    // Explicitly prevent the server's default replacement on name collisions.
    await request(FILES + "/move", {
      fid: fileId, pid: destinationId,
      conflict_policy: JSON.stringify({ [fileId]: { action: "keep_both" } }),
    });
  }

  globalThis.CleanupClient = Object.freeze({ taskPage, listPage, mkdir, move });
})();
