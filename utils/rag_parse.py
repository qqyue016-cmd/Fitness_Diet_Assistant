import re


def parse_sources(context: str) -> list[dict]:
    """从 build_context 的产物中提取参考资料。

    与 build_context 是同一个契约的两端，修改格式时必须同处更新。
    返回：[{"idx": 1, "doc": "...", "section": "...", "source": "..."}]
    """
    out = []
    for line in context.splitlines():
        line = line.strip()
        m = re.match(r"\[(\d+)\]\s*【(.+?)】", line)
        if m:
            doc, _, section = m.group(2).partition(" > ")
            out.append({
                "idx": int(m.group(1)),
                "doc": doc.strip(),
                "section": section.strip(),
                "source": "",
            })
        elif line.startswith("来源：") and out:
            out[-1]["source"] = line[len("来源："):].strip()
    return out
