"""Crosscheck helper for Cowork: receipts, extraction, numbering, evidence and quote checks.

Python 3 standard library only (pdftotext or pypdf are used for PDFs when present).
Commands:
  version
  hash FILE                      sha256, git blob and OneDrive quickXorHash of a file
  receipts RUN                   compare RUN/files or RUN/originals against RUN/expected.json
  number RUN                     code: numbered copies of RUN/files, 400-line windows over 600 lines
  extract RUN                    documents: RUN/originals -> RUN/files/NAME.txt (one paragraph per line)
                                 and numbered copies, ~24,000-character windows
  evidence RUN FINDINGS.json     is each finding's quoted evidence on its cited line (+/- 2)?
  quotes RUN DRAFT SOURCE...     are the draft's quotations found in the sources?
  scan RUN                       documents: blanks, placeholders, doubled words, tracked changes
  recheck RUN                    re-extract the originals and compare with extract.json (verify)
"""
import base64, hashlib, json, os, re, subprocess, sys, unicodedata, zipfile
import xml.etree.ElementTree as ET
try:  # hardened parser for uploaded .docx XML when available; expat 2.4+ also limits entity expansion
    from defusedxml.ElementTree import fromstring as parse_xml
except ImportError:
    parse_xml = ET.fromstring

VERSION = "1.2.0"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DOC_EXT = {".docx", ".pdf", ".txt", ".md"}


def git_blob(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()  # git object id, not security


def quickxor(data):
    h, mask = 0, (1 << 160) - 1
    for i, b in enumerate(data):
        p = (i * 11) % 160
        h ^= (b << p) & mask
        if p > 152:
            h ^= b >> (160 - p)
    out = bytearray(h.to_bytes(20, "little"))
    for k, x in enumerate(len(data).to_bytes(8, "little")):
        out[12 + k] ^= x
    return base64.b64encode(bytes(out)).decode()


def check(data, want):
    want = want.strip()
    if want.startswith("sha256:"):
        return hashlib.sha256(data).hexdigest(), hashlib.sha256(data).hexdigest() == want[7:].lower()
    if want.startswith("qxh:"):
        got = quickxor(data)
        return got, got == want[4:]
    want = want[5:] if want.startswith("blob:") else want
    got = git_blob(data)
    return got, got == want.lower()


def lines_of(path):
    return open(path, "rb").read().decode("utf-8", "replace").splitlines()


def norm(s):
    s = unicodedata.normalize("NFKC", s or "").replace("*", "")
    for a, b in (("\u2018", "'"), ("\u2019", "'"), ("\u201c", '"'), ("\u201d", '"'),
                 ("\u2013", "-"), ("\u2014", "-"), ("\u00a0", " "), ("\u2026", "...")):
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip()


def write_numbered(run, rel, L, budget_chars=None):
    """Write numbered copies. Code: 400-line windows over 600 lines. Documents: character budget."""
    spans = [(1, len(L))]
    if budget_chars is None and len(L) > 600:
        spans, s = [], 1
        while True:
            e = min(s + 399, len(L)); spans.append((s, e))
            if e == len(L): break
            s = e - 29
    elif budget_chars and sum(len(x) + 8 for x in L) > budget_chars:
        spans, s = [], 1
        while s <= len(L):
            size, e = 0, s
            while e <= len(L) and (size + len(L[e - 1]) + 8 <= budget_chars or e == s):
                size += len(L[e - 1]) + 8; e += 1
            e -= 1
            if e < len(L):  # prefer to end just before a heading, within the last 12 paragraphs
                for h in range(e + 1, max(s + 4, e - 11), -1):
                    if is_heading(L[h - 1]):
                        e = h - 1; break
                while e > s and L[e].startswith("[Footnote"):  # keep a footnote with its paragraph
                    e -= 1
            spans.append((s, e))
            if e >= len(L): break
            s = max(e - 1, s + 1)  # overlap of 2 paragraphs
    if len(spans) > 1:  # fold a small last window into the one before it
        tail = sum(len(x) + 8 for x in L[spans[-1][0] - 1:spans[-1][1]])
        if budget_chars and tail < budget_chars // 4:
            spans[-2:] = [(spans[-2][0], spans[-1][1])]
    out = []
    for i, (s, e) in enumerate(spans, 1):
        tag = "" if len(spans) == 1 else ".w%d" % i
        dst = os.path.join(run, "numbered", rel + tag + ".txt")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "w", encoding="utf-8") as o:
            for k in range(s, e + 1):
                o.write("%d: %s\n" % (k, L[k - 1]))
        out.append({"file": dst, "first": s, "last": e, "of": len(L)})
        print(dst, "lines %d-%d of %d" % (s, e, len(L)))
    return out


