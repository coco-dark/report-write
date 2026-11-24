"""Task / study / write HTTP routes."""

from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import shutil
import threading
import time
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse

from report_writing.api.deps import (
    _FILE_NAME,
    _PROJECT,
    _log,
    _log_event,
    _safe_name,
    _unique_path,
    load_task,
    resolve_path,
    sse_response,
    task_dir,
    task_root,
    writing_model,
)
from report_writing.controller import (
    _best_chapter_excerpt,
    _excerpt_foreign_sequence,
    adopt_study,
    analyze_template,
    attach_source,
    auto_study_selected_chapters,
    clear_blueprint_sample,
    confirm_auto_study,
    confirm_outline,
    confirm_outline_extract,
    confirm_study,
    ensure_task,
    extract_outline_from_document,
    apply_staged_outline_extract_merge,
    discard_staged_outline_extract,
    generate_outline,
    generate_outline_from_sample,
    import_outline,
    add_repeat_instance,
    confirm_materials_expand_for_task,
    confirm_materials_expand_content_for_task,
    expand_repeat_instances,
    maybe_restore_outline_from_source_blueprint,
    propose_materials_expand_for_task,
    outline_as_text,
    outline_from_pasted_text,
    parse_chapter_analysis,
    rejudge_task_layouts,
    remember_dataset,
    remove_repeat_instance,
    rename_repeat_instance,
    renumber_task_outline,
    resolve_sample_text,
    revoke_outline,
    save_blueprint_sample,
    save_element_nodes,
    save_outline,
    save_spec_meta,
    study_from_outline,
    suggest_chapter_keywords,
    suggest_repeat_instances,
    write_from_study,
)
from report_writing.domain.models import (
    AutoStudyConfirmRequest,
    AutoStudyTextRequest,
    ConfirmChapterRequest,
    ConfirmOutlineExtractRequest,
    ConfirmStudyRequest,
    ConfirmedExport,
    CreateTaskRequest,
    OutlineExtractMergeRequest,
    OutlineTextRequest,
    JudgeLayoutRequest,
    MetaFromPointsRequest,
    SuggestKeywordsRequest,
    PolishChapterSpecRequest,
    ElementDraftFromPointRequest,
    ParsePointsRequest,
    RunChaptersRequest,
    SampleDocument,
    MaterialsExpandConfirmRequest,
    MaterialsExpandContentRequest,
    MaterialsExpandProposeRequest,
    RepeatAddInstanceRequest,
    RepeatExpandRequest,
    RepeatRemoveInstanceRequest,
    RepeatRenameInstanceRequest,
    RepeatSuggestRequest,
    SaveElementsRequest,
    SaveOutlineRequest,
    SpecMetaRequest,
    StudiedTemplate,
    StudyRecord,
    GenerateBoilerplateRequest,
    UseStudyRequest,
    WritingTask,
)
from report_writing.services.corpus import normalize_biz_type
from report_writing.services.documents import MATERIAL_SUFFIXES, read_material
from report_writing.services.pipeline import confirm_chapter, export_confirmed, rerun_chapter, run_chapters, run_task
from report_writing.services.store import TaskStore
from report_writing.infra.postgres import open_library

router = APIRouter(tags=["tasks"])


def _reject_blueprint_write(task_id: str) -> None:
    """库蓝本（bp*）只读：章节配置真源是文档副本，写库只能走「同步到蓝本库」。

    蓝本视图里改写作要求会直接改掉库，下一份文档选用时被污染；
    这里拦成 400，让前端提示用户先打开写作副本。
    """
    from report_writing.services.task_ids import is_blueprint_task_id

    if is_blueprint_task_id(task_id):
        raise HTTPException(
            status_code=400,
            detail="当前在蓝本视图，请先打开写作副本再改（写回库请用「同步到蓝本库」）",
        )


@router.post("/api/writing/tasks", response_model=WritingTask)
def create_task(body: CreateTaskRequest) -> WritingTask:
    template = resolve_path(body.template_path)
    dataset = resolve_path(body.dataset_dir)
    if not template.is_file():
        raise HTTPException(status_code=400, detail="模板文件不存在")
    if not dataset.is_dir():
        raise HTTPException(status_code=400, detail="数据集目录不存在")
    try:
        material_type = normalize_biz_type(body.biz_type)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return run_task(
        template,
        dataset,
        task_dir(body.task_id),
        task_root() / "cache",
        material_type,
        body.force_study,
        model=writing_model(),
    )



@router.post("/api/writing/uploads")
async def upload_materials(
    task_id: str = Form(...),
    biz_type: str = Form(...),
    files: list[UploadFile] = File(...),
    template: UploadFile | None = File(None),
    template_biz_type: str = Form(""),
) -> dict:
    task_dir(task_id)
    try:
        material_type = normalize_biz_type(biz_type)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if not files:
        raise HTTPException(status_code=400, detail="请上传至少一个资料文件")
    dataset = task_root() / "uploads" / task_id / "materials"
    typed_dir = dataset / material_type
    if typed_dir.exists():
        shutil.rmtree(typed_dir)
    saved: list[str] = []
    for upload in files:
        name = _safe_name(upload.filename or "")
        suffix = Path(name).suffix.lower()
        if suffix == ".doc":
            raise HTTPException(status_code=400, detail="旧版 .doc 请另存为 .docx 后再上传")
        if suffix not in MATERIAL_SUFFIXES:
            raise HTTPException(status_code=400, detail="资料请上传 Word、PDF、Excel、图片或文本")
        target = _unique_path(typed_dir / name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(await upload.read())
        try:
            read_material(target)
        except (ValueError, OSError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        saved.append(str(target.relative_to(dataset)))
    remember_dataset(task_dir(task_id), dataset)
    _log.info("资料已上传 任务 %s 类型 %s 文件 %s", task_id, material_type, "、".join(saved))
    if not (task_dir(task_id) / "task.json").exists():
        _log.warning("任务 %s 还没有学习结果。上传资料不会创建任务，需要先分析模版。", task_id)
    template_path = ""
    template_source = ""
    bound_type = ""
    if template is not None and template.filename:
        try:
            bound_type = normalize_biz_type(template_biz_type or material_type)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        if bound_type != material_type:
            raise HTTPException(status_code=400, detail="资料类型与模版类型需要一致")
        raw = await template.read()
        template_path, template_source = _store_template(task_id, bound_type, raw, template.filename or "")
    return {
        "template_path": str(template_path),
        "template_source": str(template_source),
        "template_biz_type": bound_type,
        "dataset_dir": str(dataset),
        "biz_type": material_type,
        "files": saved,
    }



@router.post("/api/writing/tasks/stream")
def stream_task(body: CreateTaskRequest) -> StreamingResponse:
    template = resolve_path(body.template_path)
    dataset = resolve_path(body.dataset_dir)
    if not template.is_file():
        raise HTTPException(status_code=400, detail="模板文件不存在")
    if not dataset.is_dir():
        raise HTTPException(status_code=400, detail="数据集目录不存在")
    try:
        material_type = normalize_biz_type(body.biz_type)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    def worker(emit) -> None:
        task = run_task(
            template,
            dataset,
            task_dir(body.task_id),
            task_root() / "cache",
            material_type,
            body.force_study,
            emit,
            model=writing_model(),
        )
        emit({"type": "task", "task": task.to_dict()})

    return sse_response(worker)



@router.post("/api/writing/tasks/analyze/stream")
async def analyze_stream(
    task_id: str = Form(...),
    biz_type: str = Form(...),
    template: UploadFile = File(...),
    force_study: str = Form("false"),
) -> StreamingResponse:
    """兼容旧客户端：上传后自动确认目录并学习章节。"""
    task_dir(task_id)
    try:
        material_type = normalize_biz_type(biz_type)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    raw = await template.read()
    template_path, source = _store_template(task_id, material_type, raw, template.filename or "")
    learn_again = force_study.strip().lower() in {"1", "true", "on", "yes"}

    def worker(emit) -> None:
        # 旧接口仍走 template.json；有原文时优先按目录先行再学习
        path = source if source.suffix.lower() in {".pdf", ".doc", ".docx"} else template_path
        task = analyze_template(
            path,
            task_dir(task_id),
            task_root() / "cache",
            material_type,
            learn_again,
            emit,
            model=writing_model(),
        )
        emit({"type": "task", "task": task.to_dict()})

    return sse_response(worker)



@router.post("/api/writing/tasks/outline/generate/stream")
async def outline_generate_stream(
    task_id: str = Form(...),
    biz_type: str = Form("002"),
    template: UploadFile | None = File(None),
    use_llm: bool = Form(False),
    use_sample: bool = Form(False),
) -> StreamingResponse:
    """上传 Word/PDF 或使用蓝本样本，RAG 解析后自动抽取目录大纲。"""
    task_dir(task_id)
    try:
        material_type = normalize_biz_type(biz_type)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    use_sample_flag = bool(use_sample)
    raw = b""
    source = None
    version = ""
    if not use_sample_flag:
        if template is None or not template.filename:
            raise HTTPException(status_code=400, detail="请上传文件，或选择依据蓝本样本")
        raw = await template.read()
        if not raw:
            raise HTTPException(status_code=400, detail="上传文件为空")
        _template_path, source = _store_template(task_id, material_type, raw, template.filename or "")
        version = hashlib.sha256(raw).hexdigest()[:16]

    def worker(emit) -> None:
        try:
            if use_sample_flag:
                task = generate_outline_from_sample(
                    task_dir(task_id),
                    use_llm=bool(use_llm),
                    on_event=emit,
                    model=writing_model(),
                )
            else:
                task = generate_outline(
                    source,
                    task_dir(task_id),
                    material_type,
                    version=version,
                    use_llm=bool(use_llm),
                    on_event=emit,
                    model=writing_model(),
                )
            emit({"type": "task", "task": task.to_dict()})
        except Exception as error:
            _log.exception("生成目录失败")
            emit({"type": "error", "message": str(error)})

    return sse_response(worker)



@router.post("/api/writing/tasks/{task_id}/sample", response_model=WritingTask)
async def post_blueprint_sample(task_id: str, file: UploadFile = File(...)) -> WritingTask:
    """蓝本上传样本并 RAG 解析缓存。"""
    load_task(task_id)
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="上传文件为空")
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".pdf", ".doc", ".docx"}:
        raise HTTPException(status_code=400, detail="样本请上传 PDF 或 Word")
    directory = task_root() / "uploads" / task_id / "sample"
    directory.mkdir(parents=True, exist_ok=True)
    # 清空旧样本目录内容
    for old in directory.iterdir():
        try:
            if old.is_file():
                old.unlink()
        except OSError:
            pass
    target = directory / _safe_name(file.filename or f"sample{suffix}")
    target.write_bytes(raw)
    try:
        return save_blueprint_sample(task_dir(task_id), target, original_name=file.filename or target.name)
    except Exception as error:
        _log.exception("样本解析失败")
        raise HTTPException(status_code=500, detail=f"样本解析失败：{error}") from error



