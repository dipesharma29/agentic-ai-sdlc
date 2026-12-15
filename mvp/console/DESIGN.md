# AI DLC Console: design system

The frontend implements this file exactly. Where SPEC.md and this file disagree on behaviour,
SPEC.md wins; on look, this file wins. Values are final unless the owner changes them.

## 1. Design read

**Scene.** Saturday demo: the console is projected in a daylit meeting room, a developer
drives it from a laptop, and a stakeholder reads the gate panel from the back of the room.
The rest of the week one engineer keeps it open beside an editor and answers gates.
That forces: a **light** theme, high contrast even for secondary text, a larger base size
than a typical dense tool, and one obvious place where "the human is needed".

**Family.** Calm developer tool: Linear, Vercel Geist, GitHub Primer, Langfuse traces.
Earned familiarity, not novelty. Restrained colour strategy: neutral greys plus ONE accent
(cobalt) on less than 10% of any screen.

**Signature (the one memorable thing).** Human gates are a different *shape* from agent
steps everywhere they appear: square nodes in the stepper, an amber-framed gate panel,
"Needs you" in tables. Agents are circles; people are squares. Everything else stays quiet.

**What the research said, and what we took:**
- Geist uses 14px as the most common body and label size, 13px for secondary text and
  13px mono for inline code, 12px only for tertiary text in dense views. We copy this.
- Primer: 14px body, 4px base step with an 8px rhythm above it, control heights 28/32/40.
  We copy the control heights.
- Radix Colors: a 12-step scale where steps 1-2 are backgrounds, 3-5 component fills,
  6-8 borders, 9-10 solid fills, 11-12 text. Our tokens follow that role split.
- Langfuse: trace as tree plus a timeline of bars with duration and cost per step, and
  optional colouring of a step by its share of total cost/latency. We show duration and
  cost per agent as plain numbers and bars, no heat colours.
- Linear uses 13px base for maximum density. We deliberately go to 14px because of the
  projector; density comes from tight line-heights and 40px rows, not from small type.

## 2. Typography

No webfont download. System stacks only (Segoe UI on the Windows demo machine).

```css
--font-sans: "Segoe UI Variable Text", "Segoe UI", -apple-system, BlinkMacSystemFont,
             system-ui, Roboto, "Helvetica Neue", Arial, sans-serif;
--font-mono: "Cascadia Mono", ui-monospace, "SF Mono", Menlo, Consolas, "Liberation Mono", monospace;
```

One sans family for everything; mono only for ids, session ids, branch names, file paths,
code, diffs, timestamps in the timeline, token counts in the timeline. Numbers in tables
stay sans with `font-variant-numeric: tabular-nums`.

| Token | px / line-height | Weight | Used for |
|---|---|---|---|
| `--text-xs` | 12 / 16 | 500 | badges, table header cells, chart axis labels, sidebar status line. Never body copy. |
| `--text-sm` | 13 / 18 | 400 | secondary meta (ids, "started 3m ago"), helper and error text under fields, timeline detail, diff lines |
| `--text-md` | 14 / 20 | 400 | **base**: table cells, nav items, buttons, inputs, tabs, timeline titles, list items |
| `--text-lg` | 16 / 24 | 400 | story text in the gate panel and Stories page (prose meant to be read aloud) |
| `--text-xl` | 20 / 28 | 600 | page title (h1) |
| `--text-2xl` | 24 / 32 | 600 | Usage page total figures only |

Section headings inside a page (h2) are `--text-md` 600 with `--text-1`, 16px of space
above. Ratio between steps is about 1.15: product UI, not a magazine.

Rules: weights 400, 500, 600 only (no 300, no 700+). Letter-spacing 0 everywhere except
h1 at -0.01em. No uppercase-tracked labels ("eyebrows") anywhere; table headers are
sentence case. Prose max width 72ch (story text, comments). `text-wrap: balance` on h1.
Use `…` not `...`, and end loading text with `…` ("Loading runs…").

Why 14px: at 1280x720 on a projector a 13px x-height is about 1.5 mm on a 2 m wide screen;
14px plus 600-weight titles is the smallest size that survives the back row. 12px is the
floor for any text, and only for short labels.

