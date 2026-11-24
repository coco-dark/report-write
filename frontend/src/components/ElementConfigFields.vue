<template>
  <div v-if="model" class="element-config-fields">
    <a-row v-if="showLibraryMeta" :gutter="12">
      <a-col :span="12">
        <a-form-item label="分类">
          <UiAutoComplete
            v-model="model.category"
            :fetch-suggestions="queryCategory"
            clearable
            placeholder="如：个人信息（可选用已有）"
            style="width: 100%"
            popup-class-name="rw-element-config-popper"
          />
        </a-form-item>
      </a-col>
      <a-col :span="12">
        <a-form-item label="标签">
          <a-select
 v-model:value="model.tags"
 style="width: 100%" popup-class-name="rw-element-config-popper"
 mode="tags" show-search>
            <a-select-option v-for="t in tagOptions" :key="t" :value="t">{{ t }}</a-select-option>
          </a-select>
        </a-form-item>
      </a-col>
    </a-row>
    <a-form-item v-if="showLibraryMeta" label="作用说明">
      <a-textarea v-model:value="model.purpose" :rows="2" placeholder="这个要素在写作里解决什么问题" />
    </a-form-item>

    <a-form-item
      v-if="showDocumentLinks && (linkSites?.length || chapterLinkOptions?.length)"
      label="本文档引用"
    >
      <p class="field-hint">
        同一要素可在多章、多条写作要点复用；下方为已挂位置。要点级请在各章「写作要点」行单独关联。
      </p>
      <div v-if="linkSites?.length" class="link-sites">
        <a-tag v-for="(site, idx) in linkSites" :key="`${site.chapter_key}-${site.scope}-${idx}`" size="small">
          {{ formatElementLinkSite(site) }}
        </a-tag>
      </div>
      <p v-else class="field-hint muted-tip">尚未挂到任何章节</p>
      <a-select
        v-if="chapterLinkOptions?.length"
        v-model:value="extraChapterKeys"
        mode="multiple"
        allow-clear
        show-search
        option-filter-prop="label"
        style="width: 100%; margin-top: 8px"
        placeholder="额外关联到其它章（章级，可多选）"
        :options="chapterLinkOptions"
      />
    </a-form-item>

    <a-form-item label="名称">
      <a-input v-model:value="model.name" placeholder="要素在拓扑上的显示名" />
    </a-form-item>
    <a-form-item label="类型">
      <a-select
 v-model:value="model.kind"
 style="width: 100%" popup-class-name="rw-element-config-popper"
 @change="onKindChange"
 >
        <a-select-option value="kv">键值对</a-select-option>
        <a-select-option value="fixed">固定值</a-select-option>
        <a-select-option value="table">表格</a-select-option>
        <a-select-option value="file">文件</a-select-option>
        <a-select-option value="file_slot">引用槽位</a-select-option>
        <a-select-option value="llm_generate">LLM 生成</a-select-option>
        <a-select-option value="image">图片</a-select-option>
        <a-select-option v-if="showNodeRef" value="node_ref">引用结果</a-select-option>
      </a-select>
    </a-form-item>

    <a-form-item v-if="volatileEligible" label="变动要素">
      <a-checkbox v-model:checked="model.volatile">
        每次写作前需要确认已更新
      </a-checkbox>
      <p class="field-hint">
        勾选后写作前会检查这份固定数据自上次写作后是否改过：没改就拦下，要求确认沿用或先去修改，
        避免旧日期/编号被再次写进正文。
      </p>
    </a-form-item>

    <a-form-item v-if="model.kind === 'kv'" label="键值对列表" class="kv-form-item">
      <p class="field-hint">每行一条；值支持多行大段文本，写作时合并为要素内容。</p>
      <div class="kv-list">
        <article v-for="(row, index) in model.kv_pairs" :key="index" class="kv-list-item">
          <header class="kv-list-item-head">
            <span class="kv-list-index">{{ index + 1 }}</span>
            <a-button
 size="small"
 :disabled="model.kv_pairs.length <= 1"
 @click="removeKvRow(index)"
 type="text" danger>
              删除
            </a-button>
          </header>
          <div class="kv-list-item-body">
            <div class="kv-field">
              <label class="kv-field-label">键</label>
              <a-input v-model:value="row.key" placeholder="如：个人简介" />
            </div>
            <div class="kv-field kv-field-value">
              <label class="kv-field-label">值</label>
              <a-textarea
                v-model:value="row.value"
                :auto-size="{ minRows: 4, maxRows: 16 }"
                placeholder="可粘贴长段落、列表说明等"
              />
            </div>
          </div>
        </article>
        <a-button class="kv-list-add" type="primary" @click="addKvRow">+ 添加一行</a-button>
      </div>
    </a-form-item>

    <template v-else-if="isFileKind">
      <a-form-item label="对应文件" class="kv-form-item">
        <p class="field-hint warn">
          文件类型必须上传对应文件（可多份）。上传后不会自动解析；请点击「解析」，解析完成后才能读取相关内容。
        </p>
        <div class="file-attach-list">
          <article v-for="(row, index) in model.files || []" :key="row.file_id || index" class="file-attach-item">
            <div class="file-attach-meta">
              <strong>{{ row.file_name || row.file_id }}</strong>
              <span class="parse-status" :class="row.parse_status || 'pending'">
                {{ parseStatusLabel(row.parse_status) }}
              </span>
              <span v-if="row.parse_error" class="field-hint warn">{{ row.parse_error }}</span>
            </div>
            <div class="file-attach-actions">
              <a-button
 size="small"
 type="primary"
 :loading="parsingId === row.file_id"
 :disabled="!row.file_id || busy"
 @click="parseOne(row)"
 >
                {{ row.parse_status === "parsed" ? "重新解析" : "解析" }}
              </a-button>
              <a-button size="small" :disabled="busy" @click="removeAttached(index)" type="text" danger>
                删除
              </a-button>
            </div>
            <div v-if="parseJobs[row.file_id]" class="parse-job">
              <div class="parse-job-head">
                <span class="parse-job-stage">{{ parseJobs[row.file_id].stage }} · {{ parseJobs[row.file_id].percent }}%</span>
                <span class="parse-job-detail">{{ parseJobs[row.file_id].detail }}</span>
              </div>
              <div class="parse-job-steps">
                <span
                  v-for="(step, si) in PARSE_STAGES"
                  :key="step"
                  class="parse-job-step"
                  :class="{
                    active: parseJobs[row.file_id].stage === step,
                    done: PARSE_STAGES.indexOf(parseJobs[row.file_id].stage) > si,
                  }"
                >{{ step }}</span>
              </div>
              <div class="parse-job-track">
                <div
                  class="parse-job-fill"
                  :class="{ moving: parseJobs[row.file_id].indeterminate }"
                  :style="{ width: (parseJobs[row.file_id].indeterminate ? 100 : parseJobs[row.file_id].percent) + '%' }"
                ></div>
              </div>
            </div>
          </article>
        </div>
        <label class="file-upload-btn" :class="{ disabled: busy }">
          {{ uploading ? "上传中…" : "+ 上传文件" }}
          <input
            type="file"
            multiple
            hidden
            accept=".pdf,.doc,.docx,.xls,.xlsx,.txt,.md"
            :disabled="busy"
            @change="onUploadFiles"
          />
        </label>
      </a-form-item>
    </template>

    <a-form-item v-if="model.kind === 'file_slot'" label="引用槽位" class="kv-form-item">
      <p class="field-hint">
        选槽位后按本章查找项定位取段，命中后取该段后续完整内容；没有查找项时读全文。槽位文件请在资料包区上传/解析。
      </p>
      <p v-if="!packSlotOptions.length" class="field-hint warn">
        当前没有可选槽位：请先在文档窗绑定资料包并添加槽位。
      </p>
      <div class="slot-ref-list">
        <article v-for="(row, index) in model.file_slots || []" :key="`fs-${index}`" class="slot-ref-item">
          <header class="slot-ref-head">
            <span class="kv-list-index">引用 {{ index + 1 }}</span>
            <a-button
 size="small"
 :disabled="(model.file_slots || []).length <= 1"
 @click="removeFileSlotAt(index)"
 type="text" danger>
              删除
            </a-button>
          </header>
          <div class="slot-ref-body">
            <div class="kv-field">
              <label class="kv-field-label">资料包槽位</label>
              <a-select
                :value="Number(row.no) > 0 ? Number(row.no) : undefined"
                allow-clear
                show-search
                style="width: 100%"
                placeholder="选择资料包槽位"
                popup-class-name="rw-element-config-popper"
                :disabled="!packSlotSelectOptions(index).length"
                @change="(val) => onPickPackSlot(index, val)"
              >
                <a-select-option
                  v-for="opt in packSlotSelectOptions(index)"
                  :key="opt.no"
                  :value="opt.no"
                  :disabled="opt.disabled">{{ opt.label }}</a-select-option>
              </a-select>
            </div>
          </div>
        </article>
        <a-button
 class="kv-list-add"
 type="primary"
 :disabled="!canAddSlotRef"
 @click="addFileSlot"
 >
          + 添加引用
        </a-button>
      </div>
    </a-form-item>

    <a-form-item v-else-if="model.kind === 'llm_generate'" label="生成提示词">
      <a-textarea v-model:value="model.prompt" :rows="3" />
    </a-form-item>

    <template v-else-if="model.kind === 'image'">
      <a-form-item label="图片来源">
        <a-radio-group v-model:value="model.image_source">
          <a-radio-button value="upload">上传固定图</a-radio-button>
          <a-radio-button value="llm">文生图</a-radio-button>
        </a-radio-group>
      </a-form-item>
      <a-form-item v-if="model.image_source === 'llm'" label="画面描述">
        <a-textarea
          v-model:value="model.prompt"
          :auto-size="{ minRows: 3, maxRows: 8 }"
          placeholder="描述要生成的插图内容、风格、构图等"
        />
      </a-form-item>
      <a-form-item label="图片文件">
        <p v-if="model.image_path" class="field-hint">已保存：{{ model.image_path }}</p>
        <div class="image-el-actions">
          <label v-if="model.image_source === 'upload'" class="file-upload-btn" :class="{ disabled: busy || !canPersistImage }">
            {{ imageUploading ? "上传中…" : "+ 上传图片" }}
            <input
              type="file"
              hidden
              accept=".png,.jpg,.jpeg,.webp,.gif"
              :disabled="busy || !canPersistImage"
              @change="onUploadImage"
            />
          </label>
          <a-button
 v-if="model.image_source === 'llm'"
 type="primary"
 :loading="imageGenerating"
 :disabled="busy || !canPersistImage || !String(model.prompt || '').trim()"
 @click="onGenerateImage"
 >
            生成并保存
          </a-button>
          <img
            v-if="previewObjectUrl"
            class="image-el-preview"
            :src="previewObjectUrl"
            alt="要素图片预览"
          />
        </div>
        <p v-if="!canPersistImage" class="field-hint warn">请先保存要素以取得 id，再上传或文生图。</p>
        <p class="field-hint">写作时在正文中原样输出占位符 <code v-pre>{{img:要素id}}</code>，预览与 Word 会替换为图片。</p>
      </a-form-item>
    </template>

    <a-form-item v-else-if="model.kind === 'fixed'" label="固定值">
      <p class="field-hint">支持加粗、列表等格式；可直接粘贴 Word / 富文本。</p>
      <ChapterHtmlEditor
        class="fixed-value-editor"
        :model-value="model.value || ''"
        :min-height="140"
        :max-height="420"
        placeholder="输入固定正文…"
        @update:model-value="(v) => (model.value = v)"
      />
    </a-form-item>
    <a-form-item v-else-if="model.kind === 'table'" label="表格内容">
      <p class="field-hint">
        直接粘贴 Word/Excel 的表格（保留原格式）。写作时只填「答案列」，表头、列宽、合并单元格原样保留。
      </p>
      <ChapterHtmlEditor
        class="fixed-value-editor"
        :model-value="model.value || ''"
        :min-height="160"
        :max-height="460"
        placeholder="粘贴表格…"
        @update:model-value="(v) => (model.value = v)"
      />
    </a-form-item>
    <a-form-item v-else-if="model.kind === 'node_ref' && showNodeRef" label="引用章节正文">
      <p class="field-hint">
        勾选章节后，写作时按目录顺序拼接这些章节的**写作正文**（带层级编号）。
        未写作或正文为空的章节只保留标题、内容留空。内容过长仍按本章写作预算摘录。
      </p>
      <div v-if="model.ref_element_picks?.length" class="folder-pick-block">
        <div v-for="(pick, pi) in model.ref_element_picks" :key="`rp-${pi}-${pick.query}`">
          <p class="pick-title">要素「{{ pick.query }}」有多项匹配，请选择：</p>
          <a-radio-group v-model:value="pick.selected_id" class="pick-radio" @change="() => onRefPickSelected(pick)">
            <a-radio v-for="c in pick.candidates" :key="c.id" :value="c.id">
              {{ c.label || c.name || c.id }}
            </a-radio>
          </a-radio-group>
        </div>
      </div>
      <a-tree-select
        :value="refChapterSelectValue"
        :tree-data="effectiveRefChapterTree"
        :field-names="{ label: 'label', value: 'key', children: 'children' }"
        :loading="refChapterLoading"
        multiple
        tree-checkable
        label-in-value
        :show-checked-strategy="SHOW_ALL"
        tree-default-expand-all
        allow-clear
        show-search
        tree-node-filter-prop="label"
        :filter-tree-node="filterRefChapterNode"
        :max-tag-count="6"
        popup-class-name="rw-element-config-popper"
        :dropdown-style="{ maxHeight: '360px', overflow: 'auto', zIndex: 5700 }"
        placeholder="选择要引用正文的章节（可多选）"
        style="width: 100%"
        @change="onRefChaptersChange"
      />
      <p class="field-hint">
        <template v-if="effectiveRefChapterTree.length">
          已选 <strong>{{ (model.ref_chapter_keys || []).length }}</strong> 章，写作时按目录顺序拼接其正文
        </template>
        <template v-else-if="refChapterLoading">正在加载章节目录…</template>
        <template v-else-if="refChapterError">{{ refChapterError }}</template>
        <template v-else>当前任务还没有目录（taskId={{ taskId || "空" }}）</template>
      </p>
    </a-form-item>

    <a-form-item v-if="showWritePackLimit" label="写作送模字数上限" class="write-pack-field">
      <a-input-number
        v-model:value="model.write_pack_max_chars"
        :min="-1"
        :max="200000"
        :step="1000"
        style="width: 100%"
        placeholder="0"
      />
      <p class="field-hint">
        控制本要素写入写作材料时的字数上限（不是检索词、不是键值长度）。
        0=默认（单要素约 {{ defaultWritePackEach }} 字，全章约 {{ defaultWritePackTotal }} 字）；
        填如 80000 可送长清单； -1=用尽本章剩余预算（超长仍可能按要点摘录）。
      </p>
    </a-form-item>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch, watchEffect } from "vue";
