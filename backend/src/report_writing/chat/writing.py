"""Chat orchestration helpers."""

from __future__ import annotations

import copy
import json
import logging
import re
import secrets
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

from report_writing.services.chat_session import load_or_create, save_session
from report_writing.controller import (
    confirm_outline,
    ensure_task,
    outline_from_pasted_text,
    save_outline,
    save_spec_meta,
)
from report_writing.domain.models import (
    ChapterStatus,
    ChatActionPayload,
    ChatPayload,
    ChatCard,
    ChatMessage,
    ChatPhase,
    ChatRequest,
    ChatResponse,
    ChatSession,
    HumanDecision,
    OutlineNode,
    TaskStatus,
    WritingTask,
)
from report_writing.domain.outline_placeholder import is_materials_placeholder
from report_writing.services.robots import (
    get_robot,
    match_blueprints_with_agent,
    resolve_prompt,
    search_blueprints,
)
from report_writing.services.store import TaskStore

_log = logging.getLogger("report_writing.chat")

InvokeFn = Callable[[str, str], str]
EmitFn = Callable[[dict[str, Any]], None]
StreamModelFn = Callable[[str, str], Iterable[str]]

def _normalize_writing_pace(value: Any) -> str:
    from report_writing.chat.helpers import WRITING_PACE_BATCH, WRITING_PACE_STEP
    text = str(value or "").strip().lower()
    if text in {WRITING_PACE_BATCH, "all", "full", "全部", "批量"}:
        return WRITING_PACE_BATCH
    if text in {WRITING_PACE_STEP, "chapter", "one", "逐章", "逐步"}:
        return WRITING_PACE_STEP
    return ""


def _session_writing_pace(session: ChatSession) -> str:
    return _normalize_writing_pace((session.freeform or {}).get("writing_pace"))


def writing_batch_scope(task_id: str, chapter_keys: list[str]) -> str:
    tid = str(task_id or "").strip()
    keys = sorted({str(k).strip() for k in (chapter_keys or []) if str(k).strip()})
    return f"{tid}|{','.join(keys)}"


def pace_resolved_for_scope(session: ChatSession, scope: str) -> bool:
    if not scope:
        return False
    ff = dict(session.freeform or {})
    if str(ff.get("writing_pace_scope") or "").strip() != scope:
        return False
    return bool(_normalize_writing_pace(ff.get("writing_pace")))


def remember_writing_pace_choice(session: ChatSession, *, scope: str, pace: str) -> None:
    ff = dict(session.freeform or {})
    ff["writing_pace"] = _normalize_writing_pace(pace) or WRITING_PACE_BATCH
    ff["writing_pace_scope"] = str(scope or "").strip()
    session.freeform = ff


def maybe_offer_writing_pace_clarify(
    session: ChatSession,
    chapter_keys: list[str],
    *,
    writing_pace: str = "",
    task_id_hint: str = "",
) -> tuple[str, list[ChatCard]] | None:
    """多章且本轮未选定节奏时返回澄清卡片。"""
    from report_writing.chat.clarify_flow import build_writing_pace_clarify

    keys = [str(k).strip() for k in (chapter_keys or []) if str(k).strip()]
    if len(keys) < 2:
        return None
    if _normalize_writing_pace(writing_pace):
        scope = writing_batch_scope(task_id_hint or session.task_id or session.blueprint_id, keys)
        remember_writing_pace_choice(session, scope=scope, pace=writing_pace)
        return None
    scope = writing_batch_scope(task_id_hint or session.task_id or session.blueprint_id, keys)
    if pace_resolved_for_scope(session, scope):
        return None
    return build_writing_pace_clarify(
        session,
        chapter_keys=keys,
        task_id=task_id_hint or str(session.task_id or "").strip(),
    )


def _chapter_needs_write(task: WritingTask, key: str) -> bool:
    chapter = next((c for c in (task.chapters or []) if c.key == key), None)
    if chapter is None:
        return True
    if chapter.status == ChapterStatus.PENDING:
        return True
    # 占位章被历史链路误标 SKIPPED 时仍要进待写列表，否则位置闸门永远轮不到它（P126）
    node = next(
        (n for n in ((task.outline.chapters if task.outline else None) or []) if n.key == key),
        None,
    )
    return chapter.status == ChapterStatus.SKIPPED and bool(
        node is not None and is_materials_placeholder(node)
    )


def _pending_write_keys(task: WritingTask) -> list[str]:
    return [key for key in _writing_chapter_keys(task) if _chapter_needs_write(task, key)]


def materials_expand_gate_before(task: WritingTask, next_write_key: str) -> str:
    """仅当「下一章本身」是占位章时才展开。

    写到哪儿运行哪儿：点写 2.3.4.4 就只写该章，不因目录前面还有未展开占位章而提前拦截。
    顺序写作轮到占位章 key 时再走检索→确认→展开。
    """
    target = str(next_write_key or "").strip()
    if not target or task.outline is None:
        return ""
    node = next(
        (
            n
            for n in list(task.outline.chapters or [])
            if str(getattr(n, "key", "") or "").strip() == target
        ),
        None,
    )
    if node is None:
        return ""
    if bool(getattr(node, "materials_expand", False)):
        return target
    return ""


def sync_session_phase_from_task(session: ChatSession, task: WritingTask) -> None:
    """会话 phase 跟任务真实流水线对齐：没有章在写就不要停在「写作中」。"""
    task.refresh_status()
    st = task.status.value if hasattr(task.status, "value") else str(task.status)
    if st == TaskStatus.RUNNING.value:
        session.phase = ChatPhase.WRITING.value
    elif st in {TaskStatus.AWAITING_CONFIRM.value, TaskStatus.COMPLETED.value}:
        session.phase = ChatPhase.CONFIRM_EXPORT.value
    elif st == TaskStatus.STUDYING.value:
        session.phase = ChatPhase.CREATE_HANDOFF.value
    else:
        session.phase = ChatPhase.READY_TO_WRITE.value


def _chapter_write_label(task: WritingTask, key: str) -> str:
    seq = ""
    title = ""
    if task.outline is not None:
        node = next((n for n in task.outline.chapters if n.key == key), None)
        if node is not None:
            seq = str(getattr(node, "sequence", "") or "").strip()
            title = str(getattr(node, "title", "") or "").strip()
    if not title:
        chapter = next((c for c in (task.chapters or []) if c.key == key), None)
        state_title = str(getattr(chapter, "title", "") or "").strip() if chapter else ""
        if state_title and state_title != key and "_" not in state_title:
            title = state_title
    title = title or "本章"
    return f"{seq} {title}".strip() if seq else title


def _check_result_note(result: dict) -> str:
    """把检查结论压成一行过程说明。

    check 事件只带 `action/reason/comments`，没有 `note`/`detail`，过程条曾经只剩
    「检查 · 完成 · 章名」，用户看不到检出了什么缺陷，也不知道下一轮为什么又开始重写。
    """
    action = str(result.get("action") or "").strip()
    reason = str(result.get("reason") or "").strip()
    comments = result.get("comments") if isinstance(result.get("comments"), list) else []
    first = ""
    for item in comments:
        text = (
            item.get("message")
            if isinstance(item, dict)
            else getattr(item, "message", "")
        )
        first = str(text or "").strip()
        if first:
            break
    if action == "accept":
        # reason 里可能带着「资料缺口按现有资料定稿」这类说明，不能写成未发现缺陷
        return f"已通过（附说明）：{reason}" if reason else "未发现缺陷"
    if action == "needs_human":
        detail = reason or first
        return f"需人工确认：{detail}" if detail else "需人工确认"
    if action == "search":
        # 资料缺陷单独一类：过程条说清是「缺资料、下一轮重新检索」，不是写法错误
        detail = (reason or first)[:120]
        head = f"检出 {len(comments)} 处资料缺口" if comments else "资料缺口"
        return f"{head}：{detail}" if detail else head
    if action == "revise":
        # 过程条只放一行：缺陷明细在章节检查面板里看，这里只给第一条做提示
        detail = (reason or first)[:120]
        head = f"检出 {len(comments)} 处缺陷" if comments else "检出缺陷"
        return f"{head}：{detail}" if detail else head
    return reason[:120]


def emit_chat_writing_step(
    emit: EmitFn | None,
    event: dict,
    *,
    task_id: str = "",
    chapter_title: str = "",
) -> dict:
    """首写 / 重写共用：step 事件 + 会话虚线过程行（检索/通读/写作/检查/要点）。"""
    from report_writing.chat.helpers import _STEP_LABEL, _emit, _emit_process

    out = dict(event or {})
    if task_id and not out.get("task_id"):
        out["task_id"] = task_id
    title = str(out.get("title") or chapter_title or out.get("chapter") or "").strip()
    if chapter_title and (not title or title == out.get("chapter") or "_" in title):
        title = chapter_title
        out["title"] = title
    _emit(emit, out)
    if out.get("type") != "step":
        return out
    step = str(out.get("step") or "")
    status = str(out.get("status") or "")
    label = _STEP_LABEL.get(step, step or "步骤")
    status_cn = {"running": "进行中", "done": "完成", "skipped": "跳过", "error": "失败"}.get(
        status, status
    )
    result = out.get("result") if isinstance(out.get("result"), dict) else {}
    note = str((result or {}).get("note") or "").strip()
    if not note and step == "check" and status == "done":
        note = _check_result_note(result or {})
    detail = str((result or {}).get("detail") or "").strip()
    tip = f"　{label} · {status_cn}" + (f" · {title}" if title else "")
    if detail:
        # 逐轮细则（滑窗填写等）：只发细则行，不再重复「写作 · 进行中 · 章名」，
        # 否则每轮都刷一条同样的状态行，卡片会被撑满且看不出版本差异。
        _emit_process(
            emit,
            detail,
            step=step,
            status=status,
            chapter=out.get("chapter") or "",
            task_id=out.get("task_id") or task_id or "",
        )
        if note:
            # 细则之外还有结论（如检查缺陷）时必须单独补一行，不能因为带了 detail
            # 就把 note 整条丢掉（P161）
            _emit_process(
                emit,
                f"{tip} {note}",
                step=step,
                status=status,
                chapter=out.get("chapter") or "",
                task_id=out.get("task_id") or task_id or "",
            )
    else:
        if note:
            tip = f"{tip} {note}"
        _emit_process(
            emit,
            tip,
            step=step,
            status=status,
            chapter=out.get("chapter") or "",
            task_id=out.get("task_id") or task_id or "",
        )
    if step == "search" and status in {"done", "skipped"}:
        from report_writing.chat.helpers import emit_search_element_lines

        emit_search_element_lines(emit, result or {})
    if step == "write" and status == "running":
        from report_writing.chat.helpers import emit_write_points_lines

        emit_write_points_lines(emit, result or {})
    return out


def _task_has_remaining_write(task: WritingTask) -> bool:
    """还有没写完的章（确认/跳过之外都算），用于判断暂停是否还有意义。"""
    return any(
        chapter.status not in {ChapterStatus.CONFIRMED, ChapterStatus.SKIPPED}
        for chapter in (task.chapters or [])
    )