## 3. Spacing, radius, borders, elevation

**Spacing (4px base, 8px rhythm).** Use only these values:

```css
--space-0: 0; --space-0-5: 2px; --space-1: 4px; --space-2: 8px; --space-3: 12px;
--space-4: 16px; --space-5: 20px; --space-6: 24px; --space-8: 32px; --space-10: 40px;
--space-12: 48px; --space-16: 64px;
```

4px exists for icon/text gaps and badge padding. Layout gaps are multiples of 8: 8 inside a
control group, 16 between related blocks, 24 between sections of a page, 32 page padding.
Line-heights (16/18/20/24/28/32) all land on the 4px grid, so stacked text and 32/40px
controls align without fudge margins.

**Radius.** Small and consistent:
`--radius-sm: 4px` (badges, checkboxes, diff file headers), `--radius-md: 6px` (buttons,
inputs, textareas, nav items, tabs focus area), `--radius-lg: 8px` (gate panel, error
box, popovers). Nothing rounder. No pills.

**Borders over shadows.** Structure comes from 1px borders and background steps.
Shadows exist only for things that float above the page:
`--shadow-pop: 0 4px 12px rgb(24 24 27 / 0.10), 0 1px 2px rgb(24 24 27 / 0.06)` for
popovers/menus. Never a border plus a soft wide shadow on the same element. No shadows on
panels, tables, buttons or the gate panel.

**z-index scale:** `--z-sticky: 10` (sticky table header, sticky run header),
`--z-popover: 20`, `--z-toast: 30`. No other values.

## 4. Colour

Neutral grey with a faint cool cast (no cream, no warm paper). One accent: cobalt.
Every text/background pair below was computed against WCAG 2.1 (ratios in comments).

```css
:root {
  color-scheme: light;
  /* surfaces */
  --bg-page:     #FFFFFF;  /* content area */
  --bg-canvas:   #F6F6F7;  /* sidebar, table header, code blocks */
  --bg-subtle:   #EFEFF1;  /* row hover, active nav item, segmented control track */
  --bg-press:    #E6E6E9;  /* pressed ghost button */
  /* borders */
  --border-subtle:  #E4E4E8; /* row dividers, panel dividers */
  --border:         #D2D2D8; /* panel outlines, sidebar edge, table outline */
  --border-control: #8C8C96; /* inputs, textareas, checkboxes: 3.33:1 on white (non-text AA) */
  /* text */
  --text-1: #18181B;  /* primary          17.7:1 on white, 16.4:1 on canvas */
  --text-2: #4A4A54;  /* secondary         8.8:1 on white */
  --text-3: #62626C;  /* muted / meta      6.0:1 white, 5.6:1 canvas, 5.3:1 subtle */
  --text-disabled: #8C8C96; /* disabled controls only (exempt), never information */
  --text-on-solid: #FFFFFF;

  /* accent: cobalt. primary buttons, links, active tab, focus, selection, running */
  --accent:        #2747C9;  /* white on it 7.4:1; as text on white 7.4:1 */
  --accent-hover:  #1F3AA8;  /* white on it 9.4:1 */
  --accent-text:   #2747C9;
  --accent-bg:     #EEF1FD;  /* accent text on it 6.6:1 */
  --accent-border: #C5CFF7;

  /* semantic. text / bg / border / solid */
  --success-text: #17663A; --success-bg: #E9F5EC; --success-border: #B4DCC0; --success-solid: #1E7F47; /* 6.3:1 */
  --warning-text: #8A4600; --warning-bg: #FFF3DC; --warning-border: #EDC27A; --warning-solid: #B86E00; /* 6.5:1 */
  --danger-text:  #B0242C; --danger-bg:  #FDEDED; --danger-border:  #F0B8BB; --danger-solid:  #C2303A; /* 5.9:1; white on solid 5.6:1 */
  --info-text: var(--accent-text); --info-bg: var(--accent-bg); --info-border: var(--accent-border);
  --neutral-text: #4A4A54; --neutral-bg: #EFEFF1; --neutral-border: #D2D2D8;          /* 7.6:1 */

  /* human attention: rows/stepper/gate that wait for a person */
  --human-row-bg: #FFFAEE;   /* table row tint for "Needs you" rows */

  --focus-ring: #2747C9;
}
```