import { ElMessage } from "../ui.js";

import { authHeaders, docOutlineUrl, readStream, request } from "../api";
import { formatElementLinkSite, kvPairsFromElement } from "../elementUi";
import ChapterHtmlEditor from "./ChapterHtmlEditor.vue";

const model = defineModel({ type: Object, required: true });

const props = defineProps({
  tagOptions: { type: Array, default: () => [] },
  categoryOptions: { type: Array, default: () => [] },
  showLibraryMeta: { type: Boolean, default: false },
  showNodeRef: { type: Boolean, default: true },
  refTargetOptions: { type: Array, default: () => [] },
  /** 章节树（引用章节正文用）：[{ key, label, children }] */
  refChapterTree: { type: Array, default: () => [] },
  /** 资料包槽位选项：[{ no, name }]，要素引用槽位从此下拉 */
  packSlotOptions: { type: Array, default: () => [] },
  taskId: { type: String, default: "" },
  /** 蓝本 bp* 时附带写作副本 w*，避免目录取空 */
  writingTaskId: { type: String, default: "" },
  elementId: { type: String, default: "" },
  /** 文档窗要素编辑为 true；待收录弹窗不展示章节关联 */
  showDocumentLinks: { type: Boolean, default: false },
  /** 当前任务内引用位置 */
  linkSites: { type: Array, default: () => [] },
  /** 可追加章级关联的章节下拉 */
  chapterLinkOptions: { type: Array, default: () => [] },
});

