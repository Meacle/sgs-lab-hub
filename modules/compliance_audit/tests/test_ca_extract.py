"""AI 标准提炼、prompt_addon 持久化注入与一键入库单元测试（零真实网络）。"""
from __future__ import annotations

import json

import fitz
import pytest
from fastapi.testclient import TestClient

from core.llm_gateway import LLMConfigError
from modules.compliance_audit import db as ca_db
from modules.compliance_audit import public_api as ca_public_api
from modules.compliance_audit.services import batch_checker, llm_bridge, prompts, standard_extract
from modules.standard_library import public_api as sl_public_api


def _seed_docs(monkeypatch: pytest.MonkeyPatch, docs: list[dict], clauses_by_doc: dict[str, list[dict]]) -> None:
    monkeypatch.setattr(sl_public_api, "list_available_standards", lambda: list(docs))
    monkeypatch.setattr(
        sl_public_api,
        "get_standard_clauses",
        lambda doc_id, filter_compliance_only=True, include_notes=True: list(clauses_by_doc.get(doc_id, [])),
    )


def test_prompt_addon_migration_and_crud(ca_client: TestClient) -> None:
    ca_db.init_db()
    ca_db.init_db()  # 幂等可重复执行
    cols = {r["name"] for r in ca_db.query("PRAGMA table_info(check_standards)")}
    assert "prompt_addon" in cols

    r = ca_client.post(
        "/api/compliance/standards",
        json={"code": "EN X", "category": "manual", "content": "正文", "prompt_addon": "专属字高要求"},
    )
    assert r.status_code == 200
    sid = r.json()["item"]["id"]
    assert r.json()["item"]["prompt_addon"] == "专属字高要求"

    r_put = ca_client.put(
        f"/api/compliance/standards/{sid}",
        json={"code": "EN X", "category": "manual", "content": "正文2", "prompt_addon": "更新后的专属提示"},
    )
    assert r_put.status_code == 200 and r_put.json()["item"]["prompt_addon"] == "更新后的专属提示"
    r_copy = ca_client.post(f"/api/compliance/standards/{sid}/copy")
    assert r_copy.status_code == 200 and r_copy.json()["item"]["prompt_addon"] == "更新后的专属提示"