Usage rules:
- Accent appears on: primary button, links, active tab underline, focus ring, "Running"
  badge, active stepper node, chart bars. Nowhere else (the active nav item uses
  `--bg-subtle`, not accent). No accent backgrounds on large areas.
- Amber (`--warning-*`) means exactly one thing: **a human is needed** (waiting gates,
  "Needs you"). Test warnings that are not human-related use neutral or danger instead.
- Status is never colour alone: every badge has a word, every stepper node a label.
- Info uses the accent family; there is no fifth hue.
- No gradients anywhere. No dark mode for this release (single theme, locked).

**Focus ring.** `:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 2px; }`
on every interactive element, including table row links and tab buttons. Never remove an
outline without this replacement. Inputs: same ring, offset 1px, border stays.

## 5. Layout

- **Shell:** CSS grid `grid-template-columns: 224px 1fr`. Sidebar is fixed-height
  (`100dvh`, sticky), content scrolls.
- **Content:** `max-width: 1280px`, padding `32px` left/right, `24px` top, `48px` bottom.
  Left-aligned in the content area (not centered on wide screens).
- **Breakpoints:** `sm 640px`, `md 1024px`, `lg 1440px`.
  - `< 1024px`: sidebar becomes a 48px top bar (product name left, nav links inline,
    status line hidden behind the name's `title`). Content padding 24px.
  - `< 640px`: content padding 16px; tables drop the columns marked "optional" below;
    stepper turns into a vertical list; gate buttons stack full-width.
- Test widths: 1280x720 (projector), 1440x900 (laptop), 375 (sanity only).

## 6. Components

### Sidebar
Width 224px, `--bg-canvas`, right border `1px --border`. Padding 12px.
- Product name "AI DLC": `--text-md` 600 `--text-1`, height 40px, padding-left 8px. No logo
  mark, no icon, no tagline.
- Nav: Runs, Stories, Feedback, Usage. Each item 32px tall, radius 6, padding 0 8px,
  `--text-md` `--text-2`. Hover `--bg-subtle`. Active: `--bg-subtle`, `--text-1`, weight 500,
  `aria-current="page"`. 2px gap between items. Runs shows a count of runs waiting on a
  human, right-aligned: `--text-xs` 600, `--warning-text` on `--warning-bg`, radius 4,
  padding 0 6px. Hidden when zero.
- Status line pinned to the bottom, separated by a 1px `--border-subtle` top border,
  `--text-xs`, two lines: `ADK up` / `ADK down` (word coloured success-text / danger-text,
  prefix "ADK" in `--text-3`), then target repo name in mono `--text-3`, truncated.

### Page header
h1 (`--text-xl`), then an optional meta row (`--text-sm` `--text-3`, items separated by
16px gaps, not dots). Actions sit on the right of the h1 row. 24px below the header.
Run detail header: the task as h1 (2 lines max, `line-clamp: 2`, full text in `title`), then
meta row: status badge, run id (mono, first 8 chars, full id copyable on click), started,
duration, cost, PR link ("PR #123" as an accent link, opens in new tab with
`rel="noreferrer"`).

### New task box (Runs page, top)
Label "New task" (`--text-md` 500, above the field). Textarea, 3 rows (88px min height),
resizes vertically up to 240px. Placeholder `Describe the change, e.g. Add a contact page…`
Below: left hint `--text-sm` `--text-3` "Ctrl+Enter to start"; right primary button
"Start run" (md). While posting: button shows "Starting…" and is disabled; textarea stays
editable. Errors inline below the field in `--danger-text`.

### Data table
- Full width of content, outline `1px --border`, radius 8, overflow hidden on the wrapper
  only (no popovers inside).
- Header row: 32px, `--bg-canvas`, `--text-xs` 500 `--text-2`, sentence case, bottom border
  `--border`. Sticky (`--z-sticky`) when the table scrolls inside the page.
- Body rows: **40px** min height, cell padding 0 12px (first/last cell 16px), divider
  `1px --border-subtle` between rows only. Hover `--bg-subtle`. No zebra stripes.
- Text cells left-aligned, truncate with ellipsis (`min-width: 0`), full value in `title`.
- **Numeric cells right-aligned**, `tabular-nums`, header right-aligned too: tests, tokens,
  cost, duration. Started time left-aligned.
- Whole-row navigation: the task cell holds the real `<a>`; a CSS pseudo-element stretches
  it over the row so Ctrl+click and middle-click work. No `div onClick`.
- "Needs you" rows: background `--human-row-bg`, status badge in warning style. No side
  stripe, no icon.
- Runs columns: Status (140px) | Task (fluid) | Stage (140, optional) | Tests (80) |
  Tokens (96, optional) | Cost (est.) (96) | Started (128) | Duration (88, optional) | PR (72).
- Feedback columns: Time (128) | Review (176) | Verdict (120) | Comment (fluid, the widest) |
  Run (200) | Repo (176, optional, hidden below 1440px).
  Empty value is `-` in `--text-3`, never blank.

### Status badge
Height 22px, padding 0 8px, radius 4, `--text-xs` 500, 1px border, text + bg + border
from one semantic family. Text only: no dots, no icons.

| Status | Label | Family |
|---|---|---|
| running | Running | accent (`--accent-text/bg/border`) |
| waiting_story | Needs you: story | warning |
| waiting_design | Needs you: architecture | warning |
| waiting_pr | Needs you: PR | warning |
| pr_opened | PR opened | success |
| committed | Committed | success |
| finished | Finished | neutral |
| stopped | Stopped | neutral, text `--text-1` |
| failed | Failed | danger |

Story verdict badges use the same component: approved (success "Approved"),
approved_edited (success "Approved, edited"), sent_back (warning "Sent back"),
rejected (danger "Rejected"), pending (neutral "Pending"). A single story of a version can
also be dropped (neutral "Dropped").

### Pipeline stepper (run detail)
A single horizontal row of the 9 stages, full content width, 72px tall. Each stage is a
column: node (centred), label below (`--text-sm`, 500 if active/waiting), then a meta line
(`--text-xs` `--text-3`: duration, and `x2` when `rounds > 1`). Nodes are joined by a 1px
`--border` line; the segment before a done node is 2px `--text-1`.

- **Agent stages: circles**, 16px. **Human gates (story_gate, design_gate, pr_gate):
  squares**, 16px, radius 2, and their label reads "Story review (you)" /
  "Architecture review (you)" / "PR review (you)".
- States:
  - pending: 1px `--border-control` outline, white fill.
  - active: 2px `--accent` outline, `--accent-bg` fill; label `--text-1` 500. Under
    `prefers-reduced-motion: no-preference`, the outline may rotate a 90deg arc
    (1.2s linear infinite); otherwise static.
  - done: `--text-1` fill, white 10px check glyph.
  - waiting (gates only): `--warning-solid` fill, label `--warning-text` 600, meta line
    "Waiting for you".
  - skipped: 1px dashed `--border-control`, label `--text-3`.
  - failed: `--danger-solid` fill, white x glyph, label `--danger-text`.
- `< 1024px`: horizontal scroll with the active node scrolled into view.
  `< 640px`: vertical list, node left, label and meta right, 32px rows.
- Markup: `<ol>` with `aria-current="step"` on the active/waiting stage; each node has a
  visually hidden state word.

### Gate panel
Appears directly under the stepper, above the tabs, only when `gate` is set. It is the
most prominent thing on the page and the only amber-framed surface.
- Container: `1px --warning-border`, radius 8, white body. Header strip 44px,
  `--warning-bg`, bottom border `--warning-border`, padding 0 16px: title `--text-md` 600
  `--warning-text` "Story review: waiting for you" / "PR review: waiting for you", and on
  the right `--text-sm` `--text-2` "Your answer goes back to the team".
- Body padding 20px, max prose width 72ch:
  - Story gate: "User story" (h3 `--text-sm` 600 `--text-2`, 4px gap) then the story at
    `--text-lg` `--text-1`; "Acceptance criteria" as an `<ol>` at `--text-md`, 8px between
    items; "Out of scope" as plain text. 20px between blocks.
  - PR gate: title (`--text-lg` 600), body (`--text-md`, pre-wrap, max 12 lines then
    "Show more"), branch in mono, file list, diff collapsed by file (see Diff view).
- Comment: label "Comment" + textarea (3 rows) always visible. Helper text `--text-sm`
  `--text-3`: "Required to send back. Saved as feedback."
- Edit and approve (story gate): replaces the story block with a textarea prefilled with
  `story.text`, 10 rows, mono off (sans `--text-md`), and the button row becomes
  "Save and approve" (primary) / "Cancel" (ghost).
- Buttons (size lg, 40px), one row, 8px gap, 16px top margin:
  story: **Approve** (primary), Edit and approve (secondary), Send back (secondary),
  then right-aligned Reject (danger-ghost).
  PR: **Approve and open PR** (primary), Send back to Coding (secondary), Reject
  (danger-ghost, right).
- Send back with an empty comment: do not submit; focus the comment and show
  `--danger-text` "Write what should change before sending back."
- Reject: first click turns the button into an inline confirmation in place: text
  "Stop this run?" + "Reject and stop" (danger solid) + "Cancel" (ghost). No modal.
- After submit: all buttons disabled, the pressed one reads "Sending…", then the panel is
  replaced by a one-line `--text-sm` note until the next poll clears the gate: approve or
  edit "Answer sent. The team is continuing."; send back "Sent back. It goes back to the
  agent (or Coding) with your comment."; reject "Rejected. The run stops."
- Rounds: the amber header strip shows "Round N of M" when the gate carries `round` and
  `max_rounds`. When `can_send_back` is false the Send back action is hidden and a boxed
  note says "No revision round is left, so this cannot be sent back. Approve or reject."
  A 422 shows the server's detail as the error line. 409 from the API shows "This gate was already answered or
  changed. Refreshed." and reloads the run.

### Review gates v2 (REVIEW_GATES_SPEC.md section 3)
- **Story review:** feature summary on top, then one card per story (1px `--border`,
  radius 8, 16px padding): id (mono) and title, user story, criteria, out of scope, and a
  closed "Technical notes (for developers)" disclosure. The user story is `--text-lg`, as
  in the old panel. Plain-language warnings are a quiet
  note (`--text-3`, 2px left rule), never amber. Each card ends with a segmented
  Approve / Edit / Send back / Drop (Approve preselected), 40px tall with `--text-md`
  labels; "Add a comment" and the technical notes summary are at least 32px tall. Edit swaps
  the user story for a textarea; Send back and Drop open the card's comment (required for
  Send back). A dropped card sits on `--bg-canvas`, its whole body in `--text-3`, the user
  story struck through, with a neutral "Dropped" badge by the title. An old single-story
  gate (tool `submit_story`) shows as one card S1 without Drop, and its answer is sent as
  approve, edit, send_back or reject, which that gate takes. Locked cards sit on `--bg-canvas` with a success
  badge "Approved in an earlier round" and no controls. The side column holds the summary
  line ("3 approved, 1 sent back, 0 dropped"), an optional comment on the whole set,
  "Submit decisions" (primary) and "Reject all" (two-step, "Reject all and stop").
