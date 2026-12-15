import type { Changes } from "../api";
import { parseDiff, type DiffFile } from "../diff";
import { Chevron, Empty } from "./ui";

function FileDiff({ file, open }: { file: DiffFile; open: boolean }) {
  return (
    <details className="diff-file" open={open}>
      <summary>
        <span className="path" title={file.path}>
          <Chevron />
          <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{file.path}</span>
          {file.isNew ? <span className="newfile-tag">New file</span> : null}
        </span>
        <span className="stat" aria-label={`${file.added} lines added, ${file.removed} removed`}>
          <span className="a">+{file.added}</span>
          <span className="r">-{file.removed}</span>
        </span>
      </summary>
      <div className="diff-body reveal">
        <table className="diff-table">
          <tbody>
            {file.lines.map((l, i) => (
              <tr key={i} className={l.kind}>
                <td className="ln">{l.oldNo ?? ""}</td>
                <td className="ln">{l.newNo ?? ""}</td>
                <td className="mk" aria-hidden="true">
                  {l.kind === "add" ? "+" : l.kind === "del" ? "-" : ""}
                </td>
                <td className="code">
                  {l.kind === "add" ? <span className="sr-only">added: </span> : null}
                  {l.kind === "del" ? <span className="sr-only">removed: </span> : null}
                  {l.text || " "}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

export function DiffView({
  diff,
  newFiles,
  collapsed = false,
  truncated = false,
}: {
  diff: string | null | undefined;
  newFiles?: string[];
  /** Start with every file closed. Without it, files start open when there are 3 or fewer. */
  collapsed?: boolean;
  /** The backend cut the diff short: say so. */
  truncated?: boolean;
}) {
  const files = parseDiff(diff);
  const known = new Set(files.map((f) => f.path));
  const extraNew = (newFiles ?? []).filter((p) => !known.has(p));
  for (const f of files) if (newFiles?.includes(f.path)) f.isNew = true;
  // new files first, as the design asks
  const ordered = [...files.filter((f) => f.isNew), ...files.filter((f) => !f.isNew)];
  const openAll = !collapsed && ordered.length <= 3;
  if (ordered.length === 0 && extraNew.length === 0) {
    return <Empty sentence="No changes recorded." next="The diff appears after Coding shows its changes." />;
  }
  return (
    <div className="diff-view">
      {extraNew.length > 0 ? (
        <div className="new-files">
          <h3>New files</h3>
          <ul>
            {extraNew.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </div>
      ) : null}
      <div className="diff-list">
        {ordered.map((f) => (
          <FileDiff key={f.path} file={f} open={openAll} />
        ))}
      </div>
      {truncated ? (
        <p className="note diff-truncated">The diff was cut short here. The full change is on the branch.</p>
      ) : null}
    </div>
  );
}

export function ChangesView({ changes }: { changes: Changes | null }) {
  if (!changes) {
    return <Empty sentence="No changes yet." next="The diff appears after Coding shows its changes." />;
  }
  return (
    <div>
      {changes.branch ? (
        <p className="meta-row" style={{ marginTop: 0, marginBottom: 12 }}>
          <span>
            Branch <code className="mono">{changes.branch}</code>
          </span>
        </p>
      ) : null}
      <DiffView diff={changes.diff} newFiles={changes.new_files} truncated={changes.truncated} />
    </div>
  );
}
