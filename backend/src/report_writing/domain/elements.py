"""独立要素节点的落盘、关联解析与章节子树运行范围。"""

from __future__ import annotations

import json
import logging
import re
import uuid
from pathlib import Path
from typing import Any

from report_writing.services.corpus import Corpus
from report_writing.domain.models import ChapterRequirement, ElementNode, OutlineTree, WritingTask
from report_writing.infra.postgres import load_database_settings

_log = logging.getLogger("uvicorn.error")

_ELEMENT_SCHEMA = """
CREATE TABLE IF NOT EXISTS writing_element_node (
    task_id varchar(128) NOT NULL,
    element_id varchar(64) NOT NULL,
    name varchar(256) NOT NULL,
    kind varchar(32) NOT NULL,
    config json NOT NULL,
    result text,
    PRIMARY KEY (task_id, element_id),
    KEY writing_element_task_idx (task_id)
)
"""


def new_element_id() -> str:
    return f"el-{uuid.uuid4().hex[:10]}"


class VolatileElementsPending(RuntimeError):
    """变动要素没更新也没确认沿用：开写前拦截，由前端弹预检清单。"""

    def __init__(self, elements: list[ElementNode]):
        self.elements = list(elements)
        names = "、".join(str(node.name or node.id) for node in self.elements)
        super().__init__(f"变动要素未确认：{names}。请先修改数据或确认沿用，再开始写作")


def pending_volatile_elements(task: WritingTask) -> list[ElementNode]:
    """任务里「上次写完后没改过」的变动要素：开写前必须显式确认沿用。"""
    return [node for node in (task.element_nodes or []) if node.volatile_pending]


def stamp_volatile_elements(task: WritingTask, element_ids: list[str] | None = None) -> None:
    """把变动要素当前数据签名记为已用于本轮写作。"""
    wanted = {str(eid or "").strip() for eid in (element_ids or []) if str(eid or "").strip()}
    for node in task.element_nodes or []:
        if not node.volatile:
            continue
        if wanted and str(node.id or "").strip() not in wanted:
            continue
        node.volatile_sig_at_run = node.volatile_data_signature()


def confirm_volatile_elements(task: WritingTask, element_ids: list[str] | None = None) -> None:
    """用户确认沿用：清掉上次写作签名，再次开写就按「已确认」放行。"""
    wanted = {str(eid or "").strip() for eid in (element_ids or []) if str(eid or "").strip()}
    for node in task.element_nodes or []:
        if not node.volatile:
            continue
        if wanted and str(node.id or "").strip() not in wanted:
            continue
        node.volatile_sig_at_run = ""


def volatile_element_brief(node: ElementNode) -> dict[str, Any]:
    """预检清单给前端的字段：只要定位信息，不把整段固定正文带出去。"""
    return {
        "id": str(node.id or ""),
        "name": str(node.name or node.id or ""),
        "kind": str(node.kind or ""),
    }


def ensure_element_ids(elements: list[ElementNode]) -> list[ElementNode]:
    cleaned = []
    for item in elements:
        node = item if isinstance(item, ElementNode) else ElementNode.model_validate(item)
        if not node.id:
            node.id = new_element_id()
        cleaned.append(node)
    return cleaned


def union_element_ids(*seqs) -> list[str]:
    """保序去重合并章节/要点上的要素 id。"""
    out: list[str] = []
    seen: set[str] = set()
    for seq in seqs:
        for raw in list(seq or []):
            eid = str(raw or "").strip()
            if not eid or eid in seen:
                continue
            seen.add(eid)
            out.append(eid)
    return out


def save_elements(
    task: WritingTask,
    elements: list[ElementNode],
    *,
    replace: bool = False,
) -> WritingTask:
    """保存要素表。

    replace=False（默认）：并集。保护「文档窗逐条保存」场景 ——
    前端只带本次改动的几条时，不能把别的要素删掉。
    replace=True：**整表替换**。用户明确删除要素时用，
    否则并集逻辑会让刚删掉的要素复活（写作时又出现在资料里）。
    """
    incoming = ensure_element_ids(elements)
    existing = [
        item
        for item in list(getattr(task, "element_nodes", None) or [])
        if str(getattr(item, "id", "") or "").strip()
    ]
    if replace:
        # 整表替换：只保留 incoming，不做任何并集
        task.element_nodes = list(incoming)
        _sync_elements_table(task.id, task.element_nodes)
        return task
    # 空列表不覆盖：切会话/未 hydrate 时前端曾把整表清空
    if not incoming:
        if existing:
            return task
        task.element_nodes = []
        _sync_elements_table(task.id, task.element_nodes)
        return task
    merged: dict[str, ElementNode] = {
        str(item.id).strip(): item for item in existing if str(item.id or "").strip()
    }
    for item in incoming:
        eid = str(getattr(item, "id", "") or "").strip()
        if not eid:
            continue
        merged[eid] = item
    # 勿按「未引用」删掉库中已有要素：文档窗常逐条保存，刚配好尚未挂章的草稿也会被误删。
    # 保序：已有 → 新来
    ordered: list[ElementNode] = []
    seen: set[str] = set()
    for item in existing:
        eid = str(item.id or "").strip()
        node = merged.get(eid)
        if node is None or eid in seen:
            continue
        seen.add(eid)
        ordered.append(node)
    for item in incoming:
        eid = str(getattr(item, "id", "") or "").strip()
        node = merged.get(eid)
        if node is None or eid in seen:
            continue
        seen.add(eid)
        ordered.append(node)
    task.element_nodes = ordered
    _sync_elements_table(task.id, task.element_nodes)
    return task