def _finalize_task_pause(
    home: Path,
    session: ChatSession,
    writing: WritingTask,
    *,
    emit: EmitFn | None,
    events: list[dict],
    requested: bool = False,
) -> WritingTask | None:
    """整份任务落成暂停态：保留待写章，已写完的章照常同步。

    返回暂停后的任务；没有待写章（已全部写完）返回 None，让调用方按正常收尾。
    """
    from report_writing.chat.cards import _progress_and_confirm_cards
    from report_writing.chat.helpers import _emit, _emit_process
    from report_writing.services.store import TaskStore
    from report_writing.services.task_chapters import sync_confirmed_chapters
    from report_writing.services.writing_pause import (
        is_task_writing_paused,
        pause_task_writing,
        resume_task_writing,
    )

    task_dir = home / "tasks" / writing.id
    marker = is_task_writing_paused(task_dir)
    if not marker and not requested:
        return None
    if requested and not marker:
        pause_task_writing(task_dir, session_id=session.id)
    try:
        task = TaskStore(task_dir).load()
    except Exception as error:
        _log.warning("pause reload task %s failed: %s", writing.id, error)
        task = writing
    if not _task_has_remaining_write(task):
        # 最后一章已经写完：暂停没有可停的章，清掉标记按正常收尾
        resume_task_writing(task_dir)
        task.pause_requested = False
        task.refresh_status()
        TaskStore(task_dir).save(task)
        return None
    task.pause_requested = True
    try:
        sync_confirmed_chapters(task)
    except Exception as error:
        _log.warning("pause sync chapters failed: %s", error)
    task.refresh_status()
    TaskStore(task_dir).save(task)
    session.freeform = {**(session.freeform or {}), "writing_paused": True}
    cards_now = _progress_and_confirm_cards(task, pace=_session_writing_pace(session))
    paused = {
        "type": "writing_paused",
        "task_id": task.id,
        "cards": [c.to_dict() for c in cards_now],
    }
    events.append(paused)
    _emit(emit, paused)
    _emit_process(emit, "写作已暂停；已确认的章节已写入数据库，剩余章节不会自动开写。")
    return task


def _run_writing_keys(
    home: Path,
    session: ChatSession,
    writing: WritingTask,
    keys: list[str],
    *,
    emit: EmitFn | None = None,
    model=None,
) -> tuple[WritingTask, list[dict]]:
    from report_writing.chat.cards import (
        _chapter_draft_text,
        _chapter_progress_row,
        _progress_and_confirm_cards,
    )
    from report_writing.chat.helpers import WRITING_PACE_STEP, _emit, _emit_process
    events: list[dict] = []
    run_keys = [str(k).strip() for k in (keys or []) if str(k).strip()]
    total = len(run_keys) or 1

    def on_event(event: dict) -> None:
        # 正文增量只做实时推送：逐条存进 events 会把整章正文灌进会话记录
        if str(event.get("type") or "") == "token":
            _emit(emit, event)
            return
        events.append(
            emit_chat_writing_step(emit, event, task_id=str(getattr(writing, "id", "") or ""))
        )

    from report_writing.services.writing_cancel import is_writing_cancelled
    from report_writing.services.writing_pause import is_task_writing_paused

    try:
        from report_writing.chat.session_goal import apply_session_goal_to_task
        from report_writing.services.pipeline import run_chapters
        from report_writing.services.store import TaskStore

        # 开写时强制注入一次；之后用户清空补充提示词不再被重试写回
        if apply_session_goal_to_task(session, writing, force=True):
            TaskStore(home / "tasks" / writing.id).save(writing)
            from report_writing.services.doc_outline_cache import invalidate_doc_outline_cache

            invalidate_doc_outline_cache(writing.id)
        from report_writing.chat.writing_brief import attach_dialogue_content_basis

        attach_dialogue_content_basis(session, writing)
        TaskStore(home / "tasks" / writing.id).save(writing)

        # 变动要素：批次开写前统一预检一次。未确认就不进入写作循环，
        # 否则每章都会被 pipeline 拦成失败，用户只看到一串报错。
        from report_writing.domain.elements import (
            VolatileElementsPending,
            pending_volatile_elements,
            volatile_element_brief,
        )

        pending_volatile = pending_volatile_elements(writing)
        if pending_volatile:
            names = "、".join(f"「{str(node.name or node.id)}」" for node in pending_volatile)
            notice = {
                "type": "process",
                "message": f"变动要素{names}自上次写作后没有更新。请先修改数据或确认沿用，再开始写作。",
            }
            events.append(notice)
            _emit(emit, notice)
            gate = {
                "type": "volatile_elements_pending",
                "task_id": writing.id,
                "elements": [volatile_element_brief(node) for node in pending_volatile],
            }
            events.append(gate)
            _emit(emit, gate)
            return writing, events

        for key in run_keys:
            if is_writing_cancelled(session.id) or is_task_writing_paused(
                home / "tasks" / writing.id
            ):
                paused_task = _finalize_task_pause(
                    home,
                    session,
                    writing,
                    emit=emit,
                    events=events,
                    requested=is_writing_cancelled(session.id),
                )
                if paused_task is not None:
                    return paused_task, events
                # 没有待写章：暂停没有意义，按正常流程收尾
                break
            # 占位章闸门：写作顺序碰到 materials_expand 时先提取目录，对话确认后再继续
            gate_key = materials_expand_gate_before(writing, key)
            if gate_key:
                from report_writing.chat.actions import build_materials_expand_confirm_bundle
                from report_writing.controller import propose_materials_expand_for_task

                gate_label = _chapter_write_label(writing, gate_key)

                def _mx_gate_emit(ev: dict) -> None:
                    events.append(ev)
                    _emit(emit, ev)

                try:
                    writing, pending = propose_materials_expand_for_task(
                        home / "tasks" / writing.id,
                        gate_key,
                        on_event=_mx_gate_emit,
                    )
                except Exception as gate_err:
                    _log.warning("materials expand propose failed: %s", gate_err)
                    err = {
                        "type": "error",
                        "detail": f"占位章展开失败：{gate_err}",
                        "task_id": writing.id,
                    }
                    events.append(err)
                    _emit(emit, err)
                    _emit_process(emit, f"▶ 占位章展开失败：{gate_err}")
                    break
                remaining = [str(k).strip() for k in run_keys[run_keys.index(key) :] if str(k).strip()]
                session.freeform = {
                    **(session.freeform or {}),
                    "write_chapter_keys": remaining,
                    "materials_expand_resume": True,
                    "materials_expand_placeholder": gate_key,
                    # 顺序写作撞上占位：确认后还要续写本轮剩余章，不是只写新展开章
                    "materials_expand_only": False,
                }
                session.phase = ChatPhase.WRITING.value
                reply, cards = build_materials_expand_confirm_bundle(
                    writing.id,
                    pending,
                    task=writing,
                    auto_from_writing=True,
                    materials_expand_only=False,
                )
                gate_ev = {
                    "type": "materials_expand_gate",
                    "task_id": writing.id,
                    "placeholder_key": gate_key,
                    "title": gate_label,
                    "reply": reply,
                    "cards": [c.to_dict() for c in cards],
                }
                events.append(gate_ev)
                _emit(emit, gate_ev)
                # 闸门暂停：不再发 run_done，避免前端当成整轮写完
                return writing, events
            index = run_keys.index(key) + 1
            label = _chapter_write_label(writing, key)
            start_ev = {
                "type": "chapter_start",
                "task_id": writing.id,
                "chapter": key,
                "title": label,
                "index": index,
                "total": total,
            }
            events.append(start_ev)
            _emit(emit, start_ev)

            from report_writing.chat.writing_supplement_check import (
                load_registry,
                save_registry,
                snapshot_chapter_gaps_at_write,
            )

            reg = load_registry(session)
            snapshot_chapter_gaps_at_write(reg, key)
            save_registry(session, reg)

            from report_writing.services.writing_lease import clear_writing_lease

            try:
                writing = run_chapters(
                    home / "tasks" / writing.id,
                    chapter_keys=[key],
                    robot_id=session.robot_id or "",
                    on_event=on_event,
                    model=model,
                    force_rerun=True,
                )
            except VolatileElementsPending as gate_err:
                # 预检后才被改回旧值/另一终端刚写过：整批停下，不再把后面章节写成失败
                names = "、".join(f"「{str(n.name or n.id)}」" for n in gate_err.elements)
                notice = {
                    "type": "process",
                    "message": f"变动要素{names}自上次写作后没有更新。请先修改数据或确认沿用，再开始写作。",
                }
                events.append(notice)
                _emit(emit, notice)
                gate = {
                    "type": "volatile_elements_pending",
                    "task_id": writing.id,
                    "elements": [volatile_element_brief(n) for n in gate_err.elements],
                }
                events.append(gate)
                _emit(emit, gate)
                return writing, events
            except Exception as chapter_err:
                # 单章失败不能带走整批：模型服务抖动一次，后面勾选的章原本会全跳过（P286）。
                # 记成待人工，正文进度保留，用户可稍后单独重试这一章。
                _log.exception("chapter %s failed: %s", key, chapter_err)
                from report_writing.chat.helpers import _load_task

                failed = _load_task(home, writing.id) or writing
                try:
                    failed_state = failed.chapter(key)
                except KeyError:
                    failed_state = next(
                        (c for c in (failed.chapters or []) if c.key == key), None
                    )
                if failed_state is not None:
                    failed_state.status = ChapterStatus.NEEDS_HUMAN
                    failed_state.human_note = failed_state.human_note or (
                        f"本章中途失败：{chapter_err}"
                    )
                    failed.refresh_status()
                    TaskStore(home / "tasks" / failed.id).save(failed)
                writing = failed
                err = {
                    "type": "error",
                    "detail": f"「{label}」写入失败：{chapter_err}",
                    "task_id": writing.id,
                    "chapter": key,
                }
                events.append(err)
                _emit(emit, err)
                _emit_process(
                    emit,
                    f"⚠ 「{label}」写入失败：{chapter_err}。已跳过本章，其余章继续；可稍后重试本章。",
                    chapter=key,
                    task_id=writing.id,
                )
                continue
            finally:
                # 正常结束/失败都释放租约：下次重写立即可用，不必等过期
                clear_writing_lease(home / "tasks" / writing.id)
                # 中断或提前返回时本章可能还停在 writing：立刻退回待写，
                # 不能等轮询/重启时再回收，页面上不允许长期挂「写作中」。
                from report_writing.chat.helpers import _load_task
                from report_writing.services.writing_lease import reset_chapter_if_stuck

                latest = _load_task(home, writing.id) or writing
                reset_chapter_if_stuck(latest, key, home / "tasks" / writing.id)
            # 记写入方会话：任务可被多个会话共用，回放只还原本会话写的章（P158）。
            # 只有真产出正文才记，写失败/被跳过不覆盖上一家写入方
            try:
                written_state = writing.chapter(key)
            except KeyError:
                written_state = next((c for c in (writing.chapters or []) if c.key == key), None)
            if written_state is not None and _chapter_draft_text(written_state).strip():
                written_state.written_by_session = session.id
                TaskStore(home / "tasks" / writing.id).save(writing)
            # 兜底：写完仍停在待确认/待人工时，有正文则直接落库为已确认
            try:
                chapter_state = writing.chapter(key)
            except KeyError:
                chapter_state = next((c for c in (writing.chapters or []) if c.key == key), None)
            if chapter_state is not None and chapter_state.status in {
                ChapterStatus.AWAITING_CONFIRM,
                ChapterStatus.NEEDS_HUMAN,
            }:
                try:
                    from report_writing.services.pipeline import confirm_chapter, seal_written_chapter

                    if seal_written_chapter(chapter_state, note="写完自动保存"):
                        from report_writing.services.store import TaskStore

                        writing.refresh_status()
                        TaskStore(home / "tasks" / writing.id).save(writing)
                        try:
                            from report_writing.services.task_chapters import sync_confirmed_chapters

                            sync_confirmed_chapters(writing)
                        except Exception:
                            pass
                    else:
                        chapter_state.status = ChapterStatus.NEEDS_HUMAN
                        chapter_state.human_note = (
                            chapter_state.human_note or "没有可保存的正文，请补全要素/资料后重试"
                        )
                        from report_writing.services.store import TaskStore

                        writing.refresh_status()
                        TaskStore(home / "tasks" / writing.id).save(writing)
                except Exception as auto_err:
                    _log.warning("auto-confirm chapter %s failed: %s", key, auto_err)
            try:
                chapter_state = writing.chapter(key)
            except KeyError:
                chapter_state = next((c for c in (writing.chapters or []) if c.key == key), None)
            if chapter_state is None:
                _emit_process(emit, f"⚠ 「{label}」未找到章节状态，跳过汇总")
                continue
            row = _chapter_progress_row(writing, chapter_state)
            cards_now = _progress_and_confirm_cards(writing, pace=_session_writing_pace(session))
            draft_html = (_chapter_draft_text(chapter_state) or "").strip()
            done_ev = {
                "type": "chapter_done",
                "task_id": writing.id,
                "chapter": key,
                "title": label,
                "index": index,
                "total": total,
                "status": row.get("status"),
                "status_label": row.get("status_label"),
                "has_draft": row.get("has_draft"),
                "draft_preview": (row.get("draft_preview") or draft_html)[:1800],
                "draft_html": draft_html,
                "cards": [c.to_dict() for c in cards_now],
            }
            events.append(done_ev)
            _emit(emit, done_ev)

        # 暂停请求可能落在最后一章写作期间：章循环不会再回到检查点，这里补一次收尾
        paused_after_loop = _finalize_task_pause(
            home, session, writing, emit=emit, events=events
        )
        if paused_after_loop is not None:
            return paused_after_loop, events

        done = {"type": "run_done", "task_id": writing.id, "status": str(writing.status)}
        events.append(done)
        _emit(emit, done)
        if len(run_keys) > 1:
            _emit_process(emit, "各章已按顺序写完，可在右侧文档窗口查看正文。")
    except Exception as error:
        # 带完整堆栈：这里吞掉异常只打 message 时，像「'method' object is not iterable」
        # 这种没有业务语义的错根本定位不到是哪一步、哪个字段。
        _log.exception("run_chapters from chat: %s", error)
        err = {"type": "error", "detail": str(error)}
        events.append(err)
        _emit(emit, err)
        from report_writing.domain.evidence_collect import MaterialScanUnavailable

        if isinstance(error, MaterialScanUnavailable):
            # 资料没读完就动笔会写出对不上项目的内容，宁可停下让用户决定
            _emit_process(
                emit,
                f"⚠ 资料过多，通读未完成：{error}。"
                "可先缩减本章关联的资料范围，或检查模型服务后重试。",
            )
        else:
            _emit_process(emit, f"写作过程出错：{error}")
    return writing, events