const extraChapterKeys = defineModel("extraChapterKeys", { type: Array, default: () => [] });

const imageUploading = ref(false);
const imageGenerating = ref(false);

// 章节树：父组件传入优先；未传时按 taskId 自取，避免「引用结果」里选不到章节
const fetchedChapterTree = ref([]);
const refChapterLoading = ref(false);
const refChapterError = ref("");
let chapterTreeRequestId = 0;

function chapterRowKey(row) {
  // writing-point-items 用 chapter_key；doc-outline / 大纲节点用 key
  return String(row?.key || row?.chapter_key || "").trim();
}

watch(
  () => [
    String(props.taskId || "").trim(),
    String(props.writingTaskId || "").trim(),
    (props.refChapterTree || []).length,
    props.showNodeRef,
  ],
  async ([tid, wid, passedLen, nodeRefOn]) => {
    if (!nodeRefOn) return;
    if (passedLen) {
      refChapterError.value = "";
      return;
    }
    if (!tid) {
      fetchedChapterTree.value = [];
      refChapterError.value = "";
      return;
    }
    const rid = ++chapterTreeRequestId;
    refChapterLoading.value = true;
    refChapterError.value = "";
    try {
      const qs = new URLSearchParams();
      if (wid && !/^w/i.test(tid)) qs.set("writing_task_id", wid);
      const q = qs.toString();
      const pointUrl = `/api/writing/tasks/${encodeURIComponent(tid)}/writing-point-items${
        q ? `?${q}` : ""
      }`;
      let rows = [];
      try {
        const data = await request(pointUrl);
        rows = Array.isArray(data?.chapters) ? data.chapters : [];
      } catch (err) {
        // 要点接口失败时退回目录
        const outlineUrl = docOutlineUrl(tid, { fresh: true, writingTaskId: wid });
        if (!outlineUrl) throw err;
        const data = await request(outlineUrl);
        rows = Array.isArray(data?.chapters) ? data.chapters : [];
      }
      if (rid !== chapterTreeRequestId) return;
      const tree = buildChapterTree(rows);
      fetchedChapterTree.value = tree;
      if (!tree.length) {
        refChapterError.value = rows.length
          ? "目录数据缺少章节 key，无法构建树"
          : "当前任务还没有目录";
      }
    } catch (err) {
      if (rid !== chapterTreeRequestId) return;
      fetchedChapterTree.value = [];
      refChapterError.value = `加载目录失败：${err?.message || err}`;
    } finally {
      if (rid === chapterTreeRequestId) refChapterLoading.value = false;
    }
  },
  { immediate: true }
);

