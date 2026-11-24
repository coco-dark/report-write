"""书写任务的实体。接口、落盘和阶段之间都使用这些对象。"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_serializer, field_validator, model_validator

from report_writing.domain.evidence_fact import Fact, FactOrigin, coerce_facts


class ChapterStatus(str, Enum):
    PENDING = "pending"
    SEARCHING = "searching"
    WRITING = "writing"
    CHECKING = "checking"
    AWAITING_CONFIRM = "awaiting_confirm"
    CONFIRMED = "confirmed"
    NEEDS_HUMAN = "needs_human"
    SKIPPED = "skipped"


class TaskStatus(str, Enum):
    STUDYING = "studying"
    RUNNING = "running"
    IDLE = "idle"
    AWAITING_CONFIRM = "awaiting_confirm"
    COMPLETED = "completed"
    # 任务级暂停：用户主动停止整批写作，待写章保留，可继续写作
    PAUSED = "paused"


class CheckAction(str, Enum):
    ACCEPT = "accept"
    REVISE = "revise"
    # 资料缺陷：资料缺失/没抽到事实，要用缺口词重新检索再通读，
    # 与「写法要改」的 revise 分开，调度器据此整轮重跑（P223）
    SEARCH = "search"
    NEEDS_HUMAN = "needs_human"


class HumanDecision(str, Enum):
    APPROVE = "approve"
    EDIT = "edit"
    RETURN = "return"
    SKIP = "skip"


class Entity(BaseModel):
    model_config = ConfigDict(extra="ignore")

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    @classmethod
    def from_dict(cls, data: dict[str, Any]):
        return cls.model_validate(data)


class ExtractItem(Entity):
    """一章需要从项目资料里取出的一项。"""

    name: str
    kind: str = "文本"
    source: str = ""
    hint: str = ""
    required: bool = True
    style: str = "归纳"


class ContentBlock(Entity):
    """章节内容块：文字、表格结构或图片占位（图片暂不生成）。"""

    kind: str = "text"  # text | table | image
    note: str = ""
    rows: int = 0
    cols: int = 0
    headers: list[str] = Field(default_factory=list)
    merges: list[dict[str, Any]] = Field(default_factory=list)
    cells_sample: list[list[str]] = Field(default_factory=list)
    # 表格列分析：header / role(fixed|variable|mixed) / note
    column_roles: list[dict[str, Any]] = Field(default_factory=list)
    # 相对固定的表头/栏目名/单位行等（跨项目可复用）
    fixed_items: list[str] = Field(default_factory=list)
    # 随项目变化的单元格/行项（写作时需从资料填充）
    variable_items: list[str] = Field(default_factory=list)
    # 条件行：这些行不是固定内容，只有项目资料里确实存在对应内容时才保留。
    # 每项形如 {"row": 2, "label": "电气一次系统单元", "match": "电气一次",
    #          "column": 1, "action": "drop"}
    conditional_rows: list[dict[str, Any]] = Field(default_factory=list)
    compose: str = ""  # source_only | hybrid | auto_generate | fixed；空=跟随章节
    template_text: str = ""  # 套话原文，可用 {{槽名}}

    @field_validator("cells_sample", mode="before")
    @classmethod
    def _coerce_cells_sample(cls, value: Any) -> list[list[str]]:
        # 模型常返回一维字符串列表；入库/校验前统一成二维
        from report_writing.domain.content_blocks import normalize_cells_sample

        return normalize_cells_sample(value)

    @model_validator(mode="after")
    def _fill_conditional_rows(self):
        """表格未声明条件行时兜底推断，避免样板行被当成固定内容原样输出。"""
        if getattr(self, "kind", "") != "table" or getattr(self, "conditional_rows", None):
            return self
        from report_writing.domain.conditional_rows_infer import infer_conditional_rows

        inferred = infer_conditional_rows(
            {
                "kind": "table",
                "headers": list(self.headers or []),
                "cells_sample": list(self.cells_sample or []),
            }
        )
        if inferred:
            self.conditional_rows = inferred
        return self


def _fold_compose_input(data: Any) -> Any:
    """把旧字段 presence / fixed_output 折算成 compose，保证只有 compose 一个事实源。"""
    if not isinstance(data, dict):
        return data
    presence = data.get("presence")
    fixed = data.get("fixed_output")
    if presence in (None, "") and fixed is None:
        return data
    from report_writing.domain.chapter_compose import normalize_compose

    return {
        **data,
        "compose": normalize_compose(
            data.get("compose"),
            fixed_output=bool(fixed),
            presence=presence,
        ),
    }


class ChapterRequirement(Entity):
    key: str
    title: str
    sequence: str = ""
    level: int = 1
    parent: str = ""
    # 用户在章节配置里手写的检索词。与 describes 里的要点不同：这里写的是
    # 「到资料里找什么、从哪个分组找」，收集阶段直接吃它，不靠模型再拆一遍。
    keywords: list[str] = Field(default_factory=list)
    describes: str = ""
    # 章节写作要求：富文本（HTML），与 OutlineNode.describes 同源，直接进提示词
    # （不降成纯文本，模型自己读 <p>/<ol> 结构）。
    extracts: list[ExtractItem] = Field(default_factory=list)
    content_blocks: list[ContentBlock] = Field(default_factory=list)
    # 整章版式，与 OutlineNode.layout 同源：single_paragraph 时整章一次成文。
    # 不解析 describes 的措辞来判断（P31），只在分析阶段由模型给值。
    layout: str = "multi_paragraph"
    reference_text: str = ""  # 参考正文：学写法/格式；fixed_output 时作为必须照抄的固定正文
    boundary: str = ""
    depends_on: list[str] = Field(default_factory=list)
    material_files: list[str] = Field(default_factory=list)
    element_ids: list[str] = Field(default_factory=list)
    element_results: list[dict[str, Any]] = Field(default_factory=list)
    # 对话里用户说明的原文，写作时与要素同为内容依据；不据此生成/回填要素槽
    content_basis: list[str] = Field(default_factory=list)
    structure_only: bool = False  # 纯目录节点：不写正文、不检索
    # 资料展开占位章：`structure_only` 为真但它是写作入口（要先展开成同级多章），
    # 不能当目录节点跳过，否则批量写作会把它静默标成 SKIPPED（P126）。
    materials_expand: bool = False
    # 占位章展开生成的章：正文来自展开时确认的资料原文，只整理不改写（不检索、不通读、不做改写检查）
    materials_expand_generated: bool = False
    compose: str = "hybrid"  # source_only | hybrid | auto_generate | fixed

    @model_validator(mode="before")
    @classmethod
    def _rich_describes(cls, data: Any) -> Any:
        """写作要求统一成富文本：各处构造点可能仍给纯文本（如样本分析）。

        已是富文本原样保留；纯文本按行首标记整理成段落 + 列表，
        这样 `#describes` 段永远是 HTML，不需要再降级。
        """
        if not isinstance(data, dict):
            return data
        raw = str(data.get("describes") or "")
        if not raw.strip():
            return data
        from report_writing.domain.chapter_spec import ensure_spec_html

        return {**data, "describes": ensure_spec_html(raw)}

    @property
    def scope_text(self) -> str:
        """本章可能写到对象名的全部文本：标题、检索词、写作说明、查找项、对话补充原文。

        用途是和资料的分组名（工作表名、片名）做字面匹配来收窄范围。
        必须合在一处取：用户把「只要某某范围」写在检索词、标题还是写作说明里，
        过滤都得同样生效 —— 分开取会让同一句话换个地方写就不灵。
        """
        parts = [self.title, self.describes, *self.keywords]
        for item in self.extracts:
            parts.extend([item.name, item.hint, item.source])
        parts.extend(self.content_basis)
        return " ".join(part.strip() for part in parts if part and part.strip())

    @computed_field  # type: ignore[prop-decorator]
    @property
    def fixed_output(self) -> bool:
        """由 compose 派生：固定内容即 compose=fixed，不再单独存一份。"""
        from report_writing.domain.chapter_compose import COMPOSE_FIXED, normalize_compose

        return normalize_compose(self.compose) == COMPOSE_FIXED

    @computed_field  # type: ignore[prop-decorator]
    @property
    def presence(self) -> str:
        """由 compose 派生：资料驱动才「有资料才写」。"""
        from report_writing.domain.chapter_compose import (
            COMPOSE_SOURCE_ONLY,
            PRESENCE_ALWAYS,
            PRESENCE_IF_MATERIALS,
            normalize_compose,
        )

        if normalize_compose(self.compose) == COMPOSE_SOURCE_ONLY:
            return PRESENCE_IF_MATERIALS
        return PRESENCE_ALWAYS

    @model_validator(mode="before")
    @classmethod
    def _fold_compose_aliases(cls, data: Any) -> Any:
        """只传 presence / fixed_output 的老调用方：先折算成 compose，再走校验。"""
        return _fold_compose_input(data)

    @model_validator(mode="after")
    def _sync_compose_fields(self):
        from report_writing.domain.chapter_compose import apply_compose_fields

        apply_compose_fields(self)
        return self


class ChapterElement(Entity):
    """兼容旧版：章节内嵌要素。新路径请用独立 ElementNode + element_ids。"""

    id: str = ""
    name: str = ""
    kind: str = "fixed"  # fixed | kv | table | file（旧 rag_search）| file_slot | llm_generate | node_ref | image
    value: str = ""
    prompt: str = ""
    ref_key: str = ""
    ref_field: str = "points"  # points | describes | extracts（旧值 generate 按 points 处理，不参与写作）
    required: bool = True


class KeyValueEntry(Entity):
    """键值对一行（要素库 / 任务要素可多条）。"""

    key: str = ""
    value: str = ""


class FileSlotDef(Entity):
    """蓝本/要素上预设的文件插槽：编号 + 名称。

    `no=0` 表示尚未配置编号（前端新增行就是 0）。解析侧遇到 0 跳过并报警，
    不能回落成 1 号槽 —— 那等于静默把要素接到另一份文件上。
    """

    no: int = 0
    name: str = ""


class ElementAttachedFile(Entity):
    """要素「文件」类型上挂载的附件；上传后需手动解析才能读取。"""

    file_id: str = ""
    file_name: str = ""
    source_path: str = ""
    parse_status: str = "pending"  # pending | parsed | error
    parse_error: str = ""
    file_size: int = 0
    created_at: str = ""
    parsed_at: str = ""


class MaterialsSlotFill(Entity):
    """资料包内某一槽位的文件填充。"""

    slot_no: int = 1
    file_id: str = ""
    file_name: str = ""
    source_path: str = ""  # 相对用户工作区或绝对路径
    # pending | parsed | error；资料包负责上传/解析，检索词在要素上
    parse_status: str = ""
    parse_error: str = ""
    parsed_at: str = ""


class MaterialsPack(Entity):
    """资料包：项目文件按槽位填充；可被多文档引用；入库后出现在资料库。"""

    id: str = ""
    name: str = ""
    user_id: str = ""
    in_library: bool = False  # false=待入库收集；true=资料库可选
    # 槽位定义（编号/名称）；检索词不在资料包上，由要素引用时配置
    slot_schema: list[FileSlotDef] = Field(default_factory=list)
    # 展示顺序：slot_no 列表；空则按编号升序。编号本身仍是稳定身份（文件目录 / 要素引用）
    slot_order: list[int] = Field(default_factory=list)
    # 曾与之同步过的蓝本 id，便于蓝本改槽位时回写资料库中的包
    blueprint_ids: list[str] = Field(default_factory=list)
    slots_fill: list[MaterialsSlotFill] = Field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""


class ElementNode(Entity):
    """独立要素节点：可单独新建，再通过连线挂到章节。"""

    id: str = ""
    name: str = ""
    # fixed | kv | file（旧 rag_search）| llm_generate | node_ref | file_slot | image
    kind: str = "file"
    value: str = ""
    kv_pairs: list[KeyValueEntry] = Field(default_factory=list)
    prompt: str = ""
    ref_key: str = ""
    ref_kind: str = "chapter"  # chapter | element
    ref_field: str = "points"  # points | describes | result | draft（旧值 generate 按 points 处理）
    # 引用章节写作正文：多选章节 key（按大纲顺序拼接），ref_kind=chapter 且 ref_field=draft 时生效。
    # 章节未写作或正文为空则该段留空，不伪造内容。
    ref_chapter_keys: list[str] = Field(default_factory=list)
    material_files: list[str] = Field(default_factory=list)
    # 兼容旧数据；知识库已下线，新流程勿再写入
    knowledge_folder_ids: list[str] = Field(default_factory=list)
    knowledge_scope: str = "both"
    # 文件插槽：蓝本预设编号槽位；写作时从绑定资料包取文件全文
    file_slots: list[FileSlotDef] = Field(default_factory=list)
    # 文件要素：多附件；需手动解析后才能读取
    files: list[ElementAttachedFile] = Field(default_factory=list)
    result: str = ""
    required: bool = True
    library_item_id: str = ""  # 从个人要素库克隆时记录来源 lib-el-*
    # 库收录元数据：未收入要素库时也保留在任务要素上，避免「暂不收录」后分类/标签/作用丢失
    category: str = ""
    tags: list[str] = Field(default_factory=list)
    purpose: str = ""
    # 写作送模型时本要素 value 字数上限；0=系统默认，-1=本章剩余预算内尽量全文
    write_pack_max_chars: int = 0
    # 图片要素：upload=上传固定图；llm=文生图（prompt）
    image_source: str = "upload"
    image_path: str = ""
    # 变动要素：日期、编号、口径这类每次写作都要人工更新一遍的固定数据。
    # 写作前比对签名，写完后又没改过就拦下，要求确认沿用或去修改（避免旧数据写进正文）。
    volatile: bool = False
    # 上次写作所用数据的签名：留着且当前数据没改 = 还没确认沿用；确认后清空
    volatile_sig_at_run: str = ""

    def volatile_data_signature(self) -> str:
        """变动要素的人工数据指纹：只算 kind / value / 键值对，不含解析结果与名称。"""
        import hashlib

        kv = sorted([[str(pair.key or ""), str(pair.value or "")] for pair in (self.kv_pairs or [])])
        raw = json.dumps([str(self.kind or ""), str(self.value or ""), kv], ensure_ascii=False)
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()

    @computed_field  # type: ignore[prop-decorator]
    @property
    def volatile_pending(self) -> bool:
        """变动要素自上次写作/确认后没改过：开写前须确认沿用，前端据此显示「待确认」。"""
        stamp = str(self.volatile_sig_at_run or "").strip()
        return bool(self.volatile and stamp) and stamp == self.volatile_data_signature()


class ElementLibraryItem(Entity):
    """个人要素库条目（跨任务复用）；拓扑上通过 link_ids 互相关联。"""

    id: str = ""
    name: str = ""
    kind: str = "kv"
    value: str = ""
    kv_pairs: list[KeyValueEntry] = Field(default_factory=list)
    prompt: str = ""
    ref_key: str = ""
    ref_kind: str = "element"
    ref_field: str = "result"
    material_files: list[str] = Field(default_factory=list)
    knowledge_folder_ids: list[str] = Field(default_factory=list)
    knowledge_scope: str = "both"
    file_slots: list[FileSlotDef] = Field(default_factory=list)
    files: list[ElementAttachedFile] = Field(default_factory=list)
    required: bool = True
    category: str = ""
    tags: list[str] = Field(default_factory=list)
    purpose: str = ""  # 作用说明
    write_pack_max_chars: int = 0
    image_source: str = "upload"
    image_path: str = ""
    link_ids: list[str] = Field(default_factory=list)  # 关联的其它库内要素 id
    created_at: str = ""
    updated_at: str = ""


class OutlineNode(Entity):
    """目录树的一个节点。确认后作为学习与写作的章节骨架。"""

    key: str = ""
    sequence: str = ""
    title: str
    level: int = 1
    parent: str = ""
    parent_sequence: str = ""
    keywords: list[str] = Field(default_factory=list)
    # 章节写作要求：唯一存储字段，内容是富文本（HTML）。
    # 段落 = 怎么写（写作要点 / 写作风格 / 格式 / 描述方式 / 特点），有序列表 = 写什么。
    describes: str = ""
    content_blocks: list[ContentBlock] = Field(default_factory=list)
    reference_text: str = ""  # 参考正文；fixed_output 时为固定正文
    # 用户手动改过/清空过参考正文：分析/重新分析不得自动覆盖（除非用户显式要求）
    reference_text_edited: bool = False
    material_files: list[str] = Field(default_factory=list)
    element_ids: list[str] = Field(default_factory=list)
    elements: list[ChapterElement] = Field(default_factory=list)
    structure_only: bool = False  # 仅目录标题，不需要写作要点/检索词
    # 不参与自动编号：前言、目录、摘要这类章本来就没有序号。
    # 置为 True 时序号恒为空，重排序号时也不占同级编号（否则一次「重排序号」就会把号补回来）。
    unnumbered: bool = False
    # 整章版式：single_paragraph 时整章一次成文（版式要求单段落/不分段/不分条列），
    # 否则按组成块分块写。分析阶段由模型给值，不在这里解析写作要求的措辞。
    layout: str = "multi_paragraph"
    compose: str = "hybrid"
    extracts: list[ExtractItem] = Field(default_factory=list)
    # 可重复章模板：蓝本保留一个锚点，写作副本按项目实例展开为多章
    repeatable: bool = False
    repeat_group: str = ""
    title_pattern: str = ""  # 如「对侧{name}工程概况」
    instance_hint: str = ""  # 判定说明，如「依据工程有无对侧变电站信息生成」
    instance_name: str = ""  # 仅实例节点；模板为空
    from_template_key: str = ""  # 实例回溯模板 key
    # 占位章：从资料展开为同级多章（非套模板改名）
    materials_expand: bool = False
    # 资料展开确认后自动生成的章：留在写作文档，同步/收录蓝本库时排除
    materials_expand_generated: bool = False

    # 写作要求的纯文本视图：不落库，由富文本派生。
    # 提示词、检查、检索都用这一份 —— 直接喂 HTML 模型会照抄标签。
    @property
    def describes_text(self) -> str:
        from report_writing.domain.chapter_spec import html_to_text

        return html_to_text(self.describes)

    def set_describes_text(self, value: str) -> None:
        """按纯文本写入：行首 `1.` / `-` 还原成列表，其余成段。

        自动分析产出的是「1. …\\n2. …」分点文本，不能整段塞进一个 <p>，
        否则富文本里看到的是一坨带编号的长句。
        """
        from report_writing.domain.chapter_spec import text_to_spec_html

        self.describes = text_to_spec_html(str(value or ""))

    @model_validator(mode="before")
    @classmethod
    def _normalize_describes(cls, data: Any) -> Any:
        """兼容老字段名与纯文本：`spec_html` / 纯文本 describes 都折成富文本。

        已是富文本的 describes 原样保留，不重排。points 是已废弃字段，存量数据不处理，
        出现就丢掉（写什么统一写进 describes 的列表项）。
        """
        if not isinstance(data, dict):
            return data
        from report_writing.domain.chapter_spec import ensure_spec_html

        merged = dict(data)
        merged.pop("points", None)
        legacy_html = str(merged.pop("spec_html", "") or "").strip()
        current = str(merged.get("describes") or "").strip()
        if legacy_html:
            merged["describes"] = legacy_html
        elif current:
            merged["describes"] = ensure_spec_html(current)
        return merged

    @computed_field  # type: ignore[prop-decorator]
    @property
    def fixed_output(self) -> bool:
        """由 compose 派生：固定内容即 compose=fixed，不再单独存一份。"""
        from report_writing.domain.chapter_compose import COMPOSE_FIXED, normalize_compose

        return normalize_compose(self.compose) == COMPOSE_FIXED

    @computed_field  # type: ignore[prop-decorator]
    @property
    def presence(self) -> str:
        """由 compose 派生：资料驱动才「有资料才写」。"""
        from report_writing.domain.chapter_compose import (
            COMPOSE_SOURCE_ONLY,
            PRESENCE_ALWAYS,
            PRESENCE_IF_MATERIALS,
            normalize_compose,
        )

        if normalize_compose(self.compose) == COMPOSE_SOURCE_ONLY:
            return PRESENCE_IF_MATERIALS
        return PRESENCE_ALWAYS

    @model_validator(mode="before")
    @classmethod
    def _fold_compose_aliases(cls, data: Any) -> Any:
        """只传 presence / fixed_output 的老调用方：先折算成 compose，再走校验。"""
        return _fold_compose_input(data)

    @model_validator(mode="after")
    def _sync_compose_fields(self):
        from report_writing.domain.chapter_compose import apply_compose_fields

        apply_compose_fields(self)
        return self


class AutoStudyDraft(Entity):
    """依据文档学习后待人工确认的章节要点草案；可含资料中新发现的子章节。"""

    chapter_key: str = ""
    sequence: str = ""
    title: str = ""
    keywords: list[str] = Field(default_factory=list)
    describes: str = ""
    content_blocks: list[ContentBlock] = Field(default_factory=list)
    matched: bool = False
    sample_excerpt: str = ""
    is_new: bool = False
    parent_key: str = ""
    level: int = 1
    accepted: bool = True
    structure_only: bool = False
    layout: str = "multi_paragraph"
    extracts: list[dict[str, Any]] = Field(default_factory=list)
    presence: str = "always"
    compose: str = "hybrid"
    boilerplate: str = ""
    # 生成草案时的配置版本：章节配置在其后发生过修改即视为过期，不再要求确认
    config_rev: int = 0


class OutlineDiffItem(Entity):
    """Agent tool：学习时发现的目录差异项。"""

    action: str = "add"  # add
    sequence: str = ""
    title: str = ""
    parent_sequence: str = ""
    chapter_key: str = ""


class OutlineExtractDraft(Entity):
    """extract_outline_from_document 待确认的新目录章节。"""

    chapter_key: str = ""
    sequence: str = ""
    title: str = ""
    parent_key: str = ""
    parent_sequence: str = ""
    level: int = 1
    accepted: bool = True


class ExtractOutlineToolResult(Entity):
    """extract_outline_from_document tool 的结构化结果。"""

    tool: str = "extract_outline_from_document"
    needs_confirmation: bool = True
    outline_mismatch: bool = False
    message: str = ""
    new_chapter_count: int = 0
    outline_diff: list[OutlineDiffItem] = Field(default_factory=list)
    selected_chapter_keys: list[str] = Field(default_factory=list)
    drafts: list[OutlineExtractDraft] = Field(default_factory=list)


class StudyDocumentToolResult(Entity):
    """study_from_document tool 的结构化结果（仅写作要点，不含目录 diff）。"""

    tool: str = "study_from_document"
    needs_confirmation: bool = True
    outline_mismatch: bool = False
    message: str = ""
    new_chapter_count: int = 0
    outline_diff: list[OutlineDiffItem] = Field(default_factory=list)
    drafts: list[AutoStudyDraft] = Field(default_factory=list)


class MaterialsExpandChapterDraft(Entity):
    """占位章从资料展开：待确认的同级章（序号 / 名称 / 内容摘录）。"""

    temp_id: str = ""
    sequence: str = ""
    parent_sequence: str = ""  # 确认卡可选手动上级（序号）
    title: str = ""
    summary: str = ""  # 一句依据说明
    content: str = ""  # 资料中与该章相关的内容摘录，供确认时展示
    structure_only: bool = False  # 模型标记的目录/清单/索引类节点
    accepted: bool = True


class MaterialsExpandPending(Entity):
    """资料展开两阶段草案：先确认匹配内容，再确认章节目录+内容。"""

    tool: str = "propose_materials_expand"
    needs_confirmation: bool = True
    # content = 待确认整段匹配内容；chapters = 待确认拆章结果
    stage: str = "content"
    placeholder_key: str = ""
    placeholder_title: str = ""
    placeholder_sequence: str = ""
    placeholder_parent: str = ""
    insert_after_key: str = ""
    message: str = ""
    keywords: str = ""
    instruction: str = ""
    snippet_chars: int = 0
    raw_snippets: str = ""  # 关键词截取的原始资料
    matched_content: str = ""  # 阶段1 章节行序列化成的 HTML（确认卡展示用）
    # 阶段1 模型分批产出的章节行（序号 / 名称 / 内容）：阶段2 只换号落盘，
    # 不再把整段内容重新分段喂模型拆章（P332）
    matched_rows: list[MaterialsExpandChapterDraft] = Field(default_factory=list)
    source_text: str = ""  # 内容确认后供复查使用
    chapters: list[MaterialsExpandChapterDraft] = Field(default_factory=list)
    # 本占位章上一次展开写入的章节 key：再次展开时按此精确替换，
    # 避免仅靠序号/父链推断（首章可能被顺延成 2.6 之类，结构上无法区分）。
    expanded_chapter_keys: list[str] = Field(default_factory=list)


class SpecMetaRequest(Entity):
    """写作规格的分类与标签（供后续 Agent 选用）。"""

    title: str = ""
    category: str = ""
    tags: list[str] = Field(default_factory=list)
    description: str = ""


class ProjectFoldersRequest(Entity):
    """写作任务绑定的项目资料根（知识库文件夹）。"""

    project_folder_ids: list[str] = Field(default_factory=list)
    project_folder_label: str = ""


class CreateBlueprintRequest(Entity):
    title: str = ""
    category: str = ""
    tags: list[str] = Field(default_factory=list)
    description: str = ""
    biz_type: str = "002"


class BlueprintSummary(Entity):
    id: str
    title: str = ""
    category: str = ""
    tags: list[str] = Field(default_factory=list)
    description: str = ""
    chapter_count: int = 0
    element_count: int = 0
    outline_confirmed: bool = False
    enabled: bool = True
    updated_at: str = ""


class BlueprintEnabledRequest(Entity):
    enabled: bool = True


class AutoStudyConfirmRequest(Entity):
    drafts: list[AutoStudyDraft] = Field(default_factory=list)


class AutoStudyTextRequest(Entity):
    chapter_keys: list[str] = Field(default_factory=list)
    text: str = ""
    use_sample: bool = False  # 使用蓝本已上传并 RAG 解析的样本
    use_llm: bool = False  # 是否用模型整理目录（默认关，避免覆盖目录页规则结果）
    re_extract: bool = False  # 用户主动整本重提：先解开 outline_confirmed 再 generate
    # 显式重学：默认「已有写作要点就不重算」，仅用户点名重学时才为 True
    force: bool = False
    # 是否由用户显式发起。页面兜底、触发回放等自动链路传 False，
    # 此时服务端忽略 force，按「已有要点跳过 + 刚跑完跳过」处理（P239）
    user_initiated: bool = True


class ConfirmOutlineExtractRequest(Entity):
    drafts: list[OutlineExtractDraft] = Field(default_factory=list)
    apply_outline: bool = True
    continue_study: bool = True


class OutlineExtractMergeRequest(Entity):
    accept_ids: list[str] = Field(default_factory=list)


class OutlineTree(Entity):
    chapters: list[OutlineNode] = Field(default_factory=list)


class ParsePointsRequest(Entity):
    """粘贴原文，让模型单独解析本章写作要点。"""

    text: str = ""
    title: str = ""
    sequence: str = ""


class SuggestKeywordsRequest(Entity):
    """按当前写作要点生成检索词；不改写作要点本身。"""

    chapter_key: str = ""
    title: str = ""
    describes: str = ""


class JudgeLayoutRequest(Entity):
    """按现有写作要点重判整章版式；只改 layout，不动写作要点。"""

    chapter_keys: list[str] = Field(default_factory=list)


class MetaFromPointsRequest(Entity):
    """按当前写作要求（富文本）/ 原文重新生成章节说明（不改补充提示词）。"""

    chapter_key: str = ""
    title: str = ""
    sequence: str = ""
    # 当前写作要求：富文本原样进提示词，不再拆成要点行
    describes: str = ""
    point_items: list[dict] = Field(default_factory=list)
    compose: str = ""
    presence: str = ""
    reference_text: str = ""


class PolishChapterSpecRequest(Entity):
    """把用户写在富文本框里的草稿润色成结构化的章节写作要求。"""

    chapter_key: str = ""
    title: str = ""
    spec_text: str = ""


class ElementDraftFromPointRequest(Entity):
    """要点待补项 → 要素配置草稿。"""

    chapter_key: str = ""
    title: str = ""
    sequence: str = ""
    describes: str = ""
    point_text: str = ""
    slot: str = ""
    point_id: str = ""


class WritingBrief(Entity):
    template_id: str
    template_version: str
    analyzed_by: str = ""
    voice: str = ""
    layout: str = ""
    paragraph_format: str = ""
    chapters: list[ChapterRequirement] = Field(default_factory=list)

    def chapter(self, key: str) -> ChapterRequirement:
        for item in self.chapters:
            if item.key == key:
                return item
        raise KeyError(key)


class EvidenceCard(Entity):
    id: str
    point: str = ""
    source_file: str = ""
    location: str = ""
    excerpt: str = ""
    query: str = ""
    relevance: int = 0
    specificity: int = 0
    source_score: int = 0
    consistency: int = 0
    adopted: bool = False
    reject_reason: str | None = None

    @computed_field
    @property
    def total(self) -> int:
        return self.relevance + self.specificity + self.source_score + self.consistency


class Paragraph(Entity):
    index: int
    text: str = ""
    evidence_ids: list[str] = Field(default_factory=list)
    # 这一段写作时可用到的事实的出处。检查据此回读那几行原文，核对数值与专名；
    # 单次生成、固定组稿等没有分块归属的路径留空 —— 这类段落只核写作要点（P125）。
    fact_origins: list[FactOrigin] = Field(default_factory=list)
    # 检查判定要删的原文片段：不从 `text` 里物理删除，只记成划掉标记；
    # 导出、预览、检查与计分统一按标记过滤，原文仍可恢复（P307）。
    excluded_spans: list[str] = Field(default_factory=list)
    # 整段被划掉：`text` 保留，仅从可见正文与检查输入里移除。
    excluded: bool = False

    def visible_text(self) -> str:
        """段落的可见正文：整段划掉返回空，段内划掉的片段逐字剔除。"""
        if self.excluded:
            return ""
        text = self.text
        for span in self.excluded_spans:
            if span:
                text = text.replace(span, "")
        return text


class ChapterDraft(Entity):
    title: str = ""
    paragraphs: list[Paragraph] = Field(default_factory=list)
    uncovered_points: list[str] = Field(default_factory=list)


class ParagraphComment(Entity):
    index: int
    message: str = ""
    # 缺陷类型。`note` 只是给人看的建议，不参与退回，也不回放给下一轮写作 ——
    # 否则「建议…」这类条目会每轮以「上一轮的建议未落实」重现，而写作侧按设计
    # 不会为它重写，用户看到的就是同一句话永远改不掉。
    kind: str = ""
    # 检查模型对「这条是否必须改」的显式判断：True=可执行缺陷、False=建议类。
    # None 表示模型没给（老数据/漏填），调用方再按文案规则兜底。
    actionable: bool | None = None
    # 资料原文里的正确值：正文写错了数值/专名时，检查模型顺手给出该怎么改。
    # 只给改写用，不参与路由判定。
    expected: str = ""
    # `expected` 的出处（如 `seg-0007 第12–14行`），便于写作与人工核对。
    origin: str = ""
    # 检查模型显式给出的「应回原文查找的项名/字段名」（如 `建设单位`、`设计单位`）。
    # 只作为缺口轮的检索词，不参与「是否缺口」的判定（判定看 kind + expected）；
    # 取值为空或给出整句都会被丢弃 —— 检索词必须能在片段原文里字面命中。
    search_terms: list[str] = Field(default_factory=list)
    # 章内重复缺陷：本条指向的段要删，这一项指向要**保留**的那一段（段号，-1 = 未指定）。
    # 只有它能让改稿指令写成「保留第 N 段、本段输出空」，避免两段各删一次（P128）。
    keep_index: int = -1
    # 结构化「要删掉的原文」：检查模型逐字给出，写作侧据此从本轮事实与上一稿里剔除。
    # 比从 message 里正则抠引号可靠 —— 正则可作为模型漏填时的兜底，不能当主路径（P277）。
    removals: list[str] = Field(default_factory=list)
    # 整段删除：按 index 定位该段，写作侧把上一稿该段整段清空、并把该段原文当删除句剔除。
    # 只写「请整段删除」而不给原文时，写作侧无从执行，只能靠这个布尔字段（P283）。
    drop_paragraph: bool = False


class CheckResult(Entity):
    action: CheckAction
    comments: list[ParagraphComment] = Field(default_factory=list)
    reason: str = ""
    # 写作检查分 0–100，只供展示；不参与是否重写的判定
    score: int = 0
    # 是否存在重大缺陷（编造数值/引用无据/串写邻章/组成块缺失）：重写的唯一依据
    below_threshold: bool = False
    # 判定入参摘要：两次检查结论不同时，靠它分辨是资料/事实变了，还是判据变了
    audit: dict[str, Any] = Field(default_factory=dict)


class ChapterState(Entity):
    key: str
    title: str = ""
    status: ChapterStatus = ChapterStatus.PENDING
    evidence: list[EvidenceCard] = Field(default_factory=list)
    # 收集阶段通读资料抽出的事实清单：写作阶段只消费，不再重读资料。
    # facts_ready=False 表示通读没跑通（脚本模型 / 无模型 / 失败），写作会记成缺口。
    # 每条事实带来源位置（段号 / 表号），文本与表格重叠时才能在收集阶段判重。
    facts: list[Fact] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    facts_ready: bool = False
    fact_windows: int = 0  # 通读用了几段资料（过程条展示）
    # 本章为每个查找项读过的片（`{查找项: [片号]}`）：只在**本章内**去重，
    # 绝不跨章共享 —— 跨章共享会让标记误判的片在后续章永远读不到（P154）。
    # 按查找项分记而不按章合并：新查找项的内容可能就在旧查找项读过的片里，
    # 按章合并会把这些片判成「已读」而漏掉（P157）
    read_seg_ids: dict[str, list[str]] = Field(default_factory=dict)
    # 收集需求（查找项、只要什么、写作意图）随章节保存，一章只算一次。
    # 不缓存就会有：检索按 A 组查找项找资料、通读按 B 组抽事实，两边对不上，
    # 同一份写作要求两次成文拿到的依据都不同。要求改动时按签名重算。
    brief: dict[str, Any] = Field(default_factory=dict)
    draft: ChapterDraft | None = None
    checks: list[CheckResult] = Field(default_factory=list)
    revision_count: int = 0
    # 缺口补搜轮数：缺口只在本章已读片段内回查，不再扩大检索；
    # 轮数保留用于上限判断与人工提示（见 check/supervisor，P308）
    supplement_rounds: int = 0
    # 连续几次通读一条新事实都没抽到：达到上限说明资料里确实没有本章要写的内容，
    # 再读也是同一批片，转人工补充资料，不再重试（P249）。重新检索到新资料时归零。
    facts_stall: int = 0
    official_text: str = ""
    human_note: str = ""
    # 写这一章的会话 id：任务可在多个会话间共用（复用焦点文档、切焦点），
    # 会话回放时只还原本会话写的章，否则会把别的会话的写作过程显示出来（P158）。
    # 空串表示不是对话写作写的（任务 API / 老任务），回放时按「不属于任何会话」照旧显示
    written_by_session: str = ""

    @model_validator(mode="before")
    @classmethod
    def _coerce_facts(cls, data: Any) -> Any:
        """老任务落盘的是 `list[str]`：读回时补成只有内容、没有来源的事实。"""
        if isinstance(data, dict) and data.get("facts") is not None:
            data = {**data, "facts": coerce_facts(data["facts"])}
        return data

    @model_validator(mode="before")
    @classmethod
    def _coerce_read_ids(cls, data: Any) -> Any:
        """老任务落盘的是章级 `list[str]`：读回时清空，宁可重读一遍也不能漏读。"""
        if isinstance(data, dict) and isinstance(data.get("read_seg_ids"), list):
            data = {**data, "read_seg_ids": {}}
        return data

    def adopted_evidence(self) -> list[EvidenceCard]:
        return [card for card in self.evidence if card.adopted]


class StepEvent(Entity):
    """流水线一步的执行状态和结果。

    ``result`` 只作过程展示，**会被截断**（见 ``compact``）：
    整条任务存在 MySQL 单文档里（上限 16MB），历史步骤只增不减曾撑到 15MB
    导致保存失败、任务记录被删。
    """

    step: str
    status: str
    chapter: str = ""
    title: str = ""
    result: dict[str, Any] = Field(default_factory=dict)

    # 单条步骤结果里，字符串字段的截断上限
    _RESULT_STR_MAX = 600
    _RESULT_LIST_MAX = 12

    def compact(self) -> "StepEvent":
        """返回精简副本：长文本/长列表截断，只保留过程展示所需。"""

        def _shrink(value: Any) -> Any:
            if isinstance(value, str):
                raw = value
                if len(raw) <= self._RESULT_STR_MAX:
                    return raw
                return raw[: self._RESULT_STR_MAX] + "…（过程记录已截断）"
            if isinstance(value, list):
                head = [_shrink(v) for v in value[: self._RESULT_LIST_MAX]]
                if len(value) > self._RESULT_LIST_MAX:
                    head.append(f"…共 {len(value)} 项")
                return head
            if isinstance(value, dict):
                return {k: _shrink(v) for k, v in value.items()}
            return value

        return StepEvent(
            step=self.step,
            status=self.status,
            chapter=self.chapter,
            title=self.title,
            result={k: _shrink(v) for k, v in (self.result or {}).items()},
        )


# 任务保留的步骤条数上限：历史只作过程回看，留最近这些足够
MAX_KEPT_STEPS = 400


def compact_steps(steps: list[Any] | None) -> list[Any]:
    """截断步骤历史，避免整条任务撑爆单文档上限。"""
    rows = list(steps or [])
    if len(rows) > MAX_KEPT_STEPS:
        rows = rows[-MAX_KEPT_STEPS:]
    out: list[Any] = []
    for item in rows:
        if isinstance(item, StepEvent):
            out.append(item.compact())
        else:
            out.append(item)
    return out


class WritingTask(Entity):
    id: str
    template_id: str = ""
    template_version: str = ""
    dataset_name: str = ""
    template_path: str = ""
    source_path: str = ""
    # 蓝本绑定的学习/大纲样本（上传后 RAG 解析，缓存旁路 .rag-parse.md）
    sample_path: str = ""
    sample_name: str = ""
    sample_chars: int = 0
    sample_ready: bool = False
    dataset_dir: str = ""
    biz_type: str = ""
    title: str = ""
    category: str = ""
    tags: list[str] = Field(default_factory=list)
    description: str = ""
    # 对话开写时从蓝本 clone 出来的写作任务，指向源蓝本 id
    source_blueprint_id: str = ""
    # 本写作任务的项目资料根（知识库文件夹 id）；兼容旧路径，主路径改用资料包
    project_folder_ids: list[str] = Field(default_factory=list)
    project_folder_label: str = ""  # 展示用，如「项目A」
    # 资料包按写作文档绑定（非蓝本级）；空=未绑/不用，检索时跳过资料包槽位
    materials_pack_id: str = ""
    enabled: bool = True  # 蓝本启用/停用；停用后不参与对话匹配
    status: TaskStatus = TaskStatus.STUDYING
    # 任务级暂停：整批写作在章节边界停下，待写章保留；继续写作时清零
    pause_requested: bool = False
    outline: OutlineTree | None = None
    outline_confirmed: bool = False
    # 用户曾显式增删目录（replace_tree）：禁止读文档时从源蓝本把删掉的章补回来
    outline_structure_locked: bool = False
    brief: WritingBrief | None = None
    brief_from_cache: bool = False
    brief_confirmed: bool = True
    study_runs: int = 0
    chapters: list[ChapterState] = Field(default_factory=list)
    steps: list[StepEvent] = Field(default_factory=list)
    element_nodes: list[ElementNode] = Field(default_factory=list)
    pending_outline: list[OutlineExtractDraft] = Field(default_factory=list)
    pending_outline_tool: ExtractOutlineToolResult | None = None
    # 写作副本重提目录：新章暂存，用户穿梭框勾选后再 merge（不直接盖正式 outline）
    outline_extract_pending: list[dict[str, Any]] = Field(default_factory=list)
    pending_study: list[AutoStudyDraft] = Field(default_factory=list)
    pending_study_tool: StudyDocumentToolResult | None = None
    pending_materials_expand: MaterialsExpandPending | None = None
    # 每个占位章上一次展开写入的章节 key（placeholder_key → [chapter_key]）。
    # 再次展开同一占位章时按此精确替换，避免靠序号/父链猜（首章可能被顺延成 2.6，结构上无法区分）。
    materials_expand_history: dict[str, list[str]] = Field(default_factory=dict)
    study_chapter_keys: list[str] = Field(default_factory=list)
    # 本轮开写仅处理这些章 key；完整 outline 仍用于文档窗展示
    write_chapter_scope: list[str] = Field(default_factory=list)
    # 开写前/写后待补充项登记（与对话 registry 同步）
    writing_supplement_gaps: list[dict[str, Any]] = Field(default_factory=list)
    # 开写时从对话摘录的原文内容依据（非整槽要素）
    writing_content_basis: list[str] = Field(default_factory=list)
    user_id: str = ""
    # 章节配置乐观锁：每次任务保存 +1，PATCH writing-config 带旧值则 409
    config_revision: int = 0

    def chapter(self, key: str) -> ChapterState:
        for item in self.chapters:
            if item.key == key:
                return item
        raise KeyError(key)

    def refresh_status(self) -> None:
        """任务状态只跟章节流水线，禁止「还有没写的章」就标成正在写。"""
        if self.outline is not None and not self.outline_confirmed:
            self.status = TaskStatus.STUDYING
            return
        if self.brief is not None and not self.brief_confirmed:
            self.status = TaskStatus.STUDYING
            return
        inflight = {
            ChapterStatus.SEARCHING,
            ChapterStatus.WRITING,
            ChapterStatus.CHECKING,
        }
        awaiting = {ChapterStatus.AWAITING_CONFIRM, ChapterStatus.NEEDS_HUMAN}
        done = {ChapterStatus.CONFIRMED, ChapterStatus.SKIPPED}
        statuses = [item.status for item in self.chapters]
        # 暂停优先于「还有章在写」：用户已经要求停，界面不应再显示正在写。
        # 全部写完时仍按 COMPLETED 收尾，避免最后一章写完后停在「已暂停」。
        if self.pause_requested and statuses and not all(item in done for item in statuses):
            self.status = TaskStatus.PAUSED
            return
        if any(item in inflight for item in statuses):
            self.status = TaskStatus.RUNNING
            return
        if any(item in awaiting for item in statuses):
            self.status = TaskStatus.AWAITING_CONFIRM
            return
        if statuses and all(item in done for item in statuses):
            self.status = TaskStatus.COMPLETED
            return
        self.status = TaskStatus.IDLE


class StudiedTemplate(Entity):
    """已经学过、可以再次选用的模版。"""

    sample_id: str
    sample_version: str
    title: str
    biz_type: str
    chapter_count: int = 0


class StudyRecord(Entity):
    """从已写样板学到的书写要求，按样板编号和版本落盘。"""

    sample_id: str
    sample_version: str
    brief: WritingBrief


class SampleChapter(Entity):
    key: str
    title: str
    level: int = 1
    paragraphs: list[str] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)


class SampleDocument(Entity):
    """之前写过的报告样板。"""

    id: str
    version: str
    title: str = ""
    chapters: list[SampleChapter] = Field(default_factory=list)

    def chapter(self, key: str) -> SampleChapter:
        for item in self.chapters:
            if item.key == key:
                return item
        raise KeyError(key)


class ConfirmStudyRequest(Entity):
    voice: str = ""
    layout: str = ""
    paragraph_format: str = ""
    chapters: list[ChapterRequirement] = Field(default_factory=list)


class SaveOutlineRequest(Entity):
    chapters: list[OutlineNode] = Field(default_factory=list)
    # 增删改结构时为 True；默认 False：已确认大纲若被短列表子集覆盖则按 key 合并，避免分析/写作预览裁掉整棵树
    replace_tree: bool = False


class RepeatAddInstanceRequest(Entity):
    template_key: str = ""
    instance_name: str = ""


class RepeatExpandRequest(Entity):
    template_key: str = ""
    instance_names: list[str] = Field(default_factory=list)
    remove_template: bool = False


class RepeatRemoveInstanceRequest(Entity):
    instance_key: str = ""


class RepeatRenameInstanceRequest(Entity):
    instance_key: str = ""
    instance_name: str = ""


class RepeatSuggestRequest(Entity):
    template_key: str = ""


class MaterialsExpandProposeRequest(Entity):
    placeholder_key: str = ""


class MaterialsExpandConfirmRequest(Entity):
    """确认占位展开。accepted_temp_ids 空=全部已勾选 accepted 的章。"""

    accepted_temp_ids: list[str] = Field(default_factory=list)
    chapters: list[MaterialsExpandChapterDraft] = Field(default_factory=list)
    continue_study: bool = False
    resume_writing: bool = False


class MaterialsExpandContentRequest(Entity):
    """阶段2：确认阶段1 的章节列表（空=用 propose 阶段缓存的行）。"""

    # 确认卡上编辑后的章节行；优先于 matched_content
    chapters: list[MaterialsExpandChapterDraft] = Field(default_factory=list)
    matched_content: str = ""


class SaveElementsRequest(Entity):
    elements: list[ElementNode] = Field(default_factory=list)
    # True=整表替换（用户删除要素）；False=并集（文档窗逐条保存，不误删别的章要素）
    replace_elements: bool = False


class RunChaptersRequest(Entity):
    chapter_key: str = ""
    include_children: bool = False
    chapter_keys: list[str] = Field(default_factory=list)
    robot_id: str = ""


class Robot(Entity):
    """书写机器人：提示词 + 蓝本/渲染/要素库/资料库绑定。"""

    id: str = ""
    name: str = ""
    description: str = ""
    chat_prompt: str = ""
    study_prompt: str = ""
    write_prompt: str = ""
    blueprint_ids: list[str] = Field(default_factory=list)
    render_template_ids: list[str] = Field(default_factory=list)
    word_style_ids: list[str] = Field(default_factory=list)
    knowledge_folder_ids: list[str] = Field(default_factory=list)
    element_library_ids: list[str] = Field(default_factory=list)
    materials_pack_ids: list[str] = Field(default_factory=list)
    user_id: str = ""
    created_at: str = ""
    updated_at: str = ""


class RobotSummary(Entity):
    id: str
    name: str = ""
    description: str = ""
    blueprint_count: int = 0
    render_template_count: int = 0
    word_style_count: int = 0
    knowledge_folder_count: int = 0
    element_library_count: int = 0
    materials_pack_count: int = 0
    updated_at: str = ""


class RenderTemplateSummary(Entity):
    id: str
    name: str = ""
    desc: str = ""
    format: str = ""
    updated: str = ""
    tone: str = ""
    margin: str = ""
    font: str = ""
    heading: str = ""
    header: str = ""


class WritingPace(str, Enum):
    BATCH = "batch"
    STEP = "step"


class SessionGoal(Entity, Mapping[str, Any]):
    """会话级写作目标（类型 / 标题 / 项目 / 备注）。"""

    summary: str = ""
    doc_category: str = ""
    doc_title: str = ""
    project: str = ""
    notes: str = ""
    updated_at: str = ""

    def get(self, key: str, default: Any = None) -> Any:
        if key in type(self).model_fields:
            value = getattr(self, key)
            return default if value in (None, "") and default is not None else value
        return default

    def __getitem__(self, key: str) -> Any:
        data = self.to_dict()
        if key in data:
            return data[key]
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        return iter(self.to_dict())

    def __len__(self) -> int:
        return len(self.to_dict())


class ChatActionPayload(Entity, Mapping[str, Any]):
    """对话 action / Tool 入参。点选、口语 Tool、调度层共用，避免散落的 dict[str]。"""

    model_config = ConfigDict(extra="allow")

    q: str = ""
    message: str = ""
    text: str = ""
    notes: str = ""
    user_message: str = ""
    task_id: str = ""
    blueprint_id: str = ""
    card_key: str = ""
    chapter_key: str = ""
    chapter_key_hint: str = ""
    focus_chapter_key: str = ""
    sequence: str = ""
    chapter_keys: list[str] = Field(default_factory=list)
    write_chapter_keys: list[str] = Field(default_factory=list)
    chapter_sequences: list[str] = Field(default_factory=list)
    writing_pace: str = ""
    decision: str = ""
    comment: str = ""
    pause_after: bool = False
    skip_empty: bool = True
    confirm: bool = False
    regenerate: bool = False
    reopen_edit: bool = False
    outline_text: str = ""
    revision_instructions: str = ""
    title: str = ""
    category: str = ""
    gap_id: str = ""
    hint: str = ""
    user_note: str = ""
    slot: str = ""
    slot_label: str = ""
    name: str = ""
    already_persisted: bool = False
    from_doc_window: bool = False
    skip_supplement_check: bool = False
    aux_prompt: str = ""
    describes: str = ""
    reference_text: str = ""
    points_text: str = ""
    keywords_text: str = ""
    pack_id: str = ""
    option_id: str = ""
    option_label: str = ""
    explicit_create: bool = False
    force_new: bool = False
    dismiss: bool = False
    project_folder_label: str = ""
    project_folder_ids: list[str] = Field(default_factory=list)
    element_ids: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    writing_task_id: str = ""
    sequence: str = ""
    chapter_title: str = ""
    kind: str = ""
    element_id: str = ""
    element_name: str = ""
    points: Any = None
    keywords: Any = None
    point_items: list[Any] = Field(default_factory=list)
    elements: list[Any] = Field(default_factory=list)
    chapters: list[Any] = Field(default_factory=list)
    point_index: Any = None
    fixed_output: bool = False
    presence: str = ""
    compose: str = ""
    source_text: str = ""
    structure_only: bool = False
    preserve_chapter_meta: bool = False
    # 可重复章模板（writing-config PATCH）
    repeatable: bool = False
    repeat_group: str = ""
    title_pattern: str = ""
    instance_hint: str = ""
    instance_name: str = ""
    from_template_key: str = ""
    materials_expand: bool = False
    touch_point_bindings: bool = False
    force_clear_bindings: bool = False
    clear_chapter_element_ids: bool = False
    clear_element_ids: bool = False
    wizard_command: str = ""
    step: str = ""
    resource: str = ""
    accept: bool = False
    title_hint: str = ""
    clarify_id: str = ""
    blueprint_title: str = ""
    chapter_label: str = ""
    slot_no: int = 0
    no: int = 0
    materials_pack_id: str = ""
    sequences: list[str] = Field(default_factory=list)
    working_task_id: str = ""
    item_id: str = ""
    document_title: str = ""
    doc_title: str = ""
    target_document: str = ""
    action: str = ""
    target: str = ""
    options: list[Any] = Field(default_factory=list)
    question: str = ""
    source: str = ""
    mode: str = ""
    count: int = 0
    steps: list[Any] = Field(default_factory=list)
    confirmed_create: bool = False
    from_entry_path: bool = False

    @classmethod
    def parse(cls, raw: Any = None) -> ChatActionPayload:
        if isinstance(raw, cls):
            return raw
        if raw is None or raw == "":
            return cls()
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError:
                return cls()
        if not isinstance(raw, dict):
            if hasattr(raw, "model_dump"):
                raw = raw.model_dump()
            else:
                return cls()
        data = dict(raw)
        if data.get("chapter_keys_json") and not data.get("chapter_keys"):
            data["chapter_keys"] = data.get("chapter_keys_json")
        for key in (
            "chapter_keys",
            "write_chapter_keys",
            "chapter_sequences",
            "element_ids",
            "tags",
            "project_folder_ids",
            "sequences",
        ):
            if key in data:
                data[key] = _as_str_list(data.get(key))
        if data.get("_skip_supplement_check") and not data.get("skip_supplement_check"):
            data["skip_supplement_check"] = bool(data.get("_skip_supplement_check"))
        return cls.model_validate(data)

    def as_dict(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True)

    def with_updates(self, **kwargs: Any) -> ChatActionPayload:
        data = self.as_dict()
        data.update(kwargs)
        return ChatActionPayload.parse(data)

    def __getitem__(self, key: str) -> Any:
        extra = self.model_extra or {}
        if key in extra:
            return extra[key]
        if key in self.model_fields_set:
            return getattr(self, key)
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        return iter(self.as_dict())

    def __len__(self) -> int:
        return len(self.as_dict())

    def get(self, key: str, default: Any = None) -> Any:
        extra = self.model_extra or {}
        if key in extra:
            return extra[key]
        if key in self.model_fields_set:
            return getattr(self, key)
        return default

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        return key in self.model_fields_set or key in (self.model_extra or {})

    def pop(self, key: str, default: Any = None) -> Any:
        extra = self.model_extra
        if extra is not None and key in extra:
            return extra.pop(key, default)
        if key in self.model_fields_set:
            value = getattr(self, key)
            field = type(self).model_fields[key]
            if field.default_factory is not None:
                setattr(self, key, field.default_factory())
            else:
                setattr(self, key, field.default)
            self.model_fields_set.discard(key)
            return value
        return default


def _as_str_list(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("["):
            try:
                value = json.loads(text)
            except json.JSONDecodeError:
                value = [text]
        else:
            value = [part.strip() for part in text.replace("，", ",").split(",") if part.strip()]
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def action_payload_dict(payload: Any = None) -> dict[str, Any]:
    """把 Tool/点选入参收成普通 dict（仅已填字段），给仍走 dict 的旧调用。"""
    return ChatActionPayload.parse(payload).as_dict()


ChatPayload = ChatActionPayload | dict[str, Any] | None


class ClarifyOption(Entity):
    """澄清卡上的一个选项。"""

    model_config = ConfigDict(extra="allow")

    id: str = ""
    label: str = ""
    slots: dict[str, Any] = Field(default_factory=dict)

    def get(self, key: str, default: Any = None) -> Any:
        extra = self.model_extra or {}
        if key in extra:
            return extra[key]
        if key in type(self).model_fields:
            return getattr(self, key)
        return default


class ClarifyCandidate(Entity):
    """澄清点选后要执行的候选 Tool。"""

    model_config = ConfigDict(extra="allow")

    kind: str = ""
    name: str = ""
    command: str = ""
    tool: str = ""
    payload: ChatActionPayload = Field(default_factory=ChatActionPayload)

    @field_validator("payload", mode="before")
    @classmethod
    def _coerce_payload(cls, value: Any) -> ChatActionPayload:
        return ChatActionPayload.parse(value)

    @field_serializer("payload")
    def _dump_payload(self, value: ChatActionPayload) -> dict[str, Any]:
        if isinstance(value, ChatActionPayload):
            return value.as_dict()
        return dict(value or {})

    def get(self, key: str, default: Any = None) -> Any:
        extra = self.model_extra or {}
        if key in extra:
            return extra[key]
        if key in type(self).model_fields:
            value = getattr(self, key)
            if key == "payload" and isinstance(value, ChatActionPayload):
                return value.as_dict()
            return value
        return default


class ClarifyPending(Entity, Mapping[str, Any]):
    """会话挂起的澄清卡（session.freeform.intent_clarify）。"""

    model_config = ConfigDict(extra="allow")

    id: str = ""
    source: str = ""
    question: str = ""
    options: list[ClarifyOption] = Field(default_factory=list)
    candidate: ClarifyCandidate = Field(default_factory=ClarifyCandidate)
    slots: dict[str, Any] = Field(default_factory=dict)
    phase_hint: str = ""
    ask_count: int = 0

    @field_validator("options", mode="before")
    @classmethod
    def _coerce_options(cls, value: Any) -> list:
        if not value:
            return []
        rows = []
        for item in value:
            if isinstance(item, ClarifyOption):
                rows.append(item)
            elif isinstance(item, dict):
                rows.append(ClarifyOption.model_validate(item))
        return rows

    @field_validator("candidate", mode="before")
    @classmethod
    def _coerce_candidate(cls, value: Any) -> ClarifyCandidate:
        if isinstance(value, ClarifyCandidate):
            return value
        return ClarifyCandidate.model_validate(value or {})

    @classmethod
    def parse(cls, raw: Any = None) -> ClarifyPending | None:
        if isinstance(raw, cls):
            return raw
        if not raw:
            return None
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError:
                return None
        if not isinstance(raw, dict) or not str(raw.get("id") or "").strip():
            return None
        return cls.model_validate(raw)

    @classmethod
    def from_any(cls, raw: Any = None) -> ClarifyPending:
        hit = cls.parse(raw)
        if hit is not None:
            return hit
        data = raw.to_dict() if hasattr(raw, "to_dict") else dict(raw or {})
        if not str(data.get("id") or "").strip():
            data["id"] = "_"
        return cls.model_validate(data)

    def get(self, key: str, default: Any = None) -> Any:
        data = self.to_dict()
        return data.get(key, default)

    def __getitem__(self, key: str) -> Any:
        data = self.to_dict()
        if key in data:
            return data[key]
        raise KeyError(key)

    def __setitem__(self, key: str, value: Any) -> None:
        if key in type(self).model_fields:
            setattr(self, key, value)
            self.model_fields_set.add(key)
            return
        extra = self.model_extra
        if extra is None:
            object.__setattr__(self, "__pydantic_extra__", {key: value})
        else:
            extra[key] = value

    def __iter__(self) -> Iterator[str]:
        return iter(self.to_dict())

    def __len__(self) -> int:
        return len(self.to_dict())


class ClarifySpec(Entity, Mapping[str, Any]):
    """澄清点选结果：交给 execute_clarify_spec 执行。"""

    model_config = ConfigDict(extra="allow")

    candidate: ClarifyCandidate = Field(default_factory=ClarifyCandidate)
    slots: dict[str, Any] = Field(default_factory=dict)
    option_id: str = ""
    defaulted: bool = False
    note: str = ""
    source: str = ""

    @field_validator("candidate", mode="before")
    @classmethod
    def _coerce_candidate(cls, value: Any) -> ClarifyCandidate:
        if isinstance(value, ClarifyCandidate):
            return value
        return ClarifyCandidate.model_validate(value or {})

    @classmethod
    def parse(cls, raw: Any = None) -> ClarifySpec:
        if isinstance(raw, cls):
            return raw
        if raw is None:
            return cls()
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError:
                return cls()
        if not isinstance(raw, dict):
            if hasattr(raw, "to_dict"):
                raw = raw.to_dict()
            else:
                return cls()
        return cls.model_validate(raw)

    def with_slots(self, **kwargs: Any) -> ClarifySpec:
        slots = dict(self.slots)
        slots.update(kwargs)
        return self.model_copy(update={"slots": slots})

    def get(self, key: str, default: Any = None) -> Any:
        return self.to_dict().get(key, default)

    def __getitem__(self, key: str) -> Any:
        data = self.to_dict()
        if key in data:
            return data[key]
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        return iter(self.to_dict())

    def __len__(self) -> int:
        return len(self.to_dict())


class ChatPhase(str, Enum):
    INTENT = "intent"
    BLUEPRINT_SELECT = "blueprint_select"
    CREATE_HANDOFF = "create_handoff"
    FREEFORM_ASK = "freeform_ask"
    FREEFORM_OUTLINE = "freeform_outline"
    FREEFORM_POINTS = "freeform_points"
    READY_TO_WRITE = "ready_to_write"  # 已选蓝本/大纲，待点击开始写作
    WRITING = "writing"
    CONFIRM_EXPORT = "confirm_export"


class ChatCard(Entity):
    """对话内可交互卡片（蓝本选择、跳转、进度、章节确认、导出）。"""

    card_id: str = ""
    used: bool = False
    type: str = ""
    title: str = ""
    payload: ChatActionPayload = Field(default_factory=ChatActionPayload)

    @field_validator("payload", mode="before")
    @classmethod
    def _coerce_payload(cls, value: Any) -> ChatActionPayload:
        return ChatActionPayload.parse(value)

    @field_serializer("payload")
    def _dump_payload(self, value: ChatActionPayload) -> dict[str, Any]:
        if isinstance(value, ChatActionPayload):
            return value.as_dict()
        return dict(value or {})


class ChatMessage(Entity):
    role: str = "assistant"
    text: str = ""
    cards: list[ChatCard] = Field(default_factory=list)
    # 过程进度（写作/检索/打分）只在前端当次会话内展示，不落库：刷新后不再回放
    # 同会话多文档：本条所属焦点文档（bp:… / task:…）；闲聊可空
    document_key: str = ""
    # 与 document_key 同值，显式给前端 / LLM 当「文档 id」用
    document_id: str = ""


class ChatUiStateRequest(Entity):
    """同步对话 UI：已点卡片、卡片快照、蓝本向导进度等；过程进度不落库。"""

    used_card_keys: list[str] = Field(default_factory=list)
    message_patches: list[dict[str, Any]] = Field(default_factory=list)
    freeform_patch: dict[str, Any] = Field(default_factory=dict)
    chapter_edits: dict[str, Any] = Field(default_factory=dict)
    # 文档小窗切换焦点（同会话多文档）
    focus_document_key: str = ""
    focus_task_id: str = ""
    focus_blueprint_id: str = ""


class ChatSessionRuntime(Entity):
    """会话内可恢复交互状态（由服务端 reconcile 与任务真值对齐）。"""

    version: int = 1
    workflows: dict[str, Any] = Field(default_factory=dict)
    blueprint_wizard: dict[str, Any] = Field(default_factory=dict)


class ChatSession(Entity):
    id: str = ""
    phase: str = ChatPhase.INTENT.value
    robot_id: str = ""
    user_id: str = ""
    blueprint_id: str = ""
    task_id: str = ""
    messages: list[ChatMessage] = Field(default_factory=list)
    pending_actions: list[dict[str, Any]] = Field(default_factory=list)
    freeform: dict[str, Any] = Field(default_factory=dict)
    runtime: ChatSessionRuntime | dict[str, Any] | None = None
    # Redis/MySQL 乐观版本；每次 save 递增，刷库 CAS 防旧覆盖新
    revision: int = 0
    created_at: str = ""
    updated_at: str = ""


class ChatSessionPage(ChatSession):
    """读会话响应：messages 只带最近一页，另给总条数与该页起点。

    会话长到几百条时整份返回会把首屏拖到秒级（前端还要一次渲染全部气泡与卡片）。
    """

    messages_total: int = 0
    messages_start: int = 0


class ChatMessagePage(Entity):
    """向上滚动分页：一段更早的会话消息（下标为绝对下标）。"""

    messages: list[ChatMessage] = Field(default_factory=list)
    start: int = 0
    total: int = 0
    has_more: bool = False


class ChatSessionSummary(Entity):
    """会话列表项（不含完整 messages）。"""

    id: str = ""
    title: str = ""
    preview: str = ""
    robot_id: str = ""
    phase: str = ""
    message_count: int = 0
    updated_at: str = ""
    created_at: str = ""


class ChatRequest(Entity):
    message: str = ""
    robot_id: str = ""
    session_id: str = ""
    action: str = ""  # select_blueprint | skip_blueprint | resume | confirm_chapter | start_writing | ...
    action_payload: ChatActionPayload = Field(default_factory=ChatActionPayload)
    client_sync: dict[str, Any] = Field(default_factory=dict)


class ChatResponse(Entity):
    reply: str = ""
    robot_id: str = ""
    blueprint_ids: list[str] = Field(default_factory=list)
    render_template_ids: list[str] = Field(default_factory=list)
    word_style_ids: list[str] = Field(default_factory=list)
    session_id: str = ""
    phase: str = ""
    cards: list[ChatCard] = Field(default_factory=list)
    task_id: str = ""
    events: list[dict[str, Any]] = Field(default_factory=list)
    runtime: dict[str, Any] = Field(default_factory=dict)
    blueprint_wizard: dict[str, Any] = Field(default_factory=dict)


class GenerateRobotPromptsRequest(Entity):
    """根据用户描述生成机器人提示词。"""

    text: str = ""
    kind: str = "all"  # all | chat | study | write
    name: str = ""
    description: str = ""


class GenerateRobotPromptsResponse(Entity):
    chat_prompt: str = ""
    study_prompt: str = ""
    write_prompt: str = ""


class OutlineTextRequest(Entity):
    text: str = ""
    use_llm: bool = False
    biz_type: str = ""


class CreateTaskRequest(Entity):
    template_path: str
    dataset_dir: str
    task_id: str
    biz_type: str
    force_study: bool = False


class UseStudyRequest(Entity):
    task_id: str
    biz_type: str
    sample_id: str
    sample_version: str


class GenerateBoilerplateRequest(Entity):
    source_text: str = ""


class ConfirmChapterRequest(Entity):
    decision: HumanDecision
    text: str = ""
    comment: str = ""


class ConfirmedExport(Entity):
    template_id: str
    template_version: str
    chapters: dict[str, str]


class RenderRequest(Entity):
    """任务渲染：有 template_id 走占位填充；否则走 LLM（或 plain）。"""

    template_id: str = ""
    mode: str = "auto"  # auto | template | llm | plain
    confirmed_only: bool = True


class RenderTemplateUpsert(Entity):
    id: str = ""
    name: str = ""
    desc: str = ""
    format: str = "DOCX"
    tone: str = ""
    margin: str = ""
    font: str = ""
    heading: str = ""
    header: str = ""
    html: str = ""


class DatabaseSettings(Entity):
    """与 Java `application-local.yml` 里 `spring.datasource.druid.master` 相同的业务库。"""

    host: str
    port: int = 3306
    database: str
    user: str
    password: str = ""
    ssl: bool = False


class EmbeddingModel(Entity):
    """书写服务自己的嵌入模型，不使用 t_ai_llm_model。"""

    code: str
    provider: str
    model_name: str
    base_url: str
    dimensions: int
    active: bool = True


class BailianSettings(Entity):
    """与 Java `bailian.deepseek` 相同的百炼兼容接口配置。"""

    api_key: str
    base_url: str
    completions_path: str = "/chat/completions"
    model_name: str
    timeout: int = 60
    temperature: float = 0
    max_tokens: int = 4096
    thinking_level: str = "NONE"
    chat_template_kwargs_enabled: bool = False

    def request_extras(self) -> dict[str, Any]:
        level = self.thinking_level.upper()
        thinking = level in {"MEDIUM", "HIGH"}
        if "api.deepseek.com" in (self.base_url or "").lower():
            # 官网 DeepSeek 的思考开关是 thinking.type，默认 enabled；
            # 它不认 enable_thinking，不传这个字段时所有调用都会先思考，
            # 单次耗时能翻几倍（P323）。
            extras: dict[str, Any] = {
                "thinking": {"type": "enabled" if thinking else "disabled"}
            }
            if level == "HIGH":
                extras["reasoning_effort"] = "high"
            return extras
        if self.chat_template_kwargs_enabled:
            kwargs: dict[str, Any] = {"thinking": thinking}
            if self.thinking_level.upper() == "MEDIUM":
                kwargs["reasoning_effort"] = "medium"
            elif self.thinking_level.upper() == "HIGH":
                kwargs["reasoning_effort"] = "high"
            return {"chat_template_kwargs": kwargs}
        return {"enable_thinking": thinking}