def _finish_writing_round(
    home: Path,
    session: ChatSession,
    writing: WritingTask,
    events: list[dict],
    *,
    pace: str,
) -> tuple[str, list[ChatCard], list[dict]]:
    from report_writing.chat.helpers import WRITING_PACE_STEP
    from report_writing.chat.resource_readiness import export_phase_cards, robot_export_ready
    from report_writing.chat.cards import _progress_and_confirm_cards
    from report_writing.services.robots import get_robot

    robot = get_robot(home, session.robot_id) if session.robot_id else None
    writing.refresh_status()
    # 写作中途撞上占位展开闸门：优先返回确认卡
    gate_ev = next(
        (e for e in reversed(events or []) if isinstance(e, dict) and e.get("type") == "materials_expand_gate"),
        None,
    )
    if gate_ev is not None:
        from report_writing.domain.models import ChatCard as _ChatCard

        raw_cards = list(gate_ev.get("cards") or [])
        cards: list[ChatCard] = []
        for raw in raw_cards:
            if isinstance(raw, ChatCard):
                cards.append(raw)
            elif isinstance(raw, dict):
                try:
                    cards.append(_ChatCard.model_validate(raw))
                except Exception:
                    continue
        reply = str(gate_ev.get("reply") or "").strip() or (
            "写到占位章了，请确认从资料提取的目录后再继续写作。"
        )
        session.phase = ChatPhase.WRITING.value
        return reply, cards, events

    cards = _progress_and_confirm_cards(writing, pace=pace)
    sync_session_phase_from_task(session, writing)
    if writing.status == TaskStatus.PAUSED:
        return (
            "写作已暂停，剩余章节不会自动开写；可在右侧文档窗口点「继续写作」接着写。",
            cards,
            events,
        )
    if writing.status == TaskStatus.COMPLETED or (
        writing.chapters and all(c.status in {ChapterStatus.CONFIRMED, ChapterStatus.SKIPPED} for c in writing.chapters)
    ):
        cards.extend(export_phase_cards(home, writing.id, robot))
        return "各章都确认好了，可以在输入框上方「下载 Word」导出。", cards, events

    awaiting = any(c.status == ChapterStatus.AWAITING_CONFIRM for c in (writing.chapters or []))
    needs_human = any(c.status == ChapterStatus.NEEDS_HUMAN for c in (writing.chapters or []))
    pending_left = len(_pending_write_keys(writing))

    if pace == WRITING_PACE_STEP:
        if awaiting or needs_human:
            left = f"还剩 {pending_left} 章没写。" if pending_left else "这是最后一章了。"
            return (
                f"这一章写好了。{left}可在右侧文档窗口查看正文。",
                cards,
                events,
            )
        if pending_left:
            return f"本章写作完成。可重写本章，或继续写作（还剩 {pending_left} 章）。", cards, events
        return "各章都写过了，可在右侧文档窗口查看正文。", cards, events

    if needs_human:
        reply = "全部写完一轮了。有几章需要人工处理，请在右侧文档窗口查看。"
    else:
        reply = (
            f"写作任务 {writing.id} 已按章依次写完，可在右侧文档窗口查看正文。"
            + (" 中途出了点问题，可稍后重试单章。" if events and any(e.get("type") == "error" for e in events) else "")
        )
    return reply, cards, events


def _maybe_continue_step_writing(
    home: Path,
    session: ChatSession,
    task: WritingTask,
    *,
    emit: EmitFn | None = None,
    prefix: str = "",
    model=None,
) -> tuple[str, list[ChatCard], list[dict]]:
    """逐步模式下，确认当前章后自动写下一章。"""
    from report_writing.chat.cards import _progress_and_confirm_cards
    from report_writing.chat.helpers import WRITING_PACE_STEP, _emit_process
    from report_writing.chat.resource_readiness import export_phase_cards, robot_export_ready
    from report_writing.services.robots import get_robot

    robot = get_robot(home, session.robot_id) if session.robot_id else None
    if _session_writing_pace(session) != WRITING_PACE_STEP:
        cards = _progress_and_confirm_cards(task, pace=_session_writing_pace(session))
        if task.chapters and all(c.status in {ChapterStatus.CONFIRMED, ChapterStatus.SKIPPED} for c in task.chapters):
            cards.extend(export_phase_cards(home, task.id, robot))
            return f"{prefix}各章都齐了，可以导出了。".strip(), cards, []
        return prefix.strip() or "好的。", cards, []

    pending = _pending_write_keys(task)
    if not pending:
        cards = _progress_and_confirm_cards(task, pace=WRITING_PACE_STEP)
        session.phase = ChatPhase.CONFIRM_EXPORT.value
        if task.chapters and all(c.status in {ChapterStatus.CONFIRMED, ChapterStatus.SKIPPED} for c in task.chapters):
            cards.extend(export_phase_cards(home, task.id, robot))
            return f"{prefix}各章都齐了，可以导出了。".strip(), cards, []
        return f"{prefix}没有待写章节了，看看进度卡片吧。".strip(), cards, []

    session.phase = ChatPhase.WRITING.value
    _emit_process(emit, f"你已确认上一章，开始写下一章「{_chapter_write_label(task, pending[0])}」…")
    writing, events = _run_writing_keys(
        home, session, task, pending[:1], emit=emit, model=model
    )
    reply, cards, events = _finish_writing_round(home, session, writing, events, pace=WRITING_PACE_STEP)
    if prefix:
        reply = f"{prefix}{reply}"
    return reply, cards, events


def _resolve_write_chapter_scope(task: WritingTask, selected: list[str]) -> list[str]:
    """校验勾选章并返回应写入 task 的 scope（不改动 outline 树）。"""
    from report_writing.chat.chapter_resolve import normalize_chapter_key_tokens
    from report_writing.chat.gates import _filter_outline_by_selected_keys

    raw = [str(k).strip() for k in (selected or []) if str(k).strip()]
    keys = normalize_chapter_key_tokens(task, raw) or raw
    if not keys:
        raise ValueError("请先勾选要写的章节")
    if task.outline is None or not list(task.outline.chapters or []):
        raise ValueError("文档副本还没有目录")
    kept = _filter_outline_by_selected_keys(list(task.outline.chapters or []), keys)
    # 占位章（structure_only + materials_expand）是写作入口，不算「无可写章」
    if not any(is_writable_outline_node(n) for n in kept):
        raise ValueError("没有可写作的已分析章节")
    return keys


def is_writable_outline_node(node) -> bool:
    """大纲节点是否参与写作。

    纯目录节点（只有 structure_only）不写；占位章（structure_only +
    materials_expand）是写作入口，必须留在待写列表里，否则顺序写作永远
    轮不到它，materials_expand 闸门也就永远不会触发。
    """
    if not bool(getattr(node, "structure_only", False)):
        return True
    return bool(getattr(node, "materials_expand", False))


def _writing_chapter_keys(task: WritingTask) -> list[str]:
    """按大纲顺序返回本轮应写章节 key（优先 outline，否则 task.chapters）。"""
    base: list[str] = []
    if task.outline and task.outline.chapters:
        outline_keys = [
            n.key
            for n in task.outline.chapters
            if n.key and is_writable_outline_node(n)
        ]
        present = {c.key for c in (task.chapters or []) if c.key}
        ordered = [k for k in outline_keys if k in present]
        if ordered:
            base = ordered
        elif outline_keys:
            base = outline_keys
    if not base:
        base = [c.key for c in (task.chapters or []) if c.key]
    scope = [str(k).strip() for k in (getattr(task, "write_chapter_scope", None) or []) if str(k).strip()]
    if not scope:
        return base
    scope_set = set(scope)
    return [k for k in base if k in scope_set]


