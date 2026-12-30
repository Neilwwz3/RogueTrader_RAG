# Rogue Trader Wiki 检索工具

从 Rogue Trader Wiki 抓取页面，清洗为 Markdown，按章节切块，用 Vertex AI 生成向量，再用 FAISS 检索。仓库只含脚本和依赖清单，不含凭据、网页、向量或索引。

## 从源码恢复

在仓库根目录用 PowerShell 执行。已有本地 Python 环境时也可直接使用。批处理入口使用仓库内的 `.venv`。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-roguetrader-free.txt -r requirements-vertex-embed.txt
python -m playwright install chromium
python crawl_roguetrader_free.py --limit 5
python check_roguetrader_progress.py
python clean_roguetrader_wiki.py
python chunk_for_rag.py
```

原始页面写入 `RogueTrader_Wiki_Free/`，清洗结果和索引写入 `RogueTrader_Wiki_Clean/`。记录内有生成时的绝对路径，移动数据后请重新检查。抓取仅覆盖这次发现的页面。

## 向量与检索

以下命令会向 Vertex AI 发送文本，可能产生费用。先在本机设置 `GOOGLE_CLOUD_PROJECT` 和 `GOOGLE_APPLICATION_CREDENTIALS`，后者指向仓库外的服务账号文件。也可以分别传入 `--project` 和 `--credentials`。

```powershell
python embed_vertex_wiki.py --rag-chunks RogueTrader_Wiki_Clean/rag_chunks.jsonl --output RogueTrader_Wiki_Clean/chunk_embeddings.jsonl --no-strip-boilerplate --resume --limit 5
python build_faiss_index.py
python search_faiss_vertex.py --query "Navigator" --top-k 3
```

这组命令只验证少量切块。要处理完整语料，先调整抓取规模并重新清洗和切块，再移除向量命令的 `--limit 5` 并重建索引。查询与建库须使用相同的模型和向量维度。