def is_heading(s):
    s = s.strip()
    if not s or len(s) > 160 or s.startswith("[Footnote"):
        return False
    if re.match(r"^([IVXLC]+|[A-Z]|\d{1,2})[.)]\s+\S", s):
        return True
    return len(s) <= 80 and s.upper() == s and any(c.isalpha() for c in s)


def docx_paragraphs(path):
    z = zipfile.ZipFile(path)
    stats = {"tracked_insertions": 0, "tracked_deletions": 0, "comments": 0, "footnotes": 0}
    notes = {}
    if "word/footnotes.xml" in z.namelist():
        for fn in parse_xml(z.read("word/footnotes.xml")).iter(W + "footnote"):
            fid = fn.get(W + "id")
            if fn.get(W + "type") in ("separator", "continuationSeparator") or fid in ("-1", "0"):
                continue
            txt = " ".join(para_text(p, stats) for p in fn.iter(W + "p")).strip()
            notes[fid] = txt
    if "word/comments.xml" in z.namelist():
        stats["comments"] = len(list(parse_xml(z.read("word/comments.xml")).iter(W + "comment")))
    body = parse_xml(z.read("word/document.xml")).find(W + "body")
    out, order = [], {}

    def emit(p_text, refs):
        if p_text.strip():
            out.append(p_text.strip())
        for r in refs:
            if r in notes:
                n = order.setdefault(r, len(order) + 1)
                out.append("[Footnote %d] %s" % (n, notes[r]))
                stats["footnotes"] += 1

    for el in body:
        if el.tag == W + "p":
            refs = [x.get(W + "id") for x in el.iter(W + "footnoteReference")]
            emit(para_text(el, stats, order, notes), refs)
        elif el.tag == W + "tbl":
            for tr in el.iter(W + "tr"):
                cells, refs = [], []
                for tc in tr.findall(W + "tc"):
                    cells.append(" ".join(para_text(p, stats, order, notes) for p in tc.iter(W + "p")).strip())
                    refs += [x.get(W + "id") for x in tc.iter(W + "footnoteReference")]
                emit(" | ".join(c for c in cells if c), refs)
    return out, stats


def _on(rpr, tag):
    el = rpr.find(W + tag) if rpr is not None else None
    return el is not None and el.get(W + "val", "true").lower() not in ("0", "false", "none")


def para_text(p, stats, order=None, notes=None):
    """Paragraph text; bold, italic or underlined runs are wrapped in *asterisks*."""
    stats["tracked_insertions"] += len(list(p.iter(W + "ins")))
    stats["tracked_deletions"] += len(list(p.iter(W + "del")))
    pieces = []
    for r in p.iter(W + "r"):
        rpr = r.find(W + "rPr")
        emph = _on(rpr, "b") or _on(rpr, "i") or _on(rpr, "u")
        txt = []
        for node in r:
            t = node.tag
            if t == W + "t":
                txt.append(node.text or "")
            elif t == W + "tab":
                txt.append("\t")
            elif t in (W + "br", W + "cr"):
                txt.append(" ")
            elif t == W + "footnoteReference" and order is not None:
                ref = node.get(W + "id")
                if notes and ref in notes:
                    txt.append("[fn %d]" % order.setdefault(ref, len(order) + 1))
        text = "".join(txt)
        if text:
            pieces.append((text, emph and any(c.isalnum() for c in text)))
    out, run = [], []
    for text, emph in pieces + [("", False)]:
        if emph or (run and not text.strip() and text):
            run.append(text); continue
        if run:
            joined = "".join(run); core = joined.strip()
            lead = joined[:len(joined) - len(joined.lstrip())]; trail = joined[len(joined.rstrip()):]
            out.append(lead + "*" + core + "*" + trail); run = []
        out.append(text)
    return re.sub(r"[ \t]+", " ", "".join(out))


def pdf_paragraphs(path):
    pages = None
    try:
        txt = subprocess.run(["pdftotext", "-enc", "UTF-8", path, "-"], capture_output=True,
                             timeout=300).stdout.decode("utf-8", "replace")
        pages = txt.split("\f")
    except (OSError, subprocess.SubprocessError):
        try:
            from pypdf import PdfReader
            pages = [pg.extract_text() or "" for pg in PdfReader(path).pages]
        except Exception as exc:  # noqa: BLE001
            raise SystemExit("cannot read PDF %s: %s" % (path, exc))
    out = []
    for n, pg in enumerate(pages, 1):
        if not pg.strip():
            continue
        out.append("[Page %d]" % n)
        for block in re.split(r"\n\s*\n", pg):
            b = re.sub(r"\s+", " ", block).strip()
            if b:
                out.append(b)
    return out, {"pages": len([p for p in pages if p.strip()])}