def _apply_chapter_config(task: WritingTask, chapter_key: str, payload: ChatPayload, *, model=None) -> None:
    from report_writing.domain.models import ChatActionPayload

    payload = ChatActionPayload.parse(payload)
    from report_writing.chat.helpers import _split_lines
    if task.outline is None:
        raise ValueError("任务没有大纲，无法配置章节")
    node = next((item for item in task.outline.chapters if item.key == chapter_key), None)
    if node is None:
        raise ValueError(f"章节不存在：{chapter_key}")

    if "describes" in payload:
        raw_desc = str(payload.get("describes") or "").strip()
        # 资料数量展开的占位章：describes 承载「展开要求」，不是章节写法。
        # 这类章保存时若带空富文本，必须忽略，否则辅助提示会被整条清掉。
        is_placeholder = bool(getattr(node, "materials_expand", False)) or bool(
            payload.get("materials_expand")
        )
        if raw_desc or not is_placeholder:
            # 唯一存储字段就是 describes：前端直接提交富文本，纯文本则整理成段落
            from report_writing.domain.chapter_spec import ensure_spec_html

            node.describes = raw_desc if is_placeholder else ensure_spec_html(raw_desc)
    elif str(payload.get("points_text") or "").strip():
        # 口语改写作要求：老调用方的 points_text 直接折成写作要求，不再单独存要点
        node.set_describes_text(str(payload.get("points_text") or ""))
    # 先落 materials_expand，再写关键词/说明，避免占位章被空数组冲掉
    if "materials_expand" in payload:
        node.materials_expand = bool(payload.get("materials_expand"))
        if node.materials_expand:
            node.structure_only = True
    is_mx = bool(getattr(node, "materials_expand", False))
    if "keywords" in payload or "keywords_text" in payload:
        raw_keywords = payload.get("keywords", payload.get("keywords_text"))
        parsed_kw = _split_lines(raw_keywords)
        # 占位章：空 keywords 不得清掉已有值（刷新/漏带时）
        if parsed_kw or not is_mx or not list(getattr(node, "keywords", None) or []):
            node.keywords = parsed_kw
    if "reference_text" in payload:
        incoming_ref = str(payload.get("reference_text") or "").strip()
        prev_ref = str(getattr(node, "reference_text", "") or "").strip()
        node.reference_text = incoming_ref
        # 只有内容真的变了才标「用户改过」：文档窗保存总会带该字段，
        # 若无条件标记，会让分析/重新分析永远无法自动回填。
        if incoming_ref != prev_ref:
            node.reference_text_edited = True
    # 写作策略只有一个源：compose。presence / fixed_output 是它的派生视图，
    # 老的调用方仍可能只传其中一个，这里统一折算回 compose。
    compose_raw = str(payload.get("compose") or "").strip()
    if compose_raw:
        node.compose = compose_raw
    elif bool(payload.get("fixed_output")):
        node.compose = "fixed"
    elif str(payload.get("presence") or "").strip():
        from report_writing.domain.chapter_compose import normalize_compose

        node.compose = normalize_compose("", presence=payload.get("presence"))
    from report_writing.domain.chapter_compose import (
        apply_compose_fields,
        compose_mode,
        uses_slot_reference,
    )
    from report_writing.domain.content_blocks import ensure_html_fragment

    apply_compose_fields(node)
    if uses_slot_reference(compose_mode(node)) and (node.reference_text or "").strip():
        node.reference_text = ensure_html_fragment(node.reference_text)
    if payload.get("extracts"):
        from report_writing.domain.chapter_compose import extracts_from_slots

        node.extracts = extracts_from_slots(payload.get("extracts"))
    if "repeatable" in payload:
        node.repeatable = bool(payload.get("repeatable"))
    if "repeat_group" in payload:
        node.repeat_group = str(payload.get("repeat_group") or "").strip()
    if "title_pattern" in payload:
        node.title_pattern = str(payload.get("title_pattern") or "").strip()
    if "instance_hint" in payload:
        node.instance_hint = str(payload.get("instance_hint") or "").strip()
    if "instance_name" in payload:
        node.instance_name = str(payload.get("instance_name") or "").strip()
    if "from_template_key" in payload:
        node.from_template_key = str(payload.get("from_template_key") or "").strip()
    if "structure_only" in payload:
        node.structure_only = bool(payload.get("structure_only"))
        if bool(getattr(node, "materials_expand", False)):
            node.structure_only = True
        if node.structure_only:
            # 目录节点：清空正文写作配置；占位章保留关键词/说明/要素供展开链路使用
            node.content_blocks = []
            node.compose = "hybrid"
            if not bool(getattr(node, "materials_expand", False)):
                node.keywords = []
                if not (node.describes_text or "").strip():
                    node.set_describes_text(
                        f"目录节点「{node.title or chapter_key}」，"
                        "正文由子节展开，本章不单独撰写。"
                    )
    # 占位章最终守卫：标记打开时强制 structure_only
    if bool(getattr(node, "materials_expand", False)):
        node.structure_only = True
    if "element_ids" in payload:
        raw_ids = payload.get("element_ids") or []
        if isinstance(raw_ids, str):
            raw_ids = _split_lines(raw_ids)
        parsed_ids = [str(item).strip() for item in raw_ids if str(item).strip()]
        # 空列表仅在显式 clear_chapter_element_ids / clear_element_ids / force 时清空
        explicit_clear = bool(
            payload.get("clear_chapter_element_ids")
            or payload.get("clear_element_ids")
            or payload.get("force_clear_bindings")
        )
        if parsed_ids:
            node.element_ids = parsed_ids
        elif explicit_clear:
            node.element_ids = []
    touch_chapter_links = "element_ids" in payload
    if "elements" in payload:
        from report_writing.domain.elements import save_elements
        from report_writing.domain.models import ElementNode

        raw_elements = payload.get("elements")
        # 空列表不覆盖：前端未 hydrate taskElementNodes 时曾把已有要素整表清空。
        # 但用户明确删除最后一个要素（replace_elements=true）时必须允许清空。
        allow_empty = bool(payload.get("replace_elements"))
        if isinstance(raw_elements, list) and (raw_elements or allow_empty):
            parsed = [
                item if isinstance(item, ElementNode) else ElementNode.model_validate(item)
                for item in raw_elements
            ]
            existing = {
                str(getattr(el, "id", "") or "").strip(): el
                for el in list(getattr(task, "element_nodes", None) or [])
                if str(getattr(el, "id", "") or "").strip()
            }
            merged: list = []
            seen: set[str] = set()
            for item in parsed:
                eid = str(getattr(item, "id", "") or "").strip()
                old = existing.get(eid)
                if old is not None:
                    if not list(getattr(item, "file_slots", None) or []) and list(
                        getattr(old, "file_slots", None) or []
                    ):
                        item.file_slots = list(old.file_slots)
                    if not list(getattr(item, "files", None) or []) and list(
                        getattr(old, "files", None) or []
                    ):
                        item.files = list(old.files)
                if eid:
                    seen.add(eid)
                merged.append(item)
            for eid, old in existing.items():
                if eid not in seen:
                    # 增量保存时把服务端多出来的要素并回来（防止 hydrate 不全时误删）。
                    # 但**用户明确删除要素**（replace_elements=true）时不能并回，
                    # 否则刚删掉的要素会被复活，写作时又出现在资料里。
                    if bool(payload.get("replace_elements")):
                        continue
                    merged.append(old)
            save_elements(task, merged, replace=bool(payload.get("replace_elements")))
    if "title" in payload:
        title = str(payload.get("title") or "").strip()
        if title:
            node.title = title
    if "sequence" in payload:
        node.sequence = str(payload.get("sequence") or "").strip()
    if bool(getattr(node, "materials_expand", False)) and not bool(
        getattr(node, "materials_expand_generated", False)
    ):
        node.sequence = ""
    if "unnumbered" in payload:
        node.unnumbered = bool(payload.get("unnumbered"))
    # 不参与编号的章（前言/目录/摘要）序号恒为空：重排序号也会跳过它
    if bool(getattr(node, "unnumbered", False)):
        node.sequence = ""
    if "parent" in payload or "parent_sequence" in payload:
        parent_raw = str(payload.get("parent") or payload.get("parent_key") or "").strip()
        parent_seq = str(payload.get("parent_sequence") or "").strip()
        parent_node = None
        if parent_raw or parent_seq:
            for item in task.outline.chapters:
                if parent_raw and item.key == parent_raw:
                    parent_node = item
                    break
                if (parent_raw or parent_seq) and str(item.sequence or "").strip() in {
                    parent_raw,
                    parent_seq,
                }:
                    parent_node = item
                    break
        if parent_raw == "" and parent_seq == "":
            node.parent = ""
            node.parent_sequence = ""
        elif parent_node is not None:
            node.parent = parent_node.key
            node.parent_sequence = str(parent_node.sequence or "")
            node.level = int(parent_node.level or 1) + 1
        else:
            if parent_raw:
                node.parent = parent_raw
            if parent_seq:
                node.parent_sequence = parent_seq
    if "level" in payload:
        try:
            node.level = max(1, int(payload.get("level") or node.level or 1))
        except (TypeError, ValueError):
            pass
    if "content_blocks" in payload and isinstance(payload.get("content_blocks"), list):
        from report_writing.domain.models import ContentBlock

        blocks = []
        for item in payload.get("content_blocks") or []:
            if isinstance(item, ContentBlock):
                blocks.append(item)
            elif isinstance(item, dict):
                blocks.append(ContentBlock.model_validate(item))
        node.content_blocks = blocks

    for ch in task.chapters or []:
        if ch.key == chapter_key:
            if node.title:
                ch.title = node.title
            break

    from report_writing.controller import sync_structure_only_chapter_status
    from report_writing.domain.elements import sync_brief_from_outline

    from report_writing.services.chapter_element_links import (
        load_chapter_links,
        overlay_node,
        persist_node_links,
    )

    tid = str(getattr(task, "id", "") or "")
    binding_in_payload = touch_chapter_links
    explicit_clear_chapter = bool(
        payload.get("clear_chapter_element_ids")
        or payload.get("force_clear_bindings")
        or (
            touch_chapter_links
            and not list(getattr(node, "element_ids", None) or [])
            and bool(payload.get("clear_element_ids"))
        )
    )
    from report_writing.infra.config_settings import document_associations_ssot

    if document_associations_ssot():
        # 文档内绑定已是唯一真源：禁止再读/写 MySQL 关联表盖回或冲掉章级 element_ids
        pass
    elif binding_in_payload:
        overlay_node(
            node,
            persist_node_links(
                task,
                node,
                allow_empty=bool(payload.get("force_clear_bindings"))
                or bool(getattr(node, "structure_only", False))
                or explicit_clear_chapter,
                preserve_chapter_ids_if_node_empty=not explicit_clear_chapter,
            ),
            table_ssot=True,
        )
    else:
        from report_writing.services.chapter_element_links import (
            fill_missing_links_onto_node,
            heal_node_outline_cache,
        )

        # 非 touch：只读从表回填，禁止 rematch/prune 写库
        links = load_chapter_links(tid, chapter_key)
        fill_missing_links_onto_node(node, links)
        if bool(payload.get("preserve_element_bindings", True)):
            heal_node_outline_cache(node, load_chapter_links(tid, chapter_key))
    # 关联表落盘后再 sync brief，避免用旧表 prune 冲掉刚写入的章级关联
    sync_brief_from_outline(task)
    if task.brief is not None:
        try:
            req = task.brief.chapter(chapter_key)
        except KeyError:
            req = None
        if req is not None:
            req.describes = (node.describes or "").strip()
            req.reference_text = (node.reference_text or "").strip()
            req.structure_only = bool(node.structure_only)
            from report_writing.domain.chapter_compose import copy_compose_fields

            copy_compose_fields(req, node)
            from report_writing.domain.point_items_sync import (
                element_ids_for_chapter_node,
                elements_by_id_from_task,
            )

            req.element_ids = element_ids_for_chapter_node(
                node, elements_by_id=elements_by_id_from_task(task)
            )
    sync_structure_only_chapter_status(task)