- **Architecture review:** neutral badge "Design changes" / "No design impact", summary at
  `--text-lg`, files changed (mono list), the docs diff in the Diff view (plain text in a
  code block when it is not a diff), then the usual comment and buttons.
- **PR review tests:** a bordered "Tests" block above the diff: counts (failed in
  `--danger-text`), "Ran after the last change" (`--text-3`) or "Code changed after the
  last test run" (`--danger-text`, not amber: no person is needed), failures as in the
  Tests tab, new test files, and a closed list of every case.

### Buttons

| Size | Height | Padding x | Text |
|---|---|---|---|
| sm | 28px | 10px | `--text-sm` 500 |
| md | 32px | 12px | `--text-md` 500 |
| lg | 40px | 16px | `--text-md` 500 |

Radius 6. Labels never wrap (`white-space: nowrap`). Verb-first, specific labels.
- primary: `--accent` bg, white text, no border; hover `--accent-hover`; active
  `translateY(1px)`.
- secondary: white bg, `1px --border` (hover `--border-control`), `--text-1`; hover bg
  `--bg-canvas`.
- danger: `--danger-solid` bg, white text; hover darken to `#A3222A`.
- danger-ghost: transparent, `--danger-text`; hover `--danger-bg`.
- ghost: transparent, `--text-2`; hover `--bg-subtle`, active `--bg-press`.
- disabled (all): `--bg-subtle` bg, `--text-disabled` text, no border change,
  `cursor: not-allowed`. Loading: label changes to "<Verb>ing…", width does not jump
  (`min-width` set to its idle width).