/** 扁平章列表 → 树 [{key,label,children}]，容忍缺 parent 的孤儿 */
function buildChapterTree(rows) {
  const byKey = new Map();
  for (const row of rows || []) {
    const key = chapterRowKey(row);
    if (!key) continue;
    const seq = String(row?.sequence || "").trim();
    const title = String(row?.title || "").trim() || key;
    byKey.set(key, { key, label: seq ? `${seq} ${title}` : title, children: [] });
  }
  const roots = [];
  for (const row of rows || []) {
    const key = chapterRowKey(row);
    if (!key) continue;
    const node = byKey.get(key);
    const parent = String(row?.parent || "").trim();
    if (parent && byKey.has(parent) && parent !== key) {
      byKey.get(parent).children.push(node);
    } else {
      roots.push(node);
    }
  }
  return roots;
}

const effectiveRefChapterTree = computed(() =>
  props.refChapterTree?.length ? props.refChapterTree : fetchedChapterTree.value
);

/** 树形下拉：父子联动勾选；值含父章本身（父章有正文时一起拼接） */
const SHOW_ALL = "SHOW_ALL";

function filterRefChapterNode(inputValue, node) {
  const q = String(inputValue || "").trim().toLowerCase();
  if (!q) return true;
  return String(node?.label || node?.title || "").toLowerCase().includes(q);
}

