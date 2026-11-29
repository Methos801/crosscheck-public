# Hazard lens

Every finding carries one of these ids. They are the defects that a controlled demo
run usually does not show. Read the list once per T2 review, and give it to every reviewer.

| id | What to look for | The rehearsal that exposes it |
|---|---|---|
| `concurrency` | Shared mutable state touched from threads, async tasks, worker pools or processes without a lock or an owner. Check-then-act (TOCTOU). Re-entrant handlers. The same event or message handled twice. | Two clients or two runs at once; a burst of events. |
| `ordering-timing` | Use before init. A missing `await`. Callbacks firing before the thing they need is ready. `sleep()` as synchronization. Timers and debounce. Frame or tick order in games. Startup and shutdown order. | Cold start; a slow dependency; shutdown in the middle of work. |
| `lifecycle-resources` | Files, sockets, subprocesses, subscriptions, listeners, GPU or model memory that are never released, released twice, or not released on the error path. | Run it 50 times in a loop; watch handles and memory. |
| `references-identity` | The wrong object. A stale or dangling reference after a reload or a free. An aliased mutable default or shared list. A loop variable captured by a closure. A recursive or circular reference. Shadowing. Copy vs reference. A freed node (Godot `queue_free`). | Reload, respawn, or reopen the same thing twice. |
| `context-limits` | LLM token budgets: silent truncation, history or prompt growing without bound, output caps, a context-window problem mislabeled as an output-length problem, a JIT-loaded model with a tiny default context. | A long session; a real-size document; the model not preloaded. |
| `io-filesystem` | Partial or non-atomic writes. Windows file locks. OneDrive and other sync folders. A file watcher reacting to its own writes. Path separators, encodings, BOM, CRLF, long paths, case sensitivity. | Write while another process reads; run from a synced folder on Windows. |
| `network` | No timeout. Retries without backoff or idempotency. A proxy in the way of a local address. LAN or tailnet host not reachable from where it actually runs. Warm-up or preload not awaited. Offline behaviour. Partial or streamed reads. | Pull the network mid-request; point at the real LAN host; first request after idle. |
| `state-persistence` | Schema or version migration. A stale cache. Half-written state after a crash. Config precedence. State shared across sessions or users. | Kill it mid-save and start again; upgrade over old data. |
| `error-paths` | Swallowed or bare exceptions. Error values never checked. Retries hiding a real failure. A fallback that silently does the wrong thing. Messages that mislead. | Inject the failure and read what the user sees. |
| `bounds-scale` | Unbounded input, loops, lists or recursion. O(n²) on real-size data. Memory growth. Empty, null and zero cases. Off-by-one. | 10× the input; an empty input. |
| `contracts` | A call site that disagrees with the definition: arguments, order, types, units, return shape, `None`/`undefined`, sync vs async. A wrong assumption about an external API or file format. | Exercise the real integration, not a mock. |
| `platform-env` | Windows vs POSIX. Shell quoting. An environment variable or PATH entry missing in the real launch context (a desktop app, a service, a hook). Permissions. Locale, time zones, DST. | Launch it the way the user will. |
| `security` | Injection. Secrets in logs, output or URLs. Path traversal. Unsafe deserialization. A missing authorization check. | Feed hostile input; grep the logs for secrets. |
| `test-honesty` | Tests that cannot fail. Mocks that hide the integration under test. Assertions on the mock. A smoke test presented as verification. | Break the code on purpose; the test must fail. |

## Severity

- **blocker**: will crash, corrupt data, hang, or give wrong results in normal use.
- **major**: will fail under realistic conditions (load, timing, a second run, Windows, a
  network loss, a large input).
- **minor**: real but low impact. Never holds the gate.

Style, naming, formatting and missing comments are not findings.