@router.delete("/api/writing/tasks/{task_id}/sample", response_model=WritingTask)
def delete_blueprint_sample(task_id: str) -> WritingTask:
    load_task(task_id)
    return clear_blueprint_sample(task_dir(task_id))



@router.put("/api/writing/tasks/{task_id}/outline", response_model=WritingTask)
def put_outline(task_id: str, body: SaveOutlineRequest) -> WritingTask:
    load_task(task_id)
    try:
        return save_outline(
            task_dir(task_id),
            body.chapters,
            replace_tree=bool(getattr(body, "replace_tree", False)),
        )
    except (RuntimeError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error



@router.post("/api/writing/tasks/{task_id}/outline/import", response_model=WritingTask)
async def post_outline_import(task_id: str, file: UploadFile = File(...)) -> WritingTask:
    task_dir(task_id)
    raw = await file.read()
    try:
        return import_outline(task_dir(task_id), raw)
    except (RuntimeError, ValueError, json.JSONDecodeError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error



@router.post("/api/writing/tasks/{task_id}/outline/from-text", response_model=WritingTask)
def post_outline_from_text(task_id: str, body: OutlineTextRequest) -> WritingTask:
    task_dir(task_id)
    try:
        return outline_from_pasted_text(
            task_dir(task_id),
            body.text,
            use_llm=body.use_llm,
            biz_type=body.biz_type,
        )
    except (RuntimeError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error



@router.post("/api/writing/tasks/{task_id}/outline/confirm", response_model=WritingTask)
def post_outline_confirm(task_id: str) -> WritingTask:
    load_task(task_id)
    try:
        return confirm_outline(task_dir(task_id))
    except RuntimeError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/api/writing/tasks/{task_id}/outline/merge-extracted", response_model=WritingTask)
def post_merge_extracted_outline(task_id: str, body: OutlineExtractMergeRequest) -> WritingTask:
    from report_writing.services.task_ids import is_writing_task_id

    load_task(task_id)
    if not is_writing_task_id(task_id):
        raise HTTPException(status_code=400, detail="仅写作文档副本支持选择性合并目录")
    try:
        return apply_staged_outline_extract_merge(task_dir(task_id), list(body.accept_ids or []))
    except (RuntimeError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/api/writing/tasks/{task_id}/outline/discard-extracted-pending", response_model=WritingTask)
def post_discard_extracted_outline_pending(task_id: str) -> WritingTask:
    load_task(task_id)
    return discard_staged_outline_extract(task_dir(task_id))


@router.post("/api/writing/tasks/{task_id}/outline/renumber", response_model=WritingTask)
def post_outline_renumber(task_id: str) -> WritingTask:
    load_task(task_id)
    try:
        return renumber_task_outline(task_dir(task_id))
    except (RuntimeError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/api/writing/tasks/{task_id}/outline/repeat/add-instance", response_model=WritingTask)
def post_repeat_add_instance(task_id: str, body: RepeatAddInstanceRequest) -> WritingTask:
    load_task(task_id)
    try:
        return add_repeat_instance(task_dir(task_id), body.template_key, body.instance_name)
    except (RuntimeError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/api/writing/tasks/{task_id}/outline/repeat/expand", response_model=WritingTask)
def post_repeat_expand(task_id: str, body: RepeatExpandRequest) -> WritingTask:
    load_task(task_id)
    try:
        return expand_repeat_instances(
            task_dir(task_id),
            body.template_key,
            list(body.instance_names or []),
            remove_template=bool(body.remove_template),
        )
    except (RuntimeError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/api/writing/tasks/{task_id}/outline/repeat/remove-instance", response_model=WritingTask)
def post_repeat_remove_instance(task_id: str, body: RepeatRemoveInstanceRequest) -> WritingTask:
    load_task(task_id)
    try:
        return remove_repeat_instance(task_dir(task_id), body.instance_key)
    except (RuntimeError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/api/writing/tasks/{task_id}/outline/repeat/rename-instance", response_model=WritingTask)
def post_repeat_rename_instance(task_id: str, body: RepeatRenameInstanceRequest) -> WritingTask:
    load_task(task_id)
    try:
        return rename_repeat_instance(task_dir(task_id), body.instance_key, body.instance_name)
    except (RuntimeError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/api/writing/tasks/{task_id}/outline/repeat/suggest")
def post_repeat_suggest(task_id: str, body: RepeatSuggestRequest) -> dict:
    load_task(task_id)
    try:
        return suggest_repeat_instances(task_dir(task_id), body.template_key)
    except (RuntimeError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/api/writing/tasks/{task_id}/outline/materials-expand")
def post_materials_expand_propose(task_id: str, body: MaterialsExpandProposeRequest) -> dict:
    """占位章从资料展开：提取同级目录草案（确认后再分析要点）。"""
    load_task(task_id)
    key = str(getattr(body, "placeholder_key", "") or "").strip()
    if not key:
        raise HTTPException(status_code=400, detail="需要 placeholder_key")
    try:
        _task, pending = propose_materials_expand_for_task(task_dir(task_id), key)
    except (RuntimeError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    pending_payload = pending.model_dump() if hasattr(pending, "model_dump") else dict(pending or {})
    if isinstance(pending_payload, dict):
        pending_payload.pop("source_text", None)
        # 阶段1 的确认对象是模型分批产出的章节行：前端统一按 chapters 渲染
        if pending_payload.get("stage") == "content":
            pending_payload["chapters"] = pending_payload.get("matched_rows") or []
    return {
        "task_id": task_id,
        "pending": pending_payload,
    }


@router.post("/api/writing/tasks/{task_id}/outline/materials-expand/content")
def post_materials_expand_content(task_id: str, body: MaterialsExpandContentRequest) -> dict:
    """阶段2：确认阶段1 的章节列表，按占位号映射成待保存章节草案。"""
    load_task(task_id)
    try:
        _task, pending = confirm_materials_expand_content_for_task(
            task_dir(task_id),
            chapters=list(body.chapters or []) or None,
            matched_content=body.matched_content or None,
        )
    except (RuntimeError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    pending_payload = pending.model_dump() if hasattr(pending, "model_dump") else dict(pending or {})
    if isinstance(pending_payload, dict):
        pending_payload.pop("source_text", None)
    return {"task_id": task_id, "pending": pending_payload}


@router.post("/api/writing/tasks/{task_id}/outline/materials-expand/confirm", response_model=WritingTask)
def post_materials_expand_confirm(task_id: str, body: MaterialsExpandConfirmRequest) -> WritingTask:
    """确认占位展开：删占位、插同级、重排；可选分析要点 / 续写。"""
    load_task(task_id)
    try:
        task, _result = confirm_materials_expand_for_task(
            task_dir(task_id),
            accepted_temp_ids=list(getattr(body, "accepted_temp_ids", None) or []) or None,
            chapters_override=list(getattr(body, "chapters", None) or []) or None,
            continue_study=bool(getattr(body, "continue_study", False)),
        )
        return task
    except (RuntimeError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/api/writing/tasks/{task_id}/outline/revoke", response_model=WritingTask)
def post_outline_revoke(task_id: str) -> WritingTask:
    load_task(task_id)
    try:
        return revoke_outline(task_dir(task_id))
    except RuntimeError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error



@router.get("/api/writing/tasks/{task_id}/outline/text")
def get_outline_text(task_id: str) -> dict:
    task = load_task(task_id)
    if task.outline is None:
        raise HTTPException(status_code=400, detail="还没有目录结构")
    return {"text": outline_as_text(task.outline)}



@router.post("/api/writing/tasks/{task_id}/outline/parse-points")
def post_parse_points(task_id: str, body: ParsePointsRequest) -> dict:
    load_task(task_id)
    try:
        source = body.text or ""
        # 粘贴多章全文时先按序号切章，避免模型从同名 7.4 摘参考正文
        if (body.sequence or "").strip() and len(source) > 1200:
            excerpt, matched = _best_chapter_excerpt(
                source,
                sequence=body.sequence or "",
                title=body.title or "",
                allow_full_fallback=False,
            )
            if matched and excerpt.strip():
                source = excerpt
        (
            points,
            describes,
            content_blocks,
            reference_text,
            structure_only,
            _slots,
            presence,
            compose,
            _layout,
        ) = parse_chapter_analysis(
            source,
            title=body.title,
            sequence=body.sequence,
            model=writing_model(),
            compose=str(getattr(body, "compose", "") or ""),
            presence=str(getattr(body, "presence", "") or ""),
        )
        # 参考正文固定为切章结果（或原文），防止模型串到同名其它章；不截断
        if (body.sequence or "").strip():
            reference_text = source
        elif _excerpt_foreign_sequence(reference_text or "", body.sequence or ""):
            reference_text = source
    except RuntimeError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    # 写作要求是唯一字段：解析出的要点并进 describes，返回时不再让前者丢了
    if points:
        describes = "\n".join(
            [str(describes or "").strip(), *[str(p).strip() for p in points if str(p).strip()]]
        ).strip()
    return {
        "points": points,
        "describes": describes,
        "content_blocks": content_blocks,
        "reference_text": reference_text,
        "structure_only": structure_only,
        "presence": presence,
        "compose": compose,
    }


@router.post("/api/writing/tasks/{task_id}/outline/suggest-keywords")
def post_suggest_keywords(task_id: str, body: SuggestKeywordsRequest) -> dict:
    """按写作要点生成检索词；只回检索词，不改章节配置。"""
    task = load_task(task_id)
    chapter_key = str(body.chapter_key or "").strip()
    title = str(body.title or "").strip()
    describes = str(body.describes or "").strip()
    if chapter_key and task.outline and task.outline.chapters:
        node = next(
            (n for n in task.outline.chapters if str(n.key or "").strip() == chapter_key),
            None,
        )
        if node is not None:
            title = title or str(node.title or "").strip()
            describes = describes or str(node.describes or "").strip()
    if not describes:
        raise HTTPException(status_code=400, detail="本章还没有写作要点，先填写或生成要点")
    return {"keywords": suggest_chapter_keywords(title, describes, model=writing_model())}


@router.post("/api/writing/tasks/{task_id}/outline/judge-layout")
def post_judge_layout(task_id: str, body: JudgeLayoutRequest) -> dict:
    """按现有写作要点重判整章版式：只写 layout，不重跑章节分析。"""
    _reject_blueprint_write(task_id)
    try:
        return rejudge_task_layouts(
            task_dir(task_id), chapter_keys=body.chapter_keys, model=writing_model()
        )
    except RuntimeError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/api/writing/tasks/{task_id}/outline/meta-from-points")
def post_meta_from_points(task_id: str, body: MetaFromPointsRequest) -> dict:
    """根据要点/原文生成章节说明；补充提示词不生成。"""
    task = load_task(task_id)
    chapter_key = str(body.chapter_key or "").strip()
    title = str(body.title or "").strip()
    sequence = str(body.sequence or "").strip()
    parent_title = ""
    if task.outline and task.outline.chapters:
        by_key = {str(n.key or "").strip(): n for n in task.outline.chapters}
        node = by_key.get(chapter_key) if chapter_key else None
        if node is not None:
            if not title:
                title = str(node.title or "").strip()
            if not sequence:
                sequence = str(node.sequence or "").strip()
            pk = str(getattr(node, "parent", "") or "").strip()
            parent = by_key.get(pk)
            if parent is not None:
                parent_title = str(parent.title or "").strip()
    items = [row for row in list(body.point_items or []) if isinstance(row, dict)]
    # 当前写作要求（富文本）原样交给模型：不拆要点行、不降纯文本
    source_html = str(body.describes or "").strip()
    if not source_html and chapter_key and task.outline:
        node = next((n for n in task.outline.chapters if n.key == chapter_key), None)
        if node is not None:
            source_html = str(getattr(node, "describes", "") or "").strip()
    from report_writing.domain.chapter_meta_from_points import derive_chapter_meta_from_points

    from report_writing.domain.doc_genre import category_from_task

    category = category_from_task(task)
    compose = str(body.compose or "").strip()
    presence = str(body.presence or "").strip()
    if chapter_key and task.outline:
        hit = next((n for n in task.outline.chapters if n.key == chapter_key), None)
        if hit is not None:
            if not compose:
                compose = str(getattr(hit, "compose", "") or "")
            if not presence:
                presence = str(getattr(hit, "presence", "") or "")
    describes, aux_prompt = derive_chapter_meta_from_points(
        title=title or chapter_key or "本章",
        sequence=sequence,
        category=category,
        parent_title=parent_title,
        point_items=items,
        model=writing_model(),
        compose=compose,
        presence=presence,
        reference_text=str(getattr(body, "reference_text", "") or ""),
        source_html=source_html,
    )
    return {"describes": describes, "aux_prompt": aux_prompt}


@router.post("/api/writing/tasks/{task_id}/outline/polish-spec")
def post_polish_chapter_spec(task_id: str, body: PolishChapterSpecRequest) -> dict:
    """AI 润色：把用户在富文本里写的草稿整理成结构化的章节写作要求。

    只润色表达与结构，不添事实；模型不可用时退回「仅整理格式」，返回
    `used_model=false`，前端据此说明未改写内容。
    """
    _reject_blueprint_write(task_id)
    task = load_task(task_id)
    chapter_key = str(body.chapter_key or "").strip()
    title = str(body.title or "").strip()
    compose = ""
    if chapter_key and task.outline and task.outline.chapters:
        node = next((n for n in task.outline.chapters if n.key == chapter_key), None)
        if node is not None:
            if not title:
                title = str(node.title or "").strip()
            compose = str(getattr(node, "compose", "") or "")
    from report_writing.domain.chapter_spec import html_to_text, polish_chapter_spec_html
    from report_writing.domain.doc_genre import category_from_task

    describes, used_model = polish_chapter_spec_html(
        spec_text=str(body.spec_text or ""),
        title=title,
        category=category_from_task(task),
        compose=compose,
        model=writing_model(),
    )
    return {
        "describes": describes,
        "text": html_to_text(describes),
        "used_model": used_model,
    }


@router.post("/api/writing/tasks/{task_id}/elements/draft-from-point")
def post_element_draft_from_point(task_id: str, body: ElementDraftFromPointRequest) -> dict:
    """写作要点「关联要素」：按待补项与要点文案生成要素草稿，用户确认后保存。"""
    task = load_task(task_id)
    chapter_key = str(body.chapter_key or "").strip()
    title = str(body.title or "").strip()
    sequence = str(body.sequence or "").strip()
    describes = str(body.describes or "").strip()
    if task.outline and task.outline.chapters and chapter_key:
        node = next((n for n in task.outline.chapters if n.key == chapter_key), None)
        if node is not None:
            if not title:
                title = str(node.title or "").strip()
            if not sequence:
                sequence = str(node.sequence or "").strip()
            if not describes:
                describes = str(getattr(node, "describes", "") or "").strip()
    from report_writing.domain.element_draft_from_point import derive_element_draft_from_point

    from report_writing.domain.doc_genre import category_from_task

    category = category_from_task(task)
    draft, from_llm = derive_element_draft_from_point(
        chapter_title=title or chapter_key or "本章",
        sequence=sequence,
        category=category,
        describes=describes,
        point_text=str(body.point_text or "").strip(),
        slot=str(body.slot or "").strip(),
        task_elements=list(task.element_nodes or []),
        model=writing_model(),
    )
    return {"draft": draft, "from_llm": from_llm}


@router.post("/api/writing/tasks/{task_id}/source", response_model=WritingTask)
async def post_source(
    task_id: str,
    biz_type: str = Form(""),
    source: UploadFile = File(...),
) -> WritingTask:
    """学习步上传原文报告，供按目录回文切章。"""
    task = load_task(task_id)
    try:
        material_type = normalize_biz_type(biz_type.strip() or task.biz_type or "002")
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    raw = await source.read()
    _path, stored = _store_template(task_id, material_type, raw, source.filename or "source.docx")
    try:
        return attach_source(task_dir(task_id), stored, material_type)
    except RuntimeError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error



@router.post("/api/writing/tasks/{task_id}/study/from-outline/stream")
def study_from_outline_stream(task_id: str, force_study: bool = False) -> StreamingResponse:
    load_task(task_id)

    def worker(emit) -> None:
        try:
            task = study_from_outline(
                task_dir(task_id),
                task_root() / "cache",
                force_study=force_study,
                on_event=emit,
                model=writing_model(),
            )
        except RuntimeError as error:
            emit({"type": "error", "detail": str(error)})
            return
        if task is None:
            emit({"type": "error", "detail": "学习未返回任务结果"})
            return
        emit({"type": "task", "task": task.to_dict()})

    return sse_response(worker)



@router.put("/api/writing/tasks/{task_id}/study", response_model=WritingTask)
def put_study(task_id: str, body: ConfirmStudyRequest) -> WritingTask:
    load_task(task_id)
    try:
        return confirm_study(
            task_dir(task_id),
            task_root() / "cache",
            body.voice,
            body.layout,
            body.paragraph_format,
            body.chapters,
        )
    except RuntimeError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error



@router.post("/api/writing/tasks/{task_id}/write/stream")
def stream_write(task_id: str) -> StreamingResponse:
    task = load_task(task_id)
    dataset = Path(task.dataset_dir) if task.dataset_dir else Path()
    from report_writing.domain.elements import VolatileElementsPending, volatile_element_brief

    def worker(emit) -> None:
        try:
            updated = write_from_study(
                task_dir(task_id), dataset, emit, model=writing_model()
            )
        except VolatileElementsPending as error:
            emit(
                {
                    "type": "volatile_elements_pending",
                    "elements": [volatile_element_brief(node) for node in error.elements],
                }
            )
            return
        except RuntimeError as error:
            emit({"type": "error", "detail": str(error)})
            return
        emit({"type": "task", "task": updated.to_dict()})

    return sse_response(worker)



def _task_for_display(task: WritingTask) -> WritingTask:
    """接口展示用：把检查划掉的正文过滤掉，磁盘上的原稿保持不动（P307）。"""
    from report_writing.domain.draft_structure import draft_has_exclusions, visible_draft

    chapters = []
    changed = False
    for chapter in task.chapters or ():
        draft = getattr(chapter, "draft", None)
        if draft is not None and draft_has_exclusions(draft):
            chapter = chapter.model_copy(update={"draft": visible_draft(draft)})
            changed = True
        chapters.append(chapter)
    return task.model_copy(update={"chapters": chapters}) if changed else task


@router.get("/api/writing/tasks/{task_id}", response_model=WritingTask)
def get_task(task_id: str) -> WritingTask:
    task = load_task(task_id)
    from report_writing.services.writing_lease import recover_stale_writing_task

    if recover_stale_writing_task(task, task_dir(task_id)):
        task = load_task(task_id)
    return _task_for_display(maybe_restore_outline_from_source_blueprint(task_dir(task_id), task))


@router.get("/api/writing/tasks/{task_id}/progress")
def get_task_progress(task_id: str) -> dict:
    """轻量写作进度：只回章节状态与最近一次检查分数，供前端断流后轮询。

    整份任务含草稿与证据，实测 12MB；轮询不能拉它，否则每几秒搬一次全量。
    保存任务时已经写好 `progress.json` 快照，这里直接读；快照缺失才回退加载
    全量任务并补写一份（P302）。
    """
    from report_writing.services.store import (
        progress_payload,
        read_progress_snapshot,
        write_progress_snapshot,
    )

    directory = task_dir(task_id)
    cached = read_progress_snapshot(directory, task_id)
    if cached is not None:
        from report_writing.services.writing_lease import (
            progress_has_stuck,
            recover_stale_writing_task,
            writing_lease_active,
        )

        # 正常轮询只读几十 KB 快照；只有快照还挂着中间态、且没有有效写作租约时，
        # 才加载全量任务自愈，避免轮询一直返回「写作中」。
        # 任务本体可能只在 MongoDB：加载失败（如 P302 的纯快照场景）就信快照。
        if not progress_has_stuck(cached) or writing_lease_active(directory):
            return cached
        try:
            task = load_task(task_id)
        except Exception:  # noqa: BLE001 - 快照可用，任务本体缺失时不能回 404
            return cached
        recover_stale_writing_task(task, directory)
        write_progress_snapshot(directory, task)
        return progress_payload(task)
    task = load_task(task_id)
    write_progress_snapshot(directory, task)
    return progress_payload(task)


@router.get("/api/writing/tasks/{task_id}/draft-preview")
def get_draft_preview(
    task_id: str,
    written_only: bool = Query(True, description="仅包含已有正文的章节"),
    confirmed_only: bool = Query(False, description="仅已确认章节（默认含草稿）"),
    writing_task_id: str = Query(
        "",
        description="请求库蓝本 bp* 时指定本会话绑定的写作副本 w*",
    ),
    since: str = Query(
        "",
        description="客户端已持有的 revision；一致时只回 unchanged，不一致时只回变动章节",
    ),
) -> dict:
    """全文预览：按大纲顺序拼接本章写作正文为 HTML；按 task_id 隔离，不串其它文档。

    蓝本 id 时对齐 doc-outline：解析最近写作 clone，用 clone 正文（hydrate）生成预览。

    性能口径（P170）：整份重读是主要成本，所以先查 Redis 缓存；带 `since` 且与
    当前 revision 一致时直接回 `unchanged`（不重读）；不一致时按逐章片段做差集，
    只回传变动章节，客户端就地合并。
    """
    from report_writing.services.preview_cache import (
        load_cached_preview,
        load_last_sections,
        preview_version,
        save_cached_preview,
        save_last_sections,
    )
    from report_writing.services.render import (
        _hydrate_chapters_from_db,
        build_written_chapters_preview,
        merge_preview_outline_with_writing,
    )
    from report_writing.services.writing_task_catalog import (
        is_writing_task_id,
        latest_writing_task_id_for_blueprint,
        load_writing_task,
        resolve_writing_task_id_for_blueprint_view,
    )

    tid = (task_id or "").strip()
    wid = (writing_task_id or "").strip()
    since_val = (since or "").strip()
    # 蓝本视图可能回退到「最新写作副本」：实际预览的是哪一份必须进缓存键，
    # 否则同一 (bp, "") 会命中另一份副本留下的旧缓存，刚写完的章整段看不到。
    resolved_wid = ""
    if tid and not is_writing_task_id(tid):
        resolved_wid = resolve_writing_task_id_for_blueprint_view(tid, wid)
        if not resolved_wid and not wid:
            resolved_wid = latest_writing_task_id_for_blueprint(tid) or ""
    cache_wid = wid or resolved_wid
    # 版本号全程只读这一次：重算期间若有写入把它抬高了，下面就不落缓存，
    # 宁可下次 cache miss 重算，也不能把旧内容写进新版本号（否则预览永不刷新）。
    ver = preview_version(tid)
    cached = load_cached_preview(
        tid, cache_wid, written_only=written_only, confirmed_only=confirmed_only, version=ver
    )
    if cached and cached.get("revision"):
        if since_val and since_val == cached.get("revision"):
            return {
                "task_id": cached.get("task_id") or tid,
                "revision": cached["revision"],
                "unchanged": True,
                "chapter_count": cached.get("chapter_count", 0),
                "written_count": cached.get("written_count", 0),
            }
        if not since_val:
            return cached

    preview_task = None
    if resolved_wid:
        preview_task = load_writing_task(resolved_wid)
        if preview_task is None:
            try:
                preview_task = load_task(resolved_wid)
            except Exception:
                preview_task = None
    if preview_task is None:
        preview_task = load_task(tid)
    # 按章补正文：其它章已有稿时，刚写完、只在章节表里的章仍要进预览
    preview_task = _hydrate_chapters_from_db(preview_task)
    # 蓝本大纲顺序 + clone 正文：若预览落在 clone 且大纲为子集，合并蓝本大纲结构
    if (
        is_writing_task_id(str(getattr(preview_task, "id", "") or ""))
        and tid
        and not is_writing_task_id(tid)
    ):
        try:
            blueprint = load_task(tid)
            if blueprint.outline and blueprint.outline.chapters:
                preview_task.outline = merge_preview_outline_with_writing(
                    preview_task, blueprint
                )
                if not str(getattr(preview_task, "title", "") or "").strip():
                    preview_task.title = str(getattr(blueprint, "title", "") or "")
        except Exception:
            pass
    from report_writing.api.deps import data_home

    home = data_home()
    full = build_written_chapters_preview(
        preview_task,
        written_only=bool(written_only),
        confirmed_only=bool(confirmed_only),
        home=home,
        with_sections=True,
    )
    revision = str(full.get("revision") or "")
    sections: list[tuple[str, str]] = list(full.pop("sections", []) or [])
    order: list[str] = list(full.pop("order", []) or [])
    article_open = str(full.pop("article_open", "") or "")
    header_html = str(full.pop("header_html", "") or "")
    # 先读上一版再覆盖：差集要拿「客户端手里那版」比，顺序反了就永远比不出来
    last = (
        load_last_sections(tid, cache_wid, written_only=written_only, confirmed_only=confirmed_only)
        if since_val and since_val != revision
        else None
    )
    save_last_sections(
        tid, cache_wid, written_only=written_only, confirmed_only=confirmed_only,
        revision=revision, sections=sections,
    )
    # 缓存里永远放完整响应：增量只回给本次请求，别让无 since 的调用方拿到残页
    full["unchanged"] = False
    if preview_version(tid) == ver:
        save_cached_preview(
            tid, cache_wid, written_only=written_only, confirmed_only=confirmed_only,
            payload=full, version=ver,
        )

    if last and str(last.get("revision") or "") == since_val:
        old = {str(key): str(html) for key, html in (last.get("sections") or [])}
        current = dict(sections)
        return {
            "task_id": full.get("task_id") or tid,
            "revision": revision,
            "unchanged": False,
            "partial": True,
            "chapter_html": {key: html for key, html in sections if old.get(key) != html},
            "removed_keys": [key for key in old if key not in current],
            "order": order,
            "article_open": article_open,
            "header_html": header_html,
            "chapter_count": full.get("chapter_count", 0),
            "written_count": full.get("written_count", 0),
            "chapters": full.get("chapters") or [],
        }

    return full


def _resolve_doc_task_pair(task_id: str, writing_task_id: str):
    """doc-outline / doc-elements 共用：解析（蓝本/文档任务、写作副本、是否必须指定副本）。"""
    task = load_task(task_id)
    task = maybe_restore_outline_from_source_blueprint(task_dir(task_id), task)
    from report_writing.services.writing_task_catalog import (
        is_writing_task_id,
        load_writing_task,
        resolve_writing_task_id_for_blueprint_view,
        writing_task_ids_for_blueprint,
    )

    writing = None
    if not is_writing_task_id(task_id):
        wid = resolve_writing_task_id_for_blueprint_view(task_id, writing_task_id)
        writing = load_writing_task(wid) if wid else None
        if writing is None and wid:
            try:
                writing = load_task(wid)
            except Exception:
                writing = None
    writing_task_required = False
    if not is_writing_task_id(task_id) and writing is None:
        writing_task_required = len(writing_task_ids_for_blueprint(task_id, limit=2)) > 1
    return task, writing, writing_task_required


def _doc_element_models(writing, task, writing_task_required: bool) -> list:
    """按真源优先级取要素模型（去重）。overlay 前只取一次，供序列化与计数共用。"""
    element_src = []
    seen_el: set[str] = set()
    for src in (writing,) if writing_task_required else (writing, task):
        if src is None:
            continue
        for item in list(getattr(src, "element_nodes", None) or []):
            eid = str(getattr(item, "id", "") or "").strip()
            if not eid or eid in seen_el:
                continue
            seen_el.add(eid)
            element_src.append(item)
    return element_src


def _collect_doc_elements(writing, task, writing_task_required: bool) -> list[dict]:
    elements: list[dict] = []
    for item in _doc_element_models(writing, task, writing_task_required):
        if hasattr(item, "model_dump"):
            elements.append(item.model_dump())
        elif hasattr(item, "dict"):
            elements.append(item.dict())
        elif isinstance(item, dict):
            elements.append(item)
        else:
            elements.append({"id": getattr(item, "id", ""), "title": getattr(item, "title", "")})
    return elements


def _chapter_studied(node) -> bool:
    """目录列表用的「是否已分析」，口径与 chat.gates.is_chapter_analyzed 一致。"""
    from report_writing.chat.gates import is_chapter_analyzed

    return bool(is_chapter_analyzed(node))


@router.get("/api/writing/tasks/{task_id}/doc-outline")
def get_doc_outline(
    task_id: str,
    fresh: bool = Query(False, description="兼容旧客户端；目录一律直读落库"),
    writing_task_id: str = Query(
        "",
        description="请求库蓝本 bp* 时指定本会话绑定的写作副本 w*，避免误用全局最近一次",
    ),
    include_config: bool = Query(
        True,
        description="是否带每章写作要求/参考原文。文档窗列表传 false，选中章再取 writing-config",
    ),
    include_elements: bool = Query(
        True,
        description="是否带全量要素。文档窗改为点「文档要素」时再取 doc-elements",
    ),
) -> dict:
    """文档窗轻量目录：不含 steps/写作正文等大字段。一律直读落库，不走 Redis。"""
    from report_writing.services.users import current_user_id

    _ = fresh

    task, writing, writing_task_required = _resolve_doc_task_pair(task_id, writing_task_id)
    from report_writing.services.writing_lease import recover_stale_writing_task
    from report_writing.services.writing_task_catalog import is_writing_task_id

    # 文档窗是用户最常看到「写作中」的地方：读目录前先回收上次中断留下的中间态，
    # 有有效租约时不动作，真的在写不受影响。
    if writing is not None and recover_stale_writing_task(writing, task_dir(writing.id)):
        writing = load_task(writing.id)
    if is_writing_task_id(task_id) and recover_stale_writing_task(task, task_dir(task.id)):
        task = load_task(task_id)
    from report_writing.chat.cards import _chapter_draft_text
    from report_writing.domain.models import ChapterStatus

    state_by_key = {
        str(getattr(item, "key", "") or "").strip(): item for item in (task.chapters or [])
    }
    if writing is not None:
        for item in writing.chapters or []:
            key = str(getattr(item, "key", "") or "").strip()
            if not key:
                continue
            # 写作任务状态优先覆盖蓝本空状态
            prev = state_by_key.get(key)
            if prev is None:
                state_by_key[key] = item
                continue
            prev_st = str(
                getattr(getattr(prev, "status", None), "value", None)
                or getattr(prev, "status", "")
                or ""
            ).strip()
            next_st = str(
                getattr(getattr(item, "status", None), "value", None)
                or getattr(item, "status", "")
                or ""
            ).strip()
            written = {
                ChapterStatus.CONFIRMED.value,
                ChapterStatus.AWAITING_CONFIRM.value,
                ChapterStatus.NEEDS_HUMAN.value,
            }
            if next_st in written or (next_st and prev_st not in written):
                state_by_key[key] = item
    # bp* 视图解析不到唯一写作副本（该蓝本有多个副本，且未指定或指定的不匹配）：
    # 不回落蓝本的 element_nodes。蓝本值是建库快照，拿它当当前文档真值会出现
    # 「改完刷新又回到修改前」；此时返回空要素并要求前端指定副本。
    writing_outline_by_key: dict = {}
    if writing is not None and getattr(writing, "outline", None) is not None:
        writing_outline_by_key = {
            str(getattr(n, "key", "") or "").strip(): n
            for n in list(writing.outline.chapters or [])
            if str(getattr(n, "key", "") or "").strip()
        }
    from report_writing.domain.elements import union_element_ids

    outline_nodes = list((task.outline.chapters if task.outline else None) or [])
    if writing is not None and getattr(writing, "outline", None) and writing.outline.chapters:
        bp_keys = {str(getattr(n, "key", "") or "").strip() for n in outline_nodes}
        for wnode in writing.outline.chapters:
            wk = str(getattr(wnode, "key", "") or "").strip()
            if wk and wk not in bp_keys:
                outline_nodes.append(wnode)
                bp_keys.add(wk)
    chapters: list[dict] = []
    for node in outline_nodes:
        bp_node = node
        wnode = writing_outline_by_key.get(str(node.key or "").strip())
        # 分析/配置落在写作副本时：目录接口若打到库蓝本，仍返回副本上的要点与写作策略
        if wnode is not None:
            # 写作副本 w* 为要点/要素关联真源；禁止用库蓝本 point_items 覆盖（易冲掉刚落盘的关联）
            node = wnode
        # 章级 element_ids 以写作副本为准；勿把蓝本未选中的要素并进来（否则保存要点时会被误写回章级）
        if wnode is not None:
            chapter_element_ids = union_element_ids(getattr(wnode, "element_ids", None))
        else:
            chapter_element_ids = union_element_ids(getattr(node, "element_ids", None))
        state = state_by_key.get(str(node.key or "").strip())
        status = ""
        has_draft = False
        if state is not None:
            raw_status = getattr(state, "status", None)
            status = str(raw_status.value if hasattr(raw_status, "value") else raw_status or "").strip()
            try:
                has_draft = bool((_chapter_draft_text(state) or "").strip()) or bool(
                    (getattr(state, "official_text", "") or "").strip()
                )
            except Exception:
                has_draft = False
            if status in {
                ChapterStatus.CONFIRMED.value,
                ChapterStatus.AWAITING_CONFIRM.value,
                ChapterStatus.NEEDS_HUMAN.value,
            }:
                body = (_chapter_draft_text(state) or "").strip() or (
                    getattr(state, "official_text", "") or ""
                ).strip()
                has_draft = bool(body)
                if has_draft and status in {
                    ChapterStatus.CONFIRMED.value,
                    ChapterStatus.AWAITING_CONFIRM.value,
                    ChapterStatus.NEEDS_HUMAN.value,
                }:
                    status = ChapterStatus.CONFIRMED.value
                elif not has_draft:
                    status = ChapterStatus.NEEDS_HUMAN.value
        mx_placeholder = bool(getattr(node, "materials_expand", False)) and not bool(
            getattr(node, "materials_expand_generated", False)
        )
        chapters.append(
            {
                "key": node.key,
                "sequence": "" if mx_placeholder else node.sequence,
                "title": node.title,
                "level": getattr(node, "level", 1) or 1,
                "parent": getattr(node, "parent", "") or "",
                "parent_sequence": getattr(node, "parent_sequence", "") or "",
                "keywords": list(getattr(node, "keywords", None) or []),
                # 写作要求/参考原文按章懒加载：列表只要标题与状态，
                # 选中章再走 writing-config 取这两项，否则 200+ 章一次就几百 KB
                "describes": (getattr(node, "describes", "") or "") if include_config else "",
                "reference_text": (getattr(node, "reference_text", "") or "")
                if include_config
                else "",
                "config_loaded": bool(include_config),
                # 是否已分析：列表不带宽字段时前端仍要按它决定「继续分析 / 已分析」动作
                "studied": _chapter_studied(node),
                "structure_only": bool(getattr(node, "structure_only", False)),
                "unnumbered": bool(getattr(node, "unnumbered", False)),
                "fixed_output": bool(getattr(node, "fixed_output", False)),
                "presence": str(getattr(node, "presence", "") or "always"),
                "compose": str(getattr(node, "compose", "") or "hybrid"),
                "element_ids": chapter_element_ids,
                "material_files": list(getattr(node, "material_files", None) or []),
                "repeatable": bool(getattr(node, "repeatable", False)),
                "repeat_group": str(getattr(node, "repeat_group", "") or ""),
                "title_pattern": str(getattr(node, "title_pattern", "") or ""),
                "instance_hint": str(getattr(node, "instance_hint", "") or ""),
                "instance_name": str(getattr(node, "instance_name", "") or ""),
                "from_template_key": str(getattr(node, "from_template_key", "") or ""),
                "materials_expand": bool(getattr(node, "materials_expand", False)),
                "materials_expand_generated": bool(
                    getattr(node, "materials_expand_generated", False)
                ),
                "status": status,
                "has_draft": bool(has_draft),
            }
        )
    elements = (
        _collect_doc_elements(writing, task, writing_task_required) if include_elements else []
    )
    # 项目资料根：写作 clone 优先（蓝本 id 请求时上方已加载 writing）
    project_src = writing if writing is not None else task
    project_folder_ids = list(getattr(project_src, "project_folder_ids", None) or [])
    project_folder_label = str(getattr(project_src, "project_folder_label", "") or "").strip()
    # 资料包只绑写作文档；纯蓝本不返回包 id
    pack_src = writing
    if pack_src is None and (
        str(getattr(task, "source_blueprint_id", "") or "").strip()
        or str(getattr(task, "id", "") or "").startswith("w")
    ):
        pack_src = task
    materials_pack_id = (
        str(getattr(pack_src, "materials_pack_id", "") or "").strip() if pack_src is not None else ""
    )
    confirm_src = writing if writing is not None else task
    payload = {
        "id": task.id,
        "outline_confirmed": bool(getattr(confirm_src, "outline_confirmed", False)),
        "outline_extract_pending": list(
            getattr(confirm_src, "outline_extract_pending", None) or []
        ),
        "sample_ready": bool(getattr(task, "sample_ready", False)),
        "sample_name": str(getattr(task, "sample_name", "") or ""),
        "chapter_count": len(chapters),
        "chapters": chapters,
        "element_nodes": elements,
        # 列表页不带要素：给个数量让「文档要素」页签仍能显示计数，值在点开该页签后取
        "elements_omitted": not include_elements,
        "element_count": len(_doc_element_models(writing, task, writing_task_required)),
        # true：蓝本有多个写作副本且未指定，要素值无法确定真源，需前端带 writing_task_id 重取
        "writing_task_required": bool(writing_task_required),
        "project_folder_ids": project_folder_ids,
        "project_folder_label": project_folder_label,
        "materials_pack_id": materials_pack_id,
        "_owner_user_id": (getattr(task, "user_id", "") or "").strip() or current_user_id(),
    }
    out = {k: v for k, v in payload.items() if not str(k).startswith("_")}
    from report_writing.services.chapter_element_links import overlay_doc_outline_bindings

    link_tid = str(getattr(writing, "id", "") or "") or str(getattr(task, "id", "") or task_id)
    out = overlay_doc_outline_bindings(out, link_tid)
    from report_writing.services.config_revision import get_config_revision

    rev_src = writing if writing is not None else task
    out["revision"] = get_config_revision(rev_src)
    return out


@router.get("/api/writing/tasks/{task_id}/doc-elements")
def get_doc_elements(
    task_id: str,
    writing_task_id: str = Query(
        "",
        description="请求库蓝本 bp* 时指定写作副本 w*，与 doc-outline 同口径",
    ),
) -> dict:
    """文档窗「文档要素」页签按需拉取：只回要素，不重复目录。"""
    task, writing, writing_task_required = _resolve_doc_task_pair(task_id, writing_task_id)
    elements = _collect_doc_elements(writing, task, writing_task_required)
    return {
        "task_id": str(getattr(writing, "id", "") or "") or str(getattr(task, "id", "") or task_id),
        "element_nodes": elements,
        "element_count": len(elements),
        # true：蓝本有多个写作副本且未指定，要素值无法确定真源，需前端带 writing_task_id 重取
        "writing_task_required": bool(writing_task_required),
    }


@router.get("/api/writing/tasks/{task_id}/chapter-picker")
def get_chapter_picker(task_id: str) -> dict:
    """对话勾选树：按蓝本/任务返回可写章节扁平列表（前端组树）。"""
    from report_writing.chat import (
        _chapter_picker_payload,
        _outline_chapter_picker_items,
        partition_blueprint_chapters,
    )
    from report_writing.domain.models import ChatSession

    task = load_task(task_id)
    parts = partition_blueprint_chapters(task)
    meta = _chapter_picker_payload(ChatSession(blueprint_id=task_id), task)
    return {
        **meta,
        "chapters": _outline_chapter_picker_items(task),
        "analyzed_count": len(parts["analyzed"]),
        "unanalyzed_count": len(parts["unanalyzed"]),
    }



def _chapter_writing_config_payload(task, chapter_key: str) -> dict:
    from report_writing.domain.point_items_sync import (
        element_ids_for_chapter_node,
        elements_by_id_from_task,
    )

    ck = (chapter_key or "").strip()
    outline = getattr(task, "outline", None)
    if outline is None:
        raise HTTPException(status_code=404, detail="任务无大纲")
    node = next((n for n in list(outline.chapters or []) if str(getattr(n, "key", "") or "") == ck), None)
    if node is None:
        raise HTTPException(status_code=404, detail=f"章节不存在：{ck}")
    by_id = elements_by_id_from_task(task)
    ch_ids = [str(x).strip() for x in (getattr(node, "element_ids", None) or []) if str(x).strip()]
    from report_writing.infra.config_settings import document_associations_ssot
    from report_writing.services.chapter_element_links import ensure_overlay_and_heal

    tid = str(getattr(task, "id", "") or "")
    # 章级关联：文档关联 SSOT 直读大纲；旧表模式只读补缺（不落盘）
    chapter_element_ids = list(ch_ids)
    if not document_associations_ssot():
        links, _healed = ensure_overlay_and_heal(task, node)
        table_chapter_ids = [
            str(x).strip() for x in list(links.get("chapter_ids") or []) if str(x).strip()
        ]
        if table_chapter_ids:
            chapter_element_ids = table_chapter_ids
    from report_writing.services.config_revision import get_config_revision

    from report_writing.domain.chapter_spec import ensure_spec_html

    return {
        "task_id": tid,
        # key 与 chapter_key 同义：前端目录树 / TreeSelect 统一读 key
        "key": ck,
        "chapter_key": ck,
        "sequence": str(getattr(node, "sequence", "") or ""),
        "title": str(getattr(node, "title", "") or ""),
        "parent": str(getattr(node, "parent", "") or ""),
        "level": int(getattr(node, "level", 1) or 1),
        # 唯一的写作要求字段：富文本（段落=怎么写、列表=写什么）。
        # 存量纯文本在此现场转富文本，不写盘（读接口不产生副作用）。
        "describes": ensure_spec_html(str(getattr(node, "describes", "") or "")),
        "element_ids": chapter_element_ids,
        # 展示并集：勿按名称回补，否则刚取消的要点关联会被「并集」看起来又挂回来
        "element_ids_union": element_ids_for_chapter_node(
            node, elements_by_id=by_id, heal_by_label=False
        ),
        "keywords": [
            str(x).strip()
            for x in list(getattr(node, "keywords", None) or [])
            if str(x).strip()
        ],
        "reference_text": str(getattr(node, "reference_text", "") or ""),
        # 用户手改过参考正文：前端据此提示「分析不会覆盖」
        "reference_text_edited": bool(getattr(node, "reference_text_edited", False)),
        "structure_only": bool(getattr(node, "structure_only", False)),
        "unnumbered": bool(getattr(node, "unnumbered", False)),
        "fixed_output": bool(getattr(node, "fixed_output", False)),
        "compose": str(getattr(node, "compose", "") or ""),
        "presence": str(getattr(node, "presence", "") or ""),
        "repeatable": bool(getattr(node, "repeatable", False)),
        "repeat_group": str(getattr(node, "repeat_group", "") or ""),
        "title_pattern": str(getattr(node, "title_pattern", "") or ""),
        "instance_hint": str(getattr(node, "instance_hint", "") or ""),
        "instance_name": str(getattr(node, "instance_name", "") or ""),
        "from_template_key": str(getattr(node, "from_template_key", "") or ""),
        "materials_expand": bool(getattr(node, "materials_expand", False)),
        "materials_expand_generated": bool(
            getattr(node, "materials_expand_generated", False)
        ),
        "revision": get_config_revision(task),
    }


@router.get("/api/writing/tasks/{task_id}/writing-point-items")
def get_task_writing_point_items(
    task_id: str,
    writing_task_id: str = Query(
        "",
        description="请求库蓝本 bp* 时指定写作副本 w*，避免取到无关任务",
    ),
) -> dict:
    """全章要点/关联真值（直读 TaskStore，供目录刷新单路径对齐）。

    蓝本 id（bp*）无 task.json，会解析到其写作副本；目录结构以副本为准。
    """
    from report_writing.services.writing_task_catalog import (
        is_writing_task_id,
        load_writing_task,
        resolve_writing_task_id_for_blueprint_view,
    )

    resolved_id = task_id
    task = None
    if is_writing_task_id(task_id):
        task = load_task(task_id)
    else:
        # 蓝本/文档 id：优先用调用方指定的写作副本，其次按会话解析
        wid = resolve_writing_task_id_for_blueprint_view(task_id, writing_task_id)
        if wid:
            task = load_writing_task(wid)
            if task is not None:
                resolved_id = wid
        if task is None:
            # 副本不存在时退回蓝本本身（蓝本也可能有自己的目录）
            task = load_task(task_id)
    outline = getattr(task, "outline", None)
    if outline is not None:
        from report_writing.services.chapter_element_links import dump_task_links_from_outline

        # 大纲 JSON（旧缓存）→ 关联表；表回填节点后落库，之后只改表
        if dump_task_links_from_outline(task):
            TaskStore(task_dir(resolved_id)).save(task)
    chapters_out: list[dict] = []
    if outline is not None:
        for node in list(outline.chapters or []):
            key = str(getattr(node, "key", "") or "").strip()
            if not key:
                continue
            try:
                chapters_out.append(_chapter_writing_config_payload(task, key))
            except HTTPException:
                continue
    from report_writing.services.config_revision import get_config_revision

    return {
        "task_id": resolved_id,
        "revision": get_config_revision(task),
        "chapters": chapters_out,
    }


@router.get("/api/writing/tasks/{task_id}/chapters/{chapter_key}/writing-config")
def get_chapter_writing_config(task_id: str, chapter_key: str) -> dict:
    """章节写作配置真值（直读 TaskStore，不经 doc-outline 合并）。"""
    ck = (chapter_key or "").strip()
    if not ck:
        raise HTTPException(status_code=400, detail="需要 chapter_key")
    task = load_task(task_id)
    payload = _chapter_writing_config_payload(task, ck)
    payload["task_id"] = task_id
    return payload


@router.patch("/api/writing/tasks/{task_id}/chapters/{chapter_key}/writing-config")
def patch_chapter_writing_config(task_id: str, chapter_key: str, body: dict) -> dict:
    """只写本章配置（要点/关联/说明），不整树 PUT。revision 不一致返回 409。"""
    from report_writing.chat.writing import _apply_chapter_config
    from report_writing.services.config_revision import (
        bump_config_revision,
        get_config_revision,
        revision_conflicts,
    )
    from report_writing.services.store import TaskStore

    ck = (chapter_key or "").strip()
    if not ck:
        raise HTTPException(status_code=400, detail="需要 chapter_key")
    _reject_blueprint_write(task_id)
    payload = body if isinstance(body, dict) else {}
    task = load_task(task_id)
    if revision_conflicts(task, payload.get("revision")):
        current = _chapter_writing_config_payload(task, ck)
        current["task_id"] = task_id
        raise HTTPException(
            status_code=409,
            detail={
                "code": "revision_conflict",
                "revision": get_config_revision(task),
                "config": current,
            },
        )
    patch = dict(payload)
    patch.pop("revision", None)
    # 关联表 SSOT：未显式要求清空时，空 element_ids 不得清章级关联
    if "element_ids" in patch:
        raw_ids = patch.get("element_ids") or []
        if isinstance(raw_ids, str):
            raw_ids = [raw_ids]
        parsed = [str(x).strip() for x in raw_ids if str(x).strip()]
        explicit_clear = bool(
            patch.get("clear_chapter_element_ids") or patch.get("force_clear_bindings")
        )
        if parsed:
            patch["element_ids"] = parsed
            patch.pop("clear_element_ids", None)
        elif explicit_clear:
            patch["element_ids"] = []
            patch["clear_element_ids"] = True
            patch["clear_chapter_element_ids"] = True
        else:
            # 省略章级写入：可能是保存说明/要点时误带空数组
            patch.pop("element_ids", None)
            patch.pop("clear_element_ids", None)
    try:
        _apply_chapter_config(task, ck, patch)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    bump_config_revision(task)
    TaskStore(task_dir(task_id)).save(task)
    # 可重复章等字段落盘后必须失效目录缓存，否则软刷新用旧 outline 把 title_pattern 盖空
    try:
        from report_writing.services.doc_outline_cache import invalidate_doc_outline_cache

        invalidate_doc_outline_cache(task_id)
        source_bp = str(getattr(task, "source_blueprint_id", "") or "").strip()
        if source_bp:
            invalidate_doc_outline_cache(source_bp)
            invalidate_doc_outline_cache(source_bp, writing_task_id=task_id)
    except Exception:
        pass
    task = load_task(task_id)
    out = _chapter_writing_config_payload(task, ck)
    out["task_id"] = task_id
    return out


@router.post(
    "/api/writing/tasks/{task_id}/chapters/{chapter_key}/sync-to-blueprint"
)
def sync_chapter_to_blueprint(task_id: str, chapter_key: str) -> dict:
    """单章同步到蓝本库：只写这一章，蓝本没有就新增。"""
    from report_writing.chat.writing import sync_chapter_copy_to_library

    ck = (chapter_key or "").strip()
    if not ck:
        raise HTTPException(status_code=400, detail="需要 chapter_key")
    load_task(task_id)
    try:
        bid, _library, info = sync_chapter_copy_to_library(task_root(), task_id, ck)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    try:
        from report_writing.services.doc_outline_cache import invalidate_doc_outline_cache

        invalidate_doc_outline_cache(bid)
        invalidate_doc_outline_cache(bid, writing_task_id=task_id)
    except Exception:
        pass
    return {"task_id": task_id, **info}


@router.post("/api/writing/tasks/{task_id}/fact-store/clear")
def clear_task_fact_store(task_id: str) -> dict:
    """清掉本任务的事实库缓存：只删归因结果，不碰资料、切片与正文。

    事实库文件名带任务域，按 glob 精确删除即可，不会影响引用同一份资料的其它任务。
    """
    from report_writing.services.fact_store_cache import clear_task_stores

    tid = (task_id or "").strip()
    if not tid:
        raise HTTPException(status_code=400, detail="需要 task_id")
    deleted = clear_task_stores(tid)
    return {"task_id": tid, "deleted": deleted}


@router.post("/api/writing/tasks/{task_id}/sync-to-blueprint")
def sync_document_to_blueprint(task_id: str, body: dict) -> dict:
    """整份文档同步到蓝本库：可勾选章节，chapter_keys 为空表示全部可同步章节。

    逐章合并：蓝本已有该章则更新配置，没有则新增；蓝本多出的章保留不删。
    """
    from report_writing.chat.writing import sync_chapters_copy_to_library

    raw_keys = (body or {}).get("chapter_keys")
    keys = (
        [str(k).strip() for k in raw_keys if str(k or "").strip()]
        if isinstance(raw_keys, list)
        else []
    )
    load_task(task_id)
    try:
        bid, _library, items = sync_chapters_copy_to_library(
            task_root(), task_id, keys
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    try:
        from report_writing.services.doc_outline_cache import invalidate_doc_outline_cache

        invalidate_doc_outline_cache(bid)
        invalidate_doc_outline_cache(bid, writing_task_id=task_id)
    except Exception:
        pass
    return {
        "task_id": task_id,
        "blueprint_task_id": bid,
        "items": items,
        "created": sum(1 for item in items if item.get("action") == "created"),
        "updated": sum(1 for item in items if item.get("action") == "updated"),
        "dropped_element_ids": sorted(
            {eid for item in items for eid in list(item.get("dropped_element_ids") or [])}
        ),
    }


@router.put("/api/writing/tasks/{task_id}/elements", response_model=WritingTask)
def put_elements(
    task_id: str,
    body: SaveElementsRequest,
    writing_task_id: str = Query(
        "",
        description="请求库蓝本 bp* 时指定本会话绑定的写作副本 w*，与 doc-outline 读路径保持一致",
    ),
) -> WritingTask:
    """保存要素。蓝本视图必须落到写作副本：读路径要素以副本优先，写库蓝本会被盖上。"""
    from report_writing.services.writing_task_catalog import (
        is_writing_task_id,
        resolve_writing_task_id_for_blueprint_view,
    )

    load_task(task_id)
    target = task_id
    if not is_writing_task_id(task_id):
        wid = resolve_writing_task_id_for_blueprint_view(task_id, writing_task_id)
        if wid and wid != task_id:
            target = wid
    return save_element_nodes(
        task_dir(target), body.elements, replace=bool(body.replace_elements)
    )


def _volatile_target_task_id(task_id: str, writing_task_id: str) -> str:
    """要素落在写作副本上：变动要素预检/确认与 put_elements 用同一目标任务。"""
    from report_writing.services.writing_task_catalog import (
        is_writing_task_id,
        resolve_writing_task_id_for_blueprint_view,
    )

    if is_writing_task_id(task_id):
        return task_id
    wid = resolve_writing_task_id_for_blueprint_view(task_id, writing_task_id)
    return wid or task_id


@router.get("/api/writing/tasks/{task_id}/elements/volatile-pending")
def get_volatile_pending(task_id: str, writing_task_id: str = Query("")) -> dict:
    """开写前预检：返回「上次写完后没改过」的变动要素，前端据此弹确认清单。"""
    from report_writing.domain.elements import pending_volatile_elements, volatile_element_brief

    load_task(task_id)
    target = _volatile_target_task_id(task_id, writing_task_id)
    task = load_task(target)
    return {
        "task_id": target,
        "elements": [volatile_element_brief(node) for node in pending_volatile_elements(task)],
    }


@router.post("/api/writing/tasks/{task_id}/elements/volatile-confirm")
def post_volatile_confirm(
    task_id: str,
    body: dict,
    writing_task_id: str = Query(""),
) -> dict:
    """确认沿用变动要素：清掉上次写作签名，再次开写不再拦截。"""
    from report_writing.domain.elements import confirm_volatile_elements, pending_volatile_elements

    load_task(task_id)
    target = _volatile_target_task_id(task_id, writing_task_id)
    task = load_task(target)
    ids = [str(eid or "").strip() for eid in (body.get("element_ids") or []) if str(eid or "").strip()]
    confirm_volatile_elements(task, ids)
    TaskStore(task_dir(target)).save(task)
    return {"ok": True, "task_id": target, "elements": pending_volatile_elements(task)}


@router.get("/api/writing/tasks/{task_id}/elements/{element_id}/links")
def get_element_links(task_id: str, element_id: str) -> dict:
    from report_writing.chat.element_document_actions import element_link_sites

    task = load_task(task_id)
    return {"element_id": (element_id or "").strip(), "sites": element_link_sites(task, element_id)}


@router.post("/api/writing/tasks/{task_id}/elements/{element_id}/link-chapters")
def post_link_element_chapters(task_id: str, element_id: str, body: dict) -> dict:
    from report_writing.chat.writing import _apply_link_element_to_chapters
    from report_writing.services.store import TaskStore

    keys = body.get("chapter_keys") if isinstance(body, dict) else []
    if not isinstance(keys, list):
        raise HTTPException(status_code=400, detail="chapter_keys 须为数组")
    task = load_task(task_id)
    try:
        labels = _apply_link_element_to_chapters(task, element_id, [str(k) for k in keys])
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    TaskStore(task_dir(task_id)).save(task)
    return {"ok": True, "element_id": (element_id or "").strip(), "chapter_labels": labels}


@router.delete("/api/writing/tasks/{task_id}/chapters/{chapter_key}/elements/{element_id}")
def delete_chapter_element_link(
    task_id: str,
    chapter_key: str,
    element_id: str,
    point_id: str = Query("", description="要点级取消：只清该 point_id 行"),
    point_index: int = Query(-1, description="要点级取消：只清该序号行"),
) -> dict:
    """取消某章与要素的关联（含要点级）；不删除要素节点。空 element_ids 的目录 PUT 不再当取消关联。"""
    from report_writing.chat.writing import _apply_dissociate_chapter_element
    from report_writing.services.store import TaskStore

    task = load_task(task_id)
    try:
        label = _apply_dissociate_chapter_element(
            task,
            chapter_key,
            element_id,
            point_id=point_id,
            point_index=point_index,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    TaskStore(task_dir(task_id)).save(task)
    return {"ok": True, "chapter_label": label, "chapter_key": chapter_key, "element_id": element_id}



@router.put("/api/writing/tasks/{task_id}/spec", response_model=WritingTask)
def put_spec_meta(task_id: str, body: SpecMetaRequest) -> WritingTask:
    ensure_task(task_dir(task_id))
    return save_spec_meta(
        task_dir(task_id),
        title=body.title,
        category=body.category,
        tags=body.tags,
        description=body.description,
    )


@router.put("/api/writing/tasks/{task_id}/project-folders", response_model=WritingTask)
def put_project_folders(task_id: str, body: dict) -> WritingTask:
    """绑定本写作任务的项目资料根；换项目只改这里，不改蓝本要素。"""
    from report_writing.domain.models import ProjectFoldersRequest
    from report_writing.services.store import TaskStore
    from report_writing.services.writing_task_catalog import save_writing_task

    req = ProjectFoldersRequest.model_validate(body or {})
    task = load_task(task_id)
    folders = [str(x).strip() for x in (req.project_folder_ids or []) if str(x).strip()]
    task.project_folder_ids = folders
    task.project_folder_label = str(req.project_folder_label or "").strip()
    directory = task_dir(task_id)
    ensure_task(directory)
    store = TaskStore(directory)
    store.save(task)
    try:
        save_writing_task(task)
    except Exception:
        pass
    try:
        from report_writing.services.doc_outline_cache import invalidate_doc_outline_cache

        invalidate_doc_outline_cache(task_id)
        source_bp = str(getattr(task, "source_blueprint_id", "") or "").strip()
        if source_bp:
            invalidate_doc_outline_cache(source_bp)
    except Exception:
        pass
    return task



def _parse_chapter_keys_form(chapter_keys: str) -> list[str]:
    try:
        keys = json.loads(chapter_keys or "[]")
    except json.JSONDecodeError as error:
        raise HTTPException(status_code=400, detail="chapter_keys 须为 JSON 数组") from error
    if not isinstance(keys, list):
        raise HTTPException(status_code=400, detail="chapter_keys 须为 JSON 数组")
    return [str(item) for item in keys]



@router.post("/api/writing/tasks/{task_id}/study/extract-outline/stream")
async def stream_extract_outline(
    task_id: str,
    chapter_keys: str = Form("[]"),
    template: UploadFile | None = File(None),
    use_sample: bool = Form(False),
) -> StreamingResponse:
    task = load_task(task_id)
    selected = _parse_chapter_keys_form(chapter_keys)
    use_sample_flag = bool(use_sample)
    stored: Path | None = None
    if not use_sample_flag:
        if template is None or not template.filename:
            raise HTTPException(status_code=400, detail="请上传文件，或传 use_sample=true 使用蓝本样本")
        raw = await template.read()
        material_type = normalize_biz_type(task.biz_type or "002")
        _path, stored = _store_template(task_id, material_type, raw, template.filename or "study-template.docx")

    def worker(emit) -> None:
        try:
            # 未勾选章节：从样本生成整本目录（对话向导），不要求先「选章节学习」
            if use_sample_flag and not selected:
                updated = generate_outline_from_sample(
                    task_dir(task_id),
                    use_llm=True,
                    on_event=emit,
                    model=writing_model(),
                )
            elif use_sample_flag:
                updated = extract_outline_from_document(
                    task_dir(task_id),
                    selected,
                    source_text=resolve_sample_text(task),
                    on_event=emit,
                )
            else:
                updated = extract_outline_from_document(
                    task_dir(task_id),
                    selected,
                    template_path=stored,
                    on_event=emit,
                )
        except RuntimeError as error:
            emit({"type": "error", "detail": str(error)})
            return
        emit({"type": "task", "task": updated.to_dict()})

    return sse_response(worker)



def _task_has_outline(task) -> bool:
    return bool(task.outline and (task.outline.chapters or []))


def _unset_outline_confirmed_for_regen(task_id: str) -> None:
    """整本从样本重提前解开确认，与向导 re_extract_outline 一致。"""
    from report_writing.services.store import TaskStore

    store = TaskStore(task_dir(task_id))
    if not store.path.is_dir():
        return
    task = store.load()
    if not getattr(task, "outline_confirmed", False):
        return
    task.outline_confirmed = False
    task.refresh_status()
    store.save(task)


# 同任务禁止并行整本提取（前端 softSync 叠卡时的后端闸门）
_EXTRACT_OUTLINE_LOCKS: dict[str, float] = {}
_EXTRACT_OUTLINE_LOCK_TTL_SEC = 60 * 30


def _try_acquire_extract_outline_lock(task_id: str) -> bool:
    import time

    tid = (task_id or "").strip()
    if not tid:
        return False
    now = time.time()
    stale = [
        key
        for key, started in list(_EXTRACT_OUTLINE_LOCKS.items())
        if now - float(started or 0) > _EXTRACT_OUTLINE_LOCK_TTL_SEC
    ]
    for key in stale:
        _EXTRACT_OUTLINE_LOCKS.pop(key, None)
    if tid in _EXTRACT_OUTLINE_LOCKS:
        return False
    _EXTRACT_OUTLINE_LOCKS[tid] = now
    return True


def _release_extract_outline_lock(task_id: str) -> None:
    _EXTRACT_OUTLINE_LOCKS.pop((task_id or "").strip(), None)


@router.post("/api/writing/tasks/{task_id}/study/extract-outline/text/stream")
def stream_extract_outline_text(task_id: str, body: AutoStudyTextRequest) -> StreamingResponse:
    task = load_task(task_id)
    selected = [str(item) for item in (body.chapter_keys or []) if str(item).strip()]
    use_sample = bool(body.use_sample)
    re_extract = bool(body.re_extract)
    if re_extract and use_sample and not selected:
        _unset_outline_confirmed_for_regen(task_id)
        task = load_task(task_id)
    # 已确认目录时禁止静默整本 regenerate（须 re_extract 或向导先解开确认）
    block_full_regen = bool(
        use_sample
        and not selected
        and not re_extract
        and getattr(task, "outline_confirmed", False)
        and _task_has_outline(task)
    )
    full_sample = bool(use_sample and not selected)
    if full_sample and not _try_acquire_extract_outline_lock(task_id):
        def busy_worker(emit) -> None:
            emit(
                {
                    "type": "error",
                    "detail": "目录正在提取中，请勿重复触发。等当前进度完成后再操作。",
                }
            )

        return sse_response(busy_worker)

    def worker(emit) -> None:
        updated = None
        try:
            if block_full_regen:
                emit(
                    {
                        "type": "error",
                        "detail": "目录已确认。若要重提，请先点「重新提取目录」。",
                    }
                )
                return
            # 未勾选章节：从样本生成整本目录（对话向导），与蓝本页「依据样本生成大纲」一致
            if use_sample and not selected:
                from report_writing.services.task_ids import is_writing_task_id

                stage_pending = bool(
                    re_extract
                    and is_writing_task_id(task_id)
                    and _task_has_outline(load_task(task_id))
                )
                updated = generate_outline_from_sample(
                    task_dir(task_id),
                    use_llm=bool(body.use_llm),
                    on_event=emit,
                    model=writing_model(),
                    stage_pending=stage_pending,
                )
            else:
                source = body.text or ""
                if use_sample:
                    source = resolve_sample_text(task)
                updated = extract_outline_from_document(
                    task_dir(task_id),
                    selected,
                    source_text=source,
                    on_event=emit,
                )
            if updated is not None:
                emit({"type": "task", "task": updated.to_dict()})
        except RuntimeError as error:
            emit({"type": "error", "detail": str(error)})
        finally:
            if full_sample:
                _release_extract_outline_lock(task_id)

    return sse_response(worker)



@router.post("/api/writing/tasks/{task_id}/study/confirm-outline", response_model=WritingTask)
def post_confirm_outline_extract(task_id: str, body: ConfirmOutlineExtractRequest) -> WritingTask:
    """同步确认目录；若 continue_study=true 会接着学要点（耗时可改用 stream）。"""
    load_task(task_id)
    try:
        return confirm_outline_extract(
            task_dir(task_id),
            body.drafts or None,
            apply_outline=body.apply_outline,
            continue_study=body.continue_study,
        )
    except RuntimeError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error



@router.post("/api/writing/tasks/{task_id}/study/confirm-outline/stream")
def stream_confirm_outline_extract(task_id: str, body: ConfirmOutlineExtractRequest) -> StreamingResponse:
    """确认目录后按最新目录流式学习要点。"""
    load_task(task_id)

    def worker(emit) -> None:
        try:
            updated = confirm_outline_extract(
                task_dir(task_id),
                body.drafts or None,
                apply_outline=body.apply_outline,
                continue_study=body.continue_study,
                on_event=emit,
            )
        except RuntimeError as error:
            emit({"type": "error", "detail": str(error)})
            return
        emit({"type": "task", "task": updated.to_dict()})

    return sse_response(worker)



@router.post("/api/writing/tasks/{task_id}/study/points/stream")
async def stream_study_points(
    task_id: str,
    chapter_keys: str = Form("[]"),
    template: UploadFile | None = File(None),
) -> StreamingResponse:
    load_task(task_id)
    selected = _parse_chapter_keys_form(chapter_keys)
    stored = None
    if template is not None and template.filename:
        raw = await template.read()
        if raw:
            material_type = normalize_biz_type(load_task(task_id).biz_type or "002")
            _path, stored = _store_template(
                task_id, material_type, raw, template.filename or "study-template.docx"
            )

    def worker(emit) -> None:
        try:
            updated = auto_study_selected_chapters(
                task_dir(task_id),
                selected,
                template_path=stored,
                on_event=emit,
                model=writing_model(),
                # 用户上传了样板文件：本就是要按它重算，不能因为已有要点被跳过
                force=True,
            )
        except RuntimeError as error:
            emit({"type": "error", "detail": str(error)})
            return
        emit({"type": "task", "task": updated.to_dict()})

    return sse_response(worker)



# 同一任务、同一批章节的学习请求去重：前端有进程内锁，这里兜住多标签页/多客户端
# 同时开跑的情况（重复请求只回一条提示，不再跑第二遍模型）。P239
_STUDY_RUN_LOCK = threading.Lock()
_STUDY_RUNS_INFLIGHT: set[str] = set()
_STUDY_RUNS_FINISHED: dict[str, float] = {}
_STUDY_RUN_TTL = 10.0


def _study_run_key(task_id: str, selected: list[str]) -> str:
    return f"{task_id}|{','.join(sorted(selected))}"


def _claim_study_run(key: str) -> bool:
    with _STUDY_RUN_LOCK:
        if key in _STUDY_RUNS_INFLIGHT:
            return False
        finished = _STUDY_RUNS_FINISHED.get(key)
        if finished is not None and time.monotonic() - finished < _STUDY_RUN_TTL:
            return False
        _STUDY_RUNS_INFLIGHT.add(key)
        return True


def _release_study_run(key: str) -> None:
    with _STUDY_RUN_LOCK:
        if key not in _STUDY_RUNS_INFLIGHT:
            return
        _STUDY_RUNS_INFLIGHT.discard(key)
        _STUDY_RUNS_FINISHED[key] = time.monotonic()
        cutoff = time.monotonic() - _STUDY_RUN_TTL
        for old_key, at in list(_STUDY_RUNS_FINISHED.items()):
            if at < cutoff:
                _STUDY_RUNS_FINISHED.pop(old_key, None)


@router.post("/api/writing/tasks/{task_id}/study/points/text/stream")
def stream_study_points_text(task_id: str, body: AutoStudyTextRequest) -> StreamingResponse:
    task = load_task(task_id)
    selected = [str(item) for item in (body.chapter_keys or []) if str(item).strip()]
    source = body.text or ""
    if body.use_sample:
        try:
            source = resolve_sample_text(task)
        except RuntimeError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    run_key = _study_run_key(task_id, selected)
    # 只有自动触发需要这层去重；用户显式重学不能被窗口拦住
    if not body.user_initiated and not _claim_study_run(run_key):
        def skipped(emit) -> None:
            emit({"type": "process", "message": "同一批章节正在分析中，已跳过重复请求"})

        return sse_response(skipped)

    def worker(emit) -> None:
        try:
            updated = auto_study_selected_chapters(
                task_dir(task_id),
                selected,
                source_text=source,
                on_event=emit,
                model=writing_model(),
                force=body.force,
                user_initiated=body.user_initiated,
            )
        except RuntimeError as error:
            emit({"type": "error", "detail": str(error)})
            return
        finally:
            if not body.user_initiated:
                _release_study_run(run_key)
        emit({"type": "task", "task": updated.to_dict()})

    return sse_response(worker)


# 兼容旧路径：auto-study → 仅学要点；extract 请走 study/extract-outline

@router.post("/api/writing/tasks/{task_id}/auto-study", response_model=WritingTask)
async def post_auto_study(
    task_id: str,
    chapter_keys: str = Form("[]"),
    template: UploadFile = File(...),
) -> WritingTask:
    load_task(task_id)
    selected = _parse_chapter_keys_form(chapter_keys)
    raw = await template.read()
    material_type = normalize_biz_type(load_task(task_id).biz_type or "002")
    _path, stored = _store_template(task_id, material_type, raw, template.filename or "study-template.docx")
    try:
        return auto_study_selected_chapters(
            task_dir(task_id),
            selected,
            template_path=stored,
            model=writing_model(),
            force=True,
        )
    except RuntimeError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error



@router.post("/api/writing/tasks/{task_id}/auto-study/stream")
async def stream_auto_study(
    task_id: str,
    chapter_keys: str = Form("[]"),
    template: UploadFile = File(...),
) -> StreamingResponse:
    return await stream_study_points(task_id, chapter_keys=chapter_keys, template=template)



@router.post("/api/writing/tasks/{task_id}/auto-study/text/stream")
def stream_auto_study_text(task_id: str, body: AutoStudyTextRequest) -> StreamingResponse:
    return stream_study_points_text(task_id, body)



@router.post("/api/writing/tasks/{task_id}/auto-study/confirm", response_model=WritingTask)
def post_auto_study_confirm(task_id: str, body: AutoStudyConfirmRequest) -> WritingTask:
    load_task(task_id)
    try:
        return confirm_auto_study(task_dir(task_id), body.drafts or None)
    except RuntimeError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error



@router.post("/api/writing/tasks/{task_id}/chapters/run", response_model=WritingTask)
def post_run_chapters(task_id: str, body: RunChaptersRequest) -> WritingTask:
    load_task(task_id)
    from report_writing.domain.elements import VolatileElementsPending, volatile_element_brief

    try:
        return run_chapters(
            task_dir(task_id),
            chapter_key=body.chapter_key,
            include_children=body.include_children,
            chapter_keys=body.chapter_keys or None,
            robot_id=body.robot_id or "",
            model=writing_model(),
        )
    except VolatileElementsPending as error:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "volatile_elements_pending",
                "elements": [volatile_element_brief(node) for node in error.elements],
            },
        ) from error
    except RuntimeError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error



@router.post("/api/writing/tasks/{task_id}/chapters/run/stream")
def stream_run_chapters(task_id: str, body: RunChaptersRequest) -> StreamingResponse:
    load_task(task_id)
    from report_writing.domain.elements import VolatileElementsPending, volatile_element_brief

    def worker(emit) -> None:
        try:
            updated = run_chapters(
                task_dir(task_id),
                chapter_key=body.chapter_key,
                include_children=body.include_children,
                chapter_keys=body.chapter_keys or None,
                robot_id=body.robot_id or "",
                on_event=emit,
                model=writing_model(),
            )
        except VolatileElementsPending as error:
            emit(
                {
                    "type": "volatile_elements_pending",
                    "elements": [volatile_element_brief(node) for node in error.elements],
                }
            )
            return
        except RuntimeError as error:
            emit({"type": "error", "detail": str(error)})
            return
        emit({"type": "task", "task": updated.to_dict()})

    return sse_response(worker)



@router.post("/api/writing/tasks/{task_id}/rerun", response_model=WritingTask)
def post_rerun(task_id: str) -> WritingTask:
    task = load_task(task_id)
    dataset = Path(task.dataset_dir) if task.dataset_dir else None
    return rerun_chapter(
        task_dir(task_id), Path(task.template_path), dataset, model=writing_model()
    )



@router.post("/api/writing/tasks/{task_id}/rerun/stream")
def stream_rerun(task_id: str) -> StreamingResponse:
    task = load_task(task_id)
    dataset = Path(task.dataset_dir) if task.dataset_dir else None

    def worker(emit) -> None:
        updated = rerun_chapter(
            task_dir(task_id), Path(task.template_path), dataset, emit, model=writing_model()
        )
        emit({"type": "task", "task": updated.to_dict()})

    return sse_response(worker)



@router.post("/api/writing/tasks/{task_id}/chapters/{chapter_key}/boilerplate")
def post_chapter_boilerplate(
    task_id: str, chapter_key: str, body: GenerateBoilerplateRequest | None = None
) -> dict:
    from report_writing.chat.actions import apply_chapter_boilerplate
    from report_writing.services.doc_outline_cache import invalidate_doc_outline_cache

    req = body or GenerateBoilerplateRequest()
    task = load_task(task_id)
    store = TaskStore(task_dir(task_id))
    try:
        result = apply_chapter_boilerplate(
            task,
            chapter_key,
            req.source_text,
            model=writing_model(),
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    store.save(task)
    invalidate_doc_outline_cache(task_id)
    source_bp = str(getattr(task, "source_blueprint_id", "") or "").strip()
    if source_bp:
        invalidate_doc_outline_cache(source_bp)
    return result


@router.post("/api/writing/tasks/{task_id}/chapters/{chapter_key}/confirm", response_model=WritingTask)
def post_confirm(task_id: str, chapter_key: str, body: ConfirmChapterRequest) -> WritingTask:
    task = load_task(task_id)
    try:
        return confirm_chapter(
            task_dir(task_id),
            Path(task.template_path),
            Path(task.dataset_dir),
            chapter_key,
            body.decision,
            body.text,
            body.comment,
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail=f"章节不存在: {error}") from error
    except RuntimeError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error



@router.get("/api/writing/tasks/{task_id}/export", response_model=ConfirmedExport)
def get_export(task_id: str) -> ConfirmedExport:
    return ConfirmedExport.model_validate(export_confirmed(load_task(task_id)))



@router.get("/api/writing/studies", response_model=list[StudiedTemplate])
def list_studies(biz_type: str) -> list[StudiedTemplate]:
    try:
        material_type = normalize_biz_type(biz_type)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return open_library(task_root() / "cache").list_studies(material_type)



@router.post("/api/writing/tasks/use-study", response_model=WritingTask)
def post_use_study(body: UseStudyRequest) -> WritingTask:
    try:
        return adopt_study(
            task_dir(body.task_id),
            task_root() / "cache",
            body.biz_type,
            body.sample_id,
            body.sample_version,
        )
    except RuntimeError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error



@router.get("/api/writing/samples/{sample_id}/{version}", response_model=SampleDocument)
def get_sample(sample_id: str, version: str) -> SampleDocument:
    sample = open_library(task_root() / "cache").load_sample(sample_id, version)
    if sample is None:
        raise HTTPException(status_code=404, detail="样板不存在")
    return sample



@router.get("/api/writing/samples/{sample_id}/{version}/study", response_model=StudyRecord)
def get_study(sample_id: str, version: str) -> StudyRecord:
    record = open_library(task_root() / "cache").load_study(sample_id, version)
    if record is None:
        raise HTTPException(status_code=404, detail="书写要求不存在")
    return record



def _store_template(task_id: str, biz_type: str, raw: bytes, filename: str) -> tuple[Path, Path]:
    suffix = Path(filename).suffix.lower()
    if suffix not in {".pdf", ".doc", ".docx"}:
        raise HTTPException(status_code=400, detail="模版请上传 PDF 或 Word（.docx）")
    directory = task_root() / "uploads" / task_id / "templates" / biz_type
    directory.mkdir(parents=True, exist_ok=True)
    source = directory / _safe_name(filename)
    source.write_bytes(raw)
    version = hashlib.sha256(raw).hexdigest()[:16]
    path = directory / "template.json"
    try:
        from report_writing.services.documents import template_document

        parsed = template_document(source, biz_type, version)
    except ValueError:
        # 目录先行流程允许先只落盘原文，确认目录后再切章
        parsed = {
            "id": f"{biz_type}-{source.stem}",
            "version": version,
            "title": source.stem,
            "biz_type": biz_type,
            "chapters": [],
        }
    path.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
    return path, source