/** 目录树 key → 章节名称（tag 显示章节名而不是原始 key） */
const refChapterLabelIndex = computed(() => {
  const index = new Map();
  const walk = (node) => {
    const key = String(node?.key || "").trim();
    if (key) index.set(key, String(node?.label || key));
    for (const child of node?.children || []) walk(child);
  };
  for (const node of effectiveRefChapterTree.value || []) walk(node);
  return index;
});

/** 输入框回显：{value,label}，label 为章节名称 */
const refChapterSelectValue = computed(() => {
  const labels = refChapterLabelIndex.value;
  return (model.value.ref_chapter_keys || [])
    .map((k) => String(k || "").trim())
    .filter(Boolean)
    .map((key) => ({ value: key, label: labels.get(key) || key }));
});

/** 选中值统一抽成章节 key（兼容 label-in-value 对象形态） */
function normalizeRefChapterKeys(value) {
  const keys = Array.isArray(value) ? value : value == null ? [] : [value];
  return keys
    .map((k) => {
      if (k && typeof k === "object") {
        return String(k.value ?? k.key ?? "").trim();
      }
      return String(k || "").trim();
    })
    .filter(Boolean);
}

/** 树形下拉变更：保存被勾章节 key（含父章，后端按大纲顺序拼接） */
function onRefChaptersChange(value) {
  const keys = normalizeRefChapterKeys(value);
  model.value.ref_chapter_keys = keys.filter((k, i) => keys.indexOf(k) === i);
}

const defaultWritePackEach = 16000;
const defaultWritePackTotal = 48000;

const showWritePackLimit = computed(() => {
  const kind = String(model.value?.kind || "").trim();
  return Boolean(kind) && !["kv", "fixed", "image"].includes(kind);
});

/** 变动要素只对人工填写的固定数据有意义：固定值 / 键值对 */
const volatileEligible = computed(() => {
  const kind = String(model.value?.kind || "").trim();
  return kind === "fixed" || kind === "kv";
});

watchEffect(() => {
  const m = model.value;
  if (!m || m.write_pack_max_chars != null) return;
  m.write_pack_max_chars = 0;
});

const canPersistImage = computed(() => {
  const tid = String(props.taskId || "").trim();
  const eid = String(props.elementId || model.value?.id || "").trim();
  return Boolean(tid && eid);
});

const imagePreviewUrl = computed(() => {
  const tid = String(props.taskId || "").trim();
  const eid = String(props.elementId || model.value?.id || "").trim();
  if (!tid || !eid || !String(model.value?.image_path || "").trim()) return "";
  const bust = encodeURIComponent(String(model.value.image_path));
  return `/api/writing/tasks/${encodeURIComponent(tid)}/element-images/${encodeURIComponent(eid)}?v=${bust}`;
});

// <img src> 不会带 X-User-Id，非 default 用户请求会被当成 default → 404。
// 必须用带用户头的 fetch 取 blob，再交给 <img>。
const previewObjectUrl = ref("");
let previewBlobUrl = "";
let previewSeq = 0;

function clearPreview() {
  previewSeq += 1;
  if (previewBlobUrl) URL.revokeObjectURL(previewBlobUrl);
  previewBlobUrl = "";
  previewObjectUrl.value = "";
}

async function loadImagePreview() {
  const url = imagePreviewUrl.value;
  clearPreview();
  if (!url) return;
  const seq = previewSeq;
  try {
    const res = await fetch(url, { headers: authHeaders() });
    if (!res.ok || seq !== previewSeq) return;
    previewBlobUrl = URL.createObjectURL(await res.blob());
    if (seq !== previewSeq) {
      URL.revokeObjectURL(previewBlobUrl);
      previewBlobUrl = "";
      return;
    }
    previewObjectUrl.value = previewBlobUrl;
  } catch {
    // 取不到就不渲染预览，保持上传按钮可用
  }
}

watch(imagePreviewUrl, loadImagePreview, { immediate: true });
onBeforeUnmount(clearPreview);

async function onUploadImage(event) {
  const file = event?.target?.files?.[0];
  if (event?.target) event.target.value = "";
  if (!file || !canPersistImage.value) return;
  const tid = String(props.taskId || "").trim();
  const eid = String(props.elementId || model.value?.id || "").trim();
  imageUploading.value = true;
  try {
    const body = new FormData();
    body.append("file", file);
    const res = await fetch(
      `/api/writing/tasks/${encodeURIComponent(tid)}/elements/${encodeURIComponent(eid)}/image/upload`,
      { method: "POST", headers: authHeaders(), body }
    );
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    if (data?.image_path) model.value.image_path = data.image_path;
    model.value.image_source = "upload";
    model.value.kind = "image";
    ElMessage.success("图片已上传");
  } catch (e) {
    ElMessage.error(e?.message || "上传失败");
  } finally {
    imageUploading.value = false;
  }
}

async function onGenerateImage() {
  if (!canPersistImage.value) return;
  const tid = String(props.taskId || "").trim();
  const eid = String(props.elementId || model.value?.id || "").trim();
  imageGenerating.value = true;
  try {
    const data = await request(
      `/api/writing/tasks/${encodeURIComponent(tid)}/elements/${encodeURIComponent(eid)}/image/generate`,
      {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ prompt: String(model.value?.prompt || "").trim() }),
      }
    );
    if (data?.image_path) model.value.image_path = data.image_path;
    model.value.image_source = "llm";
    model.value.kind = "image";
    ElMessage.success("文生图已保存");
  } catch (e) {
    ElMessage.error(e?.message || "生成失败");
  } finally {
    imageGenerating.value = false;
  }
}

