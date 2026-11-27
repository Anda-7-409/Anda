# 校园知识库 RAG：Knowledge.txt → bge-m3 向量化 → Knowledge.db → 余弦检索 → general 链作答
# 首次提问自动建索引；Knowledge.txt 更新后（mtime 变化）自动重建——用户改一次它跟一次，勤勤恳恳 (๑•̀ㅂ•́)و✧
import json
import re
import sqlite3
from pathlib import Path

from AI import model_router, prompts
from Backend.config import Knowledge_DB_PATH

KB_FILE = Path(__file__).parent.parent / "Data" / "Knowledge.txt"
TOP_K = 3
SIM_THRESHOLD = 0.56   # 余弦阈值：实测真实命中0.58~0.72、无关问题0.50~0.54，取区分带下沿保召回（0.56 是拿数据喂出来的分界线，别乱动）

# 容错解析：`N问：` 或 `N：` 开头为问题行（半/全角冒号都兼容），`答：`（含 `答·：`）开头为答案行——手动维护的 txt，格式永远比想象中野 (。•́︿•̀。)
_Q_RE = re.compile(r"^(\d+)\s*问?\s*[：:]\s*(.+)$")
_A_RE = re.compile(r"^答[·\s]*[：:]\s*")


def _load_qa():
    # 每条 QA 一个 chunk：问题行后的所有行（含跨行）并入该条答案
    # 条目编号取「N问：」的 N——引用溯源的真实来源，宁可空缺也不编造
    qa_list, cur_no, cur_q, cur_a = [], None, None, []
    for line in KB_FILE.read_text("utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("知识库更新时间"):
            continue
        qm = _Q_RE.match(line)
        if qm:
            if cur_q:
                qa_list.append((cur_no, cur_q, "\n".join(cur_a)))
            cur_no, cur_q, cur_a = int(qm.group(1)), qm.group(2).strip(), []
        elif cur_q:
            cur_a.append(_A_RE.sub("", line, count=1).strip())
    if cur_q:
        qa_list.append((cur_no, cur_q, "\n".join(cur_a)))
    return qa_list


def _get_db():
    Knowledge_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(Knowledge_DB_PATH)
    conn.execute("""CREATE TABLE IF NOT EXISTS kb_chunk(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        entry_no INTEGER, content TEXT, embedding TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS kb_meta(
        key TEXT PRIMARY KEY, value TEXT)""")
    return conn


def _rebuild(conn) -> int:
    # 全量重建：先清空再插入——动静不小，祈祷此刻没别人在写库 (。•́︿•̀。)
    qa_list = _load_qa()
    if not qa_list:
        raise RuntimeError("Knowledge.txt 未解析出任何问答条目")
    vectors = model_router.embed([f"问：{q}\n答：{a}" for _, q, a in qa_list])
    # 换新表而不是 INSERT：老库没有 entry_no 列，重建即完成 schema 迁移，不用手动 ALTER
    conn.execute("DROP TABLE IF EXISTS kb_chunk")
    conn.execute("""CREATE TABLE kb_chunk(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        entry_no INTEGER, content TEXT, embedding TEXT)""")
    conn.execute("DELETE FROM kb_meta")
    for (no, q, a), vec in zip(qa_list, vectors):
        conn.execute("INSERT INTO kb_chunk(entry_no, content, embedding) VALUES(?, ?, ?)",
                     (no, f"问：{q}\n答：{a}", json.dumps(vec)))
    conn.execute("INSERT INTO kb_meta(key, value) VALUES('mtime', ?)",
                 (str(KB_FILE.stat().st_mtime),))
    # schema 标记：溯源展示需要条目号，v1 老库检测到没这个标记就自动重建迁移
    conn.execute("INSERT INTO kb_meta(key, value) VALUES('schema', 'v2')")
    conn.commit()
    return len(qa_list)


def _ensure_index(conn) -> int:
    mtime = str(KB_FILE.stat().st_mtime)
    meta = dict(conn.execute("SELECT key, value FROM kb_meta").fetchall())
    count = conn.execute("SELECT COUNT(*) FROM kb_chunk").fetchone()[0]
    # schema != v2 → 老库没条目号列，溯源要靠它，触发重建迁移
    if count == 0 or meta.get("schema") != "v2" or meta.get("mtime") != mtime:
        return _rebuild(conn)
    return count


def _cos(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(x * x for x in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


def _search(query: str, top_k=TOP_K):
    # hits 不过滤直接取 top_k：阈值把关放在工具层（只看 top1），
    # 弱相关片段放行给生成层自行甄别（如"洗衣服"召回的"洗衣间"片段分数不高但最有用）
    conn = _get_db()
    try:
        total = _ensure_index(conn)
        qvec = model_router.embed([query])[0]
        hits = []
        for no, content, emb in conn.execute(
                "SELECT entry_no, content, embedding FROM kb_chunk"):
            hits.append((_cos(qvec, json.loads(emb)), content, no))
        hits.sort(key=lambda h: -h[0])
        return {"ok": True, "data": {"total": total, "hits": hits[:top_k]}}
    except model_router.NoModelError:
        return {"ok": False, "message": "向量化模型不可用，知识库暂时答不了哦 ~"}
    except Exception as exc:
        return {"ok": False, "message": f"知识库检索失败：{exc}"}
    finally:
        conn.close()


def knowledge_tool(utterance, user_id, **_):
    # 工具契约：fn(utterance, user_id, **_) -> dict；支持系统知识库开关 + 用户个人知识库
    question = (utterance or "").strip()
    if not question:
        return {"ok": False, "message": "问题不能为空哦 ~"}

    from Backend.database import SessionLocal
    from Backend.service import user_knowledge_service

    db = SessionLocal()
    try:
        system_enabled = user_knowledge_service.get_system_enabled(db, user_id) if user_id else True
        hits = []
        system_error = None

        if system_enabled:
            got = _search(question)
            if got["ok"]:
                hits.extend([
                    {"score": s, "no": f"知识条目{no}", "content": c, "source": "system"}
                    for s, c, no in got["data"]["hits"]
                ])
            else:
                system_error = got.get("message")

        if user_id:
            hits.extend(user_knowledge_service.search(db, user_id, question))

        hits.sort(key=lambda h: -h["score"])
        hits = hits[:TOP_K]

        if not hits:
            if system_error:
                return {"ok": False, "message": system_error}
            message = ("安工大知识库已禁用，且你的个人知识库还没有相关条目～"
                       if not system_enabled else
                       "知识库里暂时没有相关内容，可以换个说法问问，或让我联网搜索哦 ~")
            return {"ok": True, "data": {"answer": message, "hits": []}}

        if hits[0]["score"] < SIM_THRESHOLD:
            return {"ok": True, "data": {
                "answer": "知识库里暂时没有相关内容，可以换个说法问问，或让我联网搜索哦 ~",
                "hits": []}}

        block = "\n\n".join(
            f"【片段{i + 1} · {h['no']}】\n{h['content']}"
            for i, h in enumerate(hits))
        try:
            msg, _ = model_router.chat("general", [
                {"role": "system", "content": prompts.P("knowledge.sys_rag")},
                {"role": "user", "content": prompts.P(
                    "knowledge.user_rag", block=block, utterance=question)},
            ])
            answer = (msg.get("content") or "").strip()
        except Exception:
            answer = block

        return {"ok": True, "data": {
            "answer": answer,
            "hits": [{"no": h["no"], "score": round(h["score"], 3),
                      "content": h["content"], "source": h.get("source", "system")}
                     for h in hits]}}
    finally:
        db.close()

def status():
    # /health 用：知识库索引状态
    if not KB_FILE.is_file():
        return {"ok": False, "chunks": 0, "reason": "Knowledge.txt 不存在"}
    if not Knowledge_DB_PATH.is_file():
        return {"ok": False, "chunks": 0, "reason": "尚未建索引（首次提问时自动构建）"}
    try:
        conn = _get_db()
        n = conn.execute("SELECT COUNT(*) FROM kb_chunk").fetchone()[0]
        conn.close()
        return {"ok": n > 0, "chunks": n}
    except Exception:
        return {"ok": False, "chunks": 0, "reason": "Knowledge.db 损坏"}