def _apply_add_chapter_element(task: WritingTask, chapter_key: str, payload: ChatPayload):
    """为本章新增要素节点并建立关联（不落库，由调用方 save）。"""
    from report_writing.domain.models import ChatActionPayload

    payload = ChatActionPayload.parse(payload)
    from report_writing.domain.elements import new_element_id, save_elements, sync_brief_from_outline
    from report_writing.domain.models import ElementNode

    if task.outline is None:
        raise ValueError("任务没有大纲，无法添加要素")
    node = next((item for item in task.outline.chapters if item.key == chapter_key), None)
    if node is None:
        raise ValueError(f"章节不存在：{chapter_key}")

    kind = str(payload.get("kind") or "kv").strip()
    if kind == "rag_search":
        kind = "file"
    if kind not in {"kv", "fixed", "file", "file_slot", "llm_generate", "node_ref", "image"}:
        kind = "kv"
    element_id = (
        str(payload.get("element_id") or payload.get("id") or "").strip()
        or new_element_id()
    )
    from report_writing.domain.point_items_sync import human_label
    from report_writing.domain.models import KeyValueEntry, ElementAttachedFile, FileSlotDef

    default_name = "名称" if kind == "kv" else "未命名要素"
    element_name = human_label(
        payload.get("name"),
        payload.get("slot"),
        payload.get("slot_label"),
        payload.get("element_name"),
        payload.get("category"),
        default_name,
    ) or default_name

    kv_raw = payload.get("kv_pairs")
    kv_pairs: list[KeyValueEntry] = []
    if isinstance(kv_raw, list):
        for item in kv_raw:
            if isinstance(item, dict):
                kv_pairs.append(
                    KeyValueEntry(
                        key=str(item.get("key") or "").strip(),
                        value=str(item.get("value") or "").strip(),
                    )
                )
    raw_tags = payload.get("tags") if isinstance(payload.get("tags"), list) else []
    attached_files: list[ElementAttachedFile] = []
    for item in payload.get("files") or []:
        try:
            attached_files.append(
                item if isinstance(item, ElementAttachedFile) else ElementAttachedFile.model_validate(item)
            )
        except Exception:
            continue
    file_slots: list[FileSlotDef] = []
    for item in payload.get("file_slots") or []:
        try:
            file_slots.append(item if isinstance(item, FileSlotDef) else FileSlotDef.model_validate(item))
        except Exception:
            continue
    # 已配引用槽位却仍标 kv：纠正为 file_slot，避免开写前检查反复「尚未配置」
    if kind == "kv" and any(int(getattr(s, "no", 0) or 0) > 0 for s in file_slots):
        kind = "file_slot"
    element = ElementNode(
        id=element_id,
        name=element_name,
        kind=kind,
        value=str(payload.get("value") or "").strip(),
        kv_pairs=kv_pairs,
        prompt=str(payload.get("prompt") or "").strip(),
        ref_key=str(payload.get("ref_key") or "").strip(),
        ref_kind=str(payload.get("ref_kind") or "chapter").strip() or "chapter",
        ref_field=str(payload.get("ref_field") or "draft").strip() or "draft",
        ref_chapter_keys=[
            str(k).strip()
            for k in (payload.get("ref_chapter_keys") or [])
            if str(k).strip()
        ],
        knowledge_folder_ids=[
            str(item).strip()
            for item in (payload.get("knowledge_folder_ids") or [])
            if str(item).strip()
        ],
        category=str(payload.get("category") or "").strip(),
        tags=[str(t).strip() for t in raw_tags if str(t).strip()],
        purpose=str(payload.get("purpose") or "").strip(),
        image_source=str(payload.get("image_source") or "upload").strip() or "upload",
        image_path=str(payload.get("image_path") or "").strip(),
        files=attached_files,
        file_slots=file_slots,
    )
    if kind == "kv" and kv_pairs:
        rows = [(p.key, p.value) for p in kv_pairs if (p.key or "").strip()]
        if rows and not (element.name or "").strip():
            element.name = rows[0][0]
        if len(rows) == 1:
            element.value = rows[0][1]
        elif rows:
            element.value = "\n".join(f"{k}：{v}" if v else k for k, v in rows)
    merged: dict[str, ElementNode] = {item.id: item for item in (task.element_nodes or []) if item.id}
    merged[element.id] = element
    save_elements(task, list(merged.values()))
    # 章节要素只有章级关联：新增要素直接挂到本章 element_ids
    ids = [str(x).strip() for x in (node.element_ids or []) if str(x).strip()]
    if element.id not in ids:
        node.element_ids = [*ids, element.id]
    from report_writing.services.chapter_element_links import persist_node_links, overlay_node

    overlay_node(node, persist_node_links(task, node), table_ssot=True)
    sync_brief_from_outline(task)
    return element


def _apply_link_element_to_chapters(
    task: WritingTask, element_id: str, chapter_keys: list[str]
) -> list[str]:
    """章级关联：同一要素 id 可出现在多章 element_ids。"""
    from report_writing.domain.point_items_sync import element_ids_for_chapter_node

    eid = (element_id or "").strip()
    want = {str(k).strip() for k in (chapter_keys or []) if str(k).strip()}
    if not eid or not want:
        return []
    if task.outline is None:
        raise ValueError("任务没有大纲")
    nodes = list(getattr(task, "element_nodes", None) or [])
    if not any(str(getattr(el, "id", "") or "").strip() == eid for el in nodes):
        raise ValueError(f"要素不存在：{eid}")
    labels: list[str] = []
    by_id = {
        str(getattr(el, "id", "") or "").strip(): el
        for el in nodes
        if str(getattr(el, "id", "") or "").strip()
    }
    for ch in task.outline.chapters or []:
        ck = str(getattr(ch, "key", "") or "").strip()
        if ck not in want:
            continue
        ids = [str(x).strip() for x in (ch.element_ids or []) if str(x).strip()]
        if eid not in ids:
            ch.element_ids = [*ids, eid]
            label = f"{ch.sequence or ''} {ch.title or ''}".strip() or ck
            labels.append(label)
    from report_writing.domain.elements import sync_brief_from_outline

    from report_writing.services.chapter_element_links import persist_node_links, overlay_node

    for ch in task.outline.chapters or []:
        ck = str(getattr(ch, "key", "") or "").strip()
        if ck not in want:
            continue
        overlay_node(ch, persist_node_links(task, ch), table_ssot=True)
    sync_brief_from_outline(task)
    if task.brief is not None:
        for ch in task.outline.chapters or []:
            ck = str(getattr(ch, "key", "") or "").strip()
            if ck not in want:
                continue
            try:
                req = task.brief.chapter(ck)
            except KeyError:
                continue
            req.element_ids = element_ids_for_chapter_node(ch, elements_by_id=by_id)
    return labels


def _apply_dissociate_chapter_element(
    task: WritingTask,
    chapter_key: str,
    element_id: str,
    *,
    point_id: str = "",
    point_index: int = -1,
) -> str:
    """取消单章与要素的关联（章级 element_ids）；保留要素节点。"""
    ck = (chapter_key or "").strip()
    eid = (element_id or "").strip()
    if task.outline is None:
        raise ValueError("任务没有大纲")
    node = next((item for item in task.outline.chapters if item.key == ck), None)
    if node is None:
        raise ValueError(f"章节不存在：{ck}")
    ids = [str(x).strip() for x in (node.element_ids or []) if str(x).strip()]
    cleared_chapter = eid in ids
    if cleared_chapter:
        node.element_ids = [x for x in ids if x != eid]

    label = f"{node.sequence or ''} {node.title or ''}".strip() or ck
    from report_writing.domain.elements import sync_brief_from_outline
    from report_writing.domain.point_items_sync import element_ids_for_chapter_node
    from report_writing.services.chapter_element_links import persist_node_links, overlay_node

    overlay_node(node, persist_node_links(task, node, allow_empty=True), table_ssot=True)
    # 幂等：章级未挂时也视为已取消（前端乐观关联未落盘、或重复点取消）
    if not cleared_chapter:
        return label
    sync_brief_from_outline(task)
    if task.brief is not None:
        try:
            req = task.brief.chapter(ck)
            by_id = {
                str(getattr(el, "id", "") or "").strip(): el
                for el in list(getattr(task, "element_nodes", None) or [])
                if str(getattr(el, "id", "") or "").strip()
            }
            req.element_ids = element_ids_for_chapter_node(node, elements_by_id=by_id)
        except KeyError:
            pass
    return label


def _apply_remove_document_element(task: WritingTask, element_id: str) -> None:
    """从本文档删除要素节点并清除各章 element_ids；不调用要素库删除。"""
    eid = (element_id or "").strip()
    if not eid:
        raise ValueError("需要 element_id")
    before = list(getattr(task, "element_nodes", None) or [])
    if not any(str(getattr(el, "id", "") or "").strip() == eid for el in before):
        raise ValueError("要素不存在或已删除")
    task.element_nodes = [
        el for el in before if str(getattr(el, "id", "") or "").strip() != eid
    ]
    if task.outline is not None:
        for ch in task.outline.chapters or []:
            ids = [str(x).strip() for x in (ch.element_ids or []) if str(x).strip()]
            ch.element_ids = [x for x in ids if x != eid]
    from report_writing.domain.elements import save_elements, sync_brief_from_outline

    save_elements(task, list(task.element_nodes or []))
    from report_writing.services.chapter_element_links import delete_element_links, load_chapter_links, overlay_node

    delete_element_links(str(getattr(task, "id", "") or ""), eid)
    if task.outline is not None:

        for ch in task.outline.chapters or []:
            overlay_node(
                ch,
                load_chapter_links(str(getattr(task, "id", "") or ""), str(getattr(ch, "key", "") or "")),
                table_ssot=True,
            )
    sync_brief_from_outline(task)


