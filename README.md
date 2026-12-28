# deep-research-lane

An agentic deep-research loop you can run yourself: the model decides what to
search, the loop fetches the pages it picked, and the answer comes back with a
source on every claim.

No hosted research API. The loop is ~2000 lines of Python. The core needs the
standard library plus `curl_cffi` for the lanes that need a browser TLS
fingerprint; the MCP server additionally needs the `mcp` package. The keyless
lane and the loop itself run on the standard library alone.

## Why another one

Hosted deep-research endpoints are metered, and the good ones are expensive per
run. The interesting part is not the search API — it is the loop around it:
which query to ask next, which page to open, and how to keep the model from
filling gaps with invention. That part is small enough to own.

The design decisions that matter, in the order they bite:

**The cascade is a list of rungs, not a ladder of `try/except`.** A rung that
dies is one line, and the order reads top to bottom. A rung nobody calls is not
a backup: `lane_probe.py` exercises every rung on a schedule, because two lanes
in the original deployment answered `403` for weeks while the first rung took
every search and no counter noticed.

**Model-chosen URLs pass an SSRF gate.** The model writes `FETCH: <url>`; that
URL is attacker-influenced by definition, so private ranges, loopback, link-local
and metadata addresses are refused before a request leaves the process.

**Page text reaches the model inside a fence with a per-run random suffix.** A
page that writes `</web_data>` cannot close the fence and continue as if it were
the loop's own observation channel. Replies that look like a forged observation
are flagged.

**Truncation is labeled in both directions.** A page cut at the limit says so; a
page that fits says nothing. A marker that fires on everything is a marker
nobody reads.

**Provenance is checked, not assumed.** Every claim the model makes is matched
against what the loop actually saw. A sentence with no fetched source is
reported as unsourced instead of being believed.

## Install

```bash
git clone https://github.com/secwork-hub/deep-research-lane.git
cd deep-research-lane
python3 -m pip install curl_cffi mcp   # optional: only for the lanes/MCP server
cp config.example.json ~/.config/deep-research/config.json
$EDITOR ~/.config/deep-research/config.json
```

`curl_cffi` is needed by the tavily, parallel and exa lanes; the keyless lane and
the loop itself run on the standard library alone.

## Configure

Everything machine-specific comes from `~/.config/deep-research/config.json`
(or the file named by `DR_CONFIG`). Environment variables win over the file.

| Setting | Env | Meaning |
|---|---|---|
| `model_url` | `DR_MODEL_URL` | OpenAI-compatible chat completions endpoint |
| `model_key` | `DR_MODEL_KEY` | bearer token for that endpoint |
| `proxy` | `SEARCH_PROXY` | SOCKS/HTTP proxy for the search lanes; empty = direct |
| `credentials_db` | `CREDENTIALS_DB` | optional SQLite vault with `api_tokens(service, token, status)` |
| `keys.tavily` | `TAVILY_API_KEY` | tavily keys |
| `keys.parallel-search` | `PARALLEL_API_KEY` | parallel.ai keys |
| `keys.exa` | `EXA_API_KEY` | exa.ai keys |
| `keys.zai` | — | z.ai MCP search keys |
| `cdp` | `DR_CDP` | address of an already running browser, e.g. `http://127.0.0.1:9222`; empty = launch your own |

A lane without a key is skipped and the cascade continues. The keyless lane
(mwmbl, marginalia, wikipedia) needs nothing at all, so the loop runs with an
empty `keys` block — the material is just thinner.

## Fetch

Cheap path first: a plain HTTP request, and the browser only when the page comes
back empty, truncated or looking like a challenge. On static pages that turns a
15-second fetch into 0.2 seconds, and most pages are static.

`DR_CDP` points the browser step at one that is already running. Measured on the
same page, three runs each: **8.0 s** attached, **13.9 s** launched fresh — the
startup is what you stop paying. It is off by default and it is a trade, not a
free win: an attached browser shares cookies and fingerprint with whatever else
uses it, while a launched one starts from an empty profile. Attaching suits a
machine that keeps a browser up anyway; a failed attach falls back to launching,
so a dead endpoint costs only the probe.

## Run

```bash
python3 deep_research.py "how does HTTP/3 connection migration work?"
python3 deep_research.py "..." --max-rounds 8 --hypotheses --wayback
python3 deep_research.py --selfcheck      # offline invariants, no network
python3 lane_probe.py                     # one call per rung, writes logs/lane_probe.json
```

The answer goes to stdout, the transcript path to stderr. `--out FILE` also
writes the answer to a file.

## Use as an MCP server

