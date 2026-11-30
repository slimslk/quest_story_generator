import json, os, re, sys, time
from gen_node import load_config, gen_node


def log(cfg, level, msg):
    if cfg.get("verbosity", 1) >= level:
        print(msg, flush=True)


def graph_path(cfg):
    return os.path.join(cfg["paths"]["out_dir"], "graph.json")


def save(cfg, graph):
    os.makedirs(cfg["paths"]["out_dir"], exist_ok=True)
    tmp = graph_path(cfg) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(graph, f, ensure_ascii=False, indent=2)
    os.replace(tmp, graph_path(cfg))


def clean_label(s):
    s = re.sub(r"^\s*\(?\d+[.):]?\s*", "", s)
    return s.strip(" ,.;:")


def labels_ok(page):
    labels = [clean_label(c.label) for c in page.choices][:2]
    return (len(labels) == 2
            and all(len(l.split()) >= 2 for l in labels)
            and labels[0].lower() != labels[1].lower())


def normalize_text(text):
    text = re.sub(r"</p>\s*<p>", "\n\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    paras = [re.sub(r"\s*\n\s*", " ", p).strip() for p in re.split(r"\n\s*\n", text)]
    return "\n\n".join(p for p in paras if p)


def fix_summary(summary, text):
    s = summary.strip()
    if 8 <= len(s.split()) <= 45:
        return s
    sentences = re.split(r"(?<=[.!?])\s+", text.replace("\n", " ").strip())
    return " ".join(sentences[:2])[:300]


def clean_facts(old, new, max_words=14, limit=10):
    key = lambda f: re.sub(r"\W+", " ", f.lower()).strip()
    seen = {key(f) for f in old}
    out = list(old)
    for f in new:
        k = key(f)
        if not k or len(f.split()) > max_words or k in seen:
            continue
        seen.add(k)
        out.append(f.strip())
    return out[-limit:]


def shingles(text, n=6):
    w = re.findall(r"[a-z']+", text.lower())
    return {" ".join(w[i:i + n]) for i in range(len(w) - n + 1)}


def too_similar(new, prev, limit=0.15):
    if not prev:
        return False
    a, b = shingles(new), shingles(prev)
    return bool(a) and len(a & b) / len(a) > limit


PAST = re.compile(r"\byou (tried|were|stood|felt|saw|heard|had|did|could|walked|reached|turned)\b", re.I)


def page_problems(page, node, force):
    problems = []
    if too_similar(page.text, node["prev_text"]):
        problems.append("copies previous page")
    if len(PAST.findall(page.text)) >= 2:
        problems.append("past tense")
    if not (force or page.is_ending or labels_ok(page)):
        problems.append("bad choices")
    return problems


def new_node(graph, depth, parent, via, force_end):
    nid = f"n{len(graph['nodes']) + 1:03d}"
    if parent:
        step = (f'The reader chose "{parent["via"]}". {parent["summary"]}'
                if parent["via"] else parent["summary"])
        path = parent["path"] + [step]
        facts = clean_facts(parent.get("facts", []), parent.get("new_facts", []))
    else:
        path, facts = [], []
    graph["nodes"][nid] = {
        "id": nid, "depth": depth, "status": "pending",
        "force_end": force_end, "via": via,
        "path": path, "facts": facts,
        "prev_text": parent["text"] if parent else "",
    }
    return nid


def add_children(cfg, graph, node, choices):
    """choices: [{"label": str, "end": bool}]. Every page has exactly one parent.
    A choice flagged by the model leads to an ending page (not before
    min_ending_depth), but at least one choice always continues the story.
    If the level already has enough live pages (max_width), the second
    choice becomes an ending."""
    nxt = node["depth"] + 1
    min_end = cfg["story"].get("min_ending_depth", 2)
    last_level = nxt >= graph["max_depth"]
    live_parents = sum(1 for n in graph["nodes"].values()
                       if n["depth"] == node["depth"]
                       and not n["force_end"] and not n.get("is_ending"))
    both_live = live_parents * 2 <= graph["max_width"]

    ends = [last_level or (c["end"] and nxt >= min_end) for c in choices[:2]]
    if not last_level:
        if all(ends):
            ends[0] = False
        if not both_live and not ends[0] and not ends[1]:
            ends[1] = True
    result = []
    for c, e in zip(choices[:2], ends):
        target = new_node(graph, nxt, node, c["label"], e)
        result.append({"label": c["label"], "target": target})
    return result


def make_page(cfg, graph, node):
    force = node["force_end"]
    ctx = cfg["story"]["context_pages"]
    chronicle = "\n".join(f"{i + 1}. {s}" for i, s in enumerate(node["path"][-ctx:]))
    best, best_score = None, 99
    for attempt in range(cfg["story"]["max_retries"]):
        try:
            page = gen_node(cfg, graph["premise"], chronicle, node["via"], force,
                            node["prev_text"], node.get("facts", []),
                            temp_bump=0.1 * attempt)
        except Exception as e:
            print(f"  attempt {attempt + 1}: error {e}", flush=True)
            continue
        problems = page_problems(page, node, force)
        if len(problems) < best_score:
            best, best_score = page, len(problems)
        if not problems:
            return page
        print(f"  attempt {attempt + 1}: {', '.join(problems)}, retrying", flush=True)
    if best is None:
        raise RuntimeError("model returned no valid answer")
    return best


def export_md(cfg, graph):
    lines = [f"# {graph['premise']}\n"]
    for n in graph["nodes"].values():
        if n["status"] != "done":
            continue
        lines.append(f"## Page {n['id']} (depth {n['depth']})\n")
        lines.append(n["text"] + "\n")
        if n["is_ending"]:
            lines.append("**THE END**\n")
        for c in n["choices"]:
            lines.append(f"- {c['label']} -> page {c['target']}")
        lines.append("")
    with open(os.path.join(cfg["paths"]["out_dir"], "story.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main():
    cfg = load_config()
    if os.path.exists(graph_path(cfg)):
        with open(graph_path(cfg), encoding="utf-8") as f:
            graph = json.load(f)
        log(cfg, 1, "Resuming existing graph")
    else:
        if len(sys.argv) < 2:
            sys.exit('Usage: python src/build_graph.py "story premise"')
        graph = {"premise": sys.argv[1],
                 "max_depth": cfg["story"]["max_depth"],
                 "max_width": cfg["story"]["max_width"],
                 "nodes": {}}
        new_node(graph, 0, None, "", False)
        save(cfg, graph)

    while True:
        pending = [n for n in graph["nodes"].values() if n["status"] == "pending"]
        if not pending:
            break
        node = pending[0]
        total = len(graph["nodes"])
        log(cfg, 1, f"[{total - len(pending) + 1}/{total}] {node['id']}, depth {node['depth']}")
        t = time.time()

        page = make_page(cfg, graph, node)
        text = normalize_text(page.text)
        ending = node["force_end"] or page.is_ending or not labels_ok(page)
        node.update(text=text, summary=fix_summary(page.summary, text),
                    new_facts=page.facts, is_ending=ending, choices=[], status="done")
        if not ending:
            choices = [{"label": clean_label(c.label), "end": c.leads_to_ending}
                       for c in page.choices]
            node["choices"] = add_children(cfg, graph, node, choices)
        save(cfg, graph)
        log(cfg, 2, "\n" + page.text + "\n")
        log(cfg, 1, f"  done in {time.time() - t:.0f} s")

    export_md(cfg, graph)
    log(cfg, 1, "Done: out/graph.json and out/story.md")


if __name__ == "__main__":
    main()