const uploading = ref(false);
const parsingId = ref("");
/** 解析进度（file_id → {stage, percent, detail, indeterminate}）：解析 → 清洗 → 入池 */
const PARSE_STAGES = ["解析", "清洗", "入池"];
const parseJobs = ref({});
const busy = computed(() => uploading.value || Boolean(parsingId.value));
const isFileKind = computed(() => {
  const kind = String(model.value?.kind || "").trim();
  return kind === "file" || kind === "rag_search";
});

const packSlotOptions = computed(() => {
  const seen = new Set();
  const out = [];
  for (const s of props.packSlotOptions || []) {
    const no = Number(s?.no) > 0 ? Number(s.no) : 0;
    if (no < 1 || seen.has(no)) continue;
    seen.add(no);
    out.push({
      no,
      name: String(s?.name || "").trim(),
    });
  }
  return out;
});

const canAddSlotRef = computed(() => {
  if (!packSlotOptions.value.length) return false;
  const used = new Set(
    (model.value?.file_slots || [])
      .map((r) => Number(r?.no) || 0)
      .filter((n) => n > 0)
  );
  return packSlotOptions.value.some((o) => !used.has(o.no));
});

function packSlotLabel(opt) {
  const name = String(opt?.name || "").trim();
  return name ? `槽位 ${opt.no} · ${name}` : `槽位 ${opt.no}`;
}

function packSlotSelectOptions(rowIndex) {
  const used = new Set(
    (model.value?.file_slots || [])
      .map((r, i) => (i === rowIndex ? 0 : Number(r?.no) || 0))
      .filter((n) => n > 0)
  );
  const byNo = new Map();
  for (const opt of packSlotOptions.value) {
    byNo.set(opt.no, {
      no: opt.no,
      label: packSlotLabel(opt),
      disabled: used.has(opt.no),
    });
  }
  // 已保存但不在当前资料包选项里的引用，仍要能回显
  for (const [i, row] of (model.value?.file_slots || []).entries()) {
    const no = Number(row?.no) > 0 ? Number(row.no) : 0;
    if (no < 1 || byNo.has(no)) continue;
    byNo.set(no, {
      no,
      label: `${packSlotLabel({ no, name: row?.name })}（当前引用）`,
      disabled: i !== rowIndex && used.has(no),
    });
  }
  const ordered = [];
  const seen = new Set();
  for (const opt of packSlotOptions.value) {
    if (!byNo.has(opt.no) || seen.has(opt.no)) continue;
    ordered.push(byNo.get(opt.no));
    seen.add(opt.no);
  }
  for (const opt of byNo.values()) {
    if (seen.has(opt.no)) continue;
    ordered.push(opt);
  }
  return ordered;
}

function queryCategory(query, cb) {
  const q = String(query || "").trim().toLowerCase();
  const list = (props.categoryOptions || [])
    .filter((c) => !q || String(c).toLowerCase().includes(q))
    .map((value) => ({ value }));
  cb(list);
}

function parseStatusLabel(status) {
  const s = String(status || "pending").trim();
  if (s === "parsed") return "已解析";
  if (s === "error") return "解析失败";
  return "待解析";
}

function ensureKvPairs() {
  if (!model.value) return;
  if (model.value.kind === "rag_search") {
    model.value.kind = "file";
  }
  if (model.value.kind === "kv") {
    if (!Array.isArray(model.value.kv_pairs) || !model.value.kv_pairs.length) {
      model.value.kv_pairs = kvPairsFromElement(model.value).map((p) => ({ ...p }));
    }
  }
  if (!Array.isArray(model.value.tags)) model.value.tags = [];
  if (!Array.isArray(model.value.files)) model.value.files = [];
  if (!Array.isArray(model.value.file_slots)) model.value.file_slots = [];
  if (!Array.isArray(model.value.material_files)) model.value.material_files = [];
  ensureFileSlots();
}

function ensureFileSlots() {
  if (!model.value || model.value.kind !== "file_slot") return;
  if (!Array.isArray(model.value.file_slots) || !model.value.file_slots.length) {
    model.value.file_slots = [{ no: 0, name: "" }];
  } else {
    model.value.file_slots = model.value.file_slots.map((row) => ({
      no: Number(row?.no) > 0 ? Number(row.no) : 0,
      name: String(row?.name || ""),
    }));
  }
}

watch(model, ensureKvPairs, { immediate: true, deep: false });