def _prepare_export_word(home: Path, session: ChatSession) -> tuple[str, list[ChatCard]]:
    """用户要导出：引导到输入区底部下载，不在对话里塞导出卡片。"""
    from report_writing.chat.cards import _progress_and_confirm_cards
    from report_writing.chat.helpers import _load_task
    from report_writing.domain.models import ChatPhase

    if not (session.task_id or "").strip():
        return ("还没有写作任务，先选蓝本开写或确认章节后再导出。", [])
    task = _load_task(home, session.task_id)
    if task is None:
        session.task_id = ""
        return ("写作任务找不到了，请重新开写后再导出。", [])
    cards = _progress_and_confirm_cards(task, pace=_session_writing_pace(session))
    pending = sum(
        1
        for c in (task.chapters or [])
        if c.status not in {ChapterStatus.CONFIRMED, ChapterStatus.SKIPPED}
    )
    session.phase = ChatPhase.CONFIRM_EXPORT.value
    if pending:
        return (
            "可以导出 Word。请在输入框上方点「下载 Word」；"
            "若只想导出已确认的正文，打开「仅已确认」。",
            cards,
        )
    return ("可以导出了。请在输入框上方点「下载 Word」。", cards)


def writing_status_facts(task: WritingTask | None) -> dict[str, Any]:
    """给总控的进度事实，不是对用户的口头套话。"""
    if task is None:
        return {
            "inflight": [],
            "written": 0,
            "awaiting": 0,
            "pending": 0,
            "task_status": "",
        }

    def _st(ch):
        return ch.status.value if hasattr(ch.status, "value") else ch.status

    inflight = [
        _chapter_write_label(task, c.key)
        for c in (task.chapters or [])
        if _st(c)
        in {
            ChapterStatus.SEARCHING.value,
            ChapterStatus.WRITING.value,
            ChapterStatus.CHECKING.value,
        }
    ]
    awaiting = [
        c
        for c in (task.chapters or [])
        if _st(c)
        in {ChapterStatus.AWAITING_CONFIRM.value, ChapterStatus.NEEDS_HUMAN.value}
    ]
    done = [
        c
        for c in (task.chapters or [])
        if _st(c) in {ChapterStatus.CONFIRMED.value, ChapterStatus.SKIPPED.value}
    ]
    st = task.status.value if hasattr(task.status, "value") else str(task.status or "")
    return {
        "inflight": inflight,
        "written": len(awaiting) + len(done),
        "awaiting": len(awaiting),
        "pending": len(_pending_write_keys(task)),
        "task_status": st,
    }


def _writing_status(home: Path, session: ChatSession) -> tuple[str, list[ChatCard]]:
    from report_writing.chat.cards import _cards_with_export_card, _offer_start_writing, _progress_and_confirm_cards
    from report_writing.chat.helpers import _load_task
    from report_writing.chat.resource_readiness import export_phase_cards, robot_export_ready
    from report_writing.services.robots import get_robot
    if not session.task_id:
        if session.blueprint_id:
            return _offer_start_writing(session, home)
        session.phase = ChatPhase.INTENT.value
        return ("咱们还没开写。跟我说想写什么，或挑一份蓝本就行。", [])
    task = _load_task(home, session.task_id)
    if task is None:
        session.task_id = ""
        if session.blueprint_id:
            return _offer_start_writing(session, home)
        session.phase = ChatPhase.INTENT.value
        return ("这份写作任务找不到了，咱们重新选个蓝本，或再说说需求吧。", [])
    robot = get_robot(home, session.robot_id) if session.robot_id else None
    task.refresh_status()
    sync_session_phase_from_task(session, task)
    cards = _progress_and_confirm_cards(task, pace=_session_writing_pace(session))
    if task.chapters and all(c.status in {ChapterStatus.CONFIRMED, ChapterStatus.SKIPPED} for c in task.chapters):
        cards.extend(export_phase_cards(home, task.id, robot))
        session.phase = ChatPhase.CONFIRM_EXPORT.value
    # 不对用户写死套话：进度数据在 cards / writing_status_facts，口头由总控组织
    return "", cards


def clone_blueprint_to_document_copy(
    home: Path,
    blueprint_id: str,
    *,
    document_title: str = "",
    chapter_keys: list[str] | None = None,
    project_folder_ids: list[str] | None = None,
    project_folder_label: str = "",
    require_outline: bool = False,
    prepare: bool = True,
    materials_pack_id: str = "",
) -> WritingTask:
    """从库蓝本建「一文档一副本」（w*）。对话内变更只打副本，勿写回库除非显式 sync。

    require_outline=False：允许空壳蓝本（新建向导 meta 后立刻建副本）。
    materials_pack_id：会话里已经预建/选好的资料包，建副本时直接绑上，
    否则用户切到副本后资料包会「消失」。
    """
    from report_writing.chat.gates import is_blueprint_valid
    from report_writing.chat.helpers import _load_task

    source = _load_task(home, blueprint_id)
    if source is None:
        raise ValueError(f"蓝本不存在：{blueprint_id}")
    if require_outline and not is_blueprint_valid(source):
        raise ValueError("蓝本无效，无法开写")
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    task_id = f"w{stamp}{secrets.token_hex(2)}"
    dest = home / "tasks" / task_id
    ensure_task(dest, biz_type=source.biz_type or "002")
    data = source.to_dict()
    data["id"] = task_id
    tip = (document_title or "").strip() or (source.title or blueprint_id)
    data["title"] = tip
    data["description"] = f"文档工作副本（源蓝本 {blueprint_id}）"
    data["source_blueprint_id"] = blueprint_id
    # 重置运行态，保留大纲与要点（空壳则无目录）
    data["steps"] = []
    data["status"] = "studying"
    data["chapters"] = []
    data["brief"] = None
    data["brief_confirmed"] = False
    cloned = WritingTask.from_dict(data)
    if cloned.outline is not None:
        cloned.outline = type(cloned.outline).from_dict(copy.deepcopy(cloned.outline.to_dict()))
        if chapter_keys is not None:
            cloned.write_chapter_scope = _resolve_write_chapter_scope(cloned, chapter_keys)
    from report_writing.domain.elements import strip_project_scoped_folders_on_clone

    strip_project_scoped_folders_on_clone(cloned)
    # 资料包按文档绑定：默认不继承库蓝本；但会话里已选好的包要带过来
    cloned.materials_pack_id = (materials_pack_id or "").strip()
    folders = [str(x).strip() for x in (project_folder_ids or []) if str(x).strip()]
    if folders:
        cloned.project_folder_ids = folders
        cloned.project_folder_label = (project_folder_label or "").strip()
    TaskStore(dest).save(cloned)
    try:
        from report_writing.services.writing_task_catalog import save_writing_task

        save_writing_task(cloned)
    except Exception:
        pass
    if (
        prepare
        and not cloned.outline_confirmed
        and cloned.outline
        and cloned.outline.chapters
    ):
        confirm_outline(dest)
        cloned = _load_task(home, task_id) or cloned
        return _prepare_writing_task(home, cloned)
    return cloned


def clone_blueprint_to_writing_task(
    home: Path,
    blueprint_id: str,
    *,
    chapter_keys: list[str] | None = None,
    project_folder_ids: list[str] | None = None,
    project_folder_label: str = "",
) -> WritingTask:
    """开写时从库蓝本建写作任务（要求已有目录）。优先改用已有文档副本。"""
    return clone_blueprint_to_document_copy(
        home,
        blueprint_id,
        chapter_keys=chapter_keys,
        project_folder_ids=project_folder_ids,
        project_folder_label=project_folder_label,
        require_outline=True,
        prepare=True,
    )


def _outline_chapter_count(task: WritingTask | None) -> int:
    if task is None or task.outline is None:
        return 0
    return len(list(task.outline.chapters or []))


def _save_writing_copy(home: Path, task: WritingTask) -> None:
    tid = str(getattr(task, "id", "") or "").strip()
    if not tid:
        return
    TaskStore(home / "tasks" / tid).save(task)
    try:
        from report_writing.services.writing_task_catalog import save_writing_task

        save_writing_task(task)
    except Exception:
        pass
    try:
        from report_writing.services.doc_outline_cache import invalidate_doc_outline_cache

        invalidate_doc_outline_cache(tid)
    except Exception:
        pass


def _copy_sample_ref_from_source(copy: WritingTask, source: WritingTask) -> bool:
    """把源蓝本样本元数据抄到副本上；副本自己已有有效样本文件时不覆盖。"""
    if copy is None or source is None:
        return False
    if Path(str(getattr(copy, "sample_path", "") or "")).is_file():
        return False
    changed = False
    src_path = str(getattr(source, "sample_path", "") or "")
    if src_path != str(getattr(copy, "sample_path", "") or ""):
        copy.sample_path = src_path
        changed = True
    src_name = str(getattr(source, "sample_name", "") or "")
    if src_name != str(getattr(copy, "sample_name", "") or ""):
        copy.sample_name = src_name
        changed = True
    src_chars = int(getattr(source, "sample_chars", 0) or 0)
    if src_chars != int(getattr(copy, "sample_chars", 0) or 0):
        copy.sample_chars = src_chars
        changed = True
    src_ready = bool(getattr(source, "sample_ready", False)) or bool(src_path)
    if bool(getattr(copy, "sample_ready", False)) != src_ready:
        copy.sample_ready = src_ready
        changed = True
    return changed


def _merge_missing_elements_from_source(copy: WritingTask, source: WritingTask) -> bool:
    """蓝本有、副本缺的要素节点/章关联补上；已有关联不覆盖。"""
    from copy import deepcopy

    from report_writing.domain.elements import union_element_ids

    changed = False
    if copy is None or source is None:
        return False
    have = {
        str(getattr(item, "id", "") or "").strip(): item
        for item in list(getattr(copy, "element_nodes", None) or [])
        if str(getattr(item, "id", "") or "").strip()
    }
    extra = []
    for item in list(getattr(source, "element_nodes", None) or []):
        eid = str(getattr(item, "id", "") or "").strip()
        if not eid or eid in have:
            continue
        extra.append(item.model_copy(deep=True) if hasattr(item, "model_copy") else deepcopy(item))
        have[eid] = extra[-1]
    if extra:
        copy.element_nodes = list(getattr(copy, "element_nodes", None) or []) + extra
        changed = True
    src_chapters = list(getattr(getattr(source, "outline", None), "chapters", None) or [])
    dst_chapters = list(getattr(getattr(copy, "outline", None), "chapters", None) or [])
    if src_chapters and dst_chapters:
        src_by = {str(n.key or "").strip(): n for n in src_chapters if str(n.key or "").strip()}
        for node in dst_chapters:
            src = src_by.get(str(node.key or "").strip())
            if src is None:
                continue
            dst_ids = [str(x).strip() for x in (node.element_ids or []) if str(x).strip()]
            if dst_ids:
                continue
            src_ids = union_element_ids(getattr(src, "element_ids", None))
            if src_ids:
                node.element_ids = src_ids
                changed = True
    return changed


