from rag.vector_store import VectorStoreService
from utils.rag_parse import parse_sources

vector = VectorStoreService()


def search(query: str) -> list[dict]:
    """调 retriever，返回 [{chunk_id, content, doc_title, section, source}]"""
    result = vector.get_retriever().invoke(query)
    result_list = []
    for hit in result:
        result_list.append({
            "chunk_id": hit.metadata["chunk_id"],
            "content": hit.page_content,
            "doc_title": hit.metadata["doc_title"],
            "section": hit.metadata["section"],
            "source": hit.metadata["source"].splitlines()[0].strip(),
        })
    return result_list


def build_context(hits: list[dict]) -> str:
    """拼成带编号的上下文"""
    context = ""
    for i, hit in enumerate(hits, 1):
        context += f"[{i}] {hit['content']}\n来源：{hit['source']}\n"
    return context


def search_nutrition_knowledge(query: str) -> str:
    """search + build_context 的对外入口，返回 str"""
    return build_context(search(query))


if __name__ == '__main__':
    hits = search("减脂期蛋白质吃多少")
    print(len(hits), len(build_context(hits)))
    print(search_nutrition_knowledge("减脂期脂肪供能比多少")[:200])
