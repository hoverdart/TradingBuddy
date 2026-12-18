import { useEffect, useState, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  Newspaper,
  MessagesSquare,
  Microscope,
  Library,
  Files,
  NotebookPen,
  Activity,
  Settings,
  ArrowRight,
  ArrowUpRight,
  ChevronRight,
  Search,
  Menu,
  X,
  Play,
  Pause,
  BookOpenCheck,
  Check,
  Clock3,
} from "lucide-react";
import "./style.css";

const pages = {
  Today: [Newspaper, "digest"],
  "Ask Buddy": [MessagesSquare, "answer"],
  Research: [Microscope, "hypothesis,question,review"],
  Memory: [Library, "lead,protocol,report,proposal,verdict,attempt"],
  Sources: [Files, "fact"],
  Theses: [NotebookPen, "thesis"],
  Activity: [Activity, "job,attempt,invocation"],
  Settings: [Settings, "watch"],
} as const;
type Page = keyof typeof pages;
type Row = {
  id: number;
  kind: string;
  title: string;
  summary: string;
  status: string;
  name: string;
  available: string;
  previous?: number;
  parents: number[];
  gaps?: string[];
  url?: string;
  citations?: {
    citation_id: string;
    value: string;
    source_urls: Record<string, string>;
    available_at_utc: string;
    receipt_sha256: string;
  }[];
  [k: string]: any;
};
type Policy = {
  paused: boolean;
  network: boolean;
  minutes: number;
  calls: number;
  rounds: number;
  documents: number;
};
type Info = {
  active: boolean;
  policy: Policy;
  model: string;
  installed: boolean;
  scheduled: boolean;
  contact: boolean;
};
const time = (t: string) =>
  new Date(t).toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