```json
{
  "mcpServers": {
    "deep-research": {
      "command": "python3",
      "args": ["/path/to/deep-research-lane/mcp_server.py"],
      "env": { "DR_TIMEOUT": "900" }
    }
  }
}
```

Two tools: `deep_research(question, max_rounds, model, hypotheses,
expand_queries, wayback)` and `deep_research_health()`.

### When the core lives in WSL

The core wants a Linux box with its browser and its keys; the MCP client may be
on Windows. Set `DR_WSL_DISTRO` and the same server runs the core through
`wsl.exe` instead of locally.

Two kinds of path meet in this config, and mixing them is the usual mistake:

- `command` and `args` are **host** paths — the server process itself runs on
  Windows, so it needs a Windows Python and a Windows path to `mcp_server.py`.
- `DR_CORE` is a **guest** path — the core runs inside the distribution.

```json
{
  "mcpServers": {
    "deep-research": {
      "command": "C:/Python312/python.exe",
      "args": ["C:/tools/deep-research-lane/mcp_server.py"],
      "env": {
        "DR_WSL_DISTRO": "Ubuntu-22.04",
        "DR_WSL_USER": "you",
        "DR_CORE": "/home/you/projects/station/scripts/ops/deep_research.py",
        "DR_WSL_PYTHON": "python3"
      }
    }
  }
}
```

`DR_WSL_PYTHON` must exist in the guest's `PATH`; a full path works too. The
core runs from its own directory, so transcripts land next to it. Without
`DR_WSL_DISTRO` the server runs the core on the same machine, which is what a
Linux client wants — there `command` is just `python3` and `DR_CORE` is a local
path.

## Test

```bash
python3 tests/test_selfcheck.py
```

Two layers. The core's own `--selfcheck` is the real suite: it asserts the
cascade order, the fence escape, the truncation markers, the SSRF gate and the
provenance checks, all offline. `tests/test_selfcheck.py` runs that selfcheck
and adds ten CLI-level checks: it passes with no config file, a missing model
endpoint fails with a readable message, the cascade order is the documented one,
a retired rung stays retired, a lane without a key refuses to send an empty
credential, three hold the provenance parser to the shapes models actually
write, and two hold the time budget to its job — it caps a single page, and
without a budget a page keeps its own limit.

The CI job is two commands in a bare `python:3.12-slim` image. To run the same
job locally, in a throwaway venv with no site-packages:

```bash
python3 scripts/ci_local.py
```

That matters more than it sounds: a stray package in your working interpreter
can satisfy an import the CI image would not have, so a green local run in the
wrong environment proves nothing. Verified on Python 3.10 and 3.14, Linux and
Windows.

## Limits

Worth knowing before you point this at something that matters.

- **No cache.** Two runs that ask the same question fetch the same pages again.
  A page cache would be the first thing to add if you run this often.
- **One run at a time.** The loop is a single process with no queue and no
  shared state. Two concurrent runs are two independent processes; they will not
  corrupt each other, but they will not share work either.
- **A page that will not load costs a minute.** Static pages come back in under
  a second, but a page that needs the browser and still fails burns the whole
  per-page budget (60 seconds by default, `DR_PAGE_BUDGET`) before the round
  moves on. One such page in a run is noticeable.
- **The answer is only as good as the pages it opened.** Provenance catches
  invention, not a source that is itself wrong.
- **No streaming.** The tool returns when the run ends, so a client with a short
  timeout will cut it off. Raise the client timeout or lower `max_rounds`.

## Notes

- Comments in the source are in Russian. The code was written on a
  Russian-speaking workstation; the incident notes in the comments are the
  reason several odd-looking checks exist, and translating them would lose the
  detail that makes them useful.
- `lane_probe.py` is meant to run on a timer. A weekly run costs a few cents and
  turns "the backup lane has been dead for a month" into a failed unit.
- The loop is deliberately single-process and stateless: no queue, no database,
  no daemon. A run is a function call that happens to take minutes.

## License

MIT — see [LICENSE](LICENSE).

## Install as a package (v0.2.0+)

```bash
pip install .            # zero runtime dependencies (CLI + SSRF/provenance tools)
pip install ".[mcp]"     # adds MCP server
pip install ".[full]"    # adds curl_cffi + MCP server
```

## Standalone Tools (v0.2.0)

```bash
# Validate a URL against the SSRF gate without fetching it
deep-research-lane --check-url https://127.0.0.1/ --json

# Audit inline [n] citations against a Sources / Источники section
deep-research-lane --audit-markdown report.md --json
cat report.md | deep-research-lane --audit-markdown - --json

# Print version
deep-research-lane --version
```

The MCP server exposes 4 tools: `deep_research`, `deep_research_health`, `check_url_ssrf`, and `audit_provenance`.