One primary button per view region.

### Inputs and textarea
`1px --border-control`, radius 6, white bg, `--text-md` `--text-1`, padding 8px 12px,
placeholder `--text-3`. Hover border `--text-3`. Focus: border `--accent` + focus ring.
Invalid: border `--danger-solid`, message below in `--text-sm` `--danger-text`,
`aria-invalid` and `aria-describedby`. Label always above (never placeholder-as-label),
4px gap label to field, 4px field to helper.
Selects (agent filter, gate filter): native `<select>`, same box styles, 32px tall.

### Tabs (run detail)
Underline tabs: row height 40px, bottom border `1px --border`. Tab: `--text-md`
`--text-2`, padding 0 12px, 2px transparent bottom border overlapping the row border.
Hover `--text-1`. Selected: `--text-1` 500, bottom border `--accent`. A count follows
the label in `--text-sm` `--text-3` tabular ("Tests 3"); failures turn the count
`--danger-text`. Real `role="tablist"` with arrow-key navigation; the active tab is
reflected in the URL (`?tab=timeline`). Order: Timeline, Tests, Usage, Stories, Changes.

### Timeline rows
Filter bar above: "Agent" select + "Kind" segmented control (All, Agents, Tools, Models,
Decisions, Errors), 32px tall, 12px gap.
Rows are a CSS grid: time 72px (mono `--text-sm` `--text-3`, `HH:MM:SS`) | agent 136px
(`--text-sm` `--text-2`) | kind 64px (mono `--text-xs` `--text-3`: `agent`, `tool`,
`model`, `gate`, `error`, `run`) | title fluid (`--text-md` `--text-1`, detail below in
`--text-sm` `--text-3`, 2 lines max, expandable) | duration 80px right, tabular.
Min height 36px, padding 8px 0, divider `--border-subtle`. Kind-specific styles:
`error` title in `--danger-text`; `decision` row background `--human-row-bg` and title like
"Story approved by you" / "PR sent back: <comment>". Consecutive model calls by the same
agent collapse into one row ("3 model calls, 12,431 tokens").