def test_long_standard_all_batches_no_truncation_and_merge(
    ca_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    clauses = []
    for i in range(1, 341):
        if i % 17 == 0:
            title = f"Instruction manual requirement section {i}"
            content = f"MANUAL_TAG_{i}: The instruction manual shall state operating limits and WARNING signal word clearly in letters of at least 3.2 mm height. " + ("Details on safe use. " * 8)
        elif i % 19 == 0:
            title = f"Product label marking warning {i}"
            content = f"LABEL_TAG_{i}: The product label marking shall carry a visible warning symbol and manufacturer address. " + ("Label durability requirements apply. " * 8)
        else:
            title = f"General mechanical performance {i}"
            content = f"GENERAL_TAG_{i}: Material thickness and tensile strength shall comply with the general specification table for clause sample {i}. " + ("General test condition text. " * 8)
        clauses.append({
            "clause_no": f"{i // 10 + 1}.{i % 10 + 1}A",
            "title": title,
            "content": content,
            "notes_text": f"实验室批注 CAL-{i}" if i % 23 == 0 else "",
        })

    _seed_docs(
        monkeypatch,
        [{"doc_id": "doc-long", "standard_code": "EN 99999:2026", "title": "超长玩具标准"}],
        {"doc-long": clauses},
    )

    calls: list[str] = []

    def fake_llm(system_prompt: str, user_prompt: str) -> str:
        calls.append(user_prompt)
        payload = {
            "manual_items": [
                {"clause_no": "5.2", "original": "Manual warning text with 3 mm letters and signal word.", "point": "警告字高≥3mm"},
            ],
            "label_items": [],
            "prompt_addon": "- 信号词统一使用大写 WARNING。\n重复要点：字高按大写高度测量。\n",
        }
        # 每个批次若包含真实说明书/标签条款，则让模型额外产出对应条目，验证全批次处理
        import re
        for m in re.finditer(r"MANUAL_TAG_(\d+)", user_prompt):
            n = m.group(1)
            payload["manual_items"].append({
                "clause_no": f"M{n}", "original": f"Original manual requirement {n} shall be included.", "point": f"说明书要点{n}",
            })
        for m in re.finditer(r"LABEL_TAG_(\d+)", user_prompt):
            n = m.group(1)
            payload["label_items"].append({
                "original_text": f"Original label requirement {n} shall be marked.", "summary": f"标签要点{n}", "clause_no": f"L{n}",
            })
        if len(calls) == 1:
            return "<think>分析中</think>\n```json\n" + json.dumps(payload, ensure_ascii=False) + "\n```"
        return json.dumps(payload, ensure_ascii=False)

    monkeypatch.setattr(standard_extract, "_call_llm", fake_llm)

    r = ca_client.post("/api/compliance/standards/extract-from-library", json={"doc_id": "doc-long", "extra": "ignored"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ok"] is True
    assert data["suggested_code"] == "EN 99999:2026"
    assert data["source_name"] == "超长玩具标准"
    assert len(calls) > 1, "长标准应被拆成多个批次处理"
    all_sent = "\n".join(calls)
    for c in clauses:
        assert f"【条款 {c['clause_no']}】" in all_sent, f"漏扫条款 {c['clause_no']}"
    assert "GENERAL_TAG_5" in all_sent and "[实验室批注] 实验室批注 CAL-23" in all_sent

    # 跨批次相同条目去重
    m52 = [x for x in data["manual_items"] if x["clause_no"] == "5.2"]
    assert len(m52) == 1
    assert len(data["manual_items"]) == 21  # 20 条手册条款 + 1 条跨批共享条款
    assert len(data["label_items"]) == 16   # 17 个 19 倍数条款中 323 同时为 17 倍数归入 manual
    for it in data["manual_items"] + data["label_items"]:
        assert set(it.keys()) == {"clause_no", "original", "point"}
    assert "WARNING" in data["prompt_addon"]
    assert "manual_items" not in data["prompt_addon"]
    assert data["warnings"] == []


def test_save_extracted_route_and_public_api(ca_client: TestClient) -> None:
    payload = {
        "code": "EN 71-1",
        "prompt_addon": "专属提示：信号词最小字高 4mm",
        "source_library_doc_id": "doc-abc",
        "source_name": "玩具安全通则",
        "manual_items": [
            {"clause_no": "7.1", "original": "Instructions shall state max load 50 kg.", "point": "标明最大载重50kg"},
            {"clause_no": "", "original": "", "point": ""},
        ],
        "label_items": [{"clause_no": "5.2", "original": "Label shall show CE mark.", "point": "标签须有CE标志"}],
    }
    r = ca_client.post("/api/compliance/standards/save-extracted", json=payload)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert {x["category"] for x in items} == {"manual", "label"}
    by_cat = {x["category"]: x for x in items}
    assert by_cat["manual"]["code"] == "EN 71-1 说明书核查清单"
    assert by_cat["label"]["code"] == "EN 71-1 标签核查清单"
    assert by_cat["manual"]["prompt_addon"] == payload["prompt_addon"]
    assert by_cat["label"]["source_library_doc_id"] == "doc-abc"
    assert "【条款 7.1】" in by_cat["manual"]["content"]
    assert "标准原文：Instructions shall state max load 50 kg." in by_cat["manual"]["content"]
    assert "【条款 补充要求】" not in by_cat["manual"]["content"]
    assert payload["prompt_addon"] not in by_cat["manual"]["content"]
    assert "AI 智能提炼自标准库" in by_cat["manual"]["note"]

    r_list = ca_client.get("/api/compliance/standards")
    codes = {x["code"] for x in r_list.json()["items"]}
    assert by_cat["manual"]["code"] in codes and by_cat["label"]["code"] in codes

    # 自定义清单名 + public_api 直接写入
    pub_res = ca_public_api.save_extracted_standards({
        "code": "ASTM F963", "manual_code": "自定义手册清单", "label_code": "自定义标签清单",
        "manual_items": [{"clause_no": "1", "original": "Manual req", "point": "要点"}],
        "label_items": [], "source_name": "上传件.pdf",
    })
    assert pub_res["ok"] is True and len(pub_res["items"]) == 1
    assert pub_res["items"][0]["code"] == "自定义手册清单"
    assert pub_res["items"][0]["source_library_doc_id"] == ""
    assert "AI 上传文件提炼（上传件.pdf）" in pub_res["items"][0]["note"]

    bad_pub = ca_public_api.save_extracted_standards({"code": "X", "manual_items": []})
    assert bad_pub["ok"] is False and bad_pub["error"]
    assert ca_client.post("/api/compliance/standards/save-extracted", json={"code": "X"}).status_code == 400


def test_prompt_addon_injected_before_json_spec(
    ca_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = ca_client.post(
        "/api/compliance/standards",
        json={
            "code": "EN-SPC-100", "category": "manual", "content": "【条款 1】\n字高要求",
            "prompt_addon": "特殊判标尺度：警示词字高须按 x-height 翻倍核算。",
        },
    )
    sid = r.json()["item"]["id"]

    # 1) 直接 build_system_prompt 兜底按 code 匹配
    sys_prompt, _ = batch_checker.build_system_prompt("manual", "EN-SPC-100", spellcheck=True)
    assert "特殊判标尺度：警示词字高须按 x-height 翻倍核算。" in sys_prompt
    assert prompts._JSON_SPEC in sys_prompt
    assert sys_prompt.index("特殊判标尺度") < sys_prompt.index(prompts._JSON_SPEC)
    assert sys_prompt.index("特殊判标尺度") < sys_prompt.index("## 四、输出格式")

    # 2) run_check_sync 按 payload standard_id 优先查询（即使 standard_name 不同）
    captured: dict[str, str] = {}

    def fake_chat(cfg, model, messages):
        captured["system"] = messages[0]["content"]
        return json.dumps({
            "summary": {"total": 1, "pass": 1, "partial": 0, "fail": 0, "na": 0, "overall_comment": "ok"},
            "items": [{"clause": "1", "requirement_cn": "r", "status": "PASS", "location": "第 1 页",
                       "manual_quote": "a", "gap_analysis": "满足", "standard_text": "s", "suggested_copy": ""}],
        }, ensure_ascii=False), ""

    monkeypatch.setattr(llm_bridge, "chat_with_reasoning", fake_chat)
    monkeypatch.setattr(
        batch_checker.parsers, "extract_pages_for_files",
        lambda refs, include_typography=True: [{"page_no": 1, "file_name": "a.txt", "text": "warning"}],
    )
    res = batch_checker.run_check_sync(
        {"standard_id": sid, "standard_ids": [sid], "standard_name": "不匹配的名称", "standard_content": "【条款 1】", "manual_text": "warning"},
        cfg={"model": "fake", "name": "fake"},
    )
    assert res["id"] > 0
    assert "特殊判标尺度" in captured["system"]
    assert prompts._JSON_SPEC in captured["system"]
    assert captured["system"].index("特殊判标尺度") < captured["system"].index(prompts._JSON_SPEC)

    # 3) 无 prompt_addon 时与原有 system prompt 完全一致
    p_old, _ = batch_checker.build_system_prompt("manual", "NO-SUCH-STANDARD-999")
    p_empty, _ = batch_checker.build_system_prompt("manual", "NO-SUCH-STANDARD-999", prompt_addons=[])
    assert p_old == p_empty and prompts.STANDARD_ADDON_HEADER not in p_old


def _make_two_page_pdf() -> bytes:
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((50, 72), "7.1 Instruction manual: The manual shall state the maximum user weight of 100 kg.", fontsize=11)
    p2 = doc.new_page()
    p2.insert_text((50, 72), "8.2 Label marking: The label shall carry the WARNING signal word with letters at least 4 mm high.", fontsize=11)
    b = doc.tobytes()
    doc.close()
    return b


def test_extract_upload_pdf_txt_and_bad_inputs(
    ca_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts_seen: list[str] = []

    def fake_llm(system_prompt: str, user_prompt: str) -> str:
        prompts_seen.append(user_prompt)
        return json.dumps({
            "manual_items": [{"clause_no": "7.1", "original": "Manual shall state maximum user weight 100 kg.", "point": "标明最大承重100kg"}],
            "label_items": [{"clause_no": "8.2", "original": "Label shall carry WARNING letters at least 4 mm high.", "point": "WARNING字高≥4mm"}],
            "prompt_addon": "字高按 WARNING 大写字母测量。",
        }, ensure_ascii=False)

    monkeypatch.setattr(standard_extract, "_call_llm", fake_llm)
    r = ca_client.post(
        "/api/compliance/standards/extract-upload",
        files={"file": ("EN_888_Test.pdf", _make_two_page_pdf(), "application/pdf")},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ok"] is True and data["suggested_code"] == "EN_888_Test"
    assert data["source_name"] == "EN_888_Test.pdf"
    assert len(data["manual_items"]) == 1 and len(data["label_items"]) == 1
    assert "字高按 WARNING" in data["prompt_addon"]
    assert "=== 第 1 页 ===" in prompts_seen[0] and "WARNING signal word" in prompts_seen[0]

    r_txt = ca_client.post(
        "/api/compliance/standards/extract-upload",
        files={"file": ("中文标准.txt", "说明书：应标注警示语。\n标签：应印制厂名。".encode("utf-8"), "text/plain")},
    )
    assert r_txt.status_code == 200 and r_txt.json()["suggested_code"] == "中文标准"
    assert "说明书：应标注警示语" in prompts_seen[-1]

    assert ca_client.post("/api/compliance/standards/extract-upload", files={"file": ("a.pdf", b"", "application/pdf")}).status_code == 400
    assert ca_client.post("/api/compliance/standards/extract-upload", files={"file": ("a.exe", b"MZ123", "application/octet-stream")}).status_code == 400

    # 空白 PDF 无文字层 -> 400 友好提示
    blank = fitz.open()
    blank.new_page()
    blank_bytes = blank.tobytes()
    blank.close()
    r_blank = ca_client.post("/api/compliance/standards/extract-upload", files={"file": ("scan.pdf", blank_bytes, "application/pdf")})
    assert r_blank.status_code == 400 and "OCR" in r_blank.json()["detail"]


def test_extract_error_handling_friendly_400(
    ca_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_docs(
        monkeypatch,
        [{"doc_id": "doc-e", "standard_code": "EN E", "title": "Err Standard"}],
        {"doc-e": [
            {"clause_no": "1.1", "title": "manual instructions", "content": "Manual shall include warning text with sufficient detail. " * 5},
            {"clause_no": "1.2", "title": "label marking", "content": "Label shall include safety symbol and address with sufficient detail. " * 5},
        ]},
    )
    r404 = ca_client.post("/api/compliance/standards/extract-from-library", json={"doc_id": "missing"})
    assert r404.status_code == 404 and r404.json()["detail"] == "标准库中未找到指定文档"

    _seed_docs(monkeypatch, [{"doc_id": "doc-empty", "standard_code": "E", "title": "Empty"}], {"doc-empty": []})
    r_empty = ca_client.post("/api/compliance/standards/extract-from-library", json={"doc_id": "doc-empty"})
    assert r_empty.status_code == 400

    _seed_docs(
        monkeypatch,
        [{"doc_id": "doc-e", "standard_code": "EN E", "title": "Err Standard"}],
        {"doc-e": [
            {"clause_no": f"{i}.1", "title": "manual instructions", "content": f"Manual warning requirement text {i}. " * 40}
            for i in range(1, 41)
        ]},
    )
    # 未启用模型配置 -> 400 且带明确提示（非 500）
    def no_cfg():
        raise LLMConfigError(llm_bridge.NO_CONFIG_MESSAGE)

    monkeypatch.setattr(llm_bridge, "get_active_config", no_cfg)
    r_cfg = ca_client.post("/api/compliance/standards/extract-from-library", json={"doc_id": "doc-e"})
    assert r_cfg.status_code == 400 and "模型配置" in r_cfg.json()["detail"]

    # 所有批次调用失败 -> 400 带原因
    monkeypatch.setattr(standard_extract, "_call_llm", lambda s, u: (_ for _ in ()).throw(RuntimeError("API 网关连接失败")))
    r_all = ca_client.post("/api/compliance/standards/extract-from-library", json={"doc_id": "doc-e"})
    assert r_all.status_code == 400 and "API 网关连接失败" in r_all.json()["detail"]

    # 部分批次失败 -> 200 + warnings
    def partial_llm(system_prompt: str, user_prompt: str) -> str:
        if "【条款 25.1】" in user_prompt:
            raise RuntimeError("单批网络超时")
        return json.dumps({"manual_items": [{"clause_no": "1.1", "original": "Manual warning.", "point": "警告"}], "label_items": [], "prompt_addon": "提示"})

    monkeypatch.setattr(standard_extract, "_call_llm", partial_llm)
    r_part = ca_client.post("/api/compliance/standards/extract-from-library", json={"doc_id": "doc-e"})
    assert r_part.status_code == 200 and len(r_part.json()["warnings"]) > 0 and r_part.json()["manual_items"]