function onKindChange(kind) {
  if (!model.value) return;
  if (kind === "rag_search") {
    model.value.kind = "file";
  }
  if (kind !== "fixed" && kind !== "kv") {
    model.value.volatile = false;
  }
  if (kind === "kv") ensureKvPairs();
  if (kind === "file" || kind === "rag_search") {
    if (!Array.isArray(model.value.files)) model.value.files = [];
  }
  if (kind === "file_slot") ensureFileSlots();
  if (kind === "image") {
    if (!model.value.image_source) model.value.image_source = "upload";
    if (model.value.image_path == null) model.value.image_path = "";
  }
  if (kind === "node_ref") {
    // 引用章节写作正文：多选，按目录顺序拼接
    model.value.ref_kind = "chapter";
    model.value.ref_field = "draft";
    if (!Array.isArray(model.value.ref_chapter_keys)) model.value.ref_chapter_keys = [];
  }
}

function addKvRow() {
  ensureKvPairs();
  model.value.kv_pairs.push({ key: "", value: "" });
}

function removeKvRow(index) {
  model.value.kv_pairs.splice(index, 1);
}

function addFileSlot() {
  ensureFileSlots();
  if (!canAddSlotRef.value) return;
  model.value.file_slots.push({ no: 0, name: "" });
}

function removeFileSlotAt(index) {
  ensureFileSlots();
  model.value.file_slots.splice(index, 1);
  if (!model.value.file_slots.length) {
    model.value.file_slots = [{ no: 0, name: "" }];
  }
}

function onPickPackSlot(index, val) {
  ensureFileSlots();
  const row = model.value.file_slots?.[index];
  if (!row) return;
  const no = Number(val) > 0 ? Number(val) : 0;
  if (!no) {
    row.no = 0;
    row.name = "";
    return;
  }
  const opt = packSlotOptions.value.find((o) => o.no === no);
  row.no = no;
  row.name = String(opt?.name || row.name || "").trim();
}

async function onUploadFiles(event) {
  const list = [...(event?.target?.files || [])];
  if (event?.target) event.target.value = "";
  if (!list.length || !model.value) return;
  if (!Array.isArray(model.value.files)) model.value.files = [];
  uploading.value = true;
  try {
    for (const file of list) {
      const form = new FormData();
      form.append("file", file);
      const attached = await request("/api/writing/element-files", {
        method: "POST",
        headers: authHeaders(),
        body: form,
      });
      model.value.files.push(attached);
    }
    ElMessage.success(`已上传 ${list.length} 个文件（待解析）`);
  } catch (error) {
    ElMessage.error(error?.message || "上传失败");
  } finally {
    uploading.value = false;
  }
}

async function parseOne(row) {
  const fid = String(row?.file_id || "").trim();
  if (!fid || !model.value) return;
  parsingId.value = fid;
  parseJobs.value = {
    ...parseJobs.value,
    [fid]: { stage: "解析", percent: 0, detail: "准备解析", indeterminate: false },
  };
  let failure = "";
  try {
    // 异步流式解析：解析（抽全文）→ 清洗（规整写缓存）→ 入池（切分 + 语义标记）
    // 已解析过的文件是「重新解析」：必须带 force，否则后端命中缓存直接返回，缓存与池都不会更新
    const again = String(row?.parse_status || "") === "parsed";
    const response = await fetch(
      `/api/writing/element-files/${encodeURIComponent(fid)}/parse/stream${again ? "?force=true" : ""}`,
      { method: "POST", headers: authHeaders({ "Content-Type": "application/json" }) }
    );
    let parsed = null;
    await readStream(response, (event) => {
      if (event?.type === "progress") {
        parseJobs.value = {
          ...parseJobs.value,
          [fid]: {
            stage: String(event.stage || ""),
            percent: Math.max(0, Math.min(100, Number(event.percent) || 0)),
            detail: String(event.detail || ""),
            indeterminate: !!event.indeterminate,
          },
        };
      } else if (event?.type === "done") {
        parsed = event.file || null;
      } else if (event?.type === "error") {
        failure = String(event.detail || "解析失败");
      }
    });
    if (failure) throw new Error(failure);
    const idx = (model.value.files || []).findIndex((f) => String(f.file_id) === fid);
    if (idx >= 0 && parsed) model.value.files[idx] = parsed;
    ElMessage.success(`「${parsed?.file_name || fid}」已解析`);
  } catch (error) {
    ElMessage.error(error?.message || "解析失败");
    const idx = (model.value.files || []).findIndex((f) => String(f.file_id) === fid);
    if (idx >= 0) {
      model.value.files[idx] = {
        ...model.value.files[idx],
        parse_status: "error",
        parse_error: error?.message || "解析失败",
      };
    }
  } finally {
    parsingId.value = "";
    window.setTimeout(() => {
      const next = { ...parseJobs.value };
      delete next[fid];
      parseJobs.value = next;
    }, 1500);
  }
}

async function removeAttached(index) {
  if (!model.value?.files?.[index]) return;
  const row = model.value.files[index];
  const fid = String(row.file_id || "").trim();
  model.value.files.splice(index, 1);
  if (!fid) return;
  try {
    await request(`/api/writing/element-files/${encodeURIComponent(fid)}`, {
      method: "DELETE",
      headers: authHeaders(),
    });
  } catch {
    /* 本地已移除即可 */
  }
}

function onRefPickSelected(pick) {
  if (!model.value || !pick?.selected_id) return;
  model.value.ref_key = pick.selected_id;
}
</script>