### Tests tab
One block per run_tests result, newest first: line 1 `--text-md` 500 "12 passed, 1 failed,
0 skipped" (failed count in `--danger-text` when > 0) + time and agent in `--text-sm`
`--text-3`. Failures listed below as mono `--text-sm` test names with the message in a
`--bg-canvas` block (pre-wrap, max 6 lines, expandable). No pass/fail bar charts.

### Diff view
Per file: a `<details>` header 36px, `--bg-canvas`, `1px --border`, radius 4 (top corners
when open), mono `--text-sm` path, right side `+12 -3` (success/danger text, tabular).
Collapsed by default when there are more than 3 files.
Body: mono 13px / 20px, `white-space: pre`, horizontal scroll inside the file block only.
The diff never widens its column (`min-width: 0` on the diff and every grid item around it),
so it never runs under the gate's answer column or past the drawer's edge.
Gutter: old/new line numbers 40px each, `--text-3`, right-aligned, not selectable.
Added line bg `--success-bg`, marker `+` in `--success-text`; removed line bg
`--danger-bg`, marker `-` in `--danger-text`; text itself stays `--text-1`. Hunk header
line `--accent-bg` / `--accent-text`. New files listed as "New file" before their diff.
Diff between story versions (nice-to-have) uses the same added/removed colours, word-level.