def chapter_subtree_keys(tree: OutlineTree | None, root_key: str, *, include_children: bool = True) -> list[str]:
    if tree is None or not tree.chapters:
        return [root_key] if root_key else []
    if not include_children:
        return [root_key]
    children: dict[str, list[str]] = {}
    order = [item.key for item in tree.chapters]
    for item in tree.chapters:
        if item.parent:
            children.setdefault(item.parent, []).append(item.key)
    for parent, kids in children.items():
        children[parent] = sorted(kids, key=lambda key: order.index(key) if key in order else 0)
    selected: list[str] = []

    def walk(key: str) -> None:
        selected.append(key)
        for child in children.get(key, []):
            walk(child)

    if root_key and any(item.key == root_key for item in tree.chapters):
        walk(root_key)
    return selected


def sync_brief_from_outline(task: WritingTask) -> None:
    if task.brief is None or task.outline is None:
        return
    by_key = {item.key: item for item in task.outline.chapters}
    for chapter in task.brief.chapters:
        node = by_key.get(chapter.key)
        if node is None:
            continue
        chapter.sequence = node.sequence
        chapter.title = node.title
        chapter.level = node.level
        chapter.parent = node.parent
        chapter.material_files = list(node.material_files or [])
        from report_writing.domain.point_items_sync import (
            element_ids_for_chapter_node,
            elements_by_id_from_task,
        )

        by_id = elements_by_id_from_task(task)
        tid = str(getattr(task, "id", "") or "").strip()
        # 写作/同步旁路：文档关联 SSOT 时直接用 outline；否则关联表只读补缺。
        from types import SimpleNamespace

        from report_writing.infra.config_settings import document_associations_ssot

        view_chapter_ids = [
            str(x).strip() for x in list(getattr(node, "element_ids", None) or []) if str(x).strip()
        ]
        if tid and not document_associations_ssot():
            from report_writing.services.chapter_element_links import (
                fill_missing_links_onto_node,
                load_chapter_links,
            )

            ck = str(getattr(node, "key", "") or "")
            links = load_chapter_links(tid, ck)
            view_node = SimpleNamespace(
                key=ck,
                element_ids=list(view_chapter_ids),
            )
            fill_missing_links_onto_node(view_node, links)
            view_chapter_ids = [
                str(x).strip()
                for x in list(getattr(view_node, "element_ids", None) or [])
                if str(x).strip()
            ]
        brief_view = SimpleNamespace(
            key=getattr(node, "key", ""),
            element_ids=view_chapter_ids,
        )
        chapter.element_ids = element_ids_for_chapter_node(
            brief_view, elements_by_id=by_id, heal_by_label=False
        )
        # 可重复章实例：写作前注入实例范围，避免串写其它对侧/同级实体
        from report_writing.domain.outline_repeat import inject_instance_write_context

        inject_instance_write_context(node)
        # 与大纲节点一致：保存/同步 brief 时不剥离待补标记、需填报句等（写作侧按需再 sanitize）
        # 写作要求只有一份（富文本），直接进提示词，不降成纯文本
        chapter.describes = str(getattr(node, "describes", "") or "")
        chapter.reference_text = (getattr(node, "reference_text", None) or "").strip()
        chapter.structure_only = bool(getattr(node, "structure_only", False))
        # 版式跟着大纲走：单段落章必须整章一次成文，否则分块拼出来是多段。
        # 写作要求明写了「全章为单一自然段」时以它为准：版式字段可能是分析模型
        # 单独给的旧判断，与用户能看到的写作要求冲突时不能覆盖它（P210）。
        from report_writing.domain.chapter_spec import layout_from_describes

        chapter.layout = (
            layout_from_describes(chapter.describes)
            or str(getattr(node, "layout", "") or "")
            or "multi_paragraph"
        )
        # 占位章标记必须同步：写作侧靠它区分「目录节点该跳过」与「占位章要先展开」（P126）
        chapter.materials_expand = bool(getattr(node, "materials_expand", False))
        chapter.materials_expand_generated = bool(
            getattr(node, "materials_expand_generated", False)
        )
        from report_writing.domain.chapter_compose import copy_compose_fields

        copy_compose_fields(chapter, node)
        node_blocks = list(getattr(node, "content_blocks", None) or [])
        if node_blocks:
            from report_writing.domain.models import ContentBlock

            chapter.content_blocks = [
                item if isinstance(item, ContentBlock) else ContentBlock.model_validate(item)
                for item in node_blocks
            ]


