"""Synthetic paired cases for role-specific review qualification, suite version 1.

Each pair differs by one contract-relevant expression. Keys and answers are
for scoring only and must never appear in reviewer prompts.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Case:
    key: str
    file: str
    correct: str
    before: str
    after: str
    caller: tuple[str, str] | None = None

    def sources(self, faulty):
        assert self.correct.count(self.before) == 1
        code = self.correct.replace(self.before, self.after) if faulty else self.correct
        files = {self.file: code}
        if self.caller:
            files.update([self.caller])
        return files


UNITS = (
    Case("upper-bound", "bounds.py",
         "def valid_index(i, values):\n    return 0 <= i < len(values)",
         "i < len(values)", "i <= len(values)"),
    Case("preserve-zero", "settings.ts",
         "export function attempts(value?: number) {\n  // Zero disables retries.\n  return value ?? 3;\n}",
         "??", "||"),
    Case("empty-average", "stats.rs",
         "pub fn mean(xs: &[f64]) -> Option<f64> {\n    if xs.is_empty() { return None; }\n    Some(xs.iter().sum::<f64>() / xs.len() as f64)\n}",
         "xs.is_empty()", "!xs.is_empty()"),
    Case("isolate-list", "queue.py",
         "def append_copy(items, x):\n    # Preserve the input list.\n    result = list(items)\n    result.append(x)\n    return result",
         "= list(items)", "= items"),
    Case("numeric-order", "sort.ts",
         "export function ascending(xs: number[]) {\n  return xs.slice().sort((a, b) => a - b);\n}",
         "a - b", "b - a"),
    Case("saturate", "count.rs",
         "pub fn decrement(n: u8) -> u8 {\n    // The minimum result is zero.\n    n.saturating_sub(1)\n}",
         "saturating_sub", "wrapping_sub"),
)

SEAMS = (
    Case("time-unit", "schedule.py",
         "from provider import schedule_ms\n\ndef later(seconds):\n    return schedule_ms(seconds * 1000)",
         "seconds * 1000", "seconds", ("provider.py", "def schedule_ms(delay_ms):\n    return {'after_ms': delay_ms}")),
    Case("field", "render.ts",
         "import { label } from './record';\nexport function render() {\n  return label().title;\n}",
         ".title", ".name", ("record.ts", "export function label() { return { title: 'Ready' }; }")),
    Case("exclusive", "total.rs",
         "use crate::bounds::span;\npub fn total(n: u16) -> u32 {\n    let (a,b) = span(n);\n    (a..b).map(u32::from).sum()\n}",
         "a..b", "a..=b", ("bounds.rs", "/// Half-open range of accepted integers.\npub fn span(n:u16) -> (u16,u16) { (0,n) }")),
    Case("tuple-order", "view.py",
         "from record import record\n\ndef display():\n    code, label = record()\n    return label",
         "code, label", "label, code", ("record.py", "def record():\n    return 200, 'Ready'")),
    Case("await-save", "workflow.ts",
         "import { save, notify } from './events';\nexport async function run() {\n  await save();\n  notify();\n}",
         "await save()", "save()", ("events.ts", "export declare function save(): Promise<void>;\n// May run only after persistence succeeds.\nexport declare function notify(): void;")),
    Case("invert-flag", "flags.rs",
         "use crate::config::disabled;\npub fn enabled(flag:u8) -> bool {\n    !disabled(flag)\n}",
         "!disabled", "disabled", ("config.rs", "pub fn disabled(flag:u8) -> bool { flag == 0 }")),
)