def text_paragraphs(path):
    t = open(path, "rb").read().decode("utf-8-sig", "replace")
    return [re.sub(r"\s+", " ", b).strip() for b in re.split(r"\n\s*\n", t) if b.strip()], {}


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__); return 0
    cmd = argv[0]
    if cmd == "version":
        print("crosscheck cc.py", VERSION); return 0
    if cmd == "hash":
        d = open(argv[1], "rb").read()
        print(json.dumps({"sha256": hashlib.sha256(d).hexdigest(), "git_blob": git_blob(d),
                          "quickXorHash": quickxor(d), "bytes": len(d)})); return 0
    run = argv[1]
    files, originals = os.path.join(run, "files"), os.path.join(run, "originals")
    if cmd == "receipts":
        exp = json.load(open(os.path.join(run, "expected.json")))
        out, bad = {}, 0
        for p, want in sorted(exp.items()):
            f = next((x for x in (os.path.join(originals, p), os.path.join(files, p)) if os.path.isfile(x)), None)
            if not f:
                out[p] = {"status": "MISSING", "expected": want}; bad += 1; print("MISSING", p); continue
            data = open(f, "rb").read()
            got, ok = check(data, want)
            bad += not ok
            out[p] = {"status": "MATCH" if ok else "MISMATCH", "expected": want, "computed": got,
                      "bytes": len(data), "lines": len(data.decode("utf-8", "replace").splitlines())}
            print(out[p]["status"], p, got, len(data), "bytes")
        json.dump(out, open(os.path.join(run, "receipts.json"), "w"), indent=1)
        print("ALL MATCH" if not bad else "%d FILE(S) NOT VERIFIED" % bad)
        return 0 if not bad else 1
    if cmd == "number":
        for root, _, names in os.walk(files):
            for n in sorted(names):
                src = os.path.join(root, n)
                write_numbered(run, os.path.relpath(src, files), lines_of(src))
        return 0
    if cmd == "extract":
        report = {}
        for n in sorted(os.listdir(originals)):
            src = os.path.join(originals, n); ext = os.path.splitext(n)[1].lower()
            if ext == ".docx":
                paras, stats = docx_paragraphs(src)
            elif ext == ".pdf":
                paras, stats = pdf_paragraphs(src)
            elif ext in (".txt", ".md"):
                paras, stats = text_paragraphs(src)
            else:
                print("SKIPPED", n, "- unsupported type; save the Cowork reader's text as files/%s.txt and disclose it" % n)
                report[n] = {"status": "SKIPPED"}; continue
            if not paras:
                print("EMPTY", n, "- no text found (scanned image?); use the Cowork reader and disclose it")
                report[n] = {"status": "EMPTY"}; continue
            paras = [p.replace("\n", " ") for p in paras]
            os.makedirs(files, exist_ok=True)
            text = "\n".join(paras) + "\n"
            text_bytes = text.encode("utf-8")
            with open(os.path.join(files, n + ".txt"), "wb") as reviewed:
                reviewed.write(text_bytes)
            windows = write_numbered(run, n, paras, budget_chars=24000)
            if len(windows) > 1:  # a whole numbered copy for cross-section reviewers
                write_numbered(run, n + ".full", paras, budget_chars=10 ** 9)
            report[n] = dict(stats, status="OK", paragraphs=len(paras), chars=len(text),
                             text_sha256=hashlib.sha256(text_bytes).hexdigest(),
                             original_sha256=hashlib.sha256(open(src, "rb").read()).hexdigest(),
                             windows=windows)
            print("EXTRACTED", n, len(paras), "paragraphs", len(text), "chars",
                  ", ".join("%s %s" % (k, v) for k, v in stats.items() if v))
        json.dump(report, open(os.path.join(run, "extract.json"), "w"), indent=1)
        return 0
    if cmd == "recheck":
        old = json.load(open(os.path.join(run, "extract.json")))
        bad = 0
        if not old:
            print("NOT EXTRACTED: no documents in extraction record")
            bad += 1
        for n, info in sorted(old.items()):
            if info.get("status") != "OK":
                print("NOT EXTRACTED", n, info.get("status"))
                bad += 1
                continue
            src = os.path.join(originals, n); ext = os.path.splitext(n)[1].lower()
            paras = {".docx": docx_paragraphs, ".pdf": pdf_paragraphs}.get(ext, text_paragraphs)(src)[0]
            text = "\n".join(p.replace("\n", " ") for p in paras) + "\n"
            same = hashlib.sha256(text.encode("utf-8")).hexdigest() == info["text_sha256"]
            on_disk = hashlib.sha256(open(os.path.join(files, n + ".txt"), "rb").read()).hexdigest() == info["text_sha256"]
            bad += not (same and on_disk)
            print("SAME" if same and on_disk else "DIFFERENT", n, "re-extracted" if same else "re-extraction differs",
                  "/ reviewed text intact" if on_disk else "/ reviewed text changed")
        print("ALL SAME" if not bad else "%d DOCUMENT(S) DIFFER OR WERE NOT EXTRACTED" % bad)
        return 0 if not bad else 1
    if cmd == "scan":
        pats = [("blank", r"_{3,}"), ("placeholder", r"\[(?:[^\]]*\b(?:insert|add|tbd|tk|xx+|name|date|amount|cite)\b[^\]]*)\]"),
                ("placeholder", r"\b(?:TBD|TODO|XX+|\?\?\?)\b"), ("placeholder", r"\((?:[^)]*\betc\.?|insert[^)]*|signatures?[^)]*)\)"),
                ("doubled-word", r"\b(\w+)\s+\1\b"), ("tripled-letter", r"([a-hj-vyz])\1\1")]
        res = []
        for root, _, names in os.walk(files):
            for n in sorted(names):
                for i, line in enumerate(lines_of(os.path.join(root, n)), 1):
                    for kind, pat in pats:
                        if kind == "blank" and not line.strip(" _\t|"):
                            continue  # a rule line made of underscores, not a blank
                        flags = re.I if kind in ("placeholder", "blank") else 0
                        for m in re.finditer(pat, line, flags):
                            if kind == "doubled-word" and m.group(1).lower() in ("that", "had", "is"):
                                continue
                            res.append({"file": os.path.relpath(os.path.join(root, n), files), "line": i,
                                        "kind": kind, "text": m.group(0)})
                            print(kind, "%s:%d" % (n, i), repr(m.group(0)))
        info = {}
        if os.path.isfile(os.path.join(run, "extract.json")):
            for n, x in json.load(open(os.path.join(run, "extract.json"))).items():
                for k in ("tracked_insertions", "tracked_deletions", "comments"):
                    if x.get(k):
                        info.setdefault(n, {})[k] = x[k]; print(k, n, x[k])
        json.dump({"hits": res, "open_markup": info}, open(os.path.join(run, "scan.json"), "w"), indent=1)
        print(len(res), "hit(s)")
        return 0
    if cmd == "evidence":
        res = []
        for f in json.load(open(argv[2])):
            path = os.path.join(files, f.get("file", ""))
            ev = norm(f.get("evidence"))
            status, at = "UNCONFIRMED", None
            if ev and os.path.isfile(path):
                L = lines_of(path); n = int(f.get("line") or 0)
                for k in sorted(range(max(1, n - 2), min(len(L), n + 2) + 1), key=lambda k: abs(k - n)):
                    line = norm(L[k - 1])
                    if line == ev or (len(ev) >= 12 and ev in line):
                        status, at = "CONFIRMED", k; break
            res.append({"id": f.get("id"), "file": f.get("file"), "line": f.get("line"),
                        "status": status, "found_at": at})
            print(status, f.get("id"), f.get("file"), f.get("line"), "found at %s" % at if at else "")
        base = os.path.basename(argv[2])
        out = "evidence.json" if base == "findings.json" else base.replace("findings", "evidence")
        json.dump(res, open(os.path.join(run, out if out != base else "evidence-" + base), "w"), indent=1)
        return 0
    if cmd == "quotes":
        draft = lines_of(os.path.join(files, argv[2]))
        sources = {s: [norm(x).casefold() for x in lines_of(os.path.join(files, s))] for s in argv[3:]}
        joined = {s: " ".join(L) for s, L in sources.items()}
        res = []
        for i, line in enumerate(draft, 1):
            for q in re.findall(r"[\u201c\"]([^\u201c\u201d\"]{25,}?)[\u201d\"]", line):
                parts = [p.strip(" .,;:") for p in re.split(r"\.\s*\.\s*\.|\u2026|\[[^\]]*\]", norm(q).casefold())]
                parts = [p for p in parts if len(p.split()) >= 3]
                if not parts:
                    continue
                hit = None
                for s, text in joined.items():
                    pos, ok = 0, True
                    for p in parts:
                        j = text.find(p, pos)
                        if j < 0:
                            ok = False; break
                        pos = j + len(p)
                    if ok:
                        k = next((n for n, x in enumerate(sources[s], 1) if parts[0] in x), None)
                        hit = {"source": s, "line": k}; break
                res.append({"draft_line": i, "quote": q[:200], "status": "FOUND" if hit else "NOT FOUND",
                            "where": hit})
                print("FOUND" if hit else "NOT FOUND", "draft line %d:" % i, q[:90],
                      "-> %s line %s" % (hit["source"], hit["line"]) if hit else "")
        json.dump(res, open(os.path.join(run, "quotes.json"), "w"), indent=1)
        return 0
    print(__doc__); return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