def _invoke_fn_for(model):
    """把 ChatModel 包成 (system, user) -> str；不可用时返回 None。"""
    if model is None:
        return None
    try:
        from report_writing.infra.llm import model_invoke_fn

        return model_invoke_fn(model)
    except Exception:
        return None


def resolve_elements_for_chapter(
    requirement: ChapterRequirement,
    elements: list[ElementNode],
    corpus: Corpus | None,
    *,
    outline: OutlineTree | None = None,
    seen: set[str] | None = None,
    robot=None,
    project_folder_ids: list[str] | None = None,
    materials_pack_id: str = "",
    home: Path | None = None,
    task_id: str = "",
    model=None,
    extra_terms: str = "",
) -> ChapterRequirement:
    by_id = {item.id: item for item in elements if item.id}
    results = []
    from report_writing.domain.point_items_sync import element_ids_for_chapter_node

    element_ids: list[str] = []
    outline_node = None
    if outline is not None:
        outline_node = next((item for item in outline.chapters if item.key == requirement.key), None)
        if outline_node is not None:
            from report_writing.infra.config_settings import document_associations_ssot

            # 文档库 SSOT：只认大纲上显式 element_id（章级 + 要点行），禁止名称推断/brief 并入串章
            if document_associations_ssot():
                element_ids = element_ids_for_chapter_node(
                    outline_node,
                    elements_by_id=by_id,
                    infer_unlinked=False,
                    heal_by_label=False,
                )
            elif str(task_id or "").strip():
                from types import SimpleNamespace

                from report_writing.services.chapter_element_links import (
                    fill_missing_links_onto_node,
                    load_chapter_links,
                )

                tid = str(task_id).strip()
                ck = str(getattr(outline_node, "key", "") or "")
                raw_links = load_chapter_links(tid, ck)
                # 只读副本：补检索视图，禁止 prune 写库，禁止改写 outline 节点绑定
                view_node = SimpleNamespace(
                    key=ck,
                    element_ids=[
                        str(x).strip()
                        for x in list(getattr(outline_node, "element_ids", None) or [])
                        if str(x).strip()
                    ],
                )
                fill_missing_links_onto_node(view_node, raw_links)
                outline_node = view_node
                element_ids = element_ids_for_chapter_node(
                    outline_node,
                    elements_by_id=by_id,
                    infer_unlinked=False,
                    heal_by_label=False,
                )
            else:
                element_ids = element_ids_for_chapter_node(
                    outline_node,
                    elements_by_id=by_id,
                    infer_unlinked=False,
                    heal_by_label=False,
                )
        else:
            element_ids = [str(item).strip() for item in (requirement.element_ids or []) if str(item).strip()]
    else:
        element_ids = [str(item).strip() for item in (requirement.element_ids or []) if str(item).strip()]
        if not element_ids:
            element_ids = element_ids_for_chapter_node(
                requirement,
                elements_by_id=by_id,
                infer_unlinked=False,
                heal_by_label=False,
            )
    jobs: list[dict[str, Any]] = []
    seen_job: set[str] = set()
    # 检索作业只认章节要素：写作要求已合并成一份说明，不再按要点行拆分。
    for eid in element_ids:
        eid = str(eid or "").strip()
        if not eid or eid not in by_id or eid in seen_job:
            continue
        seen_job.add(eid)
        jobs.append(
            {
                "element_id": eid,
                "point_index": None,
                "point_id": "",
                "point_text": "",
                "extra_query": "",
            }
        )
    if jobs:
        element_ids = [str(job.get("element_id") or "").strip() for job in jobs]
    chapter_terms = _chapter_terms(requirement)
    # 检查退回的缺口词：槽位取片按它重新定位，才可能取到上一轮没命中的那段
    if str(extra_terms or "").strip():
        chapter_terms = f"{chapter_terms} {str(extra_terms).strip()}".strip()
    for job in jobs:
        element_id = str(job.get("element_id") or "").strip()
        node = by_id.get(element_id)
        if node is None:
            continue
        extra_query = str(job.get("extra_query") or "").strip()
        # 取文只按本章查找项定位；要素不再有自己的检索词，定位不中由取文层回退全文
        # （P321）。引用型要素也用本章查找词重取（P51）。
        resolve_extra = extra_query
        if not resolve_extra and (node.kind or "").strip() in {"file", "node_ref", "file_slot"}:
            resolve_extra = chapter_terms
        parts: list[dict[str, Any]] = []
        value = _resolve_one(
            node,
            corpus,
            fallback_files=requirement.material_files,
            elements=by_id,
            outline=outline,
            seen=seen or set(),
            robot=robot,
            project_folder_ids=project_folder_ids,
            materials_pack_id=materials_pack_id,
            home=home,
            task_id=task_id,
            model=model,
            extra_query=resolve_extra,
            collect_parts=parts,
        )
        node.result = value
        kind = (node.kind or "").strip()
        # 取值为空 = 本项目没有该资料。**直接丢弃，不进 element_results**。
        # 这样写作时不会看到一堆空壳要素，也不必靠正则清洗资料。
        # 例外：file_slot 即使空也要保留，用于报告「缺槽位」。
        if kind != "file_slot" and not str(value or "").strip():
            _log.info(
                "要素取值为空，已跳过 chapter=%s element=%s kind=%s",
                str(getattr(requirement, "key", "") or ""),
                element_id,
                kind,
            )
            continue
        query = str(resolve_extra or "").strip()
        display_name = str(node.name or "").strip() or element_id
        ptext = str(job.get("point_text") or "").strip()
        if ptext:
            display_name = f"{display_name} · 要点{(job.get('point_index') or 0) + 1}"
        row: dict[str, Any] = {
            "id": node.id,
            "name": display_name,
            "kind": kind,
            "query": query,
            "ref_key": node.ref_key,
            "value": value,
            # 来源文件 key：收集阶段据此取回解析时建好的全文池（空串=不确定，按内容重建）
            "source_file": _element_source_file(node, materials_pack_id, by_id),
            # 逐槽位正文与来源 key：多槽位时按文件各自进池，不再拼成一份（P144）。
            # 空清单=不是多槽位取值，收集层走原有单源逻辑。
            "source_parts": parts if len(parts) > 1 else [],
            "write_pack_max_chars": int(getattr(node, "write_pack_max_chars", 0) or 0),
            "point_id": str(job.get("point_id") or "").strip(),
            "point_index": job.get("point_index"),
            "point_text": ptext,
        }
        if kind == "file_slot":
            gaps = file_slot_missing_nos(
                node, materials_pack_id=materials_pack_id, home=home
            )
            if gaps:
                row["slot_missing"] = gaps
                row["slot_skip_search"] = True
        results.append(row)
        if kind == "file_slot" and str(value or "").strip():
            _log.info(
                "写作要素取值 chapter=%s element=%s point=%s kind=%s value_chars=%d",
                str(getattr(requirement, "key", "") or ""),
                element_id,
                str(job.get("point_id") or ""),
                kind,
                len(str(value)),
            )
    requirement.element_ids = element_ids
    requirement.element_results = results
    return requirement


