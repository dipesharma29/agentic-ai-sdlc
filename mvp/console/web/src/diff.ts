// Unified diff parsing for the Changes tab and the PR gate.

export interface DiffLine {
  kind: "add" | "del" | "ctx" | "hunk" | "meta";
  text: string;
  oldNo: number | null;
  newNo: number | null;
}

export interface DiffFile {
  path: string;
  added: number;
  removed: number;
  isNew: boolean;
  lines: DiffLine[];
}

export function parseDiff(diff: string | null | undefined): DiffFile[] {
  if (!diff || !diff.trim()) return [];
  const files: DiffFile[] = [];
  let cur: DiffFile | null = null;
  let oldNo = 0;
  let newNo = 0;
  const start = (path: string) => {
    cur = { path, added: 0, removed: 0, isNew: false, lines: [] };
    files.push(cur);
  };
  for (const raw of diff.replace(/\r\n/g, "\n").split("\n")) {
    const git = /^diff --git a\/(.+?) b\/(.+)$/.exec(raw);
    if (git) {
      start(git[2]);
      continue;
    }
    if (raw.startsWith("--- ")) {
      if (!cur) start(raw.slice(4).replace(/^a\//, ""));
      continue;
    }
    if (raw.startsWith("+++ ")) {
      const p = raw.slice(4).replace(/^b\//, "");
      const c = cur as DiffFile | null;
      if (c && p !== "/dev/null") c.path = p;
      continue;
    }
    const f = cur as DiffFile | null;
    if (!f) continue;
    if (raw.startsWith("new file mode")) {
      f.isNew = true;
      continue;
    }
    if (/^(index |deleted file mode|old mode|new mode|similarity index|rename (from|to) |Binary files)/.test(raw)) {
      if (raw.startsWith("Binary files")) f.lines.push({ kind: "meta", text: raw, oldNo: null, newNo: null });
      continue;
    }
    const h = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(raw);
    if (h) {
      oldNo = Number(h[1]);
      newNo = Number(h[2]);
      f.lines.push({ kind: "hunk", text: raw, oldNo: null, newNo: null });
      continue;
    }
    if (raw.startsWith("+")) {
      f.added += 1;
      f.lines.push({ kind: "add", text: raw.slice(1), oldNo: null, newNo: newNo++ });
    } else if (raw.startsWith("-")) {
      f.removed += 1;
      f.lines.push({ kind: "del", text: raw.slice(1), oldNo: oldNo++, newNo: null });
    } else if (raw.startsWith("\\")) {
      f.lines.push({ kind: "meta", text: raw, oldNo: null, newNo: null });
    } else if (raw.startsWith(" ") || raw === "") {
      if (raw === "" && f.lines.length === 0) continue;
      f.lines.push({ kind: "ctx", text: raw.slice(1), oldNo: oldNo++, newNo: newNo++ });
    }
  }
  // drop a trailing empty context line produced by the final newline
  for (const file of files) {
    const last = file.lines[file.lines.length - 1];
    if (last && last.kind === "ctx" && last.text === "") file.lines.pop();
  }
  return files;
}

/** Word-level diff (LCS) for story versions. */
export function wordDiff(a: string, b: string): { kind: "same" | "add" | "del"; text: string }[] {
  const A = a.split(/(\s+)/);
  const B = b.split(/(\s+)/);
  if (A.length * B.length > 250_000) return [{ kind: "del", text: a }, { kind: "add", text: b }];
  const n = A.length;
  const m = B.length;
  const dp: number[][] = Array.from({ length: n + 1 }, () => new Array<number>(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--)
    for (let j = m - 1; j >= 0; j--) dp[i][j] = A[i] === B[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const out: { kind: "same" | "add" | "del"; text: string }[] = [];
  const push = (kind: "same" | "add" | "del", text: string) => {
    const last = out[out.length - 1];
    if (last && last.kind === kind) last.text += text;
    else out.push({ kind, text });
  };
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (A[i] === B[j]) {
      push("same", A[i]);
      i++;
      j++;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) push("del", A[i++]);
    else push("add", B[j++]);
  }
  while (i < n) push("del", A[i++]);
  while (j < m) push("add", B[j++]);
  return out;
}
