"""Task controller helpers."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path

from report_writing.agents.supervisor import run_supervisor
from report_writing.services.corpus import load_template, normalize_biz_type
from report_writing.infra.llm import or_live_model
from report_writing.domain.models import (
    ChapterRequirement,
    ChapterState,
    OutlineNode,
    OutlineTree,
    StepEvent,
    WritingTask,
)
from report_writing.domain.outline import (
    finalize_outline,
    load_outline_json,
    outline_as_text,
    outline_from_brief_chapters,
    outline_from_payload,
    outline_from_text,
    read_template_text,
    slice_toc_region,
    template_from_outline,
)
from report_writing.infra.postgres import open_library
from report_writing.services.store import BriefCache, TaskStore

_log = logging.getLogger("uvicorn.error")

def write_from_study(task_dir: Path, dataset_dir: Path, on_event=None, model=None) -> WritingTask:
    store = TaskStore(task_dir)
    task = store.load()
    if task.brief is None or not task.brief_confirmed:
        raise RuntimeError("请先确认分析结果")
    template = load_template(Path(task.template_path))
    _log.info("开始编写 任务 %s，共 %s 章", task.id, len(task.chapters))

    def index_progress(done: int, total: int) -> None:
        if on_event is None:
            return
        on_event({
            "type": "step",
            "step": "search",
            "status": "running",
            "title": f"资料索引 {done}/{total}",
            "result": {"note": f"{done}/{total}"},
        })

    from report_writing.services.corpus import load_task_corpus
    from report_writing.domain.elements import resolve_elements_for_chapter, sync_brief_from_outline
    from report_writing.domain.write_materials import apply_content_basis

    sync_brief_from_outline(task)
    # 变动要素：整本写作前先确认数据已更新；全是已定稿章时没有可写章，不拦
    from report_writing.domain.elements import (
        VolatileElementsPending,
        pending_volatile_elements,
        stamp_volatile_elements,
    )
    from report_writing.domain.models import ChapterStatus

    write_targets = [item for item in (task.chapters or []) if item.status != ChapterStatus.CONFIRMED]
    if write_targets:
        pending_volatile = pending_volatile_elements(task)
        if pending_volatile:
            raise VolatileElementsPending(pending_volatile)
    root = dataset_dir if dataset_dir and dataset_dir.is_dir() else None
    corpus = load_task_corpus(root or task.dataset_dir, task.biz_type or "002", on_progress=index_progress)
    if on_event is not None:
        on_event({
            "type": "step",
            "step": "search",
            "status": "done",
            "title": "资料就绪" if root else "准备检索资料",
            "result": {"note": "可以按章节检索"},
        })
    project_folders = list(getattr(task, "project_folder_ids", None) or [])
    pack_id = str(getattr(task, "materials_pack_id", "") or "").strip()
    home = task_dir.parent.parent if task_dir.parent.name == "tasks" else task_dir.parent
    # 对话依据在开写前只让模型判一次：每章重复判同一批话术，多章白白多花 N 次调用
    from report_writing.domain.write_materials import (
        _live_model_or_none,
        _model_invoke_or_none,
        filter_basis_by_model,
    )

    basis_lines = list(getattr(task, "writing_content_basis", None) or []) or None
    if basis_lines:
        basis_lines = filter_basis_by_model(
            basis_lines, invoke=_model_invoke_or_none(model or _live_model_or_none())
        )
    for requirement in task.brief.chapters:
        resolve_elements_for_chapter(
            requirement,
            task.element_nodes,
            corpus,
            outline=task.outline,
            project_folder_ids=project_folders,
            materials_pack_id=pack_id,
            home=home,
            task_id=task.id,
            model=model,
        )
        # 已在上方统一过滤，这里只挂载，不再逐章调模型
        apply_content_basis(requirement, basis_lines)

    # 一章一个总控会话：整批跑时每章的写作回执（含全文段落）都留在同一条 messages 里，
    # 越往后的章看到的无关历史越长，多章连跑质量明显低于单章。
    # chapters 仍传整批，prior_summary 照常能取到已写章节，跨章承接不受影响。
    writer = or_live_model(model)
    cache = BriefCache(task_dir / "unused-cache")
    managed_chapters = list(task.chapters)
    steps: list[StepEvent] = []
    for focus in list(task.chapters):
        managed = run_supervisor(
            phase="write",
            template=template,
            corpus=corpus,
            cache=cache,
            model=writer,
            brief=task.brief,
            chapters=managed_chapters,
            on_event=on_event,
            task_id=task.id,
            focus_keys=[focus.key],
        )
        managed_chapters = list(managed.chapters)
        steps.extend(managed.steps)
    if root is not None:
        task.dataset_dir = str(root)
        task.dataset_name = root.name
    task.chapters = managed_chapters
    task.steps.extend(steps)
    task.refresh_status()
    try:
        from report_writing.infra.config_settings import document_associations_ssot

        if not document_associations_ssot():
            from report_writing.services.chapter_element_links import heal_outline_bindings_from_table

            heal_outline_bindings_from_table(task)
    except Exception:
        pass
    if write_targets:
        # 本轮已用这份数据写完：记下签名，下次没改就必须显式确认沿用
        stamp_volatile_elements(task)
    store.save(task)
    return task


def remember_dataset(task_dir: Path, dataset_dir: Path) -> None:
    path = task_dir / "task.json"
    if not path.exists():
        return
    store = TaskStore(task_dir)
    task = store.load()
    task.dataset_dir = str(dataset_dir)
    task.dataset_name = dataset_dir.name
    store.save(task)


def ensure_task(task_dir: Path, biz_type: str = "002") -> WritingTask:
    from report_writing.services.store import TaskNotFoundError

    store = TaskStore(task_dir)
    try:
        return store.load()
    except TaskNotFoundError:
        pass
    from report_writing.services.users import current_user_id

    task = WritingTask(
        id=task_dir.name,
        biz_type=normalize_biz_type(biz_type or "002"),
        brief_confirmed=False,
        title="",
        category="",
        tags=[],
        description="",
        user_id=current_user_id(),
    )
    store.save(task)
    return task