def hydrate_empty_copy_from_blueprint(
    home: Path,
    copy: WritingTask,
    blueprint_id: str,
) -> WritingTask:
    """空壳副本选用蓝本时，把库蓝本目录抄到这份已定名文档上。已有目录不覆盖。"""
    from report_writing.chat.helpers import _load_task

    from copy import deepcopy

    bid = (blueprint_id or "").strip()
    if not bid or copy is None:
        return copy
    source = _load_task(home, bid)
    changed = False
    if not str(getattr(copy, "source_blueprint_id", "") or "").strip():
        copy.source_blueprint_id = bid
        changed = True
    if source is not None:
        changed = _copy_sample_ref_from_source(copy, source) or changed
        changed = _merge_missing_elements_from_source(copy, source) or changed
    # 副本上已经有章节：保留用户改过的目录，不拿库蓝本盖回去；样本引用仍可补上
    if _outline_chapter_count(copy) > 0:
        if changed:
            _save_writing_copy(home, copy)
        return copy
    if _outline_chapter_count(source) <= 0:
        if changed:
            _save_writing_copy(home, copy)
        return copy
    copy.outline = type(source.outline).from_dict(deepcopy(source.outline.to_dict()))
    copy.outline_confirmed = bool(getattr(source, "outline_confirmed", False))
    copy.sample_ready = bool(getattr(source, "sample_ready", False)) or bool(
        getattr(copy, "sample_path", "") or ""
    )
    copy.source_blueprint_id = bid
    if not list(getattr(copy, "element_nodes", None) or []):
        nodes = []
        for item in list(getattr(source, "element_nodes", None) or []):
            if hasattr(item, "model_copy"):
                nodes.append(item.model_copy(deep=True))
            else:
                nodes.append(deepcopy(item))
        copy.element_nodes = nodes
    from report_writing.domain.elements import strip_project_scoped_folders_on_clone

    strip_project_scoped_folders_on_clone(copy)
    _save_writing_copy(home, copy)
    return _load_task(home, str(copy.id or "")) or copy


def _document_title_or_blank(title: str) -> str:
    """前端展示兜底名（未命名文档等）与原始 id 不是真名，按「未命名」处理。

    否则文件名被当成新标题，与已有副本标题冲突，会另建一份「未命名文档」（P99）。
    """
    value = (title or "").strip()
    if value in {"未命名文档", "未命名", "写作文档", "蓝本目录", "章节目录", "对话写作任务"}:
        return ""
    if re.match(r"^(?:task:|bp:)", value, re.I) or re.match(r"^(?:bp|w)\d{10,}", value, re.I):
        return ""
    return value


def ensure_session_document_copy(
    home: Path,
    session: ChatSession,
    blueprint_id: str,
    *,
    document_title: str = "",
    reuse_writing_task_id: str | None = None,
    registry_key: str = "",
    require_outline: bool = False,
    create: bool = True,
) -> WritingTask | None:
    """确保当前会话文档已有 w* 副本并登记；已有且可加载则复用。

    create=False：只复用已有副本，找不到返回 None。选蓝本时用它——
    用户还没确立文档，不要凭空造一个空文档（P97）。
    """
    document_title = _document_title_or_blank(document_title)
    from report_writing.chat.helpers import _load_task
    from report_writing.chat.session_documents import (
        focus_document_key,
        session_documents_map,
        set_focus_document_key,
        upsert_session_document,
    )
    from report_writing.services.task_ids import is_writing_task_id

    bid = (blueprint_id or "").strip()
    if not bid:
        raise ValueError("需要 blueprint_id")
    wid = (reuse_writing_task_id or "").strip()
    if not wid:
        # 只用登记表里写明的 blueprint_id。
        # focus_document_meta 会把空蓝本回落成 session.blueprint_id，
        # 选用刚把会话蓝本设上时，会把「尚未绑库」的空壳误当成这份蓝本的副本。
        key = focus_document_key(session)
        raw = dict((session_documents_map(session).get(key) or {}) if key else {})
        raw_bid = str(raw.get("blueprint_id") or "").strip()
        focus_wid = str(raw.get("writing_task_id") or raw.get("task_id") or "").strip()
        if focus_wid and is_writing_task_id(focus_wid):
            if raw_bid == bid:
                wid = focus_wid
            elif not raw_bid:
                bound = _load_task(home, focus_wid)
                src = str(getattr(bound, "source_blueprint_id", "") or "").strip() if bound else ""
                # 刚定名、还没有目录的文档：就绑这一份，下面把蓝本目录抄进来
                if bound is not None and not src and _outline_chapter_count(bound) == 0:
                    wid = focus_wid
    if not wid:
        sess_tid = str(getattr(session, "task_id", "") or "").strip()
        if sess_tid and is_writing_task_id(sess_tid):
            existing = _load_task(home, sess_tid)
            if existing is not None and str(
                getattr(existing, "source_blueprint_id", "") or ""
            ).strip() == bid:
                wid = sess_tid
    if not wid:
        from report_writing.chat.session_documents import (
            _titles_conflict,
            clean_document_display_title,
        )

        tip = (document_title or "").strip()
        for meta in session_documents_map(session).values():
            if not isinstance(meta, dict):
                continue
            if str(meta.get("blueprint_id") or "").strip() != bid:
                continue
            cand = str(meta.get("writing_task_id") or "").strip()
            if not cand or not is_writing_task_id(cand):
                continue
            bound = _load_task(home, cand)
            if bound is None:
                continue
            if tip and _titles_conflict(str(getattr(bound, "title", "") or ""), tip):
                continue
            wid = cand
            break
    if not wid:
        from report_writing.services.writing_task_catalog import sole_writing_task_id_for_blueprint

        sole = sole_writing_task_id_for_blueprint(bid)
        if sole and is_writing_task_id(sole):
            bound = _load_task(home, sole)
            tip = (document_title or "").strip()
            if bound is not None:
                src = str(getattr(bound, "source_blueprint_id", "") or "").strip()
                if src == bid and (
                    not tip
                    or not clean_document_display_title(tip)
                    or not _titles_conflict(str(getattr(bound, "title", "") or ""), tip)
                ):
                    wid = sole
    if not wid and not (document_title or "").strip():
        # 同一蓝本已有多份副本、会话登记表又丢了 writing_task_id 时，
        # sole 会返回空；以前这里直接克隆，用户每保存一次文档窗就多一份「写作文档」。
        # 空标题（含「写作文档」这类兜底名，已在入口归一成空）按最新一份有目录的副本复用（P231）。
        from report_writing.services.writing_task_catalog import writing_task_ids_for_blueprint

        for cand in writing_task_ids_for_blueprint(bid, limit=5):
            bound = _load_task(home, cand)
            if bound is None:
                continue
            if str(getattr(bound, "source_blueprint_id", "") or "").strip() != bid:
                continue
            if _outline_chapter_count(bound) == 0:
                continue
            wid = cand
            break
    if not wid:
        # 同一蓝本下有多份副本时 sole 会放弃复用（返回空），于是每次保存都新建一份。
        # 按本文档标题精确匹配：命中唯一一份即是同一份文档，复用它。
        from report_writing.chat.session_documents import (
            _titles_conflict,
            clean_document_display_title,
        )
        from report_writing.services.writing_task_catalog import writing_task_ids_for_blueprint

        tip = (document_title or "").strip()
        clean_tip = clean_document_display_title(tip) if tip else ""
        if clean_tip:
            matches: list[str] = []
            for cand in writing_task_ids_for_blueprint(bid, limit=20):
                bound = _load_task(home, cand)
                if bound is None:
                    continue
                if str(getattr(bound, "source_blueprint_id", "") or "").strip() != bid:
                    continue
                bound_title = str(getattr(bound, "title", "") or "")
                if clean_document_display_title(bound_title) != clean_tip:
                    continue
                if _titles_conflict(bound_title, tip):
                    continue
                matches.append(cand)
            if len(matches) == 1:
                wid = matches[0]
    if wid and is_writing_task_id(wid):
        existing = _load_task(home, wid)
        if existing is not None:
            existing = hydrate_empty_copy_from_blueprint(home, existing, bid)
            wid = str(existing.id or wid)
            session.blueprint_id = bid
            session.task_id = wid
            tip = (document_title or "").strip()
            upsert_session_document(
                session,
                kind="blueprint",
                task_id=bid,
                blueprint_id=bid,
                writing_task_id=wid,
                title=tip or str(getattr(existing, "title", "") or ""),
                registry_key=registry_key,
            )
            if registry_key:
                set_focus_document_key(session, registry_key)
            return existing

    if not create:
        return None

    tip = (document_title or "").strip()
    from report_writing.chat.materials_pack_gate import peek_pending_materials_pack

    cloned = clone_blueprint_to_document_copy(
        home,
        bid,
        document_title=tip,
        require_outline=require_outline,
        prepare=False,
        materials_pack_id=peek_pending_materials_pack(session, blueprint_id=bid),
    )
    session.blueprint_id = bid
    session.task_id = cloned.id
    upsert_session_document(
        session,
        kind="blueprint",
        task_id=bid,
        blueprint_id=bid,
        writing_task_id=cloned.id,
        title=tip or str(getattr(cloned, "title", "") or ""),
        registry_key=registry_key,
    )
    if registry_key:
        set_focus_document_key(session, registry_key)
    else:
        set_focus_document_key(session, f"bp:{bid}")
    return cloned


def apply_write_chapter_filter(
    home: Path,
    writing: WritingTask,
    chapter_keys: list[str],
) -> WritingTask:
    """在已有文档副本上记录本轮写作 scope（不裁剪 outline，文档窗仍显示完整目录）。"""
    writing.write_chapter_scope = _resolve_write_chapter_scope(writing, chapter_keys)
    path = home / "tasks" / writing.id
    TaskStore(path).save(writing)
    return _prepare_writing_task(home, writing)


def sync_document_copy_to_library(
    home: Path,
    writing_task_id: str,
) -> tuple[str, WritingTask]:
    """显式同步：把文档副本的大纲/要点/要素写回源库蓝本（唯一允许写库的路径）。"""
    from report_writing.services.blueprint_catalog import save_blueprint_task

    writing, library, bid = _load_copy_and_library(home, writing_task_id)
    tid = writing.id

    from report_writing.domain.blueprint_sync import chapters_for_blueprint

    data = library.to_dict()
    src = writing.to_dict()
    # 模板内容：大纲 / 要素 / 样本元信息；不覆盖库 id、不带写作运行态
    for key in (
        "outline_confirmed",
        "element_nodes",
        "sample_ready",
        "sample_name",
        "sample_chars",
        "sample_path",
        "category",
        "biz_type",
    ):
        if key in src:
            data[key] = copy.deepcopy(src.get(key))
    if writing.outline and list(writing.outline.chapters or []):
        # 副本里的章节整批进库；资料展开生成的章节只在副本里，chapters_for_blueprint 会排除
        filtered = chapters_for_blueprint(list(writing.outline.chapters))
        outline_src = copy.deepcopy(src.get("outline") or {})
        if not isinstance(outline_src, dict):
            outline_src = {}
        outline_src["chapters"] = [n.to_dict() for n in filtered]
        data["outline"] = outline_src
    elif "outline" in src:
        data["outline"] = copy.deepcopy(src.get("outline"))
    # 库标题保持库侧名称；描述可注明已同步
    data["description"] = (
        (library.description or "").strip()
        or f"已从文档副本 {tid} 同步"
    )
    data["steps"] = []
    data["status"] = "studying"
    data["chapters"] = []
    data["brief"] = None
    data["brief_confirmed"] = False
    data["materials_pack_id"] = str(getattr(library, "materials_pack_id", "") or "")
    data["project_folder_ids"] = list(getattr(library, "project_folder_ids", None) or [])
    updated = WritingTask.from_dict(data)
    bp_dir = home / "tasks" / bid
    TaskStore(bp_dir).save(updated)
    if updated.outline and updated.outline.chapters and not updated.outline_confirmed:
        confirm_outline(bp_dir)
        updated = TaskStore(bp_dir).load()
    save_blueprint_task(updated)
    return bid, updated


