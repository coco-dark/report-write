"""书写任务的创建、确认和导出。机器阶段由总控 Agent 管理。"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from report_writing.agents.supervisor import run_supervisor
from report_writing.services.corpus import load_task_corpus, load_template, normalize_biz_type, open_corpus
from report_writing.infra.llm import or_live_model
from report_writing.infra.postgres import attach_materials
from report_writing.domain.models import (
    ChapterState,
    ChapterStatus,
    CheckAction,
    HumanDecision,
    ParagraphComment,
    StepEvent,
    WritingTask,
)
from report_writing.services.store import BriefCache, TaskStore

_log = logging.getLogger("uvicorn.error")


def run_task(
    template_path: Path,
    dataset_dir: Path,
    task_dir: Path,
    cache_dir: Path,
    biz_type: str,
    force_study: bool = False,
    on_event=None,
    model=None,
) -> WritingTask:
    template = load_template(template_path)
    material_type = normalize_biz_type(biz_type)
    cache = BriefCache(cache_dir)
    corpus = attach_materials(dataset_dir, open_corpus(dataset_dir, material_type))
    writer = or_live_model(model)
    studied = run_supervisor(
        phase="study",
        template=template,
        corpus=corpus,
        cache=cache,
        model=writer,
        force_study=force_study,
        on_event=on_event,
        task_id=task_dir.name,
    )
    # 章节要等学习结果出来才知道，因此先学后写、逐章隔离会话：
    # 整批跑时每章写作回执（含全文段落）都留在同一条 messages 里，
    # 越往后的章看到的无关历史越长，多章连跑质量明显低于单章。
    chapters = list(studied.chapters)
    steps: list[StepEvent] = list(studied.steps)
    if studied.brief is not None:
        for focus in list(chapters):
            managed = run_supervisor(
                phase="write",
                template=template,
                corpus=corpus,
                cache=cache,
                model=writer,
                brief=studied.brief,
                chapters=chapters,
                on_event=on_event,
                task_id=task_dir.name,
                focus_keys=[focus.key],
            )
            chapters = list(managed.chapters)
            steps.extend(managed.steps)
    task = WritingTask(
        id=task_dir.name,
        template_id=template.id,
        template_version=template.version,
        dataset_name=dataset_dir.name,
        template_path=str(template_path),
        dataset_dir=str(dataset_dir),
        biz_type=material_type,
        brief=studied.brief,
        brief_from_cache=studied.brief_from_cache,
        study_runs=studied.study_runs,
        chapters=chapters,
        steps=steps,
    )
    task.refresh_status()
    TaskStore(task_dir).save(task)
    return task


def rerun_chapter(
    task_dir: Path,
    template_path: Path,
    dataset_dir: Path | None = None,
    on_event=None,
    model=None,
) -> WritingTask:
    store = TaskStore(task_dir)
    task = store.load()
    if task.brief is None:
        raise RuntimeError("书写要求尚未生成")
    # 重跑等于重做：缺口轮次归零，否则上一轮用尽的章第一次检查就按「已用尽」定稿（P230）；
    # 连续未命中计数同步归零，新资料可能是上一轮丢弃的词命中的（P235）
    for item in task.chapters:
        item.supplement_rounds = 0
        # 重跑等于给资料一次新机会：上一轮「连续零新增」的结论不能带过来（P249）
        item.facts_stall = 0
    template = load_template(template_path)
    corpus = load_task_corpus(dataset_dir or task.dataset_dir, task.biz_type or "002")
    home = task_dir.parent.parent if task_dir.parent.name == "tasks" else task_dir.parent
    project_folders = list(getattr(task, "project_folder_ids", None) or [])
    pack_id = str(getattr(task, "materials_pack_id", "") or "").strip()

    managed = run_supervisor(
        phase="write",
        template=template,
        corpus=corpus,
        cache=BriefCache(task_dir / "unused-cache"),
        model=or_live_model(model),
        brief=task.brief,
        chapters=task.chapters,
        on_event=on_event,
        task_id=task.id,
    )
    task.chapters = managed.chapters
    task.steps = managed.steps
    task.refresh_status()
    store.save(task)
    return task


def split_placeholder_keys(task, keys: list[str]) -> tuple[list[str], list[str]]:
    """把资料展开占位章从待运行列表里挑出来：返回（可运行, 占位）。

    占位章（`structure_only + materials_expand`）不是「目录节点」——它的正文要靠
    展开资料得到同级多章。送进写作流水线只会被当成 `structure_only` 标成「跳过」，
    还会把章节状态写成 `SKIPPED`，之后连对话里的展开闸门也不认它（P126）。
    纯目录章（`structure_only` 且没有 `materials_expand`）不在此列：它本来就不运行，
    但也不该走展开。
    """
    placeholders = {
        str(getattr(node, "key", "") or "")
        for node in ((task.outline.chapters if task.outline else None) or [])
        if bool(getattr(node, "structure_only", False))
        and bool(getattr(node, "materials_expand", False))
    }
    if not placeholders:
        return list(keys), []
    writable = [key for key in keys if key not in placeholders]
    pending = [key for key in keys if key in placeholders]
    return writable, pending


def run_chapters(
    task_dir: Path,
    *,
    chapter_key: str = "",
    include_children: bool = False,
    chapter_keys: list[str] | None = None,
    robot_id: str = "",
    on_event=None,
    search_only: bool = False,
    model=None,
    force_rerun: bool = False,
) -> WritingTask:
    """运行指定章节；父节点默认带子树。

    结束后必须释放写作租约：租约按 pid 判定活跃，同一进程继续存活时，
    残留的租约会让界面在写完后仍显示「写作中 / 锁定」直到 30 分钟过期。
    """
    from report_writing.services.writing_lease import clear_writing_lease

    try:
        return _run_chapters_impl(
            task_dir,
            chapter_key=chapter_key,
            include_children=include_children,
            chapter_keys=chapter_keys,
            robot_id=robot_id,
            on_event=on_event,
            search_only=search_only,
            model=model,
            force_rerun=force_rerun,
        )
    finally:
        clear_writing_lease(task_dir)


def _run_chapters_impl(
    task_dir: Path,
    *,
    chapter_key: str = "",
    include_children: bool = False,
    chapter_keys: list[str] | None = None,
    robot_id: str = "",
    on_event=None,
    search_only: bool = False,
    model=None,
    force_rerun: bool = False,
) -> WritingTask:
    """运行指定章节；父节点默认带子树。"""
    from report_writing.domain.elements import chapter_subtree_keys, resolve_elements_for_chapter, sync_brief_from_outline
    from report_writing.domain.write_materials import (
        _live_model_or_none,
        _model_invoke_or_none,
        apply_content_basis,
        filter_basis_by_model,
    )
    from report_writing.services.robots import get_robot

    store = TaskStore(task_dir)
    task = store.load()
    from report_writing.services.writing_lease import touch_writing_lease

    touch_writing_lease(task_dir)
    _raw_on_event = on_event

    def on_event(event: dict) -> None:
        touch_writing_lease(task_dir)
        if _raw_on_event is not None:
            _raw_on_event(event)

    home = task_dir.parent.parent if task_dir.parent.name == "tasks" else task_dir.parent
    robot = get_robot(home, robot_id) if (robot_id or "").strip() else None
    if task.outline is None or not task.outline_confirmed:
        raise RuntimeError("请先确认目录结构")
    if task.brief is None or not task.brief_confirmed:
        from report_writing.controller import _ensure_brief_ready

        _ensure_brief_ready(task)
        store.save(task)
    if task.brief is None:
        raise RuntimeError("书写要求尚未生成，请先完成分析或保存大纲配置")
    if not task.template_path:
        # 无模版路径时用大纲生成最小 template.json，便于后续写章
        from report_writing.controller import _ensure_outline_template

        _ensure_outline_template(task, task_dir)
        store.save(task)
    if not task.template_path:
        raise RuntimeError("缺少模版路径，请先按目录分析或绑定原文")

    sync_brief_from_outline(task)
    if chapter_keys:
        keys = [key for key in chapter_keys if key]
    elif chapter_key:
        keys = chapter_subtree_keys(task.outline, chapter_key, include_children=include_children)
    else:
        raise RuntimeError("请指定要运行的章节")
    if not keys:
        raise RuntimeError("没有可运行的章节")

    # 占位章按目录顺序停在原位：先写它之前的章，遇到未展开的占位章就发闸门事件返回；
    # 已展开过的占位壳直接跳过（生成章由前端续跑的 remaining 继续）。
    from report_writing.controller.study_flow import sync_structure_only_chapter_status

    sync_structure_only_chapter_status(task)
    _, placeholders = split_placeholder_keys(task, keys)
    placeholder_set = set(placeholders)
    expanded = {
        str(key): list(value or [])
        for key, value in (getattr(task, "materials_expand_history", None) or {}).items()
        if value
    }
    gate_key = next(
        (key for key in keys if key in placeholder_set and not expanded.get(str(key))),
        None,
    )
    if gate_key:
        if on_event is None:
            raise RuntimeError("所选章节包含未展开的资料占位章，请先展开后再写作")
        at = keys.index(gate_key)
        remaining = keys[at:]
        keys = keys[:at]
        titles = {item.key: item.title for item in (task.chapters or [])}
        on_event(
            {
                "type": "materials_expand_gate",
                "chapter": gate_key,
                "title": titles.get(gate_key) or gate_key,
                "remaining": remaining,
            }
        )
        _log.info("[pipeline] 占位章 %s 未展开，停在原位等待确认", gate_key)
        if not keys:
            store.save(task)
            return task
    else:
        keys = [key for key in keys if key not in placeholder_set]

    key_set = set(keys)
    selected = [item for item in task.chapters if item.key in key_set]
    if not selected:
        raise RuntimeError("任务中没有匹配的章节状态，请先完成分析并确认")
    selected.sort(key=lambda item: keys.index(item.key) if item.key in keys else 0)

    # 重跑前清掉旧草稿/证据/检查，避免写作员沿用上一稿导致「改配置后仍一模一样」
    from report_writing.domain.models import ChapterStatus

    for chapter in selected:
        if chapter.status == ChapterStatus.CONFIRMED and not force_rerun:
            # 已确认章不重写草稿，但**证据必须按当前关联重建**：
            # 用户可能刚取消了某个要素/要点的关联，旧 evidence 里还留着它，
            # 沿用下去会让「已取消关联的资料」继续参与写作。
            chapter.evidence = []
            continue
        chapter.draft = None
        chapter.evidence = []
        # 草稿已清空，上一稿的缺陷随之作废：留着会把已失效的「第 N 段」地址
        # 带进本轮提示词，模型只能照着不存在的段号改（P138）。
        chapter.checks = []
        chapter.revision_count = 0
        # 缺口轮次跟着重写一起归零：不重置的话，上一轮用尽 3 次的章重写时
        # 第一次检查就把缺口判成「已用尽」，实际一次检索都不会发生（P230）。
        chapter.supplement_rounds = 0
        chapter.facts_stall = 0
        # 每次写作都从零读：已读片、事实与缺口是上一轮的中间态，留着会让本章
        # 跳过归因、只补读少量片，通写质量因此低于单章重跑（P326）。
        chapter.read_seg_ids = {}
        chapter.facts = []
        chapter.missing = []
        chapter.facts_ready = False
        chapter.fact_windows = 0
        chapter.official_text = ""
        chapter.human_note = ""
        chapter.status = ChapterStatus.PENDING if search_only else ChapterStatus.SEARCHING

    # 变动要素：每次写作前都要确认数据已更新。写完后又没改过就拦下，
    # 避免旧日期/编号/口径被再次写进正文；只检索或全是已定稿章时不拦。
    write_keys = [item.key for item in selected if item.status != ChapterStatus.CONFIRMED]
    if not search_only and write_keys:
        from report_writing.domain.elements import VolatileElementsPending, pending_volatile_elements

        pending_volatile = pending_volatile_elements(task)
        if pending_volatile:
            raise VolatileElementsPending(pending_volatile)

    # 检索优先走要素解析结果（文件 / 引用槽位）；本地 corpus 作可选补充
    corpus = load_task_corpus(task.dataset_dir, task.biz_type or "002")
    project_folders = list(getattr(task, "project_folder_ids", None) or [])
    pack_id = str(getattr(task, "materials_pack_id", "") or "").strip()
    # 对话依据在开写前只让模型判一次：每章重复判同一批话术，
    # 多章的额外调用完全重复，还可能在两次判定间给出不一致的结果。
    basis_lines = list(getattr(task, "writing_content_basis", None) or []) or None
    if basis_lines:
        basis_lines = filter_basis_by_model(
            basis_lines, invoke=_model_invoke_or_none(model or _live_model_or_none())
        )
    for requirement in task.brief.chapters:
        if requirement.key in key_set:
            resolve_elements_for_chapter(
                requirement,
                task.element_nodes,
                corpus,
                outline=task.outline,
                robot=robot,
                project_folder_ids=project_folders,
                materials_pack_id=pack_id,
                home=home,
                task_id=task.id,
                model=model,
            )
            # 已在上方统一过滤，这里只挂载，不再逐章调模型
            apply_content_basis(requirement, basis_lines)

    if search_only:
        from report_writing.agents.supervisor import execute_chapter_search

        # 只检索：不在这里通读资料。写作阶段会重新检索并调用 collect_facts，
        # 提前通读只是把同一批资料多读一遍。
        new_steps: list[StepEvent] = []

        def on_step(step: str, status: str, chapter: str = "", title: str = "", payload: dict | None = None) -> None:
            event = {
                "type": "step",
                "step": step,
                "status": status,
                "chapter": chapter,
                "title": title,
                "result": payload or {},
            }
            new_steps.append(StepEvent.from_dict(event))
            if on_event is not None:
                on_event(event)

        for chapter in selected:
            touch_writing_lease(task_dir, chapter=chapter.key)
            requirement = task.brief.chapter(chapter.key)
            execute_chapter_search(
                chapter,
                requirement,
                on_step,
                search_only=True,
                chapters=task.chapters,
                brief=task.brief,
            )
        task.steps = list(task.steps) + new_steps
        task.refresh_status()
        try:
            from report_writing.services.chapter_element_links import heal_outline_bindings_from_table

            heal_outline_bindings_from_table(task, chapter_keys=keys)
        except Exception:
            pass
        store.save(task)
        return task

    template = load_template(Path(task.template_path))
    # 一章一个总控会话：整批跑时每章的写作回执（含全文段落）都会留在同一条
    # messages 里，越往后的章看到的无关历史越长，实测多章连跑质量明显低于单章。
    # 会话隔离不丢跨章信息：chapters 仍传整批，prior_summary 照常能取到已写章节。
    writer = or_live_model(model)
    cache = BriefCache(task_dir / "unused-cache")
    managed_chapters = list(selected)
    steps: list[StepEvent] = []
    for focus in list(selected):
        touch_writing_lease(task_dir, chapter=focus.key)
        managed = run_supervisor(
            phase="write",
            template=template,
            corpus=corpus,
            cache=cache,
            model=writer,
            brief=task.brief,
            chapters=managed_chapters,
            on_event=on_event,
            robot=robot,
                task_id=task.id,
            focus_keys=[focus.key],
        )
        managed_chapters = list(managed.chapters)
        steps.extend(managed.steps)
        touch_writing_lease(task_dir)
    by_key = {item.key: item for item in managed_chapters}
    task.chapters = [by_key.get(item.key, item) for item in task.chapters]
    task.steps = list(task.steps) + steps
    task.refresh_status()
    try:
        from report_writing.services.chapter_element_links import heal_outline_bindings_from_table

        heal_outline_bindings_from_table(task, chapter_keys=keys)
    except Exception:
        pass
    if write_keys:
        # 本轮已用这份数据写完：记下签名，下次没改就必须显式确认沿用
        from report_writing.domain.elements import stamp_volatile_elements

        stamp_volatile_elements(task)
    store.save(task)
    if any(c.status == ChapterStatus.CONFIRMED for c in (task.chapters or [])):
        try:
            from report_writing.services.task_chapters import sync_confirmed_chapters

            sync_confirmed_chapters(task)
        except Exception:
            pass
    return task


def _append_outline_node_from_blueprint(task: WritingTask, chapter_key: str) -> bool:
    """写作 clone 大纲缺 key 时，从 source_blueprint 拷贝同 key 节点（正文仍落 clone）。"""
    key = (chapter_key or "").strip()
    if not key or task.outline is None:
        return False
    if any(str(getattr(n, "key", "") or "") == key for n in (task.outline.chapters or [])):
        return True
    source_bp = str(getattr(task, "source_blueprint_id", "") or "").strip()
    if not source_bp:
        return False
    blueprint = None
    try:
        from report_writing.services.blueprint_catalog import load_blueprint_task

        blueprint = load_blueprint_task(source_bp)
    except Exception:
        blueprint = None
    if blueprint is None:
        # 文件系统回落：与 clone 同级 tasks/{bp}
        try:
            from report_writing.services.task_ids import is_blueprint_task_id

            if is_blueprint_task_id(source_bp):
                # 无法在无 home 时可靠定位；调用方 confirm_chapter 会再试
                pass
        except Exception:
            pass
        return False
    if blueprint.outline is None:
        return False
    node = next(
        (n for n in (blueprint.outline.chapters or []) if str(getattr(n, "key", "") or "") == key),
        None,
    )
    if node is None:
        return False
    import copy

    task.outline.chapters = list(task.outline.chapters or [])
    task.outline.chapters.append(copy.deepcopy(node))
    return True


def ensure_chapter_state(
    task: WritingTask,
    chapter_key: str,
    *,
    home: Path | None = None,
) -> ChapterState:
    """按 key 取章节状态；大纲里有但 chapters 未建时补一条，便于保存/确认正文。"""
    key = (chapter_key or "").strip()
    if not key:
        raise KeyError(chapter_key)
    for item in task.chapters or []:
        if item.key == key:
            return item
    title = key
    structure_only = False
    if task.outline is not None:
        node = next((n for n in (task.outline.chapters or []) if n.key == key), None)
        if node is None:
            # 写作 clone 子集大纲：尝试从蓝本补节点
            if _append_outline_node_from_blueprint(task, key):
                node = next((n for n in (task.outline.chapters or []) if n.key == key), None)
            if node is None and home is not None:
                source_bp = str(getattr(task, "source_blueprint_id", "") or "").strip()
                if source_bp:
                    bp_path = Path(home) / "tasks" / source_bp
                    if (bp_path / "task.json").is_file():
                        try:
                            bp_task = TaskStore(bp_path).load()
                            bp_node = next(
                                (
                                    n
                                    for n in ((bp_task.outline.chapters if bp_task.outline else None) or [])
                                    if n.key == key
                                ),
                                None,
                            )
                            if bp_node is not None:
                                import copy

                                task.outline.chapters = list(task.outline.chapters or [])
                                task.outline.chapters.append(copy.deepcopy(bp_node))
                                node = task.outline.chapters[-1]
                        except Exception:
                            node = None
            if node is None:
                raise KeyError(key)
        title = (node.title or "").strip() or key
        structure_only = bool(getattr(node, "structure_only", False))
    else:
        raise KeyError(key)
    state = ChapterState(key=key, title=title)
    if structure_only:
        state.status = ChapterStatus.SKIPPED
        state.human_note = "目录节点，无需解析与写作"
    task.chapters.append(state)
    return state


def confirm_chapter(
    task_dir: Path,
    template_path: Path,
    dataset_dir: Path,
    chapter_key: str,
    decision: HumanDecision,
    text: str = "",
    comment: str = "",
    model=None,
) -> WritingTask:
    store = TaskStore(task_dir)
    task = store.load()
    home = task_dir.parent.parent if task_dir.parent.name == "tasks" else task_dir.parent
    chapter = ensure_chapter_state(task, chapter_key, home=home)
    if decision == HumanDecision.SKIP:
        chapter.status = ChapterStatus.SKIPPED
        chapter.human_note = comment
    elif decision == HumanDecision.APPROVE:
        # 待人工/待确认：可直接用编辑后的正文确认；无正文时回落草稿
        if text.strip():
            chapter.official_text = text.strip()
        elif chapter.draft is not None:
            chapter.official_text = _draft_text(chapter)
        elif (chapter.official_text or "").strip():
            chapter.official_text = chapter.official_text.strip()
        else:
            raise RuntimeError("没有可确认的正文，请先编辑后再确认")
        chapter.status = ChapterStatus.CONFIRMED
        chapter.human_note = comment
    elif decision == HumanDecision.EDIT:
        if not text.strip():
            raise RuntimeError("改字后通过需要提供正文")
        chapter.official_text = text.strip()
        chapter.status = ChapterStatus.CONFIRMED
        chapter.human_note = comment
    elif decision == HumanDecision.RETURN:
        if task.brief is None or chapter.draft is None:
            raise RuntimeError("没有可退回的草稿")
        chapter.checks.append(
            _return_comment(chapter, comment or "请按人工意见修改本章")
        )
        chapter.status = ChapterStatus.WRITING
        _rewrite(task, chapter, template_path, dataset_dir, home=home, model=model)
    task.refresh_status()
    store.save(task)
    if decision in {HumanDecision.APPROVE, HumanDecision.EDIT}:
        try:
            from report_writing.services.task_chapters import sync_confirmed_chapters

            sync_confirmed_chapters(task)
        except Exception:
            pass
    return task


def export_confirmed(task: WritingTask) -> dict[str, Any]:
    chapters = {}
    for chapter in task.chapters:
        chapters[chapter.key] = chapter.official_text if chapter.status == ChapterStatus.CONFIRMED else ""
    return {"template_id": task.template_id, "template_version": task.template_version, "chapters": chapters}


def _rewrite(
    task: WritingTask,
    chapter: ChapterState,
    template_path: Path,
    dataset_dir: Path,
    *,
    home: Path | None = None,
    model=None,
) -> None:
    template = load_template(template_path)
    corpus = attach_materials(dataset_dir, open_corpus(dataset_dir, normalize_biz_type(task.biz_type)))
    # 单章重写同样重置缺口轮次，重写后还能重新走满 3 轮缺口检索（P230）
    chapter.supplement_rounds = 0
    chapter.facts_stall = 0
    project_folders = list(getattr(task, "project_folder_ids", None) or [])
    pack_id = str(getattr(task, "materials_pack_id", "") or "").strip()

    managed = run_supervisor(
        phase="revise",
        template=template,
        corpus=corpus,
        cache=BriefCache(Path(template_path).parent / ".unused"),
        model=or_live_model(model),
        brief=task.brief,
        chapters=[chapter],
        task_id=task.id,
    )
    index = next(position for position, item in enumerate(task.chapters) if item.key == chapter.key)
    task.chapters[index] = managed.chapters[0]
    task.steps.extend(managed.steps)


def _return_comment(chapter: ChapterState, comment: str):
    from report_writing.domain.draft_structure import visible_draft
    from report_writing.domain.models import CheckResult

    visible = visible_draft(chapter.draft).paragraphs if chapter.draft else []
    comments = [
        ParagraphComment(index=paragraph.index, message=comment)
        for paragraph in visible
    ]
    return CheckResult(action=CheckAction.REVISE, comments=comments, reason=comment)


def _paragraphs_html(chapter: ChapterState) -> str:
    if chapter.draft is None:
        return ""
    from report_writing.domain.content_blocks import ensure_html_fragment
    from report_writing.domain.draft_structure import visible_draft

    # 划掉的正文不进导出/确认：原文仍留在草稿里，可恢复（P307）
    parts = [
        ensure_html_fragment(paragraph.text)
        for paragraph in visible_draft(chapter.draft).paragraphs
        if paragraph.text
    ]
    return "\n".join(parts).strip()


def _draft_text(chapter: ChapterState) -> str:
    """确认/导出：已保存正文优先；没有再拼本轮草稿。"""
    official = (getattr(chapter, "official_text", None) or "").strip()
    if official:
        return official
    return _paragraphs_html(chapter)


def seal_written_chapter(chapter: ChapterState, *, note: str = "写完自动保存") -> bool:
    """有正文则直接落库为已确认。重写后以本轮草稿覆盖旧 official_text。"""
    text = (_paragraphs_html(chapter) or _draft_text(chapter)).strip()
    if not text:
        return False
    chapter.official_text = text
    chapter.status = ChapterStatus.CONFIRMED
    chapter.human_note = note
    return True