### Stories page
Grouped by run: run header row (task as a link `--text-md` 500, run id mono, date).
The latest version shows in full: verdict badge + "Version 3" + time, story at
`--text-lg`, criteria list, out of scope, reviewer comment in a `--bg-canvas` block with
"Comment" label. Earlier versions collapse into a `<details>` "2 earlier versions"; each
shows version, verdict badge, comment and the story at `--text-md`. 32px between runs,
separated by `1px --border-subtle`. Not cards. In a later round's version, a story
approved in an earlier round (locked) has the success badge "Approved in an earlier
round", never "Pending".

### Usage page
- Totals: one row of four figures, plain layout (no boxes): label `--text-sm` `--text-3`
  above value `--text-2xl` tabular: Runs, Prompt tokens, Output tokens, Estimated cost.
  48px between figures. Below: `--text-sm` `--text-3` "Estimated from list prices as of
  2026-12. Unpriced models count as $0."
- Then "Cost per day" (vertical bars), "By model" and "By agent" (horizontal bars, side by
  side at >= 1024px), "Top runs by cost" (table).

### Bar charts (hand-drawn SVG)
- Horizontal bars (by model/agent): row 28px; label column 160px `--text-sm` `--text-2`
  left; bar 12px tall, radius 2, fill `--accent`, starting at 0; value right of the bar in
  `--text-sm` tabular ("$0.0312, 48.2k tokens"). No background track. Sorted descending.
- Vertical bars (per day): bar width `min(24px, slot - 8px)`, radius 2 top only, fill
  `--accent`; baseline 1px `--border`; 3 horizontal gridlines at 0/50/100% in
  `--border-subtle`; y labels `--text-xs` `--text-3` left; x labels `--text-xs` dates
  ("8 Dec"). Chart height 160px.
- One colour per chart. Every chart has a `<title>`, `role="img"` + `aria-label`
  summarising it, and the same numbers available as a table (visually hidden or below).
- Zero data: draw the axis and the text "No runs in this period", never an empty box.

### Empty, loading and error states
- **Loading:** skeleton blocks in the real layout: table rows at 40px with 12px tall
  `--bg-subtle` bars, radius 4, at 60/30/40% widths; pulse opacity 1 to 0.6 over 1.2s
  only under `prefers-reduced-motion: no-preference`. Run detail: stepper of 8 pending
  nodes, then 6 timeline skeleton rows. Never a centred spinner.
  Polling refreshes never show skeletons again; data swaps in place.
- **Empty:** left-aligned, at the position the content would be, `--text-md` `--text-1`
  sentence + `--text-sm` `--text-3` next step. Runs: "No runs yet." / "Describe a task
  above and press Ctrl+Enter." Stories: "No stories yet." / "Stories appear when the team
  proposes one in a run." Feedback: "No decisions recorded yet." Usage: "No usage yet."
  No illustrations, no icons.
- **Error:** inline box: `1px --danger-border`, `--danger-bg`, radius 8, padding 12px 16px,
  title `--text-md` 500 `--danger-text` ("Could not load runs"), detail `--text-sm`
  `--text-1` (the API `detail`), and a secondary sm button "Retry". ADK down: a
  warning-family box at the top of Runs: "The dev team service is not reachable at
  <adk_url>. Runs from the audit trail are still shown." Live updates use
  `aria-live="polite"`.

## 7. Motion

Motion signals state, nothing else. Durations: 120ms colour/background on hover/press,
160ms `cubic-bezier(0.25, 1, 0.5, 1)` (ease-out-quart) for `<details>` and panel
reveals (opacity + 4px translate only). List properties explicitly; never
`transition: all`. No page-load animation, no staggered entrances, no counters that count
up. Allowed loops: the active stepper node arc and the skeleton pulse, both disabled under
`@media (prefers-reduced-motion: reduce)` (then static).

## 8. Formatting

Use `Intl.DateTimeFormat` / `Intl.NumberFormat` with the browser locale; never hand-format.
- **Dates (local time):** today `14:32`; this year `8 Dec, 14:32`; older `8 Dec 2025`.
  Timeline: `14:32:07` mono. Running rows may add "3m ago" in `--text-3`. Every date has
  the full ISO timestamp in `title`/`<time datetime>`.