const url = (s: string) => (s.startsWith("https://") ? s : undefined);
async function api(path: string, body?: unknown, method = "POST") {
  const res = await fetch(
    "/api/v1/" + path,
    body === undefined
      ? {}
      : {
          method,
          headers: { "X-Research": "1", "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  const x = await res.json();
  if (!res.ok)
    throw Error(
      typeof x.detail === "string"
        ? x.detail
        : "Check the form fields and try again.",
    );
  return x;
}
function status(s: string) {
  return <span className={"status " + s}>{s.replaceAll("_", " ")}</span>;
}
function Entry({ item, open }: { item: Row; open: (id: number) => void }) {
  return (
    <button className="entry" onClick={() => open(item.id)}>
      <span className="copy">
        <span className="meta">
          {item.kind} <span>·</span> {time(item.available)}{" "}
          {status(item.status)}
        </span>
        <strong>{item.title}</strong>
        {item.summary && <span className="excerpt">{item.summary}</span>}
      </span>
      <ChevronRight size={18} />
    </button>
  );
}
function Reader({
  id,
  close,
  open,
  back,
  follow,
  revised,
}: {
  revised: (id: number) => void;
  follow: (r: Row) => void;
  id: number;
  close: () => void;
  open: (n: number) => void;
  back?: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [data, set] = useState<{
    record: Row;
    links: Row[];
    current: boolean;
  }>();
  const [err, fail] = useState("");
  useEffect(() => {
    ref.current?.showModal();
    api("records/" + id)
      .then(set)
      .catch((e) => fail(e.message));
  }, [id]);
  const [reason, editReason] = useState("");
  const [submitting, submit] = useState(false);
  const x = data?.record;
  async function revise(action: "challenge" | "restore") {
    submit(true);
    try {
      revised(
        await api(
          "theses/" + id + "/" + action,
          action === "challenge" ? { reason } : {},
        ),
      );
    } catch (e) {
      fail((e as Error).message);
    } finally {
      submit(false);
    }
  }
  return (
    <dialog ref={ref} onCancel={close} aria-label="Research record">
      <div className="controls">
        <button onClick={back || close}>
          {back ? "Back" : "Research record"}
        </button>
        <button aria-label="Close" onClick={close}>
          <X />
        </button>
      </div>
      {err ||
        (!x ? (
          "Loading…"
        ) : (
          <>
            <div className="meta">
              {x.kind} #{x.id} {status(x.status)}
            </div>
            <h2>{x.title}</h2>
            {x.observation && (
              <div className="field">
                <b>Verified release · {x.edition}</b>
                {x.observation}
              </div>
            )}
            {x.objection && (
              <div className="field">
                <b>Open objection</b>
                {x.objection}
              </div>
            )}
            <p>{x.summary}</p>
            {["thesis", "answer", "verdict"].includes(x.kind) &&
              x.alternative && (
                <small>
                  Model interpretation · Review before relying on it
                </small>
              )}
            {data?.current &&
              x.kind === "thesis" &&
              x.status === "watching" && (
                <details>
                  <summary>Challenge this draft</summary>
                  <p>
                    Set it aside until evidence changes or you withdraw the
                    objection.
                  </p>
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      void revise("challenge");
                    }}
                  >
                    <textarea
                      required
                      minLength={3}
                      maxLength={500}
                      aria-label="Reason for challenge"
                      value={reason}
                      placeholder="Which claim needs better evidence?"
                      onChange={(e) => editReason(e.target.value)}
                    />
                    <button disabled={submitting || reason.trim().length < 3}>
                      Set aside
                    </button>
                  </form>
                </details>
              )}
            {data?.current &&
              x.kind === "thesis" &&
              x.status === "challenged" && (
                <p>
                  <button
                    disabled={submitting}
                    onClick={() => revise("restore")}
                  >
                    Withdraw objection
                  </button>
                </p>
              )}
            {x.lead &&
              ["thesis", "answer"].includes(x.kind) &&
              x.status !== "challenged" && (
                <p>
                  <button onClick={() => follow(x)}>
                    Ask a follow-up <ArrowRight size={16} />
                  </button>
                </p>
              )}
            {x.url && url(x.url) && (
              <p>
                <a href={x.url} target="_blank" rel="noreferrer">
                  Open publisher <ArrowUpRight size={15} />
                </a>
              </p>
            )}
            {Object.entries({
              alternative: "Counterargument",
              invalidate_if: "What would invalidate it",
              investigate: "Next investigation",
              horizon: "Horizon",
              reopen: "Reopen when",
              comparator: "Comparison",
              lead: "Lead",
              sha: "Source hash",
              milliseconds: "Inference time (ms)",
              request_hash: "Request hash",
              model_sha: "Model hash",
              checked: "Last checked",
              rights: "Use",
              documents: "Documents reviewed",
              calls: "Model calls",
            }).map(
              ([k, v]) =>
                x[k] != null && (
                  <div key={k} className="field">
                    <b>{v}</b>
                    {String(x[k])}
                  </div>
                ),
            )}
            {x.gaps?.length ? <p>Coverage gaps · {x.gaps.join(", ")}</p> : null}
            {x.citations?.map((e, i) => (
              <div className="field" key={i}>
                <b>
                  {e.citation_id} · {e.value}
                </b>
                {Object.entries(e.source_urls).map(([name, u]) => (
                  <a href={url(u)} target="_blank" rel="noreferrer" key={name}>
                    {name} <ArrowUpRight size={14} />
                  </a>
                ))}
                <small>
                  Available {e.available_at_utc}
                  <br />
                  {e.receipt_sha256}
                </small>
              </div>
            ))}
            <p className="muted">Journal time · {x.available}</p>
            {x.previous && (
              <button onClick={() => open(x.previous!)}>
                Earlier revision #{x.previous}
              </button>
            )}
            {!!data?.links.filter((i) => i.id !== x.previous).length && (
              <h3>Linked records</h3>
            )}
            {data?.links
              .filter((i) => i.id !== x.previous)
              .map((i) => (
                <Entry key={i.id} item={i} open={open} />
              ))}
          </>
        ))}
    </dialog>
  );
}
const filters: Partial<Record<Page, Record<string, string>>> = {
  Sources: {
    "Source fields": "fact",
    "Consistency checks": "check",
    "Discovery inbox": "source",
    Coverage: "coverage",
  },
  Research: {
    Hypotheses: "hypothesis",
    Questions: "question",
    "Review queue": "review",
  },
  Memory: {
    "All records": "lead,protocol,report,proposal,verdict,attempt",
    Leads: "lead",
    Protocols: "protocol",
    Proposals: "proposal",
    Reports: "report",
    Verdicts: "verdict",
  },
  Activity: {
    "All activity": "job,attempt,invocation",
    Cycles: "job",
    Attempts: "attempt",
    "Model calls": "invocation",
  },
};
function App() {
  const [page, go] = useState<Page>("Today"),
    [menu, toggle] = useState(false),
    [info, setInfo] = useState<Info>(),
    [items, set] = useState<Row[]>([]),
    [briefs, show] = useState<Row[]>([]),
    [coverage, checks] = useState<Row[]>([]),
    [stack, path] = useState<number[]>([]);
  const [query, search] = useState(""),
    [filter, pick] = useState(""),
    [offset, skip] = useState(0),
    [total, count] = useState(0),
    [revision, refresh] = useState(0);
  const [busy, wait] = useState(""),
    [error, fail] = useState(""),
    [text, write] = useState(""),
    [thread, reply] = useState<Row>(),
    [topic, edit] = useState(""),
    [watchType, select] = useState("private"),
    [notice, tell] = useState("");
  const open = (id: number) => path((x) => [...x, id]);
  const navigate = (p: Page, f = "") => {
    go(p);
    reply(undefined);
    pick(f);
    skip(0);
    search("");
    toggle(false);
    set([]);
    tell("");
    window.scrollTo(0, 0);
  };
  const active = filter || pages[page][1],
    policy = info?.policy;
  useEffect(() => {
    let alive = true;
    const update = () =>
      api("status")
        .then((s) => {
          if (alive) setInfo(s);
        })
        .catch(() =>
          fail("Local server unavailable. Check the research service."),
        );
    update();
    const timer = setInterval(update, 5000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [revision]);
  const prev = useRef(false);
  useEffect(() => {
    if (prev.current && !info?.active) refresh((n) => n + 1);
    prev.current = !!info?.active;
  }, [info?.active]);
  useEffect(() => {
    let alive = true;
    const timer = setTimeout(() => {
      Promise.all([
        api(
          "records?kinds=" +
            active +
            "&offset=" +
            offset +
            "&q=" +
            encodeURIComponent(query),
        ),
        api("records?kinds=thesis"),
        api("records?kinds=coverage"),
      ])
        .then(([r, t, c]) => {
          if (alive) {
            set(r.items);
            count(r.total);
            show(t.items);
            checks(c.items);
          }
        })
        .catch((e) => fail(e.message));
    }, 100);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [page, query, active, offset, revision]);
  async function act(label: string, fn: () => Promise<void>) {
    wait(label);
    fail("");
    tell("");
    try {
      await fn();
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait("");
      refresh((n) => n + 1);
    }
  }
  const update = (p: Policy) =>
    act("Saving settings", async () => {
      await api("settings", p, "PUT");
      tell("Settings saved");
    });
  const watching = briefs.filter((r) => r.status === "watching").length;
  const last = items[0],
    disabled = !!busy || !!info?.active || policy?.paused;
  const gaps = coverage.filter((r) =>
    ["disabled", "missing", "blocked"].includes(r.status),
  );
  const list = items.map((i) => <Entry key={i.id} item={i} open={open} />);
  return (
    <div className="layout">
      <aside className={menu ? "on" : ""}>
        <div className="brand">
          <BookOpenCheck size={26} /> TradingBuddy
          <button
            className="mobile"
            aria-label="Hide menu"
            onClick={() => toggle(false)}
          >
            <X />
          </button>
        </div>
        <nav>
          {(Object.keys(pages) as Page[]).map((k) => {
            const Icon = pages[k][0];
            return (
              <button
                className={k === page ? "chosen" : ""}
                key={k}
                onClick={() => navigate(k)}
              >
                <Icon size={19} />
                {k}
              </button>
            );
          })}
        </nav>
        <div className="foot">
          <b>Research only</b>
          <small>Local inference · No trading</small>
        </div>
      </aside>
      <main>
        <header>
          <button
            className="mobile"
            aria-label="Show menu"
            onClick={() => toggle(true)}
          >
            <Menu />
          </button>
          <h1>{page}</h1>
          <span className="spacer" />
          {(busy || info?.active || policy?.paused) && (
            <span role="status">
              {busy || (info?.active ? "Working…" : "Paused")}
            </span>
          )}
          {page === "Today" && (
            <button
              className="primary"
              disabled={disabled}
              onClick={() =>
                act("Reviewing evidence…", async () => {
                  await api("cycles", {});
                })
              }
            >
              <Play size={15} />
              Run research
            </button>
          )}
        </header>
        {error && (
          <p className="alert" role="alert">
            {error}
            <button onClick={() => fail("")}>Dismiss</button>
          </p>
        )}
        {notice && (
          <p role="status">
            <Check size={15} /> {notice}
          </p>
        )}
        {page === "Today" ? (
          <>
            <div className="intro">
              <div>
                <small>
                  {last
                    ? "Latest review · " + time(last.available)
                    : "No completed cycles"}
                </small>
                <h2>
                  {last
                    ? watching +
                      (watching === 1
                        ? " draft thesis under review"
                        : " draft theses under review")
                    : "Start your first research cycle"}
                </h2>
                <p>
                  {last?.summary ||
                    "Check official releases and look for relevant research."}
                </p>
                {last && (
                  <button className="link" onClick={() => open(last.id)}>
                    Review digest <ArrowRight size={16} />
                  </button>
                )}
              </div>
              <div className="schedule">
                <Clock3 size={21} />
                <b>
                  {info?.scheduled ? "Daily at 4 PM Pacific" : "Manual cycles"}
                </b>
                <small>
                  {last
                    ? last.calls +
                      " model calls · " +
                      last.documents +
                      " references screened"
                    : "Awaiting first digest"}
                </small>
              </div>
            </div>
            <div className="columns">
              <div>
                <div className="section">
                  <h3>Research notebook</h3>
                  <button
                    className="link"
                    onClick={() => navigate("Ask Buddy")}
                  >
                    Ask Buddy <ArrowRight size={16} />
                  </button>
                </div>
                {briefs.map((b) => (
                  <Entry item={b} key={b.id} open={open} />
                ))}
                <h3>Earlier reviews</h3>
                {list.slice(1, 5)}
              </div>
              <div>
                <div className="section">
                  <h3>Source health</h3>
                  <button
                    className="link"
                    onClick={() => navigate("Sources", "coverage")}
                  >
                    All
                  </button>
                </div>
                <p className="muted">
                  {gaps.length
                    ? gaps.length + " sources need attention"
                    : "No gaps reported"}
                </p>
                {[...gaps, ...coverage.filter((r) => !gaps.includes(r))]
                  .slice(0, 8)
                  .map((r) => (
                    <button
                      key={r.id}
                      className="check"
                      onClick={() => open(r.id)}
                    >
                      {r.title}
                      {status(r.status)}
                    </button>
                  ))}
              </div>
            </div>
          </>
        ) : page === "Settings" && policy ? (
          <>
            <h2>Local research</h2>
            <p>
              {info.model} · {info.installed ? "Installed" : "Unavailable"} ·
              One local inference at a time
            </p>
            <form
              className="options"
              key={JSON.stringify(policy)}
              onSubmit={(e) => {
                e.preventDefault();
                const f = new FormData(e.currentTarget);
                update({
                  ...policy,
                  network: f.has("network"),
                  calls: Number(f.get("calls")),
                  minutes: Number(f.get("minutes")),
                  rounds: Number(f.get("rounds")),
                  documents: Number(f.get("documents")),
                });
              }}
            >
              {(
                [
                  ["minutes", "Minutes", 45],
                  ["documents", "References", 20],
                  ["rounds", "Review rounds", 3],
                  ["calls", "Model calls", 30],
                ] as const
              ).map(([k, v, max]) => (
                <label key={k}>
                  {v}
                  <input
                    name={k}
                    required
                    min={1}
                    max={max}
                    type="number"
                    defaultValue={policy[k]}
                  />
                </label>
              ))}
              <label>
                <input
                  type="checkbox"
                  name="network"
                  defaultChecked={policy.network}
                />{" "}
                Check public sources
              </label>
              <button className="primary">Save limits</button>
              <button
                type="button"
                onClick={() => update({ ...policy, paused: !policy.paused })}
              >
                {policy.paused ? <Play /> : <Pause />}
                {policy.paused ? "Resume" : "Pause"} research
              </button>
            </form>
            <h3>Standing topics and issuers</h3>
            <p>
              Private topics prioritize local review. Public keywords are sent
              to academic indexes. SEC access is{" "}
              {info.contact
                ? "configured"
                : "off until a contact is configured"}
              .
            </p>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                act("Saving", async () => {
                  await api("watch", { type: watchType, text: topic });
                  edit("");
                });
              }}
            >
              <select
                aria-label="Topic type"
                value={watchType}
                onChange={(e) => select(e.target.value)}
              >
                <option value="private">Private topic</option>
                <option value="public">Public search</option>
                <option value="issuer">SEC issuer</option>
              </select>
              <input
                required
                maxLength={120}
                placeholder={watchType === "issuer" ? "Ten-digit CIK" : "Topic"}
                value={topic}
                onChange={(e) => edit(e.target.value)}
              />
              <button>Add</button>
            </form>
            {items
              .filter((w) => w.status !== "removed")
              .map((w) => (
                <div className="check" key={w.id}>
                  {w.title} · {w.status}
                  <button
                    onClick={() =>
                      act("Removing", async () => {
                        await api("watch", { type: "removed", text: w.title });
                      })
                    }
                  >
                    Remove
                  </button>
                </div>
              ))}
          </>
        ) : (
          <>
            {page === "Ask Buddy" ? (
              <>
                <p>
                  Ask about jobless claims, core CPI or bank margins. Other
                  topics return related research for review.
                </p>
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    act("Checking sources…", async () => {
                      open(
                        await api("questions", { text, reply_to: thread?.id }),
                      );
                      reply(undefined);
                      write("");
                      skip(0);
                    });
                  }}
                >
                  {thread && (
                    <div>
                      Following up on {thread.title}
                      <button type="button" onClick={() => reply(undefined)}>
                        Clear
                      </button>
                    </div>
                  )}
                  <textarea
                    aria-label="Research question"
                    required
                    minLength={3}
                    maxLength={700}
                    value={text}
                    onChange={(e) => write(e.target.value)}
                    placeholder="What do the latest jobless claims tell us?"
                  />
                  <button disabled={disabled} className="primary">
                    Ask <ArrowRight size={17} />
                  </button>
                </form>
                <h3>Previous questions</h3>
              </>
            ) : (
              <>
                <div className="tabs">
                  {Object.entries(filters[page] || {}).map(([k, v]) => (
                    <button
                      key={k}
                      className={v === active ? "chosen" : ""}
                      onClick={() => navigate(page, v)}
                    >
                      {k}
                    </button>
                  ))}
                </div>
                {page === "Theses" && (
                  <p>
                    Working interpretations. Check the linked fields, competing
                    explanations and evidence that would change each view.
                  </p>
                )}
                <div className="search">
                  <Search size={19} />
                  <input
                    aria-label="Search"
                    type="search"
                    placeholder={"Search " + page.toLowerCase()}
                    value={query}
                    onChange={(e) => {
                      search(e.target.value);
                      skip(0);
                    }}
                  />
                  <small>{total} records</small>
                </div>
              </>
            )}
            {list.length ? list : <p className="muted">No matching records.</p>}
            {total > 100 && (
              <div className="controls">
                <button
                  disabled={offset === 0}
                  onClick={() => skip(offset - 100)}
                >
                  Previous
                </button>
                {offset + 1}–{offset + items.length}
                <button
                  disabled={offset + 100 >= total}
                  onClick={() => skip(offset + 100)}
                >
                  Next
                </button>
              </div>
            )}
          </>
        )}
      </main>
      {stack.length > 0 && (
        <Reader
          key={stack.at(-1)}
          revised={(id) => {
            path([id]);
            refresh((n) => n + 1);
          }}
          id={stack.at(-1)!}
          open={open}
          follow={(r) => {
            path([]);
            navigate("Ask Buddy");
            reply(r);
            write("");
          }}
          close={() => path([])}
          back={stack.length > 1 ? () => path(stack.slice(0, -1)) : undefined}
        />
      )}
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