def _syncable_chapter_fields() -> tuple[str, ...]:
    """单章同步要搬的配置字段：只含写作配置，不含任何写作运行态。"""
    return (
        "title",
        "keywords",
        "describes",
        "content_blocks",
        "reference_text",
        "reference_text_edited",
        "material_files",
        "element_ids",
        "elements",
        "structure_only",
        "materials_expand",
        "compose",
        "extracts",
        "repeatable",
        "repeat_group",
        "title_pattern",
        "instance_hint",
    )


def _next_sibling_sequence(chapters: list, parent_sequence: str) -> str:
    """给蓝本里新增的章分配同级下一个序号。"""
    from report_writing.domain.outline import parent_sequence_of

    ps = (parent_sequence or "").strip()
    used: list[int] = []
    for node in chapters:
        seq = str(getattr(node, "sequence", "") or "").strip()
        node_ps = str(getattr(node, "parent_sequence", "") or "").strip() or parent_sequence_of(seq)
        if node_ps != ps:
            continue
        tail = seq.rsplit(".", 1)[-1]
        if tail.isdigit():
            used.append(int(tail))
    nxt = max(used) + 1 if used else 1
    return f"{ps}.{nxt}" if ps else str(nxt)


def _known_element_ids(home: Path, node) -> set[str]:
    """本章要素关联的合法 id 集合：个人要素库 ∪ 副本自身的要素。

    要素是用户级资源池（`element_library/items.json`），任务和蓝本都只是引用。
    不能拿蓝本的 `element_nodes` 当判据 —— 那是建库快照，副本里新关联的要素
    会被判成"蓝本没有"而静默丢光。
    """
    ids: set[str] = set()
    path = home / "element_library" / "items.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                eid = str(item.get("id") or "").strip()
                if eid:
                    ids.add(eid)
    for item in list(getattr(node, "elements", None) or []):
        eid = str(getattr(item, "id", "") or "").strip()
        if eid:
            ids.add(eid)
    return ids


def _load_copy_and_library(
    home: Path, writing_task_id: str
) -> tuple[WritingTask, WritingTask, str]:
    """加载文档副本与它的源蓝本，返回 (副本, 蓝本, 蓝本 id)。"""
    from report_writing.chat.helpers import _load_task
    from report_writing.services.task_ids import is_writing_task_id

    tid = (writing_task_id or "").strip()
    if not tid or not is_writing_task_id(tid):
        raise ValueError("需要文档写作副本 id")
    writing = _load_task(home, tid)
    if writing is None:
        raise ValueError("写作副本不存在")
    bid = str(getattr(writing, "source_blueprint_id", "") or "").strip()
    if not bid:
        raise ValueError("该副本没有源蓝本，无法同步到蓝本库")
    library = _load_task(home, bid)
    if library is None:
        raise ValueError(f"源蓝本不存在：{bid}")
    return writing, library, bid


def _apply_chapter_copy_to_library(
    home: Path, writing: WritingTask, library: WritingTask, chapter_key: str
) -> dict:
    """把副本里的一章写进蓝本 outline（原地改 library），返回这一章的同步结果。

    - 只动这一章：其它章节、要素、样本元信息都不碰；
    - 蓝本里有这一章就更新配置，没有就按副本的层级/序号新增；
    - 占位章可同步；资料展开生成的章节只在写作副本里，拒绝同步。
    """
    ck = (chapter_key or "").strip()
    if not ck:
        raise ValueError("需要 chapter_key")

    source_nodes = list(getattr(getattr(writing, "outline", None), "chapters", None) or [])
    node = next((n for n in source_nodes if str(n.key or "").strip() == ck), None)
    if node is None:
        raise ValueError(f"副本里没有该章节：{ck}")
    if bool(getattr(node, "materials_expand_generated", False)):
        raise ValueError(f"资料展开生成的章节不同步到蓝本库：{ck}")

    fields = _syncable_chapter_fields()
    payload = copy.deepcopy(node.model_dump())
    if library.outline is None:
        from report_writing.domain.models import OutlineTree

        library.outline = OutlineTree(chapters=[])
    # 持引用而非浅拷贝：新建章要真正落进蓝本，后续 finalize 才能看到
    bp_nodes = library.outline.chapters
    # 要素：只保留要素库里真实存在的引用；库里还没有任何要素时不过滤，
    # 避免把副本的关联整片丢光。样本、资料包、全文要求等文档级字段一律不动。
    known_ids = _known_element_ids(home, node)
    dropped: list[str] = []
    if known_ids:
        kept: list[str] = []
        for eid in list(payload.get("element_ids") or []):
            eid = str(eid).strip()
            if not eid:
                continue
            if eid in known_ids:
                kept.append(eid)
            else:
                dropped.append(eid)
        payload["element_ids"] = kept
        keep = set(kept)
        payload["elements"] = [
            item
            for item in list(payload.get("elements") or [])
            if str((item or {}).get("id") or "").strip() in keep
        ]

    sequence = str(payload.get("sequence") or "").strip()
    title = str(payload.get("title") or "").strip()
    parent_sequence = str(payload.get("parent_sequence") or "").strip()
    existing = next((n for n in bp_nodes if str(n.key or "").strip() == ck), None)
    if existing is None and sequence:
        existing = next(
            (n for n in bp_nodes if str(n.sequence or "").strip() == sequence),
            None,
        )
    if existing is None and title:
        existing = next(
            (
                n
                for n in bp_nodes
                if str(n.title or "").strip() == title
                and (
                    str(n.parent_sequence or "").strip()
                    or ""
                )
                == parent_sequence
            ),
            None,
        )

    if existing is not None:
        # 章节已存在：保留蓝本的 key / 序号 / 层级，只换写作配置
        for field in fields:
            setattr(existing, field, payload.get(field))
        # 蓝本里不该有展开生成的章；旧版本误同步进来的同 key 节点顺手清掉标记
        existing.materials_expand_generated = False
        action = "updated"
        target = existing
    else:
        if not sequence:
            # 副本没有序号（新加章）：按同级下一个序号排在末尾
            sequence = _next_sibling_sequence(bp_nodes, parent_sequence)
        payload["sequence"] = sequence
        payload["parent_sequence"] = parent_sequence
        payload["level"] = max(1, (parent_sequence.count(".") + 2) if parent_sequence else 1)
        payload["parent"] = ""
        # 占位章是模板节点，同步进蓝本后仍应是占位章
        target = type(node).model_validate(payload)
        bp_nodes.append(target)
        action = "created"

    return {
        "chapter_key": ck,
        "title": str(getattr(target, "title", "") or title),
        "sequence": str(getattr(target, "sequence", "") or sequence),
        "action": action,
        "dropped_element_ids": dropped,
        "blueprint_task_id": str(getattr(library, "id", "") or ""),
    }


def _persist_library_sync(home: Path, bid: str, library: WritingTask) -> WritingTask:
    """同步收尾：重排 outline、写盘、补 brief、目录未确认则确认、登记蓝本目录。"""
    from report_writing.domain.models import OutlineTree
    from report_writing.domain.outline import finalize_outline
    from report_writing.services.blueprint_catalog import save_blueprint_task

    bp_nodes = list(getattr(getattr(library, "outline", None), "chapters", None) or [])
    ordered = list(finalize_outline(bp_nodes, preserve_parents=True).chapters or [])
    if library.outline is None:
        library.outline = OutlineTree(chapters=ordered)
    else:
        library.outline.chapters = ordered

    bp_dir = home / "tasks" / bid
    store = TaskStore(bp_dir)
    store.save(library)
    from report_writing.controller import _ensure_brief_ready

    _ensure_brief_ready(library)
    store.save(library)
    if library.outline and library.outline.chapters and not library.outline_confirmed:
        from report_writing.controller import confirm_outline

        confirm_outline(bp_dir)
        library = store.load()
    save_blueprint_task(library)
    return library


def sync_chapter_copy_to_library(
    home: Path,
    writing_task_id: str,
    chapter_key: str,
) -> tuple[str, WritingTask, dict]:
    """显式同步**单个章节**：把文档副本里这一章的写作配置写回源库蓝本。"""
    writing, library, bid = _load_copy_and_library(home, writing_task_id)
    info = _apply_chapter_copy_to_library(home, writing, library, chapter_key)
    return bid, _persist_library_sync(home, bid, library), info


def sync_chapters_copy_to_library(
    home: Path,
    writing_task_id: str,
    chapter_keys: list[str] | None = None,
) -> tuple[str, WritingTask, list[dict]]:
    """显式同步若干章节：chapter_keys 为空表示全部可同步章节。

    逐章合并：蓝本已有该章则更新配置，没有则按序号新增；蓝本多出的章保留不删。
    占位章可同步；资料展开生成的章节只在写作副本里，不参与同步。
    """
    writing, library, bid = _load_copy_and_library(home, writing_task_id)
    nodes = list(getattr(getattr(writing, "outline", None), "chapters", None) or [])
    generated_keys = {
        str(getattr(n, "key", "") or "").strip()
        for n in nodes
        if bool(getattr(n, "materials_expand_generated", False))
    }
    keys = [str(k or "").strip() for k in list(chapter_keys or []) if str(k or "").strip()]
    if keys:
        blocked = [k for k in keys if k in generated_keys]
        if blocked:
            raise ValueError(
                f"资料展开生成的章节不同步到蓝本库：{'、'.join(blocked)}"
            )
    else:
        keys = [
            str(getattr(n, "key", "") or "").strip()
            for n in nodes
            if not bool(getattr(n, "materials_expand_generated", False))
        ]
        keys = [k for k in keys if k]
    if not keys:
        raise ValueError("副本里没有可同步到蓝本库的章节")
    items = [_apply_chapter_copy_to_library(home, writing, library, k) for k in keys]
    return bid, _persist_library_sync(home, bid, library), items


def _prepare_writing_task(home: Path, task: WritingTask) -> WritingTask:
    from report_writing.controller import _ensure_brief_ready, _ensure_outline_template

    path = home / "tasks" / task.id
    store = TaskStore(path)
    task = store.load()
    from report_writing.services.writing_lease import recover_stale_writing_task

    recover_stale_writing_task(task, path)
    task = store.load()
    if task.outline and not task.outline_confirmed:
        confirm_outline(path)
        task = store.load()
    _ensure_brief_ready(task)
    _ensure_outline_template(task, path)
    store.save(task)
    return task