- **Durations:** `< 1 s` "640 ms"; `< 60 s` "12.4 s"; `< 1 h` "2m 14s"; else "1h 03m".
  Running: live, counting from `started_at`, updated each poll.
- **Cost (USD):** below $1: 4 decimals `$0.0312`; $1 and up: 2 decimals `$1.24`;
  exactly 0 with tokens > 0 and `priced: false`: "n/a" with `title` "No price for <model>".
  Column headers say "Cost (est.)". Never show more precision than 4 decimals.
- **Tokens:** tables `12,431`; above 100,000 compact `128.4k`, above 1,000,000 `1.24M`,
  full number in `title`. Usage page totals show full grouped numbers.
- **Tests:** "12/13" in the runs table (passed/total), failed > 0 renders the number in
  `--danger-text`; null renders `-`.
- **Ids:** mono, first 8 characters, full value in `title` and copied on click (toast:
  "Copied run id", `aria-live`).
- Hyphen `-` for ranges and separators. No em-dashes or en-dashes in UI copy.

## 9. Copy

Sentence case for buttons, headings, tabs, table headers. Name things the way the user
sees them: "Story review", "PR review", "Send back", "Needs you", not "confirmation",
"adk_request_confirmation", "functionResponse". Errors say what happened and what to do.
No exclamation marks, no "Oops", no emoji.

## 10. Projector check

Before the demo, open every page at 1280x720 and look from 3 m away:
1. Smallest text is 12px and only on short labels; body and table text 14px; story text
   16px. Browser zoom 125% must not break layout (everything is in px tokens converted to
   rem from a 16px root, so zoom scales cleanly; no `maximum-scale`).
2. Every text colour is at least 5.3:1 on its background, muted text included. Projectors
   wash out light greys first; nothing informational uses `#8C8C96` or lighter.
3. Structure does not depend on hairlines: tables have a `--border` outline and
   `--bg-canvas` header; the gate panel has the amber header strip; the stepper uses filled
   shapes for done/waiting/failed, not thin outlines.
4. States are readable without colour: badges carry words, gates are squares, the
   waiting stage says "Waiting for you". Only the gate says that: on the Dashboard graph
   the agent whose gate is open reads "Paused for review", neutral.
5. The gate panel is visible without scrolling at 1280x720 on the run detail page
   (header + stepper + panel top fit in 720px: about 120 + 96 + 44 px before content).
6. Click targets for the gate are 40px tall; the presenter can hit them quickly.
7. No motion except the active node; nothing flickers on poll refresh.
8. The Dashboard team graph opens at 100% zoom or more, so its 12px text stays 12px.
   When the team does not fit at that zoom the pane scrolls (wheel or drag), centred on
   the node the run is on, and a layout that fits the pane's width is preferred. "Fit"
   still shows the whole team at once.
9. A failed answer or stream shows a plain sentence in the run header ("The dev team
   service did not accept the answer. Try again, or check the dev team service."), with
   the raw error under a closed "Details".

## 11. Do not

- No gradients, gradient text, glows, glass or blur, background patterns or grids.
- No midnight blue + orange, no purple, no dark theme for this release.
- No coloured dots before nav items, rows or badges; no "live" pulsing dots.
- No rows of identical rounded cards with icons; no hero metric tiles with boxes; no
  card nesting. Use tables, lists and plain figure rows.
- No side-stripe borders (`border-left` > 1px) as accents on rows, panels or alerts.
- No uppercase tracked eyebrows, no "01 / 02" section numbers.
- No border + wide soft shadow combinations; no radius above 8px.
- No icon library and no decorative icons. The only glyphs are the stepper check and x
  and the disclosure chevron (tiny inline SVG, `aria-hidden`).
- No modals for gate actions; confirm inline.
- No spinners in the middle of content; no blank screens while loading.
- No `outline: none` without the focus ring; no clickable `div`s; no `transition: all`.
- No em-dashes, no "Oops", no emoji, no AI filler words ("seamless", "unleash").