def effective_element_folder_ids(
    node: ElementNode,
    *,
    project_folder_ids: list[str] | None = None,
    robot=None,
) -> list[str] | None:
    """按 knowledge_scope 合并要素通用库与任务项目资料根。"""
    from report_writing.services.robots import resolve_knowledge_folders

    return resolve_knowledge_folders(
        list(getattr(node, "knowledge_folder_ids", None) or []),
        robot,
        project_folder_ids=project_folder_ids,
        knowledge_scope=str(getattr(node, "knowledge_scope", None) or "both"),
    )


def strip_project_scoped_folders_on_clone(task: WritingTask) -> WritingTask:
    """开写 clone：项目向要素清空文件夹钉选，改由 writing.project_folder_ids 提供。"""
    nodes = list(task.element_nodes or [])
    changed = False
    for node in nodes:
        scope = str(getattr(node, "knowledge_scope", None) or "both").strip().lower()
        if scope == "project" and list(getattr(node, "knowledge_folder_ids", None) or []):
            node.knowledge_folder_ids = []
            changed = True
        # both/shared：保留要素上的通用库文件夹
    if changed:
        task.element_nodes = nodes
    # 蓝本不应自带项目根；clone 后由用户/开写流程写入
    if list(getattr(task, "project_folder_ids", None) or []):
        # 若蓝本误存了项目根，清空以免串到新项目（调用方可再 set）
        task.project_folder_ids = []
        task.project_folder_label = ""
        changed = True
    return task


