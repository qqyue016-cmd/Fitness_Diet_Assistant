import streamlit as st

import api_client
from utils.logger_tool import logger
from utils.rag_parse import parse_sources
from utils.auth_gate import require_access

require_access()

TOOL_LABELS = {
    "search_knowledge": "📚 查询营养知识库",
    "today_report": "📊 查询今日摄入",
    "search_foods_tool": "🔍 搜索食物库",
}
MAX_HISTORY = 40

st.title("问问 AI")

if "chat_history" not in st.session_state:
    st.session_state["chat_history"] = []

plan = st.session_state.get("plan")
if plan is None:
    st.info("请先在主页生成计划")
else:
    history = st.session_state["chat_history"]

    for m in history:
        with st.chat_message(m["role"]):
            st.write(m["content"])
            if m.get("sources"):
                with st.expander(f"📖 参考资料（{len(m['sources'])} 条）"):
                    for s in m["sources"]:
                        st.markdown(f"**[{s['idx']}] {s['doc']} · {s['section']}**　\n{s['source']}")

    prompt = st.chat_input("问点什么…")
    if prompt:
        history.append({"role": "user", "content": prompt})
        st.chat_message("user").write(prompt)

        with st.chat_message("assistant"):
            box = st.empty()
            hint = st.empty()
            buf = ""
            source = []
            try:
                for ev in api_client.stream_chat(history[-MAX_HISTORY:], plan["target"],
                                                 st.session_state.get("goal_label", "")):
                    if ev["type"] == "text":
                        buf += ev["content"]
                        box.markdown(buf)
                    elif ev["type"] == "tool":
                        hint.caption(TOOL_LABELS.get(ev["name"], f"调用 {ev['name']}"))
                    elif ev["type"] == "tool_result":
                        if ev.get("name") == "search_knowledge":
                            source.append(ev["content"])
            except api_client.ApiCallError as e:
                logger.warning("chat 中断: %s", e.message)
                box.error(f"AI 服务出错了：{e.message}")
                history.pop()
            except Exception:
                logger.exception("chat_stream failed")
                box.error("AI 服务出错了，请稍后重试。")
                history.pop()
            else:
                refs = parse_sources("\n".join(source))
                if refs:
                    with st.expander(f"📖 参考资料（{len(refs)} 条）"):
                        for s in refs:
                            st.markdown(f"**[{s['idx']}] {s['doc']} · {s['section']}**　\n{s['source']}")
                if buf:
                    history.append({"role": "assistant", "content": buf, "sources": refs})
            finally:
                hint.empty()