<style scoped>
.link-sites {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 4px;
}
.muted-tip {
  color: var(--ay-muted, #888);
}
.field-hint {
  margin: 0 0 8px;
  font-size: 12px;
  color: var(--ay-muted);
}
.field-hint.warn {
  color: #d48806;
}
.kv-form-item :deep(.ant-form-item-control) {
  width: 100%;
}
.kv-list {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.kv-list-item {
  border: 1px solid var(--ay-line);
  border-radius: 10px;
  background: #fafbfc;
  overflow: hidden;
}
.kv-list-item-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 12px;
  background: #f0f2f5;
  border-bottom: 1px solid var(--ay-line);
}
.kv-list-index {
  font-size: 12px;
  font-weight: 600;
  color: var(--ay-muted);
}
.kv-list-item-body {
  display: grid;
  grid-template-columns: minmax(120px, 32%) 1fr;
  gap: 12px;
  padding: 12px;
  align-items: start;
}
.slot-ref-list {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.slot-ref-item {
  border: 1px solid var(--ay-line);
  border-radius: 10px;
  background: #fafbfc;
  overflow: hidden;
}
.slot-ref-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 12px;
  background: #f0f2f5;
  border-bottom: 1px solid var(--ay-line);
}
.slot-ref-body {
  display: grid;
  grid-template-columns: minmax(160px, 36%) 1fr;
  gap: 12px;
  padding: 12px;
  align-items: start;
}
.file-slot-body {
  grid-template-columns: 100px minmax(120px, 28%) 1fr;
}
.kv-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}
.kv-field-label {
  font-size: 12px;
  color: var(--ay-muted);
}
.kv-field-value :deep(.ant-input) {
  font-size: 13px;
  line-height: 1.55;
}
.kv-list-add {
  width: 100%;
  border-style: dashed;
}
.folder-pick-block {
  margin-bottom: 10px;
  padding: 10px 12px;
  border-radius: 8px;
  background: #f5f7fa;
  border: 1px solid var(--ay-line);
}
.ref-chapter-tree {
  border: 1px solid var(--ay-line, #e2e8f0);
  border-radius: 8px;
  padding: 4px 6px 2px;
  background: #fff;
}
.pick-title {
  margin: 0 0 8px;
  font-size: 13px;
}
.pick-radio {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
}
.file-attach-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 10px;
}
.file-attach-item {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid var(--ay-line);
  border-radius: 10px;
  background: #fafbfc;
}
.file-attach-meta {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.parse-status {
  font-size: 12px;
  color: #94a3b8;
}
.parse-status.parsed {
  color: #16a34a;
}
.parse-status.error {
  color: #dc2626;
}
.parse-job {
  flex: 1 1 100%;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding-top: 6px;
  border-top: 1px dashed var(--ay-line);
}
.parse-job-head {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
}
.parse-job-stage {
  color: #2563eb;
  font-weight: 600;
}
.parse-job-detail {
  color: #64748b;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.parse-job-steps {
  display: flex;
  gap: 6px;
}
.parse-job-step {
  font-size: 11px;
  color: #94a3b8;
  padding: 1px 6px;
  border-radius: 999px;
  background: #eef1f5;
}
.parse-job-step.active {
  color: #fff;
  background: #2563eb;
}
.parse-job-step.done {
  color: #16a34a;
  background: #dcfce7;
}
.parse-job-track {
  height: 4px;
  border-radius: 999px;
  background: #eef1f5;
  overflow: hidden;
}
.parse-job-fill {
  height: 100%;
  border-radius: 999px;
  background: #2563eb;
  transition: width 0.3s ease;
}
.parse-job-fill.moving {
  background: linear-gradient(90deg, #93c5fd, #2563eb, #93c5fd);
  background-size: 200% 100%;
  animation: parse-job-move 1.2s linear infinite;
}
@keyframes parse-job-move {
  from { background-position: 0 0; }
  to { background-position: -200% 0; }
}
.file-attach-actions {
  display: flex;
  gap: 4px;
  align-items: center;
}
.file-upload-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  padding: 8px 12px;
  border: 1px dashed var(--ay-line);
  border-radius: 8px;
  color: var(--ay-blue);
  cursor: pointer;
  font-size: 13px;
}
.file-upload-btn.disabled {
  opacity: 0.55;
  pointer-events: none;
}
.image-el-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  gap: 12px;
  width: 100%;
}
.image-el-preview {
  max-width: 240px;
  max-height: 180px;
  border-radius: 8px;
  border: 1px solid var(--ay-line);
  object-fit: contain;
}
.fixed-value-editor {
  width: 100%;
  border: 1px solid var(--ay-line, #e2e8f0);
  border-radius: 8px;
  overflow: hidden;
  background: #fff;
}
.fixed-value-editor :deep(.fmt-bar) {
  border-bottom: 1px solid var(--ay-line, #e2e8f0);
  background: #fafbfc;
}
.fixed-value-editor :deep(.rich-editor) {
  padding: 10px 12px;
}
</style>

<!-- 下拉挂到 body，须高于「配置新要素」弹窗(5200)等浮层，否则选项被挡住点不到 -->
<style>
.rw-element-config-popper.ant-select-dropdown,
.rw-element-config-popper {
  z-index: 5700 !important;
}
</style>