def _chapter_terms(requirement: ChapterRequirement) -> str:
    """本章检索词：只取本章查找项名称。

    要素不再带检索词字段，取文一律按本章查找项定位，定位不中再读全文；
    只取短词，不塞整段写作要求：池子打分是 `token in 原文`，整句永远命中不了。
    """
    terms: list[str] = []
    for item in list(getattr(requirement, "extracts", None) or []):
        name = str(getattr(item, "name", "") or "").strip()
        if name and name not in terms:
            terms.append(name)
    return " ".join(terms).strip()


def _slot_no(slot: Any) -> int:
    """槽位号；缺失或非法返回 0，调用方据此跳过该槽并报警。

    旧实现缺省回落 1：要素没配槽位时会静默读资料包 1 号槽，等于换成了另一份
    文件，是「本章要素读到别人的资料」的主要来源。
    """
    raw = slot.get("no") if isinstance(slot, dict) else getattr(slot, "no", None)
    try:
        no = int(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0
    return no if no >= 1 else 0


def file_slot_missing_nos(
    node: ElementNode,
    *,
    materials_pack_id: str = "",
    home: Path | None = None,
) -> list[int]:
    """要素引用的槽位号在资料包中找不到文件时返回这些编号（不对齐 / 未上传）。"""
    pack_id = (materials_pack_id or "").strip()
    slots = list(getattr(node, "file_slots", None) or [])
    if not slots:
        return []
    if not pack_id or home is None:
        return sorted({_slot_no(s) for s in slots if _slot_no(s) > 0})
    from report_writing.services.materials_pack import get_pack, resolve_slot_file_path

    pack = get_pack(home, pack_id)
    if pack is None:
        return sorted({_slot_no(s) for s in slots if _slot_no(s) > 0})
    missing: list[int] = []
    seen: set[int] = set()
    for slot in slots:
        no = _slot_no(slot)
        if no < 1 or no in seen:
            continue
        seen.add(no)
        if resolve_slot_file_path(home, pack, no) is None:
            missing.append(no)
    return missing


def _resolve_file_slot(
    node: ElementNode,
    *,
    materials_pack_id: str = "",
    home: Path | None = None,
    extra_query: str = "",
) -> tuple[str, list[dict[str, str]]]:
    """按资料包槽位文件 + 要素预设检索词取摘录。

    返回（拼接文本, 分段清单）。分段清单每项是 `{"key": 槽位来源 key, "text": 该槽位
    正文（带槽位名头）}`：多槽位时要素的 value 是几份文件拼起来的，收集资料要按
    文件分别进池，否则一份文件会同时存成「文件池」与「拼接池」两份（P144）。

    找不到对应槽位文件时不检索（跳过该槽），不回落到其它语料搜索。
    """
    pack_id = (materials_pack_id or "").strip()
    if not pack_id or home is None:
        return "", []
    slots = list(getattr(node, "file_slots", None) or [])
    if not slots:
        return "", []
    from report_writing.services.materials_pack import (
        get_pack,
        resolve_slot_file_path,
    )

    pack = get_pack(home, pack_id)
    if pack is None:
        return "", []
    parts: list[str] = []
    segments: list[dict[str, Any]] = []
    from report_writing.services.materials_pack import resolve_slot_file_text

    for slot in slots:
        no = _slot_no(slot)
        if no < 1:
            _log.warning(
                "要素槽位未配置序号，已跳过：element=%s name=%s",
                str(getattr(node, "id", "") or ""),
                str(getattr(node, "name", "") or ""),
            )
            continue
        extra = str(extra_query or "").strip()
        # 逐个短词试；最后空词读全文。要素不再配置检索词，只用本章查找项定位。
        try_queries: list[str] = []
        if extra:
            for t in re.split(r"[\s,，、;；]+", extra):
                t = t.strip()
                if len(t) >= 2 and t not in try_queries:
                    try_queries.append(t)
            if extra not in try_queries and len(extra) <= 48:
                try_queries.append(extra)
        try_queries.append("")  # 全文
        path = resolve_slot_file_path(home, pack, no)
        if path is None:
            # 槽位未对齐 / 未上传：不对该槽做任何搜索
            continue
        block = ""
        for q in try_queries:
            block = resolve_slot_file_text(path, q, focus=extra if q else "")
            if str(block or "").strip():
                break
        if block:
            label = str(
                getattr(slot, "name", None)
                or (slot.get("name") if isinstance(slot, dict) else "")
                or f"槽位{no}"
            ).strip()
            text = f"【{label}】\n{block}" if label else block
            # 只记 key 与在拼接文本里的区间，不存正文：正文已经在 value 里，
            # 再存一遍会让任务 JSON 对每章多出一份全文字数（P144）。
            offset = sum(len(item) for item in parts) + 2 * len(parts)
            segments.append(
                {
                    "key": f"slot:{pack_id}:{no}",
                    "start": offset,
                    "end": offset + len(text),
                }
            )
            parts.append(text)
    joined = "\n\n".join(parts)
    value = joined.strip()
    trim = len(joined) - len(joined.lstrip())
    if trim:
        for segment in segments:
            segment["start"] -= trim
            segment["end"] -= trim
    return value, segments


def _element_source_file(
    node: ElementNode,
    materials_pack_id: str,
    elements: dict[str, ElementNode] | None = None,
) -> str:
    """能唯一确定取值来源文件时，返回解析侧登记全文池用的 key，否则空串。

    只有单槽位的 `file_slot` 给 key：它是原文性质（`element_material_kind`
    判为 origin），解析时按同一个 `slot:<pack>:<no>` 登记过全文池，收集阶段
    据 key 取回已标记的片；槽位配了检索词也只取了其中一段，靠字面定位回到片。

    `file` / `rag_search` 判为 derived，不做语义标记：选片读的是索引行，
    标记没有收益；
    多槽位是多个文件拼接，一个 key 说不清，返回空：这类要素由
    `element_results[].source_parts` 逐槽位给 key，收集层按段拆成多个来源（P144）。

    引用要素（`kind=node_ref` + `ref_kind=element` + `ref_field=result`）的取值
    来自 target，跟随到 target 后按同样口径给 key：收集阶段才能复用那份已做语义
    标记的全文池，而不是把摘录再切一遍建影子池。
    """
    kind = (node.kind or "").strip()
    if kind == "node_ref":
        if (node.ref_kind or "chapter").strip() != "element":
            return ""
        if (node.ref_field or "result").strip() != "result":
            return ""
        target = (elements or {}).get((node.ref_key or "").strip())
        depth = 0
        while target is not None and (target.kind or "").strip() == "node_ref" and depth < 8:
            target = (elements or {}).get((target.ref_key or "").strip())
            depth += 1
        if target is None:
            return ""
        return _element_source_file(target, materials_pack_id, elements)
    if kind != "file_slot":
        return ""
    slots = list(getattr(node, "file_slots", None) or [])
    pack_id = str(materials_pack_id or "").strip()
    if len(slots) != 1 or not pack_id:
        return ""
    no = _slot_no(slots[0])
    return f"slot:{pack_id}:{no}" if no >= 1 else ""


def _resolve_one(
    node: ElementNode,
    corpus: Corpus | None,
    *,
    fallback_files: list[str] | None = None,
    elements: dict[str, ElementNode] | None = None,
    outline: OutlineTree | None = None,
    seen: set[str] | None = None,
    robot=None,
    project_folder_ids: list[str] | None = None,
    materials_pack_id: str = "",
    home: Path | None = None,
    task_id: str = "",
    model=None,
    extra_query: str = "",
    collect_parts: list[dict[str, Any]] | None = None,
) -> str:
    kind = (node.kind or "fixed").strip()
    if kind == "kv":
        pairs = list(getattr(node, "kv_pairs", None) or [])
        lines: list[str] = []
        for item in pairs:
            if hasattr(item, "key"):
                k, v = str(item.key or "").strip(), str(item.value or "").strip()
            elif isinstance(item, dict):
                k, v = str(item.get("key") or "").strip(), str(item.get("value") or "").strip()
            else:
                continue
            if not k:
                continue
            lines.append(f"{k}：{v}" if v else k)
        if lines:
            return "\n".join(lines)
        name = (node.name or "").strip()
        val = (node.value or "").strip()
        if name and val:
            return f"{name}：{val}"
        return val or name
    if kind in {"fixed", "table"}:
        # table 与 fixed 取值方式相同（都是整段 value）；
        # 区别只在写作链路：table 一定走「条目集」通路，不靠内容猜。
        return (node.value or "").strip()
    if kind == "file_slot":
        text, segments = _resolve_file_slot(
            node,
            materials_pack_id=materials_pack_id,
            home=home,
            extra_query=extra_query,
        )
        if collect_parts is not None:
            collect_parts.extend(segments)
        return text
    if kind in {"file", "rag_search"}:
        # file：要素上挂载多文件，需手动解析；rag_search 为旧 kind 兼容
        if home is None:
            return ""
        from report_writing.services.element_files import search_parsed_files

        query = str(extra_query or "").strip()
        text, unparsed = search_parsed_files(
            home,
            list(getattr(node, "files", None) or []),
            query,
            limit=64,
            invoke=_invoke_fn_for(model),
        )
        if not str(text or "").strip() and unparsed:
            _log.warning(
                "要素文件未读出内容 id=%s query=%r unparsed=%s",
                node.id,
                query,
                unparsed,
            )
        return text
    if kind == "llm_generate":
        prompt = (node.prompt or node.name or "").strip()
        if not prompt:
            return ""
        try:
            from report_writing.infra.llm import or_live_model

            model = or_live_model(model)
            if model is None:
                return prompt
            message = model.invoke(f"请根据提示生成简短要素内容，不要解释：\n{prompt}")
            return str(getattr(message, "content", None) or message).strip()
        except Exception as error:
            _log.warning("要素 LLM 生成失败 %s: %s", node.id, error)
            return ""
    if kind == "image":
        from report_writing.services.element_images import resolve_image_for_writing

        tid = str(task_id or "").strip()
        if home is None or not tid:
            from report_writing.services.element_images import image_placeholder

            ph = image_placeholder(node.id)
            return f"插图占位符：{ph}"
        return resolve_image_for_writing(home, tid, node)
    if kind == "node_ref":
        return _resolve_ref(
            node,
            elements or {},
            outline,
            seen or set(),
            corpus,
            fallback_files,
            robot=robot,
            project_folder_ids=project_folder_ids,
            materials_pack_id=materials_pack_id,
            home=home,
            task_id=task_id,
            model=model,
            extra_query=extra_query,
            collect_parts=collect_parts,
        )
    return (node.value or "").strip()


def _load_chapter_bodies(task_id: str, home: Path | None) -> dict[str, str]:
    """读取任务里各章的写作正文（chapter_key → 正文）。

    优先用本轮草稿，其次正式稿；都没有则返回空串（调用方留空，不伪造）。
    """
    tid = str(task_id or "").strip()
    if not tid or home is None:
        return {}
    try:
        from report_writing.services.writing_task_catalog import is_writing_task_id, load_writing_task
        from report_writing.services.store import TaskStore
    except Exception:
        return {}
    task = None
    try:
        if is_writing_task_id(tid):
            task = load_writing_task(tid)
        if task is None:
            task = TaskStore(Path(home) / "tasks" / tid).load()
    except Exception:
        return {}
    from report_writing.services.render import _chapter_body_html

    out: dict[str, str] = {}
    for state in list(getattr(task, "chapters", None) or []):
        key = str(getattr(state, "key", "") or "").strip()
        if not key:
            continue
        body = _chapter_body_html(state) or ""
        if body.strip():
            out[key] = body.strip()
    return out


def _strip_html_to_text(html: str) -> str:
    text = re.sub(r"(?is)<(br|/p|/div|/li|/h[1-6])\s*/?>", "\n", str(html or ""))
    text = re.sub(r"(?is)<[^>]+>", "", text)
    text = text.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def _chapter_drafts_text(outline: OutlineTree | None, chapter_keys: list[str], *, task_id: str = "", home: Path | None = None) -> str:
    """按目录顺序拼接所选章节写作正文，带层级缩进编号。

    形如：
        1 前言
          正文…
          1.1 xxx
            正文…
    **只拼有正文的章节**：正文为空的章节整条跳过（连标题都不留）。

    为什么跳过标题：只留标题会让下游（写作）看到「2.4.4 架空线路工程」这种
    空壳条目，误判「本项目有该项」。实测一份资料里 80 个引用章节中有 54 个
    只有标题没正文，直接导致表格该删的行不删。
    """
    if outline is None or not list(getattr(outline, "chapters", None) or []):
        return ""
    want = {str(k).strip() for k in (chapter_keys or []) if str(k).strip()}
    if not want:
        return ""
    bodies = _load_chapter_bodies(task_id, home)
    lines: list[str] = []
    for node in list(outline.chapters or []):
        key = str(getattr(node, "key", "") or "").strip()
        if key not in want:
            continue
        body = _strip_html_to_text(bodies.get(key, ""))
        if not body.strip():
            # 未写作/正文为空：整条跳过，不留空壳标题
            continue
        seq = str(getattr(node, "sequence", "") or "").strip()
        title = str(getattr(node, "title", "") or "").strip()
        level = max(1, int(getattr(node, "level", 1) or 1))
        indent = "  " * (level - 1)
        head = f"{seq} {title}".strip() or title or key
        lines.append(f"{indent}{head}")
        for line in body.splitlines():
            lines.append(f"{indent}  {line}")
    return "\n".join(lines).strip()


def _resolve_ref(
    node: ElementNode,
    elements: dict[str, ElementNode],
    outline: OutlineTree | None,
    seen: set[str],
    corpus: Corpus | None,
    fallback_files: list[str] | None,
    *,
    robot=None,
    project_folder_ids: list[str] | None = None,
    materials_pack_id: str = "",
    home: Path | None = None,
    task_id: str = "",
    model=None,
    extra_query: str = "",
    collect_parts: list[dict[str, Any]] | None = None,
) -> str:
    ref_kind = (node.ref_kind or "chapter").strip()
    default_field = "result" if ref_kind == "element" else "describes"
    field = (node.ref_field or default_field).strip()
    if field == "points":
        field = "describes"
    # 引用「章节写作正文」（多选）：按大纲顺序拼接，带层级缩进；
    # 章节未写作/正文为空则该段留空——不伪造内容。
    # 该模式用 ref_chapter_keys，不依赖 ref_key，故放在空值检查之前。
    if ref_kind == "chapter" and field == "draft":
        keys = [
            str(k).strip()
            for k in (getattr(node, "ref_chapter_keys", None) or [])
            if str(k).strip()
        ]
        if not keys and (node.ref_key or "").strip():
            keys = [(node.ref_key or "").strip()]
        if not keys:
            return ""
        return _chapter_drafts_text(outline, keys, task_id=task_id, home=home)
    ref_key = (node.ref_key or "").strip()
    if not ref_key or ref_key in seen:
        return ""
    seen = set(seen)
    seen.add(ref_key)
    if ref_kind == "element":
        target = elements.get(ref_key)
        if target is None:
            return ""
        target_kind = (target.kind or "").strip()
        if target_kind in {"file", "rag_search", "file_slot"}:
            # 引用结果不再吃 target.result 快照：那份快照是 target 上次解析时按
            # 它自己的 query 覆盖写下的，会把别章抽到的片段、甚至别的槽位文件带
            # 到本章。就地按引用方的检索词重解析一次，走同一套池化抽取。
            return _resolve_one(
                target,
                corpus,
                fallback_files=fallback_files,
                elements=elements,
                outline=outline,
                seen=seen,
                robot=robot,
                project_folder_ids=project_folder_ids,
                materials_pack_id=materials_pack_id,
                home=home,
                task_id=task_id,
                model=model,
                extra_query=(extra_query or "").strip(),
                collect_parts=collect_parts,
            )
        if field == "result" and target.result:
            return target.result.strip()
        return _resolve_one(
            target,
            corpus,
            fallback_files=fallback_files,
            elements=elements,
            outline=outline,
            seen=seen,
            robot=robot,
            project_folder_ids=project_folder_ids,
            materials_pack_id=materials_pack_id,
            home=home,
            task_id=task_id,
            model=model,
            collect_parts=collect_parts,
        )
    if outline is None:
        return ""
    chapter = next((item for item in outline.chapters if item.key == ref_key), None)
    if chapter is None:
        return ""
    if field == "describes":
        return (chapter.describes_text or "").strip()
    return (getattr(chapter, field, None) or "").strip() if isinstance(getattr(chapter, field, None), str) else ""


def _sync_elements_table(task_id: str, elements: list[ElementNode]) -> None:
    from report_writing.infra.config_settings import mysql_relations_only

    if mysql_relations_only():
        return
    settings = load_database_settings()
    if settings is None:
        return
    try:
        from report_writing.infra.postgres import _connect

        with _connect(settings) as connection:
            connection.execute(_ELEMENT_SCHEMA)
            connection.execute("DELETE FROM writing_element_node WHERE task_id = %s", (task_id,))
            for node in elements:
                config = {
                    "value": node.value,
                    "prompt": node.prompt,
                    "material_files": list(node.material_files or []),
                    "knowledge_folder_ids": list(getattr(node, "knowledge_folder_ids", None) or []),
                    "knowledge_scope": str(getattr(node, "knowledge_scope", None) or "both"),
                    "required": bool(node.required),
                    "file_slots": [
                        s.model_dump() if hasattr(s, "model_dump") else dict(s)
                        for s in list(getattr(node, "file_slots", None) or [])
                    ],
                    "files": [
                        f.model_dump() if hasattr(f, "model_dump") else dict(f)
                        for f in list(getattr(node, "files", None) or [])
                    ],
                    "kv_pairs": [
                        k.model_dump() if hasattr(k, "model_dump") else dict(k)
                        for k in list(getattr(node, "kv_pairs", None) or [])
                    ],
                    "category": str(getattr(node, "category", "") or ""),
                    "tags": list(getattr(node, "tags", None) or []),
                    "purpose": str(getattr(node, "purpose", "") or ""),
                }
                connection.execute(
                    """
                    INSERT INTO writing_element_node (task_id, element_id, name, kind, config, result)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        task_id,
                        node.id,
                        node.name or node.id,
                        node.kind or "rag_search",
                        json.dumps(config, ensure_ascii=False),
                        node.result or "",
                    ),
                )
    except Exception as error:
        _log.warning("要素表同步失败 task=%s: %s", task_id, error)


