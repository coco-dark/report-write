<template>
  <div class="doc-win" :class="{ docked }" :style="docked ? undefined : boxStyle" role="dialog" aria-label="文档目录与章节配置">
    <header class="doc-win-bar" @mousedown.prevent="startDrag">
      <div class="doc-win-bar-main">
        <strong>文档窗口</strong>
        <a-select v-if="documents.length" :value="activeId" size="small" placeholder="切换文档" class="doc-win-select"
          :disabled="docSwitchBlocked" :title="docSwitchBlocked ? docSwitchBlockReason : '切换文档'" @mousedown.stop
          @change="onPickDocument" show-search>
          <a-select-option v-for="doc in documents" :key="doc.id" :value="doc.id">
            <span>{{ documentOptionLabel(doc) }}</span>
          </a-select-option>
        </a-select>
        <button v-if="activeDoc" type="button" class="doc-win-rename" title="修改文档名称"
          :disabled="maskVisible || busy || renameBusy || opsLocked" @mousedown.stop @click="renameCurrentDocument">
          {{ renameBusy ? "改名中…" : "改名" }}
        </button>
      </div>
      <div class="doc-win-ops" @mousedown.stop>
        <button v-if="showSyncToBlueprintLibrary" type="button" class="doc-win-sync" title="副本里改过的章节配置回写到源蓝本库：可勾选章节，不勾选=同步全部"
          :disabled="maskVisible || busy || opsLocked" @click="openSyncBlueprintDialog">
          同步到蓝本库
        </button>
        <button v-else-if="showSaveAsBlueprint" type="button" class="doc-win-sync" title="当前还不在蓝本库：把目录与写作要点收录为新蓝本，下次可选用"
          :disabled="maskVisible || busy || opsLocked" @click="runPhaseAction({ id: 'save_as_blueprint' })">
          收录到蓝本库
        </button>
        <button type="button" class="doc-win-icon" title="刷新当前文档" :disabled="refreshDisabled"
          @click="refreshCurrentDoc">
          ↻
        </button>
        <button type="button" class="doc-win-icon" title="缩小内容" :disabled="maskVisible"
          @click="nudgeZoom(-0.1)">−</button>
        <span class="doc-win-zoom">{{ Math.round(zoom * 100) }}%</span>
        <button type="button" class="doc-win-icon" title="放大内容" :disabled="maskVisible"
          @click="nudgeZoom(0.1)">+</button>
        <button type="button" class="doc-win-icon" title="关闭" :disabled="isClosing" @click="requestClose">×</button>
      </div>
    </header>

    <div class="doc-win-body" :style="{ fontSize: `${13 * zoom}px` }">
      <p v-if="!documents.length" class="doc-win-empty">
        当前对话还没有文档。创建蓝本或开始写作后，目录和各章写作进度会出现在这里。
      </p>
      <p v-else-if="activeId && !activeDoc" class="doc-win-empty">
        正在切换到所选文档，请稍候…
      </p>
      <template v-else>
        <div class="doc-win-meta">
          <span>{{ docWorkspaceLabel }}</span>
          <span v-if="headerDocStatus">· {{ headerDocStatus }}</span>
          <span>· {{ chapters.length }} 章</span>
          <span v-if="outlineConfirmed">· 目录已确认</span>
          <span v-else-if="chapters.length">· 目录待确认</span>
          <button v-if="outlineExtractPending.length" type="button" class="cfg-save ghost outline-merge-cta"
            @click="openOutlineMergeIfPending(outlineExtractPending)">
            · {{ outlineExtractPending.length }} 章待合并
          </button>
          <span v-if="maskVisible">· {{ maskLabel }}</span>
          <span v-else-if="opsLocked" class="ops-live">· {{ opsStatusLabel }}</span>
          <span v-if="materialsPackLabelDisplay">· 资料包 {{ materialsPackLabelDisplay }}</span>
          <span v-else-if="projectFolderLabelDisplay">· 项目资料 {{ projectFolderLabelDisplay }}</span>
        </div>
        <div v-if="showMaterialsPackPanel" class="doc-win-project-pack materials-pack-panel" @mousedown.stop>
          <div class="materials-pack-head">
            <label class="project-pack-label">资料包</label>
            <span v-if="materialsPack?.name" class="materials-pack-name">{{ materialsPack.name }}</span>
            <span v-else class="materials-pack-name muted">未绑定</span>
            <button v-if="materialsPackIdLocal" type="button" class="cfg-save ghost"
              :disabled="blockingLoad" @click="poolViewerOpen = true">
              查看切分
            </button>
            <button v-if="materialsPackIdLocal" type="button" class="cfg-save ghost"
              :disabled="blockingLoad" @click="clearMaterialsPackFactStore">
              清缓存
            </button>
            <button v-if="canEditMaterialsPack" type="button" class="cfg-save ghost" :disabled="saving || blockingLoad"
              @click="bindExistingMaterialsPack">
              换绑
            </button>
            <button v-if="canEditMaterialsPack" type="button" class="cfg-save ghost" :disabled="saving || blockingLoad"
              @click="createAndBindMaterialsPack">
              新建
            </button>
            <button v-if="canEditMaterialsPack && materialsPackIdLocal" type="button" class="cfg-save ghost"
              :disabled="saving || blockingLoad" @click="unbindMaterialsPack">
              解绑
            </button>
            <button v-if="canEditMaterialsPack && materialsPack && !materialsPack.in_library" type="button"
              class="cfg-save ghost" :disabled="saving || blockingLoad" @click="confirmMaterialsPackLibrary">
              确认入库
            </button>
          </div>
          <template v-if="canEditMaterialsPack && materialsPackIdLocal">
            <p v-if="materialsPackPreviewMode" class="materials-pack-empty muted">
              已为本文档预建资料包（开写时自动绑定）。可先按槽位上传文件。
            </p>
            <MaterialsSlotCards layout="rail" :rows="materialsSlotRows" editable can-add can-remove can-reorder
              can-upload can-clear can-parse :disabled="saving || isClosing || opsLocked"
              :parse-jobs="materialParseJobs"
              @add="addMaterialsSlot" @remove="removeMaterialsSlot" @move="moveMaterialsSlot"
              @update="updateMaterialsSlot" @upload="uploadMaterialsSlot" @clear="clearMaterialsSlot"
              @parse="parseMaterialsSlot" />
            <p v-if="!materialsSlotRows.length" class="materials-pack-empty muted">
              资料包尚无槽位：点「+ 添加槽位」规划编号与名称，再上传并解析文件。检索词请在要素「引用槽位」里配置。
            </p>
          </template>
          <p v-else-if="showMaterialsPackBlueprintHint" class="materials-pack-empty muted">
            本蓝本有要素引用了资料包槽位。可先「新建」资料包并上传；开写时会自动绑到本文档。不配则不检索资料包。
          </p>
          <p v-else class="materials-pack-empty muted">
            请先「新建」或「换绑」资料包，再在资料包上配置槽位并上传文件。
          </p>
        </div>
        <p v-if="opsLocked && opsLockDetail" class="doc-win-ops-banner" role="status">
          {{ opsLockDetail }}
        </p>

        <ol v-if="(isBlueprintDoc || isFreeformSampleDoc) && wizardStepperSteps.length" class="doc-win-wizard-steps"
          aria-label="蓝本进度">
          <li v-for="(row, idx) in wizardStepperSteps" :key="row.id" class="doc-win-wizard-step" :class="{
            done: row.done,
            current: row.current,
            upcoming: !row.done && !row.current,
            clickable: row.done && !row.current,
          }" :tabindex="row.done && !row.current ? 0 : -1"
            :title="row.done && !row.current ? `回到「${row.label}」` : undefined" @click="onWizardStepperClick(row)"
            @keydown.enter.prevent="onWizardStepperClick(row)" @keydown.space.prevent="onWizardStepperClick(row)">
            <span class="step-index">{{ row.done ? "✓" : idx + 1 }}</span>
            <span class="step-label">{{ row.label }}</span>
          </li>
        </ol>

        <div class="phase-actions" role="toolbar" aria-label="按阶段操作">
          <button v-for="act in phaseActions" :key="act.id" type="button" class="cfg-save"
            :class="{ ghost: !act.primary, danger: act.danger, compact: act.compact }"
            :disabled="blockingLoad || saving || act.disabled || (busy && !isOutlinePhaseAction(act))"
            @click="runPhaseAction(act)">
            {{ act.label }}
          </button>
          <!-- 任务级暂停：不受写作锁禁用；任何阶段只要有写作在跑都能点 -->
          <button v-if="writingRunning && isWritingDoc" type="button" class="cfg-save ghost"
            :disabled="writingPaused" @click="runPhaseAction({ id: 'pause_writing' })">
            {{ writingPaused ? "暂停中…" : "暂停写作" }}
          </button>
        </div>

        <div class="view-tabs" role="tablist">
          <button type="button" class="view-tab" role="tab" :aria-selected="mainView === 'chapter'"
            :class="{ active: mainView === 'chapter' }" :disabled="tabControlsDisabled"
            @click="pickMainView('chapter')">
            章节详情
          </button>
          <button type="button" class="view-tab" role="tab" :aria-selected="mainView === 'preview'"
            :class="{ active: mainView === 'preview' }" :disabled="tabControlsDisabled"
            @click="pickMainView('preview')">
            全文预览
          </button>
          <button type="button" class="view-tab" role="tab" :aria-selected="mainView === 'elements'"
            :class="{ active: mainView === 'elements' }" :disabled="tabControlsDisabled"
            @click="pickMainView('elements')">
            文档要素
            <em v-if="elementCount" class="view-tab-count">{{ elementCount }}</em>
          </button>
        </div>

        <!-- v-show 保活：避免切 tab 反复销毁 200+ 章树 / VueFlow / 预览 HTML -->
        <div v-show="mainView === 'preview'" class="doc-win-preview">
          <div class="preview-toolbar">
            <span class="preview-meta">
              {{ previewMetaLabel }}
            </span>
            <button type="button" class="cfg-save ghost" :disabled="previewLoading || !previewTaskId"
              @click="loadDraftPreview({ force: true })">
              {{ previewLoading ? "加载中…" : "刷新预览" }}
            </button>
          </div>
          <p v-if="previewError" class="doc-win-empty sm">{{ previewError }}</p>
          <p v-else-if="previewLoading && !previewHtml" class="doc-win-empty sm">正在组合已写章节…</p>
          <p v-else-if="!previewHtml" class="doc-win-empty sm">
            当前文档还没有可预览的正文。写完若干章后再来看全文
            <template v-if="previewTaskId">（任务 {{ previewTaskId }}）</template>。
          </p>
          <div v-else ref="previewArticleEl" class="preview-article" v-html="previewHtml" />
        </div>

        <div v-show="mainView === 'elements'" class="doc-win-elements">
          <div class="doc-el-toolbar">
            <p class="doc-el-hint">
              在本页新建、修改要素；未收录的可点「收录」收入个人库。再到各章「写作准备」勾选关联章节或要点。
            </p>
            <div class="doc-el-toolbar-actions">
              <button v-if="uncollectedDocumentElementCount > 0" type="button" class="cfg-save ghost"
                :disabled="blockingLoad || saving || collectElementsBusy || !taskId"
                @click="collectUncollectedDocumentElements">
                {{ collectElementsBusy ? "收录中…" : `收录未收录（${uncollectedDocumentElementCount}）` }}
              </button>
              <button type="button" class="cfg-save" :disabled="blockingLoad || saving || !taskId"
                @click="createDocumentElement">
                新建要素
              </button>
            </div>
          </div>
          <p v-if="elementsLoading && !elementNodes.length" class="doc-win-empty sm">
            正在加载本文档要素…
          </p>
          <p v-else-if="!documentElementRows.length" class="doc-win-empty sm">
            本文档还没有要素。点「新建要素」先写好，再去章节/要点里关联。
          </p>
          <ul v-else class="doc-el-list">
            <li v-for="row in documentElementRows" :key="row.id" class="doc-el-row">
              <button type="button" class="doc-el-card" :disabled="saving || busy"
                @click="openDocumentElementEditor(row.el)">
                <span class="doc-el-kind">{{ row.kindLabel }}</span>
                <strong class="doc-el-name">{{ row.name }}</strong>
                <span v-if="row.volatile" class="doc-el-volatile" :class="{ pending: row.pending }">
                  {{ row.pending ? "变动·待更新" : "变动" }}
                </span>
                <span class="doc-el-lib" :class="row.collected ? 'in' : 'out'">
                  {{ row.collected ? "已收录" : "未收录" }}
                </span>
              </button>
              <button v-if="row.pending" type="button" class="doc-el-collect"
                :disabled="saving || busy" @click="confirmVolatileRow(row)">
                确认沿用
              </button>
              <button v-if="!row.collected" type="button" class="doc-el-collect"
                :disabled="saving || busy || collectElementsBusy || collectingElementIds.has(row.id)"
                @click="collectDocumentElement(row.el)">
                {{ collectingElementIds.has(row.id) ? "收录中…" : "收录" }}
              </button>
            </li>
          </ul>
        </div>

        <div v-show="mainView === 'chapter'" class="doc-win-split">
          <aside class="doc-win-tree" aria-label="章节目录">
            <p v-if="flatTree.length" class="tree-drag-hint">可拖拽章节调整顺序（含子级）；上移/下移会整枝移动并自动重排序号</p>
            <div v-if="flatTree.length" class="tree-filter">
              <a-input v-model:value="outlineTreeFilterText" allow-clear size="small" placeholder="过滤章节：序号、标题或状态"
                :disabled="blockingLoad" @change="onOutlineTreeFilterChange" />
              <div v-if="outlineTreeFilterActive" class="tree-filter-meta">
                <span>匹配 {{ filteredFlatTree.length }} / {{ flatTree.length }}</span>
                <button type="button" class="tree-filter-clear" @click="clearOutlineTreeFilter">
                  清除
                </button>
              </div>
            </div>
            <div v-if="flatTree.length && selectableChapterKeys.length" class="tree-bulk">
              <a-checkbox class="tree-bulk-all" :checked="allSelectableChecked"
                :indeterminate="someSelectableChecked && !allSelectableChecked" :disabled="blockingLoad"
                @change="toggleSelectAll">
                全选
              </a-checkbox>
              <span v-if="checkedKeys.length" class="tree-bulk-count">已选 {{ checkedKeys.length }}</span>
              <div v-if="checkedKeys.length" class="tree-bulk-actions">
                <button type="button" class="cfg-save ghost" :disabled="blockingLoad" @click="runBulkStudy">
                  分析
                </button>
                <button type="button" class="cfg-save" :disabled="blockingLoad" @click="runBulkWrite">
                  写作
                </button>
                <button type="button" class="cfg-save danger" :disabled="blockingLoad || saving"
                  @click="removeSelectedChapters">
                  删除
                </button>
              </div>
            </div>
            <div ref="outlineTreeScrollRef" class="doc-win-tree-scroll">
              <div v-if="!tree.length" class="doc-win-empty sm">还没有章节目录</div>
              <div v-else-if="outlineTreeFilterActive && !filteredTreeForView.length" class="doc-win-empty sm">
                没有匹配的章节，试试改关键词或点「清除」
              </div>
              <UiTree v-else-if="filteredTreeForView.length" ref="chapterOutlineTreeRef" class="doc-outline-tree"
                :style="{ minWidth: `${outlineTreeMinWidth}px` }" :data="outlineTreeData" node-key="key" show-checkbox
                highlight-current :default-expand-all="true" :check-strictly="true" :indent="14"
                :height="outlineTreeViewportHeight" :virtual-threshold="48" :item-height="26"
                :auto-expand-parent="false" :expand-on-click-node="false" :check-on-click-node="false"
                :props="outlineTreeProps" :current-node-key="selectedKey || undefined"
                :draggable="!blockingLoad && !saving" @check="onOutlineTreeCheck" @node-click="onOutlineTreeNodeClick"
                @drop="onOutlineTreeDrop">
                <template #default="{ data }">
                  <span class="tree-node-row" :class="{ run: data._run }" :title="data._treeTitle">
                    <i v-if="data._slotWarn" class="slot-warn" aria-label="槽位未对齐" tabindex="0">!</i>
                    <em v-if="data._phTag" class="outline-ph-tag" aria-label="占位章">占</em>
                    <em v-else-if="data._mxTag" class="outline-mx-gen-tag" aria-label="资料扩展章">扩</em>
                    <span class="label">{{ data._treeLabel }}</span>
                    <em v-if="data._stateLabel" :class="['tone', data._stateTone]">
                      {{ data._stateLabel }}
                    </em>
                  </span>
                </template>
              </UiTree>
            </div>
          </aside>
          <section class="doc-win-detail" aria-label="章节配置与写作信息">
            <template v-if="selectedChapter">
              <div class="detail-sticky">
                <div class="detail-head">
                  <div class="detail-head-main">
                    <a-tooltip v-if="chapterSlotMisaligned(selectedChapter)"
                      :title="chapterSlotWarnTitle(selectedChapter)" placement="top">
                      <i class="slot-warn" aria-label="槽位未对齐" tabindex="0">!</i>
                    </a-tooltip>
                    <strong>{{ chapterLabel(selectedChapter) }}</strong>
                  </div>
                  <em :class="['tone', chapterStateTone(selectedChapter)]">
                    {{ chapterStateLabel(selectedChapter) || "—" }}
                  </em>
                </div>
                <div class="detail-tabs" role="tablist">
                  <button type="button" class="detail-tab" role="tab" :aria-selected="detailTab === 'config'"
                    :class="{ active: detailTab === 'config' }" :disabled="tabControlsDisabled"
                    @click="switchDetailTab('config')">
                    基本配置
                  </button>
                  <button type="button" class="detail-tab" role="tab" :aria-selected="detailTab === 'content'"
                    :class="{ active: detailTab === 'content' }" :disabled="tabControlsDisabled"
                    @click="switchDetailTab('content')">
                    写作准备
                  </button>
                </div>

                <div class="write-actions" aria-label="章节操作">
                  <button v-for="act in chapterActions" :key="act.id" type="button" class="cfg-save compact"
                    :class="{ ghost: !act.primary, danger: act.danger }" :disabled="blockingLoad ||
                      saving ||
                      act.disabled ||
                      (busy && !isOutlinePhaseAction(act)) ||
                      (act.id === 'save_config' && (!taskId || busy))
                      " @click="runPhaseAction(act)">
                    {{
                      act.id === "save_config" && saving ? "保存中…" : act.label
                    }}
                  </button>
                  <span v-if="chapterWriteScoreLine(selectedChapter)" class="write-score-chip"
                    :class="{ bad: selectedChapter?.check_below_threshold }">{{ chapterWriteScoreLine(selectedChapter)
                    }}</span>
                  <span v-if="saveHint" class="cfg-hint">{{ saveHint }}</span>
                </div>
              </div>

              <div v-if="detailTab === 'config'" class="cfg-pane" :aria-disabled="blockingLoad">
                <div v-if="configChapterMetaBanner.length" class="cfg-meta-banner span-2">
                  <span v-for="(line, bi) in configChapterMetaBanner" :key="`cfg-meta-${bi}`" class="cfg-meta-line">{{
                    line }}</span>
                </div>
                <div class="cfg-grid" :class="{ 'is-ops-locked': blockingLoad }">
                  <label>
                    <span>章节序号</span>
                    <input v-model="configDraft.sequence" class="cfg-input"
                      :placeholder="configDraft.materials_expand ? '占位章不占序号' : '如 1.1'"
                      :disabled="blockingLoad || configDraft.materials_expand || configDraft.unnumbered" />
                    <span class="cfg-hint tiny">
                      同级先后可点「上移 / 下移」；也可改序号后保存，或用顶部「重排序号」整树编号。
                    </span>
                  </label>
                  <label>
                    <span>章节标题</span>
                    <input v-model="configDraft.title" class="cfg-input" placeholder="本章标题" :disabled="blockingLoad" />
                  </label>
                  <label class="span-2">
                    <span>上级节点</span>
                    <a-select v-model:value="configDraft.parent" allow-clear placeholder="无（顶级）"
                      class="cfg-parent-select" :disabled="blockingLoad" show-search>
                      <a-select-option v-for="item in configParentOptions" :key="item.key" :value="item.key">{{
                        `${item.sequence || '—'} ${item.title || item.key}` }}</a-select-option>
                    </a-select>
                  </label>
                  <p v-if="chapterIsMaterialsExpandGenerated(selectedChapter)" class="cfg-hint span-2">
                    资料展开自动生成：可在本文档写作，不参与收录/同步到蓝本库。
                  </p>
                  <a-checkbox v-model:checked="configDraft.materials_expand" class="cfg-switch span-2"
                    :disabled="blockingLoad || chapterIsMaterialsExpandGenerated(selectedChapter)"
                    @change="onMaterialsExpandChange">
                    占位章：写到本章时从资料自动展开
                  </a-checkbox>
                  <template v-if="configDraft.materials_expand">
                    <p class="cfg-hint span-2">
                      占位章是写作入口：点「开始写本章」会走 检索→提取目录→（可选分析）→写展开后各章。请在「写作准备」配好关键词、关联章级要素与说明（与普通章相同，不要求单独要素类型）。
                    </p>
                  </template>
                  <template v-else>
                    <a-checkbox v-model:checked="configDraft.unnumbered" class="cfg-switch span-2"
                      :disabled="blockingLoad" @change="onUnnumberedChange">
                      不参与编号（前言 / 目录 / 摘要等），固定排在最前
                    </a-checkbox>
                    <a-checkbox v-model:checked="configDraft.structure_only" class="cfg-switch span-2"
                      :disabled="blockingLoad">
                      仅目录节点（不解析 / 不写正文）
                    </a-checkbox>
                  </template>
                  <label v-if="configDraft.structure_only && !configDraft.materials_expand" class="span-2">
                    <span>节点说明</span>
                    <textarea v-model="configDescribesDisplay" class="cfg-input" rows="2" placeholder="目录节点说明"
                      :disabled="blockingLoad" />
                  </label>
                </div>
              </div>

              <div v-else-if="detailTab === 'content'" class="cfg-pane" :aria-disabled="blockingLoad">
                <!-- 占位章表单已含关键词/说明，勿再叠 banner（长说明逐字重绘会卡，且像幽灵浮层） -->
                <div v-if="!configDraft.materials_expand && configChapterMetaBanner.length"
                  class="cfg-meta-banner span-2">
                  <span v-for="(line, bi) in configChapterMetaBanner" :key="`cfg-meta-c-${bi}`" class="cfg-meta-line">{{
                    line
                    }}</span>
                </div>
                <div class="cfg-grid" :class="{ 'is-ops-locked': blockingLoad }">
                  <template v-if="configDraft.materials_expand">
                    <p class="cfg-hint span-2">
                      写作链路：检索资料 → 提取同级目录 → 可选分析要点 → 写展开后各章。请配齐关键词、关联要素、辅助提示（展开要求，会送给大模型）。
                    </p>
                    <div class="span-2 cfg-field">
                      <div class="cfg-point-items-head">
                        <span>关键词</span>
                        <button type="button" class="cfg-el-manage"
                          :disabled="blockingLoad || suggestingKeywords || !taskId"
                          @click.stop.prevent="suggestKeywordsFromSpec">
                          {{ suggestingKeywords ? "生成中…" : "根据写作要点生成" }}
                        </button>
                      </div>
                      <a-select v-model:value="configDraft.keywords" mode="tags" class="cfg-input"
                        :disabled="blockingLoad" :options="keywordOptions" :token-separators="[',', '，', '、']"
                        :max-tag-count="3"
                        placeholder="选择或输入检索词，回车确认。如：对侧变电站、扩建间隔"
                        @change="markChapterConfigDirty" />
                      <span class="cfg-hint">写作时按这些词到资料里找内容。</span>
                    </div>
                    <div class="cfg-chapter-elements span-2">
                      <div class="cfg-point-items-head">
                        <span>
                          关联要素
                          <em class="cfg-scope-badge chapter" title="对应资料槽/固定内容，展开时作为资料来源">资</em>
                        </span>
                        <button type="button" class="cfg-el-manage" :disabled="blockingLoad || !taskId"
                          @click="associateChapterElements">
                          {{ configChapterElements.length ? "管理关联要素" : "关联要素" }}
                        </button>
                      </div>
                      <div v-if="configChapterElements.length" class="cfg-element-tags">
                        <button v-for="el in configChapterElements" :key="el.id" type="button"
                          class="cfg-el-tag chapter" :title="`${el.name || el.id}（展开资料）`" :disabled="saving || busy"
                          @click="openElementEditor(el)">
                          <span class="scope">资</span>
                          <span class="kind">{{ elementKindLabel(el.kind) }}</span>
                          <span class="name">{{ el.name || el.id }}</span>
                        </button>
                      </div>
                      <p v-else class="cfg-el-empty">
                        尚未关联要素。请关联资料包槽位等要素，展开时从这些资料里提取目录。
                      </p>
                    </div>
                    <label class="span-2">
                      <span>辅助提示</span>
                      <textarea v-model="configDescribesDisplay" class="cfg-input" rows="4" :disabled="blockingLoad"
                        placeholder="展开要求（会送给大模型）：如何从资料截取/拆章，例如：按对侧变电站名称各拆同级章；标题用站名+工程概况；4.8 对齐占位 2.4；不要合并成一章。"
                        @input="markChapterConfigDirty" />
                    </label>
                  </template>
                  <template v-else-if="configDraft.structure_only">
                    <p class="cfg-hint span-2">仅目录节点无需配置写作要点；可在「基本配置」中编辑说明。</p>
                  </template>
                  <template v-else>
                    <div class="span-2 cfg-field">
                      <div class="cfg-point-items-head">
                        <span>检索词</span>
                        <button type="button" class="cfg-el-manage" :disabled="blockingLoad || !taskId"
                          @click.stop.prevent="openKeywordsEditor">
                          {{ configDraft.keywords.length ? "编辑检索词" : "配置检索词" }}
                        </button>
                      </div>
                      <div v-if="configDraft.keywords.length" class="cfg-keyword-box"
                        :class="{ 'is-disabled': blockingLoad }" role="button" tabindex="0"
                        :aria-disabled="blockingLoad" title="点击编辑全部检索词"
                        @click="openKeywordsEditor"
                        @keydown.enter.prevent="openKeywordsEditor"
                        @keydown.space.prevent="openKeywordsEditor">
                        <span v-for="(word, wi) in configDraft.keywords.slice(0, 3)" :key="`kw-${wi}`"
                          class="cfg-keyword-tag" :title="word">{{ word }}</span>
                        <span v-if="configDraft.keywords.length > 3" class="cfg-keyword-tag more"
                          :title="configDraft.keywords.slice(3).join('、')">+{{ configDraft.keywords.length - 3
                          }}</span>
                      </div>
                      <div v-else class="cfg-keyword-box is-empty" :class="{ 'is-disabled': blockingLoad }"
                        role="button" tabindex="0" :aria-disabled="blockingLoad"
                        @click="openKeywordsEditor"
                        @keydown.enter.prevent="openKeywordsEditor"
                        @keydown.space.prevent="openKeywordsEditor">
                        尚未配置检索词
                      </div>
                      <span class="cfg-hint">写作时按这些词到资料里找内容；同名小节分布在多个分册时，写全分册名才能只取本章那一册。</span>
                    </div>
                    <label class="span-2">
                      <span>写作策略</span>
                      <a-select v-model:value="configDraft.compose" class="cfg-input" :disabled="blockingLoad"
                        :options="composeOptions" option-label-prop="label" @change="onComposeChange" />
                      <span class="cfg-hint">口径随写作策略变化。固定内容输出不需要写作要求。</span>
                    </label>
                    <div v-if="!isFixedComposeMode" class="cfg-chapter-elements span-2">
                      <div class="cfg-point-items-head">
                        <span>
                          章节要素
                          <em class="cfg-scope-badge chapter" title="整章引用，不自动挂到各条写作要点">章</em>
                        </span>
                        <button type="button" class="cfg-el-manage" :disabled="blockingLoad || !taskId"
                          @click="associateChapterElements">
                          {{ configChapterElements.length ? "管理章节要素" : "关联章节要素" }}
                        </button>
                      </div>
                      <div v-if="configChapterElements.length" class="cfg-element-tags">
                        <button v-for="el in configChapterElements" :key="el.id" type="button"
                          class="cfg-el-tag chapter" :title="`${el.name || el.id}（章节要素）`" :disabled="saving || busy"
                          @click="openElementEditor(el)">
                          <span class="scope">章</span>
                          <span class="kind">{{ elementKindLabel(el.kind) }}</span>
                          <span class="name">{{ el.name || el.id }}</span>
                        </button>
                      </div>
                      <p v-else class="cfg-el-empty">
                        尚未关联章节要素。章节要素供整章检索/写作引用。
                      </p>
                    </div>
                    <div v-if="!isFixedComposeMode" class="cfg-spec-rich span-2">
                      <span class="cfg-field-head">
                        写作要求
                        <span class="cfg-field-actions">
                          <button type="button" class="cfg-el-manage" :disabled="blockingLoad || specPolishBusy"
                            @click="polishChapterSpec">
                            {{ specPolishBusy ? "正在润色…" : "AI 润色" }}
                          </button>
                          <button v-if="specPolishUndo" type="button" class="cfg-el-manage"
                            :disabled="blockingLoad || specPolishBusy" @click="undoSpecPolish">
                            撤销润色
                          </button>
                        </span>
                      </span>
                      <ChapterHtmlEditor v-model="configSpecDisplay" class="cfg-spec-editor"
                        :readonly="blockingLoad || specPolishBusy" :min-height="200" :max-height="420"
                        placeholder="先随手写下你的要求，再点「AI 润色」整理成规范写法。例如：&#10;语气客观一些，先交代本章定位再写主体&#10;1. 说明评价对象的构成&#10;2. 给出规模与参数，能列表就列表" />
                      <p class="cfg-hint">
                        段落写「怎么写」（风格、组成顺序、排版、边界），列表写「写什么」（本章要点）。
                        这段内容整段作为写作要求送给写作模型，不再单独维护写作要点行。
                      </p>
                    </div>
                    <div class="cfg-ref-rich span-2">
                      <span>{{ referenceFieldLabel }}</span>
                      <ChapterHtmlEditor v-model="configReferenceDisplay" class="cfg-ref-editor"
                        :readonly="blockingLoad" :placeholder="referenceFieldPlaceholder" :min-height="160"
                        :max-height="360" />
                      <p class="cfg-hint">
                        参考正文作为「版式参考」随章节信息一起进写作提示词：
                        照它的结构（表格列、层级、固定句式）写，内容按本项目资料填，
                        资料里没有的项按本章写作要求处理。
                      </p>
                    </div>
                  </template>
                </div>
              </div>
            </template>
            <p v-else class="doc-win-empty sm">在左侧点一章，查看并修改配置。</p>
          </section>
        </div>
      </template>
      <div v-if="maskVisible" class="doc-win-mask" role="status" aria-live="polite" aria-busy="true">
        <div class="doc-win-mask-card">
          <span class="doc-win-spinner" aria-hidden="true" />
          <strong>{{ maskTitle }}</strong>
          <p>{{ maskHint }}</p>
        </div>
      </div>
    </div>
    <div v-if="!docked" class="doc-win-resize" title="拖动调整大小" @mousedown.prevent="startResize" />

    <a-modal v-model:open="elementDialogVisible" :title="elementDialogTitle" width="760px"
      class="doc-win-element-dialog" @afterClose="onElementDialogClosed" destroy-on-close centered>
      <a-form v-if="elementDraft" layout="vertical">
        <ElementConfigFields v-model="elementDraft" :ref-target-options="elementRefTargetOptions"
          :ref-chapter-tree="elementRefChapterTree" :pack-slot-options="packSlotSelectOptions" :task-id="taskId"
          :element-id="elementDraft?.id" :show-library-meta="elementEditorFromDoc" />
      </a-form>
      <template #footer>
        <a-button v-if="elementEditorFromDoc && elementDraft?.id && documentElementExists" :disabled="saving" danger
          @click="removeDocumentElement">
          从本文档删除
        </a-button>
        <a-button v-else-if="!elementEditorFromDoc && elementDraft?.id" :disabled="saving || !selectedKey" danger
          @click="unlinkCurrentElement">
          取消关联
        </a-button>
        <a-button @click="elementDialogVisible = false">关闭</a-button>
        <a-button v-if="elementEditorFromDoc && elementDraft?.id && documentElementExists && !currentElementCollected"
          :disabled="saving || collectElementsBusy || collectingElementIds.has(elementDraft.id)"
          @click="collectDocumentElement(elementDraft)">
          收录到个人库
        </a-button>
        <a-button type="primary" :loading="saving" :disabled="saving" @click="saveElementDraft">
          保存
        </a-button>
      </template>
    </a-modal>

    <a-modal v-model:open="libraryPendingDialogVisible" title="待收录要素" width="820px"
      class="doc-win-library-pending-dialog" @afterClose="onLibraryPendingDialogClosed" destroy-on-close centered
      :footer="null">
      <ChatElementLibraryPendingCard v-if="libraryPendingDialogVisible && libraryPendingCard" :card="libraryPendingCard"
        :session-id="sessionId" :task-id="taskId" :pack-slot-options="packSlotSelectOptions"
        @changed="onLibraryPendingCardChanged" @done="onLibraryPendingDone" />
    </a-modal>

    <a-modal v-model:open="outlineMergeVisible" title="合并新提取的目录" width="720px" class="doc-win-outline-merge-dialog"
      destroy-on-close centered>
      <p class="doc-el-hint">
        重新提取只作用于当前<strong>文档副本</strong>，不会修改库内蓝本。请把要并入当前目录的章节移到右侧，未选中的不会写入。
      </p>
      <a-transfer v-model:target-keys="outlineMergeTargetKeys" :data-source="outlineMergeTransferData"
        :titles="['新提取的章节', '将合并进副本']" :render="(item) => item.title" show-search
        :list-style="{ width: '300px', height: '360px' }" />
      <template #footer>
        <a-button :disabled="outlineMergeBusy" @click="discardOutlineMergePending">放弃本次提取</a-button>
        <a-button type="primary" :loading="outlineMergeBusy" @click="applyOutlineMerge">
          合并所选章节
        </a-button>
      </template>
    </a-modal>

    <a-modal v-model:open="restudyDialogVisible" title="重新分析本章" width="640px" class="doc-win-restudy-dialog"
      @afterClose="onRestudyDialogClosed" destroy-on-close centered>
      <div class="restudy-hero">
        <strong>{{ restudyTarget.label || "当前章节" }}</strong>
        <p class="restudy-strategy">
          当前写作策略：<b>{{ restudyComposeLabel }}</b>
        </p>
        <p>选择分析方式。分析将按上述策略生成要点与写作背景；根据原文分析时，请把本章内容粘贴到文本框。</p>
      </div>
      <div class="restudy-modes">
        <button type="button" class="restudy-mode" :class="{ active: restudyMethod === 'source' }"
          @click="restudyMethod = 'source'">
          <span class="restudy-mode-title">根据原文内容分析</span>
          <span class="restudy-mode-desc">粘贴本章原文，按正文提炼写作要点</span>
        </button>
        <button type="button" class="restudy-mode" :class="{ active: restudyMethod === boundRestudyMethod }"
          @click="restudyMethod = boundRestudyMethod">
          <span class="restudy-mode-title">{{ hasSample ? "依据样本分析" : "自动分析" }}</span>
          <span class="restudy-mode-desc">{{
            hasSample
              ? sampleNameLocal
                ? `按已解析样本「${sampleNameLocal}」定位本章`
                : "按已上传样板定位本章正文"
              : "没有样本时由模型直接起草本章写作要点"
          }}</span>
        </button>
      </div>
      <div v-if="restudyMethod === 'source'" class="restudy-pane">
        <ChapterHtmlEditor v-model="restudyPasteHtml" class="restudy-rich-editor"
          placeholder="在此粘贴本章原文（从 Word / 网页复制即可）…" :min-height="180" :max-height="360" />
      </div>
      <template #footer>
        <a-button @click="restudyDialogVisible = false">取消</a-button>
        <a-button type="primary" :disabled="restudyMethod === 'source' && !restudyPastePlain"
          @click="submitRestudyDialog">
          开始分析
        </a-button>
      </template>
    </a-modal>

    <a-modal v-model:open="pointItemDialogVisible" title="编辑写作要点" width="520px" class="doc-win-point-item-dialog"
      @afterClose="onPointItemDialogClosed" destroy-on-close centered>
      <a-form layout="vertical" class="point-item-edit-form">
        <a-form-item label="要点内容">
          <a-textarea v-model:value="pointItemEditDraft.text" :rows="4" placeholder="写作要点描述" :disabled="blockingLoad" />
        </a-form-item>
        <a-form-item label="待补项">
          <a-input v-model:value="pointItemEditDraft.slot" placeholder="待补项名称，如：投资额（可选；清空则不强制关联要素）"
            :disabled="blockingLoad" allow-clear />
          <p class="cfg-hint" style="margin-top: 6px">
            清空待补项并保存，即可改成普通写作要点（可不关联要素）。也可点下方「改为普通要点」。
          </p>
        </a-form-item>
        <a-form-item>
          <template #label>
            要点要素
            <em class="cfg-scope-badge point">要点</em>
          </template>
          <div class="point-item-el-row">
            <span v-if="pointItemEditElementLabel" class="point-item-el-name" :title="pointItemEditElementLabel">{{
              pointItemEditElementLabel }}</span>
            <span v-else class="muted">未关联要点要素（可选）</span>
            <a-button size="small" :disabled="blockingLoad || !taskId" @click="associateFromPointItemEditor">
              {{ pointItemEditDraft.element_id ? "更换要点要素" : "关联要点要素" }}
            </a-button>
            <a-button v-if="pointItemEditDraft.element_id" size="small" :disabled="blockingLoad"
              @click="clearFromPointItemEditor">
              取消关联
            </a-button>
          </div>
        </a-form-item>
      </a-form>
      <template #footer>
        <a-button v-if="pointItemEditLooksSupplement" :disabled="blockingLoad" @click="convertPointItemEditorToPlain">
          改为普通要点
        </a-button>
        <a-button @click="pointItemDialogVisible = false">取消</a-button>
        <a-button type="primary" :disabled="blockingLoad" @click="savePointItemEditor">
          确定
        </a-button>
      </template>
    </a-modal>

    <a-modal v-model:open="keywordsDialogVisible" title="配置检索词" width="560px"
      class="doc-win-keywords-dialog" centered>
      <div class="cfg-point-items-head" style="margin-bottom: 8px">
        <span class="muted">回车确认，支持顿号、逗号分隔</span>
        <button type="button" class="cfg-el-manage"
          :disabled="blockingLoad || suggestingKeywords || !taskId"
          @click.stop.prevent="suggestKeywordsFromSpec">
          {{ suggestingKeywords ? "生成中…" : "根据写作要点生成" }}
        </button>
      </div>
      <a-select v-model:value="keywordDraft" mode="tags" style="width: 100%"
        :disabled="blockingLoad" :options="keywordOptions" :token-separators="[',', '，', '、']"
        placeholder="选择或输入检索词，回车确认。资料分册/分工作表时写全那一册的名字" />
      <p class="cfg-hint" style="margin: 8px 0 0">
        写作时按这些词到资料里找内容；同名小节分布在多个分册时，写全分册名才能只取本章那一册。
      </p>
      <template #footer>
        <a-button @click="keywordsDialogVisible = false">取消</a-button>
        <a-button type="primary" :disabled="blockingLoad" @click="saveKeywordsEditor">确定</a-button>
      </template>
    </a-modal>

    <a-modal v-model:open="syncBlueprintDialogVisible" title="同步到蓝本库" width="560px"
      class="doc-win-sync-dialog" centered :confirm-loading="syncBlueprintBusy" ok-text="开始同步"
      cancel-text="取消" @ok="submitSyncBlueprint" @afterClose="syncBlueprintPickedKeys = []">
      <p class="cfg-hint" style="margin-top: 0">
        勾选要回写的章节；不勾选表示同步全部可同步章节。蓝本库里已有该章则更新配置，没有则按序号新增，未勾选的章不动。
        资料展开自动生成的章节不参与同步。
      </p>
      <div class="sync-blueprint-tools">
        <a-button size="small" :disabled="syncBlueprintBusy" @click="selectAllSyncBlueprintChapters">全选</a-button>
        <a-button size="small" :disabled="syncBlueprintBusy || !syncBlueprintPickedKeys.length"
          @click="syncBlueprintPickedKeys = []">清空</a-button>
        <span class="muted">
          {{ syncBlueprintPickedKeys.length ? `已选 ${syncBlueprintPickedKeys.length} 章` : "未选 = 同步全部" }}
        </span>
      </div>
      <div class="sync-blueprint-list">
        <label v-for="row in syncBlueprintChapterRows" :key="row.key" class="sync-blueprint-row"
          :style="{ paddingLeft: `${row.depth * 14}px` }">
          <a-checkbox :checked="syncBlueprintPickedKeys.includes(row.key)" :disabled="syncBlueprintBusy"
            @change="(e) => onToggleSyncBlueprintChapter(row, !!e.target.checked)" />
          <span class="sync-blueprint-seq">{{ row.sequence || "—" }}</span>
          <span class="sync-blueprint-title">{{ row.title }}</span>
        </label>
        <p v-if="!syncBlueprintChapterRows.length" class="muted">当前文档没有可同步的正文章节。</p>
      </div>
    </a-modal>
    <MaterialsPoolDialog v-model:open="poolViewerOpen" :pack-id="materialsPackIdLocal" />
  </div>
</template>

<script setup>
import { ElMessage, ElMessageBox } from "../ui.js";
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from "vue";

import { htmlToPlain } from "../chatHtml";
import { authHeaders, docElementsUrl, docOutlineUrl, draftPreviewUrl, readStream, request } from "../api";
import {
  COMPOSE_HYBRID,
  COMPOSE_OPTIONS,
  composeLabel,
  isFixedCompose,
  normalizeCompose,
  presenceForCompose,
  usesSlotReference,
} from "../composeStrategy";
import ChapterHtmlEditor from "./ChapterHtmlEditor.vue";
import {
  blankElementDraft,
  elementKindLabel,
  kvPairsFromElement,
  mergeElementNodes,
  nodeRefDraftMissing,
  normalizeKvElementDraft,
  normalizeNodeRefDraft,
  refChapterKeysOf,
} from "../elementUi";
import {
  ensurePointItemId,
  humanLabel,
  bindPointItemElement,
  linkPointItemsToElements,
  newPointItemId,
  normalizePointItemRow,
  parseSlotFromText,
  applyPendingPointItemBindings,
  bindingsAligned,
  chapterElementIdsForPersist,
  shouldClearBindings,
  collectPointItemBindings,
  elementIdsFromPointItems,
  mergeChapterElementIds,
  pickPointItemsAuthoritative,
  pickRicherPointItems,
  mergePointItemElementLinks,
  mergeSavedPointItemsAfterPatch,
  mergeStorePointItemsWithLocal,
  pointItemsForWritingSinglePath,
  pointItemsFromChapter,
  pointItemsSignature,
  pointsFromPointItems,
  stripSupplementMarkers,
  syncPointItemsFromPoints,
  textNeedsSupplement,
} from "../pointItemsSync";
import {
  anyChapterBindingInFlight,
  beginChapterBindingFlight,
  chapterBindingInFlight,
  endChapterBindingFlight,
} from "../chapterBindingsFlight";
import {
  applyPersistedWritingConfigToChapterNode,
  chapterSnapshotFromWritingConfig,
  parseRevisionConflict,
  refreshPersistedChaptersFromServer,
  writingChapterConfigUrl,
} from "../writingChapterConfig";
import {
  chapterDraftPlain,
  shouldMarkChapterWrittenLocally,
} from "../writingConfigTruth";
import {
  canonicalConversationWritingId,
  documentWindowOptionLabel,
  hasWritingCopyWithLibrarySource,
  isWritingCopyId,
  resolveLibraryBlueprintId,
} from "../utils/documentBlueprintIdentity";
import ChatElementLibraryPendingCard from "./ChatElementLibraryPendingCard.vue";
import ElementConfigFields from "./ElementConfigFields.vue";
import MaterialsSlotCards from "./MaterialsSlotCards.vue";
import MaterialsPoolDialog from "./MaterialsPoolDialog.vue";

function documentOptionLabel(doc) {
  return documentWindowOptionLabel(doc, props.documents || []);
}

const STATUS_LABELS = {
  pending: "未开写",
  searching: "检索中",
  // 章列表不出现「写作中」：有正文就是已写作，没正文就留空
  writing: "",
  checking: "检查中",
  awaiting_confirm: "已写作",
  confirmed: "已写作",
  needs_human: "已写作",
  skipped: "已跳过",
  studying: "分析中",
  running: "进行中",
  paused: "已暂停",
  completed: "已完成",
  done: "完成",
  accept: "通过",
  error: "失败",
};

function statusLabel(value) {
  const key = String(value || "").trim();
  return STATUS_LABELS[key] || key || "";
}

function statusTone(value) {
  const key = String(value || "").trim();
  if (key === "confirmed") return "ok";
  if (key === "awaiting_confirm") return "confirm";
  if (key === "needs_human" || key === "skipped" || key === "error" || key === "paused") return "warn";
  if (key === "searching" || key === "writing" || key === "checking" || key === "running") return "run";
  return "";
}

function emptyConfigDraft() {
  return {
    sequence: "",
    title: "",
    parent: "",
    point_items: [],
    keywords: [],
    // 章节写作要求：唯一字段，富文本（段落=怎么写，列表=写什么）。
    // 纯文本输入框/提示展示用 describesPlainText 派生，不单独存储。
    describes: "",
    reference_text: "",
    fixed_output: false,
    presence: presenceForCompose(COMPOSE_HYBRID),
    compose: COMPOSE_HYBRID,
    structure_only: false,
    // 不参与编号：前言/目录/摘要这类章序号恒为空，重排序号也跳过
    unnumbered: false,
    repeatable: false,
    repeat_group: "",
    title_pattern: "",
    instance_hint: "",
    instance_name: "",
    from_template_key: "",
    materials_expand: false,
  };
}

function onUnnumberedChange() {
  if (configDraft.unnumbered) configDraft.sequence = "";
}

function keywordsFromText(text) {  return String(text || "")
    .split(/[\n,，、;；]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function keywordsToText(list) {
  return (Array.isArray(list) ? list : [])
    .map((s) => String(s || "").trim())
    .filter(Boolean)
    .join("\n");
}

function pickRepeatFields(src = {}) {
  return {
    repeatable: Boolean(src?.repeatable),
    repeat_group: String(src?.repeat_group || "").trim(),
    title_pattern: String(src?.title_pattern || "").trim(),
    instance_hint: String(src?.instance_hint || "").trim(),
    instance_name: String(src?.instance_name || "").trim(),
    from_template_key: String(src?.from_template_key || "").trim(),
    materials_expand: Boolean(src?.materials_expand),
  };
}

function mergeRepeatFields(prevSrc = {}, nextSrc = {}, { preferServer = false } = {}) {
  const local = pickRepeatFields({
    ...pickRepeatFields(prevSrc?.config),
    ...pickRepeatFields(prevSrc),
  });
  const server = pickRepeatFields({
    ...pickRepeatFields(nextSrc?.config),
    ...pickRepeatFields(nextSrc),
  });
  // 强制拉目录：以服务端为准（含取消勾选后的 false/空串）
  if (preferServer) return server;
  const serverHas =
    server.repeatable ||
    server.materials_expand ||
    Boolean(server.title_pattern) ||
    Boolean(server.instance_hint) ||
    Boolean(server.from_template_key);
  const localHas =
    local.repeatable ||
    local.materials_expand ||
    Boolean(local.title_pattern) ||
    Boolean(local.instance_hint) ||
    Boolean(local.from_template_key);
  // 软刷新空包不得冲掉本地已配好的可重复章
  if (localHas && !serverHas) return local;
  return {
    repeatable: server.repeatable || local.repeatable,
    repeat_group: server.repeat_group || local.repeat_group,
    title_pattern: server.title_pattern || local.title_pattern,
    instance_hint: server.instance_hint || local.instance_hint,
    instance_name: server.instance_name || local.instance_name,
    from_template_key: server.from_template_key || local.from_template_key,
    materials_expand: server.materials_expand || local.materials_expand,
  };
}

function suggestMaterialsExpandHint(title) {
  const t = String(title || "").trim();
  if (t) return `与「${t}」相关、需从资料展开的主题或条目`;
  return "需从资料展开的主题、实体或条目";
}

function onMaterialsExpandChange() {
  if (hydratingConfig.value) return;
  if (configDraft.materials_expand) {
    // 占位展开：保留关键词 / 要素 / 说明，清掉正文写作配置
    configDraft.repeatable = false;
    configDraft.title_pattern = "";
    configDraft.repeat_group = "";
    configDraft.from_template_key = "";
    configDraft.instance_name = "";
    configDraft.structure_only = true;
    configDraft.point_items.splice(0, configDraft.point_items.length);
    if (!Array.isArray(configDraft.keywords) || !configDraft.keywords.length) {
      const title = String(
        configDraft.title || selectedOutlineNode.value?.title || ""
      ).trim();
      if (title) configDraft.keywords = [title];
    }
    if (!String(configDraft.describes || "").trim()) {
      configDraft.describes =
        "根据关联资料识别并列实体/主题，各拆成同级章节标题；标题简短，不要合并成一章。";
    }
  }
  markChapterConfigDirty();
}

const suggestingKeywords = ref(false);
/** 检索词编辑弹窗：面板只读展示前 3 个，全部编辑在这里做，取消即丢弃。 */
const keywordsDialogVisible = ref(false);
const keywordDraft = ref([]);

function openKeywordsEditor() {
  if (blockingLoad.value) return;
  keywordDraft.value = Array.isArray(configDraft.keywords) ? [...configDraft.keywords] : [];
  keywordsDialogVisible.value = true;
}

function saveKeywordsEditor() {
  configDraft.keywords = (Array.isArray(keywordDraft.value) ? keywordDraft.value : [])
    .map((word) => String(word || "").trim())
    .filter(Boolean);
  keywordsDialogVisible.value = false;
  markChapterConfigDirty();
}

/** 按当前写作要点生成检索词；只回填检索词，不改要点本身。 */
async function suggestKeywordsFromSpec() {
  const tid = String(taskId.value || "").trim();
  if (!tid) {
    ElMessage.warning("请先生成任务目录");
    return;
  }
  const describes = htmlToPlain(String(configDraft.describes || "")).trim();
  if (!describes) {
    ElMessage.info("先填写写作要点，再生成检索词");
    return;
  }
  suggestingKeywords.value = true;
  try {
    const data = await request(
      `/api/writing/tasks/${encodeURIComponent(tid)}/outline/suggest-keywords`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          chapter_key: selectedKey.value || "",
          title: configDraft.title || "",
          describes,
        }),
      }
    );
    const list = Array.isArray(data?.keywords)
      ? data.keywords.map((item) => String(item || "").trim()).filter(Boolean)
      : [];
    if (!list.length) {
      ElMessage.warning("没有生成可用检索词，请检查写作要点或手动填写");
      return;
    }
    if (keywordsDialogVisible.value) {
      // 弹窗里生成只回填草稿：取消时不能把面板上的已存检索词换掉
      keywordDraft.value = [...list];
    } else {
      configDraft.keywords = list;
      markChapterConfigDirty();
    }
    ElMessage.success(`已生成 ${list.length} 个检索词`);
  } catch (error) {
    ElMessage.error(error?.message || "生成检索词失败");
  } finally {
    suggestingKeywords.value = false;
  }
}

function applyRepeatFieldsToConfigDraft(src = {}) {
  const next = pickRepeatFields(src);
  configDraft.repeatable = next.repeatable;
  configDraft.repeat_group = next.repeat_group;
  configDraft.title_pattern = next.title_pattern;
  configDraft.instance_hint = next.instance_hint;
  configDraft.instance_name = next.instance_name;
  configDraft.from_template_key = next.from_template_key;
  configDraft.materials_expand = next.materials_expand;
}

const composeOptions = COMPOSE_OPTIONS;

function onComposeChange(value) {
  if (hydratingConfig.value) return;
  configDraft.compose = normalizeCompose(value);
  configDraft.presence = presenceForCompose(configDraft.compose);
  configDraft.fixed_output = isFixedCompose(configDraft.compose);
  markChapterConfigDirty();
}

const props = defineProps({
  documents: { type: Array, default: () => [] },
  activeId: { type: String, default: "" },
  busy: { type: Boolean, default: false },
  /** 父级同步/关窗时的遮罩文案（仅小窗内，不盖整页） */
  busyLabel: { type: String, default: "" },
  /** 分析/写作进行中：禁止章节操作，并盖遮罩 */
  opsLocked: { type: Boolean, default: false },
  opsLockLabel: { type: String, default: "" },
  /** 写作流仍在跑：显示任务级「暂停写作」 */
  writingRunning: { type: Boolean, default: false },
  /** 已请求暂停（当前章可能还在收尾）：显示「暂停中…/继续写作」 */
  writingPaused: { type: Boolean, default: false },
  /** 父级发起关窗时为 true，小窗内显示关闭遮罩直至卸掉 */
  forceClosing: { type: Boolean, default: false },
  draftText: { type: String, default: "" },
  /** 学习计数等软刷新：可走缓存 */
  outlineReloadToken: { type: Number, default: 0 },
  /** 配置/分析/写作操作完成后父组件递增：强制 fresh 直读库 */
  outlineForceReloadToken: { type: Number, default: 0 },
  /** 文档窗本地已 PUT 落盘后递增：下一次拉目录对齐副本真值 */
  clientConfigRevision: { type: Number, default: 0 },
  /** 写完一章后父组件递增：强制重拉全文预览 */
  previewReloadToken: { type: Number, default: 0 },
  /** 父组件 DocWindowDriver 定位指令 */
  locate: {
    type: Object,
    default: () => ({
      token: 0,
      taskId: "",
      chapterKey: "",
      tab: "config",
      mainView: "",
      reason: "",
      elementId: "",
      associateKnowledge: false,
    }),
  },
  /** step | batch | all — 影响是否展示「确认本章」 */
  writingPace: { type: String, default: "step" },
  /** 无蓝本写作：禁止「依据样本学习」，改为生成写作要点 */
  isFreeform: { type: Boolean, default: false },
  /** 尚未入库：可「收录到蓝本库」 */
  canSaveAsBlueprint: { type: Boolean, default: false },
  /** 已是库蓝本的文档副本（w*）：可「同步到蓝本库」 */
  canSyncToBlueprintLibrary: { type: Boolean, default: false },
  /** 侧栏并排停靠：不遮挡会话，占满父容器 */
  docked: { type: Boolean, default: true },
  /** 开写前会话预建/预选的资料包 id（按当前蓝本解析后传入） */
  pendingMaterialsPackId: { type: String, default: "" },
  /** 会话卡片里上传/解析后回传的资料包：槽位状态以服务端为准，卡片与本窗共用一份 */
  materialsPackLive: { type: Object, default: null },
  materialsPackLiveToken: { type: Number, default: 0 },
  /** 当前会话 id：收入/暂不收录待办需要 */
  sessionId: { type: String, default: "" },
  /** 对话所选机器人：限定要素库/资料包范围 */
  robotId: { type: String, default: "" },
  /** 会话里待收入个人要素库的队列（runtime.element_library_pending） */
  elementLibraryPending: { type: Array, default: () => [] },
});

const emit = defineEmits([
  "close",
  "update:activeId",
  "focus-chapter",
  "config-saved",
  "elements-saved",
  "update:draftText",
  "write-action",
  "wizard-action",
  "sync-request",
  "project-folders-saved",
  "library-pending-changed",
  "rename-document",
  /** 开写前预建/换绑资料包：父级发 materials_pack_* 写入会话 pending */
  "materials-pack-pending",
  /** 本窗上传/解析/清除槽位后回传整包，会话卡片据此回显 */
  "materials-pack-updated",
  /** 首次落盘时按需建好写作副本（P97），父级据此刷新文档列表 */
  "document-copy-created",
  "document-state",
]);

const renameBusy = ref(false);

const robotId = computed(() => String(props.robotId || "").trim());

async function renameCurrentDocument() {
  const doc = activeDoc.value;
  if (!doc || maskVisible.value || props.busy || renameBusy.value) return;
  const prev = String(doc.title || "").trim();
  try {
    const { value } = await ElMessageBox.prompt(
      "文档打算叫什么？可写类型和题目，例如：述职报告｜2026年度个人述职",
      "修改文档名称",
      {
        confirmButtonText: "确定",
        cancelButtonText: "取消",
        inputValue: prev,
        inputPlaceholder: "文档名称",
      }
    );
    const title = String(value || "").trim();
    if (!title) {
      ElMessage.warning("请填写文档名称");
      return;
    }
    if (title === prev) return;
    renameBusy.value = true;
    // 改的是会话「文档名」；有写作 clone 优先带 writingTaskId，避免误改蓝本库条目
    const wid = String(doc.writingTaskId || "").trim();
    const kind = String(doc.kind || "").trim();
    const bid = String(doc.blueprintId || "").trim();
    const tid = String(doc.taskId || "").trim();
    emit("rename-document", {
      taskId: wid || (kind === "blueprint" ? "" : tid) || "",
      writingTaskId: wid,
      blueprintId: bid,
      title,
      previousTitle: prev,
      kind,
      docId: String(doc.id || "").trim(),
      renameDocumentOnly: true,
    });
  } catch {
    /* 取消 */
  } finally {
    renameBusy.value = false;
  }
}

function initialBox() {
  const w = Math.min(940, Math.max(700, window.innerWidth - 72));
  const h = Math.min(660, Math.max(480, window.innerHeight - 96));
  return {
    x: Math.max(12, window.innerWidth - w - 16),
    y: 36,
    w,
    h,
  };
}

const zoom = ref(1);
const box = ref(initialBox());
const selectedKey = ref("");
/** 左侧勾选：批量分析 / 写作（父子各自勾选，不级联） */
const chapterOutlineTreeRef = ref(null);
const outlineTreeScrollRef = ref(null);
const outlineTreeViewportHeight = ref(320);
const checkedKeys = ref([]);
const checkedKeySet = computed(() => new Set(checkedKeys.value));
const outlineTreeProps = {
  label: "title",
  children: "children",
  disabled: "checkDisabled",
};
const extraChapters = ref([]);
const outlineNodes = ref([]);
const elementNodes = ref([]);
// 懒加载：要素与每章写作要求都不在建窗时拉。elementsLoadedKey 记已拉到要素的文档，
// chapterConfigLoaded 记已取过 writing-config 的章（换文档整体清空）。
const elementsLoadedKey = ref("");
const elementsLoading = ref(false);
const elementCountHint = ref(0);
const chapterConfigLoaded = new Set();
const chapterConfigInflight = new Map();
const outlineConfirmedLocal = ref(false);
const outlineExtractPending = ref([]);
const outlineMergeVisible = ref(false);
const outlineMergeTargetKeys = ref([]);
const outlineMergeBusy = ref(false);

function outlinePendingRowId(row) {
  if (!row || typeof row !== "object") return "";
  const key = String(row.key || "").trim();
  if (key) return `k:${key}`;
  const seq = String(row.sequence || "").trim();
  const title = String(row.title || "").trim();
  return `s:${seq}|t:${title}`;
}

const outlineMergeTransferData = computed(() =>
  (outlineExtractPending.value || []).map((row) => {
    const id = outlinePendingRowId(row);
    const label =
      [String(row.sequence || "").trim(), String(row.title || "").trim()]
        .filter(Boolean)
        .join(" ") || id;
    return { key: id, title: label };
  })
);

function openOutlineMergeIfPending(rows) {
  const list = Array.isArray(rows) ? rows : [];
  if (!list.length || !/^w/i.test(String(outlineSourceTaskId() || ""))) return;
  outlineExtractPending.value = list;
  outlineMergeTargetKeys.value = list.map((r) => outlinePendingRowId(r)).filter(Boolean);
  outlineMergeVisible.value = true;
}

async function applyOutlineMerge() {
  const tid = String(outlineSourceTaskId() || "").trim();
  if (!tid) return;
  const keys = (outlineMergeTargetKeys.value || []).map(String).filter(Boolean);
  if (!keys.length) {
    ElMessage.warning("请至少选择一章合并");
    return;
  }
  outlineMergeBusy.value = true;
  try {
    await request(`/api/writing/tasks/${encodeURIComponent(tid)}/outline/merge-extracted`, {
      method: "POST",
      body: JSON.stringify({ accept_ids: keys }),
    });
    outlineExtractPending.value = [];
    outlineMergeVisible.value = false;
    outlineConfirmedLocal.value = false;
    ElMessage.success("已合并所选章节到当前文档副本");
    await loadFullOutline({ force: true });
  } catch (error) {
    ElMessage.error(error?.message || "合并失败");
  } finally {
    outlineMergeBusy.value = false;
  }
}

async function discardOutlineMergePending() {
  const tid = String(outlineSourceTaskId() || "").trim();
  if (!tid) {
    outlineExtractPending.value = [];
    outlineMergeVisible.value = false;
    return;
  }
  outlineMergeBusy.value = true;
  try {
    await request(
      `/api/writing/tasks/${encodeURIComponent(tid)}/outline/discard-extracted-pending`,
      { method: "POST" }
    );
    outlineExtractPending.value = [];
    outlineMergeVisible.value = false;
    ElMessage.info("已放弃本次新提取目录");
  } catch (error) {
    ElMessage.error(error?.message || "操作失败");
  } finally {
    outlineMergeBusy.value = false;
  }
}
const sampleReadyLocal = ref(false);
const sampleNameLocal = ref("");
const restudyDialogVisible = ref(false);
const restudyMethod = ref("auto");
const restudyPasteHtml = ref("");
const restudyPastePlain = computed(() => htmlToPlain(restudyPasteHtml.value || "").trim());
const restudyTarget = ref({ keys: [], sequences: [], label: "", key: "" });
const loading = ref(true); // 打开即遮罩，等首轮读数结束再关
const outlineFullyLoaded = ref(false);
const saving = ref(false);
const configRevision = ref(0);
const closing = ref(false);
const tabSwitching = ref(false);
const tabSwitchLabel = ref("正在切换视图…");
const saveHint = ref("");
const loadLabel = ref("正在打开文档窗口…");
/** 槽位解析进度：{ [slotNo]: {stage, percent, detail, indeterminate} } */
const materialParseJobs = ref({});
let tabSwitchTimer = 0;
const isClosing = computed(() => closing.value || Boolean(props.forceClosing));
/** 打开 / 关闭 / 读数 / 保存 / 写作分析锁：遮小窗本身。切 tab 不再遮罩（否则会连带重算 200+ 章树导致卡顿） */
const maskVisible = computed(
  () =>
    loading.value ||
    saving.value ||
    isClosing.value ||
    (Boolean(props.busy) && !props.opsLocked)
);
const maskTitle = computed(() => {
  if (isClosing.value) return "正在关闭文档窗口…";
  if (saving.value) {
    const hint = String(saveHint.value || "").trim();
    if (hint && !hint.includes("已")) return hint;
    return "正在保存…";
  }
  if (props.opsLocked) {
    const label = String(props.opsLockLabel || "").trim();
    if (/写作|书写/.test(label)) return label || "正在写作…";
    if (/分析|学习|要点|解析/.test(label)) return label || "正在分析…";
    return label || "请稍候…";
  }
  if (props.busy) {
    const label = String(props.busyLabel || "").trim();
    return label || "请稍候…";
  }
  return loadLabel.value || "正在加载…";
});
const maskHint = computed(() => {
  if (isClosing.value) return "正在同步本地修改，请稍候";
  if (saving.value) return "请稍候，保存完成前请勿切换章节";
  if (props.opsLocked) {
    const label = String(props.opsLockLabel || "").trim();
    if (/写作|书写/.test(label)) return "写作进行中，完成后可继续操作";
    if (/分析|学习|要点|解析/.test(label)) return "分析/要点进行中，请稍候";
    return "当前操作进行中，请稍候";
  }
  if (props.busy) return "请稍候";
  return "请稍候，读取完成前不可操作";
});
const maskLabel = computed(() => {
  if (isClosing.value) return "关闭中…";
  if (saving.value) return "保存中…";
  if (props.busy) return "处理中…";
  return "加载中…";
});
/** 加载/保存/分析中：禁用章节操作；切 tab 不计入，避免整树 checkDisabled 重算 */
const blockingLoad = computed(
  () =>
    loading.value ||
    saving.value ||
    isClosing.value ||
    Boolean(props.busy) ||
    Boolean(props.opsLocked)
);
/** 切顶栏/配置页签：加载保存中禁用；分析写作中仍可看拓扑/正文 */
const tabControlsDisabled = computed(
  () => loading.value || saving.value || isClosing.value || Boolean(props.busy)
);
/** 写作/保存/加载中禁止切文档；分析中允许切到另一份（分析在后台继续） */
const docSwitchBlocked = computed(() => {
  if (loading.value || saving.value || isClosing.value || Boolean(props.busy)) return true;
  if (props.opsLocked) {
    const label = String(props.opsLockLabel || "").trim();
    if (/写作|书写/.test(label)) return true;
    return false;
  }
  return false;
});
const docSwitchBlockReason = computed(() => {
  if (saving.value) return "正在保存配置，请稍后再切换文档";
  if (props.opsLocked) {
    const label = String(props.opsLockLabel || "").trim();
    if (/写作|书写/.test(label)) return "正在写作，请稍后再切换文档";
    if (/分析|学习|要点|解析/.test(label)) return "正在分析/解析，请稍后再切换文档";
    return label ? `${label}，请稍后再切换文档` : "当前文档操作进行中，请稍后再切换";
  }
  if (loading.value || props.busy) return "文档加载中，请稍后再切换";
  return "当前不可切换文档";
});
const refreshDisabled = computed(
  () =>
    isClosing.value ||
    saving.value ||
    Boolean(props.opsLocked) ||
    Boolean(props.busy) ||
    loading.value
);
const opsStatusLabel = computed(() => {
  const label = String(props.opsLockLabel || "").trim();
  if (label.includes("写作") || label.includes("书写")) return "写作…";
  if (label.includes("分析") || label.includes("学习")) {
    // 保留「正在分析 1/3 · 2.2 建设规模」这类细进度
    if (/\d+\s*\/\s*\d+/.test(label) || label.includes("·")) return label;
    return "分析中…";
  }
  return label || "处理中…";
});
const headerDocStatus = computed(() => {
  if (props.writingPaused) {
    // 暂停后进度卡可能还留着「正在写」，顶栏以任务真实暂停态为准
    return props.writingRunning ? "暂停中" : "已暂停";
  }
  const st = String(activeDoc.value?.status || "").trim();
  if (!st) return "";
  // 任务态 studying 会显示「分析中」，与操作锁文案叠在一起，像没学完
  if (/分析中/.test(st)) return "";
  return st;
});
const opsLockDetail = computed(() => {
  if (!props.opsLocked) return "";
  const label = String(props.opsLockLabel || "").trim();
  if (!label) return "";
  if (label.includes("分析") || label.includes("学习") || label.includes("写作")) return label;
  return "";
});
/** 当前正在分析的章节（文档窗定位 analyze 时写入） */
const analyzingKey = ref("");
const DETAIL_TAB_STORAGE_KEY = "rw:chapter-detail-tab";
function readRememberedDetailTab() {
  try {
    const raw = String(localStorage.getItem(DETAIL_TAB_STORAGE_KEY) || "").trim();
    if (raw === "content" || raw === "config") return raw;
  } catch {
    /* private mode */
  }
  return "";
}
function rememberDetailTab(tab) {
  const next = normalizeDetailTab(tab);
  try {
    localStorage.setItem(DETAIL_TAB_STORAGE_KEY, next);
  } catch {
    /* private mode */
  }
  return next;
}
const detailTab = ref(readRememberedDetailTab() || "config");
const mainView = ref("chapter");
/** 用户手动切过视图：写作期间不再把窗口抢回全文预览（P152 的延伸） */
const userViewPinned = ref(false);
/** 全文预览：按当前文档 writingTaskId/taskId 隔离缓存 */
const previewLoading = ref(false);
const previewError = ref("");
const previewHtml = ref("");
const previewWrittenCount = ref(0);
const previewChapterCount = ref(0);
const previewLoadedTid = ref("");
const previewCacheByTask = new Map();
/** 每份文档手里那版的 revision，供 `?since=` 增量请求比对（P170） */
const previewRevisionByTask = new Map();
const topologyFocus = ref(0);
/** 仅目录结构变化时递增；切 tab 不再整图 remount */
const topologyRenderKey = ref(0);
/** 首次进入拓扑后再挂载 VueFlow，之后用 v-show 保活 */
const topologyEverOpened = ref(false);
/**
 * 当前章表单草稿（要点/策略等未落盘编辑）。章节说明等展示可走 outline 真源 + configDescribesDisplay。
 * 脏判断见 isConfigDraftDirty：meta 草稿为空不算相对大纲「脏」，避免挡住 hydrate。
 */
const configDraft = reactive(emptyConfigDraft());
const isFixedComposeMode = computed(() => isFixedCompose(configDraft.compose));
const isSlotReferenceCompose = computed(() => usesSlotReference(configDraft.compose));
const referenceFieldLabel = computed(() => {
  if (isFixedComposeMode.value) return "固定正文";
  if (isSlotReferenceCompose.value) return "参考正文（版式参考）";
  return "参考正文";
});
const referenceFieldPlaceholder = computed(() => {
  if (isFixedComposeMode.value) return "本章将按原文直接输出，不改写。可从 Word 粘贴。";
  if (isSlotReferenceCompose.value) {
    return "章节配置信息之一：作为版式参考（结构/列名/层级），内容按资料写。可从 Word 粘贴。";
  }
  return "分析后保留的原文，供对照写法。可从 Word 粘贴。";
});

function composeOfChapter(key) {
  const id = String(key || "").trim();
  const node = (outlineNodes.value || []).find((item) => String(item?.key || "") === id) || {};
  const extras = { fixed_output: node.fixed_output, presence: node.presence };
  if (id && id === String(selectedKey.value || "").trim()) {
    return normalizeCompose(configDraft.compose || node.compose, {
      ...extras,
      presence: configDraft.presence || node.presence,
    });
  }
  return normalizeCompose(node.compose, extras);
}

const restudyComposeLabel = computed(() => {
  const keys = (restudyTarget.value?.keys || []).map((k) => String(k || "").trim()).filter(Boolean);
  if (!keys.length) {
    return composeLabel(configDraft.compose, { presence: configDraft.presence });
  }
  const labels = [...new Set(keys.map((k) => composeLabel(composeOfChapter(k))))];
  if (labels.length === 1) return labels[0];
  return `各章不同（${labels.join("；")}）`;
});
/** 按 taskId 缓存目录/要素，切回时先恢复本蓝本，禁止用其它蓝本填充 */
let drag = null;
let fetchToken = 0;
let outlineInflight = null;
let outlineInflightTid = "";
let outlineLoadTimer = 0;
/** 当前本地 outline 所属 taskId，切文档时用于落盘缓存与清空 */
let loadedOutlineTaskId = "";

/** activeId 已指定但列表尚未登记时返回 null，禁止回落 documents[0]（否则名是新文档、大纲仍是旧文档） */
const activeDoc = computed(() => {
  const id = String(props.activeId || "").trim();
  const docs = props.documents || [];
  if (id) {
    const hit = docs.find((item) => item.id === id);
    return hit || null;
  }
  return docs[0] || null;
});
const taskId = computed(() =>
  String(activeDoc.value?.taskId || activeDoc.value?.blueprintId || "").trim()
);
/**
 * 首次落盘时才建的写作副本（P97）：选蓝本不再凭空造空文档。
 * 切换文档即清空，避免把上一份文档的副本 id 用到新文档上。
 */
const ensuredWritingTaskId = ref("");
watch(
  () => String(props.activeId || ""),
  () => {
    ensuredWritingTaskId.value = "";
  }
);
function currentWritingTaskId(doc = activeDoc.value) {
  return String(doc?.writingTaskId || "").trim() || ensuredWritingTaskId.value;
}
/** 同一蓝本已有的写作副本：别的文档条目已绑着 w* 时，本条目不该再建一份 */
function writingCopyForBlueprint(blueprintId, exceptId = "") {
  const bid = String(blueprintId || "").trim();
  if (!bid) return "";
  for (const item of props.documents || []) {
    if (!item || String(item.id || "") === String(exceptId || "")) continue;
    if (String(item.blueprintId || "").trim() !== bid) continue;
    const wid = String(item.writingTaskId || "").trim();
    if (/^w/i.test(wid)) return wid;
  }
  return "";
}
/** 保存前确保本文件有 w* 副本：文档窗对蓝本直接写会污染库蓝本 */
async function ensureWritingCopy() {
  const doc = activeDoc.value;
  const existing = currentWritingTaskId(doc);
  if (existing) return existing;
  const docTid = String(doc?.taskId || doc?.blueprintId || "").trim();
  const sid = String(props.sessionId || "").trim();
  // 只有「文档挂在库蓝本上」才需要副本；无蓝本写作文档本身就是 w*
  const bpId = String(doc?.blueprintId || "").trim() || (/^bp/i.test(docTid) ? docTid : "");
  if (!docTid || !sid || !bpId) return "";
  // 同一蓝本的蓝本槽位已有副本（另一条条目绑着）：复用它，别再建第二份（P99）；
  // doc: 隔离槽是另一份文档，必须各自建副本，不在此复用
  const docKey = String(doc?.id || "").trim();
  if (docKey === `bp:${bpId}`) {
    const sibling = writingCopyForBlueprint(bpId, doc?.id);
    if (sibling) {
      ensuredWritingTaskId.value = sibling;
      return sibling;
    }
  }
  try {
    const data = await request(
      `/api/writing/chat/sessions/${encodeURIComponent(sid)}/document-copy`,
      {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          blueprint_id: bpId,
          // 标题交给后端清洗：「未命名文档」这类展示兜底名不能当新副本的标题
          title: String(doc?.title || "").trim(),
          registry_key: String(doc?.id || "").trim(),
        }),
      }
    );
    const wid = String(data?.writing_task_id || "").trim();
    if (wid) {
      ensuredWritingTaskId.value = wid;
      emit("document-copy-created", {
        taskId: docTid,
        writingTaskId: wid,
        focusDocumentKey: String(data?.focus_document_key || "").trim(),
      });
    }
    return wid;
  } catch (error) {
    saveHint.value = error?.message || "创建写作副本失败";
    return "";
  }
}
/** 保存配置/要素前的闸门：拿不到副本且本文档挂的是库蓝本时禁止落盘（会写脏蓝本库） */
async function ensurePersistTargetReady() {
  const wid = await ensureWritingCopy();
  if (wid) return true;
  const bp = String(activeDoc.value?.blueprintId || "").trim();
  return !bp;
}
/** 写作 clone 优先；无则回落蓝本/任务 id（后端 draft-preview 会对蓝本再解析 clone） */
function resolveWritingTaskId(doc = activeDoc.value) {
  return String(
    doc?.writingTaskId || doc?.taskId || doc?.blueprintId || ""
  ).trim();
}
/**
 * 目录/配置真源：有文档副本（w*）只读写副本；库 bp* 仅作选用源，改动靠「同步到蓝本库」。
 */
function outlineSourceTaskId(doc = activeDoc.value) {
  const wid = currentWritingTaskId(doc);
  if (wid) return wid;
  return String(doc?.taskId || doc?.blueprintId || "").trim();
}

function sessionWritingTaskId(doc = activeDoc.value) {
  const wid = currentWritingTaskId(doc);
  if (wid) return wid;
  const tid = String(doc?.taskId || doc?.blueprintId || "").trim();
  return /^w/i.test(tid) ? tid : "";
}

function requestDocOutline(taskId, { fresh = true } = {}) {
  return request(
    docOutlineUrl(taskId, {
      fresh: fresh !== false,
      writingTaskId: sessionWritingTaskId(),
    })
  );
}
/**
 * 要素/章节配置落盘目标：有写作 clone 时只写 clone，禁止双写库蓝本（否则刷新又从 bp* 盖回）。
 */
function configPersistTaskIds() {
  const tid = outlineSourceTaskId();
  return tid ? [tid] : [];
}

/** 写作副本：要点/关联读写信 w* 单路径（落库 + writing-config） */
function writingPointItemsSinglePath() {
  const wid = sessionWritingTaskId();
  if (wid) return true;
  return /^w/i.test(outlineSourceTaskId());
}

function persistWritingTaskId() {
  const wid = sessionWritingTaskId();
  if (wid) return wid;
  const tid = outlineSourceTaskId();
  return /^w/i.test(tid) ? tid : "";
}

function rememberConfigRevision(raw) {
  const n = Number(raw);
  if (Number.isFinite(n) && n >= 0) configRevision.value = n;
}

/** 预览/正文真值优先写作 clone，避免蓝本目录与另一份文档串稿 */
const previewTaskId = computed(() => resolveWritingTaskId(activeDoc.value));
const previewMetaLabel = computed(() => {
  const title = String(activeDoc.value?.title || "").trim() || "当前文档";
  if (previewLoading.value && !previewHtml.value) return `${title} · 加载中`;
  if (previewWrittenCount.value > 0) {
    return `${title} · 已写 ${previewWrittenCount.value}/${previewChapterCount.value || "—"} 章`;
  }
  return `${title} · 暂无正文`;
});
const isWritingDoc = computed(() => {
  const kind = String(activeDoc.value?.kind || "");
  return kind === "writing" || kind === "outline";
});
/** 无蓝本·依据样本支线（文档项带 wizardMode / 步骤条，但未入库） */
const isFreeformSampleDoc = computed(() => {
  const mode = String(activeDoc.value?.wizardMode || "").trim();
  if (mode === "freeform_sample" || mode === "create") return true;
  if (props.isFreeform && String(activeDoc.value?.wizardStep || "").trim()) return true;
  return false;
});
/** 库蓝本 / 选用副本：走依据样本学习；无蓝本·依据样本也有同款步骤条，但不算库蓝本 */
const isBlueprintDoc = computed(() => {
  if (isFreeformSampleDoc.value) return false;
  if (props.isFreeform) return false;
  const kind = String(activeDoc.value?.kind || "");
  if (kind === "outline" || kind === "writing") return false;
  return kind === "blueprint";
});
/** 纯无蓝本自动大纲（生成写作要点）；依据样本支线不算这里 */
const isFreeformDoc = computed(() => {
  if (isFreeformSampleDoc.value) return false;
  return props.isFreeform || String(activeDoc.value?.kind || "") === "outline";
});
/** 库蓝本或无蓝本·依据样本：共用「确认目录 / 依据样本分析」操作 */
const isSampleStudyDoc = computed(() => isBlueprintDoc.value || isFreeformSampleDoc.value);
const hasSample = computed(() => Boolean(sampleReadyLocal.value));
const boundRestudyMethod = computed(() => (hasSample.value ? "sample" : "auto"));

/** 蓝本进度步进：只读当前文档的 wizardStep，不串其它报告 */
const WIZARD_STEPPER = [
  { id: "meta", label: "填写名称", match: ["meta"] },
  { id: "upload", label: "上传样板", match: ["upload", "upload_done"] },
  { id: "outline", label: "提取目录", match: ["outline", "outline_done"] },
  { id: "outline_confirm", label: "确认目录", match: ["outline_confirm"] },
  { id: "study", label: "学习分析", match: ["study", "study_done", "done"] },
];
const WIZARD_STEPPER_ORDER = [
  "meta",
  "upload",
  "upload_done",
  "outline",
  "outline_done",
  "outline_confirm",
  "study",
  "study_done",
  "done",
];

function wizardStepRank(step) {
  const s = String(step || "").trim();
  const i = WIZARD_STEPPER_ORDER.indexOf(s);
  return i >= 0 ? i : -1;
}

const wizardStepperSteps = computed(() => {
  // 库蓝本创建/选用，或无蓝本·依据样本：都展示上传→提取→确认→分析步骤条
  if (!isBlueprintDoc.value && !isFreeformSampleDoc.value) return [];
  const cur = String(activeDoc.value?.wizardStep || "").trim();
  if (!cur) return [];
  const curRank = wizardStepRank(cur);
  const studyComplete =
    String(activeDoc.value?.study_mode || "").trim() === "complete" ||
    cur === "done" ||
    cur === "study_done";
  return WIZARD_STEPPER.map((row) => {
    const ranks = row.match.map(wizardStepRank).filter((n) => n >= 0);
    const rowRank = ranks.length ? Math.min(...ranks) : -1;
    if (row.id === "study" && studyComplete) {
      return { id: row.id, label: row.label, current: false, done: true };
    }
    const current = row.match.includes(cur);
    const done = !current && curRank > rowRank && rowRank >= 0;
    return { id: row.id, label: row.label, current, done };
  });
});
/** 任务真值 + 向导已到学习分析时对齐，避免小窗还卡在「待确认」 */
const outlineConfirmed = computed(() => {
  if (outlineConfirmedLocal.value) return true;
  if (activeDoc.value?.outlineConfirmed) return true;
  const step = String(activeDoc.value?.wizardStep || "");
  return step === "study" || step === "study_done" || step === "done";
});
const topologyOutline = computed(() => {
  // 全量 outlineNodes 未到时，先用文档预览章节（向导卡 / live）画拓扑，避免「同步中」空窗卡住
  if (outlineNodes.value.length) {
    return { chapters: omitDocWindowPlaceholderChapters(outlineNodes.value) };
  }
  if (displayChapters.value.length) {
    return { chapters: displayChapters.value };
  }
  return null;
});

function unionElementIds(...candidates) {
  const out = [];
  const seen = new Set();
  for (const raw of candidates) {
    if (!Array.isArray(raw)) continue;
    for (const id of raw) {
      const s = String(id || "").trim();
      if (!s || seen.has(s)) continue;
      seen.add(s);
      out.push(s);
    }
  }
  return out;
}

/** 关联 id：优先非空列表。文档/进度卡常带空 []，不能用 || 盖住大纲刚写入的关联 */
function pickElementIds(...candidates) {
  let fallback = null;
  for (const raw of candidates) {
    if (!Array.isArray(raw)) continue;
    const ids = raw.map((id) => String(id || "").trim()).filter(Boolean);
    if (fallback === null) fallback = ids;
    if (ids.length) return ids;
  }
  return fallback ? [...fallback] : [];
}

/** 要素关联：乐观态暂存；落盘成功或 GET 对齐后必须清空，勿长期当第二真源 */
const pendingChapterElementIds = new Map();
const pendingPointItemBindings = new Map();
/** 触发章级标签 / 要点徽章重算（Map 本身非响应式） */
const bindingRevision = ref(0);
/** 重分析已清空要素关联的章：合并大纲时勿把旧 element_ids / 要点关联加回来 */
const studyClearedElementKeys = new Set();

function bumpBindingRevision() {
  bindingRevision.value += 1;
}

function rememberPendingElementIds(chapterKey, ids, { replace = true } = {}) {
  const key = String(chapterKey || "").trim();
  if (!key) return;
  const list = unionElementIds(ids);
  // replace 时空数组表示「显式清空章级」，必须保留 key，否则开写/保存会漏发 clear
  if (replace) {
    pendingChapterElementIds.set(key, list);
    bumpBindingRevision();
    return;
  }
  if (!list.length) return;
  const merged = unionElementIds(pendingChapterElementIds.get(key), list);
  pendingChapterElementIds.set(key, merged);
  bumpBindingRevision();
}

/** 本章要素关联是否相对大纲有未落盘改动（仅关联，不含说明/标题） */
function isChapterBindingDirty(chapterKey, draftItems = null) {
  const key = String(chapterKey || selectedKey.value || "").trim();
  if (!key) return false;
  if (chapterBindingInFlight(key)) return true;
  if (pendingChapterElementIds.has(key)) return true;
  if (pendingPointItemBindings.get(key)?.size) return true;
  const node = outlineNodes.value.find((ch) => String(ch?.key || "") === key) || {};
  const items =
    draftItems ||
    (configDraft.structure_only ? [] : draftPointItemsForSave().map((row) => ({ ...row })));
  const nodeItems = pointItemsFromChapter(node, node, node?.config);
  const draftCh = unionElementIds(
    selectedElementIds.value,
    pendingChapterElementIds.has(key) ? pendingChapterElementIds.get(key) : null,
    node?.element_ids,
    node?.config?.element_ids
  );
  const nodeCh = unionElementIds(node?.element_ids, node?.config?.element_ids);
  if (draftCh.join("\0") !== nodeCh.join("\0")) return true;
  const draftBind = items
    .map((row) => `${String(row?.id || "").trim()}\t${String(row?.element_id || "").trim()}`)
    .join("\n");
  const nodeBind = nodeItems
    .map((row) => `${String(row?.id || "").trim()}\t${String(row?.element_id || "").trim()}`)
    .join("\n");
  return draftBind !== nodeBind;
}

function rememberPendingPointItemBindings(chapterKey, pointItems) {
  const key = String(chapterKey || "").trim();
  if (!key) return;
  if (!Array.isArray(pointItems) || !pointItems.length) {
    pendingPointItemBindings.delete(key);
    bumpBindingRevision();
    return;
  }
  // 整表替换（含空关联）：取消/换绑不得把旧 element_id 留在 pending 里再填回
  pendingPointItemBindings.set(key, collectPointItemBindings(pointItems));
  bumpBindingRevision();
}

function hydrateConfigDraftFromWritingConfig(cfg) {
  if (!cfg || typeof cfg !== "object") return;
  const items = (Array.isArray(cfg?.point_items) ? cfg.point_items : []).map((row) => ({
    ...row,
  }));
  const keywords = Array.isArray(cfg?.keywords)
    ? cfg.keywords.map((s) => String(s || "").trim()).filter(Boolean)
    : [];
  const materials_expand = Boolean(cfg?.materials_expand);
  const structure_only = Boolean(materials_expand ? true : cfg?.structure_only);
  applyRepeatFieldsToConfigDraft(cfg);
  configDraft.keywords = [...keywords];
  configDraft.describes = String(cfg?.describes ?? "");
  configSpecBaseline.value = configDraft.describes;
  // 撤销只对同一章的本次润色有效：切章/重新回读后不得把别章内容还原回来
  specPolishUndo.value = "";
  configDraft.reference_text = String(cfg?.reference_text ?? "");
  configDraft.materials_expand = materials_expand;
  configDraft.structure_only = structure_only;
  if (items.length || structure_only) {
    // 保留「用户主动取消关联」的标记：服务端数据可能还没反映本次取消，
    // 直接整表替换会让标记丢失，下次保存又把旧值补回来。
    const unlinked = new Set(
      configDraft.point_items
        .filter((row) => row && row._element_unlinked === true)
        .map((row) => String(row?.id || "").trim())
        .filter(Boolean)
    );
    const merged = items.map((row) => {
      const rid = String(row?.id || "").trim();
      if (!rid || !unlinked.has(rid)) return { ...row };
      const next = { ...row };
      delete next.element_id;
      delete next.element_name;
      next._element_unlinked = true;
      return next;
    });
    configDraft.point_items.splice(
      0,
      configDraft.point_items.length,
      ...merged
    );
  }
  const chIds = mergeChapterElementIds(cfg?.element_ids, { replace: true });
  selectedElementIds.value = [...chIds];
  hydrateConfigDraft({ force: true });
}

/**
 * 保存后读库：单章 writing-config · 多章 writing-point-items · 全包 doc-outline。
 */
async function reloadFromServerAfterPersist(chapterKeys, opts = {}) {
  const docTid = String(opts.taskId || configPersistTaskIds()[0] || "").trim();
  if (!docTid) return null;
  const requireSelected = Boolean(opts.requireSelected);
  const syncSession = opts.syncSession !== false;
  const quiet = Boolean(opts.quiet);
  const hydrateDraft = opts.hydrateDraft !== false;
  const keysArg =
    chapterKeys === "all" || chapterKeys == null
      ? "all"
      : (Array.isArray(chapterKeys) ? chapterKeys : [chapterKeys])
        .map((k) => String(k || "").trim())
        .filter(Boolean);
  try {
    const pack = await refreshPersistedChaptersFromServer(request, docTid, keysArg, {
      totalChapters: outlineNodes.value.length,
    });
    if (pack.scope === "full") {
      await loadFullOutline({ force: true });
      return pack;
    }
    rememberConfigRevision(pack.revision);
    const applyOne = (key, payload) => {
      outlineNodes.value = outlineNodes.value.map((ch) =>
        String(ch?.key || "") === key
          ? applyPersistedWritingConfigToChapterNode(ch, payload)
          : ch
      );
      extraChapters.value = extraChapters.value.map((ch) =>
        String(ch?.key || "") === key
          ? applyPersistedWritingConfigToChapterNode(ch, payload)
          : ch
      );
      pendingChapterElementIds.delete(key);
      pendingPointItemBindings.delete(key);
      endChapterBindingFlight(key);
      syncExtraChapterRowFromOutline(key);
    };
    const emitSaved = (key, snap) => {
      if (!snap || !syncSession) return;
      emit("config-saved", {
        taskId: docTid,
        chapterKey: key,
        chapter: snap,
        elementNodes: elementNodes.value,
        syncSession: true,
        alreadyPersisted: true,
        quiet,
        fromWritingConfig: true,
      });
    };
    if (pack.scope === "single") {
      const key = pack.chapterKey;
      if (requireSelected && String(selectedKey.value || "").trim() !== key) {
        return null;
      }
      applyOne(key, pack.cfg);
      const snap = chapterSnapshotFromWritingConfig(pack.cfg);
      if (hydrateDraft && String(selectedKey.value || "").trim() === key) {
        hydrateConfigDraftFromWritingConfig(pack.cfg);
      }
      emitSaved(key, snap);
      return pack.cfg;
    }
    for (const [key, snap] of pack.byKey.entries()) {
      applyOne(key, snap);
      if (hydrateDraft && String(selectedKey.value || "").trim() === key && pack.scope === "multi") {
        hydrateConfigDraftFromWritingConfig({
          ...snap,
          chapter_key: key,
          revision: pack.revision,
        });
      }
      emitSaved(key, snap);
    }
    return pack;
  } catch {
    return null;
  }
}

/** 直读落库章节配置，刷新写作准备表格（不经过 doc-outline 合并） */
async function syncConfigDraftFromServer(tid, chapterKey, { syncSession = true } = {}) {
  const key = String(chapterKey || "").trim();
  const docTid = String(tid || "").trim();
  if (!key || !docTid) return null;
  return reloadFromServerAfterPersist([key], {
    taskId: docTid,
    syncSession,
    quiet: true,
    hydrateDraft: true,
    requireSelected: true,
  });
}

function patchChapterBindingsFromServer(chapterKey, serverChapter) {
  const key = String(chapterKey || "").trim();
  if (!key || !serverChapter || typeof serverChapter !== "object") return;
  const items = (
    Array.isArray(serverChapter.point_items) && serverChapter.point_items.length
      ? serverChapter.point_items
      : Array.isArray(serverChapter.config?.point_items)
        ? serverChapter.config.point_items
        : []
  ).map((row) => ({ ...row }));
  // 章级以服务端 element_ids 为准；勿按要点行剔除（章/要点可并存）
  const ids = unionElementIds(
    serverChapter.element_ids,
    serverChapter.config?.element_ids
  );
  const pts = pickRicherList(serverChapter.points, serverChapter.config?.points);
  const applyOne = (ch) => {
    if (String(ch?.key || "") !== key) return ch;
    const cfg = ch.config && typeof ch.config === "object" ? ch.config : {};
    const nextCfg =
      serverChapter.config && typeof serverChapter.config === "object"
        ? serverChapter.config
        : {};
    // 关联落盘回包只更新绑定字段。禁止 ...serverChapter 整章覆盖：
    // 关联 PATCH 往往不带 materials_expand/关键词/说明，回包 false/空会把占位章配置冲掉，再 hydrate 就像「关联完自动刷新丢配置」。
    const localMx = Boolean(
      ch?.materials_expand || cfg?.materials_expand || configDraft.materials_expand
    );
    const snapMx = Boolean(
      serverChapter.materials_expand ?? nextCfg.materials_expand
    );
    const materials_expand = localMx || snapMx;
    const keywords = pickRicherList(
      pickRicherList(ch?.keywords, cfg?.keywords),
      pickRicherList(
        Array.isArray(configDraft.keywords) ? configDraft.keywords : null,
        pickRicherList(serverChapter.keywords, nextCfg.keywords)
      )
    );
    const localDesc = String(
      ch?.describes ?? cfg?.describes ?? configDraft.describes ?? ""
    ).trim();
    const serverDesc = String(
      serverChapter.describes ?? nextCfg.describes ?? ""
    ).trim();
    const describes = materials_expand
      ? localDesc || serverDesc
      : pickRicherText(localDesc || ch?.describes, serverDesc || serverChapter.describes);
    const structure_only = materials_expand
      ? true
      : Boolean(
        ch?.structure_only ?? cfg?.structure_only ?? serverChapter.structure_only
      );
    const serverDeclaresChapterIds =
      Object.prototype.hasOwnProperty.call(serverChapter, "element_ids") ||
      Object.prototype.hasOwnProperty.call(nextCfg, "element_ids");
    // 服务端显式带回 element_ids（含 []）以落盘为准；仅缺失字段时才回落本地
    const mergedIds = serverDeclaresChapterIds
      ? [...ids]
      : ids.length
        ? ids
        : unionElementIds(
          ch?.element_ids,
          cfg?.element_ids,
          String(selectedKey.value || "") === key ? selectedElementIds.value : null
        );
    return {
      ...ch,
      element_ids: [...mergedIds],
      points: pts.length ? pts : ch.points,
      point_items: items.map((row) => ({ ...row })),
      keywords: [...keywords],
      describes,
      materials_expand,
      structure_only,
      config: {
        ...cfg,
        element_ids: [...mergedIds],
        points: pts.length ? pts : cfg.points,
        point_items: items.map((row) => ({ ...row })),
        keywords: [...keywords],
        describes,
        materials_expand,
        structure_only,
      },
    };
  };
  outlineNodes.value = outlineNodes.value.map(applyOne);
  extraChapters.value = extraChapters.value.map(applyOne);
  // 只同步关联芯片，勿 force hydrate 冲掉正在编辑的占位章草稿
  if (String(selectedKey.value || "") === key) {
    bumpBindingRevision();
    if (configDraft.materials_expand) configDraft.structure_only = true;
  }
}

/** 关联/配置落盘后：以本次 PATCH/服务端本章覆盖本地并结束飞行，不再额外 GET 冲真值 */
function commitChapterBindingsFromServer(chapterKey, serverChapter) {
  const key = String(chapterKey || "").trim();
  if (!key) return;
  // 先清 pending/flight，再覆盖，避免 hydrate 把旧草稿叠回刚落盘的真值
  pendingChapterElementIds.delete(key);
  pendingPointItemBindings.delete(key);
  endChapterBindingFlight(key);
  if (serverChapter) patchChapterBindingsFromServer(key, serverChapter);
  bumpBindingRevision();
}

async function refreshChapterBindingsFromServer(tid, chapterKey) {
  const key = String(chapterKey || "").trim();
  const docTid = String(tid || "").trim();
  if (!docTid || !key) return;
  const persistTid = persistWritingTaskId() || docTid;
  try {
    if (writingPointItemsSinglePath() && /^w/i.test(persistTid)) {
      const cfg = await request(
        `/api/writing/tasks/${encodeURIComponent(persistTid)}/chapters/${encodeURIComponent(key)}/writing-config`
      );
      const snap = chapterSnapshotFromWritingConfig(cfg);
      if (snap) commitChapterBindingsFromServer(key, snap);
      else {
        pendingChapterElementIds.delete(key);
        pendingPointItemBindings.delete(key);
        endChapterBindingFlight(key);
      }
      return;
    }
    const wid = String(activeDoc.value?.writingTaskId || "").trim();
    const data = await request(docOutlineUrl(docTid, { fresh: true, writingTaskId: wid }));
    const hit = (data?.chapters || []).find((c) => String(c?.key || "") === key);
    if (hit) commitChapterBindingsFromServer(key, hit);
    else {
      pendingChapterElementIds.delete(key);
      pendingPointItemBindings.delete(key);
      endChapterBindingFlight(key);
    }
  } catch {
    endChapterBindingFlight(key);
  }
}

function markStudyClearedElementBindings(chapterKey) {
  const key = String(chapterKey || "").trim();
  if (!key) return;
  studyClearedElementKeys.add(key);
  pendingChapterElementIds.delete(key);
  pendingPointItemBindings.delete(key);
  bumpBindingRevision();
}

function clearChapterElementBindingsLocal(chapterKey) {
  const key = String(chapterKey || "").trim();
  if (!key) return;
  markStudyClearedElementBindings(key);
  const stripOne = (ch) => {
    if (String(ch?.key || "") !== key) return ch;
    const prevItems = Array.isArray(ch.point_items)
      ? ch.point_items
      : Array.isArray(ch?.config?.point_items)
        ? ch.config.point_items
        : [];
    const nextItems = (prevItems || []).map((row, i) => {
      const norm = normalizePointItemRow(row, i);
      if (!norm) return null;
      const next = { ...norm };
      delete next.element_id;
      delete next.element_name;
      const text = String(next.text || "");
      const slot = String(next.slot || "").trim() || parseSlotFromText(text);
      if (slot) next.slot = slot;
      delete next.needs_supplement;
      return next;
    }).filter(Boolean);
    const cfg = ch.config && typeof ch.config === "object" ? ch.config : {};
    return {
      ...ch,
      element_ids: [],
      point_items: nextItems,
      config: {
        ...cfg,
        element_ids: [],
        point_items: nextItems,
      },
    };
  };
  outlineNodes.value = (outlineNodes.value || []).map(stripOne);
  extraChapters.value = (extraChapters.value || []).map(stripOne);
  if (String(selectedKey.value || "") === key) {
    const rows = (configDraft.point_items || []).map((row, i) => {
      const norm = normalizePointItemRow(row, i);
      if (!norm) return null;
      const next = { ...norm };
      delete next.element_id;
      delete next.element_name;
      const text = String(next.text || "");
      const slot = String(next.slot || "").trim() || parseSlotFromText(text);
      if (slot) next.slot = slot;
      delete next.needs_supplement;
      return next;
    }).filter(Boolean);
    configDraft.point_items.splice(0, configDraft.point_items.length, ...rows);
  }
}

function pickRicherList(nextVal, prevVal) {
  const next = Array.isArray(nextVal) ? nextVal : null;
  const prev = Array.isArray(prevVal) ? prevVal : null;
  if (next?.length) return [...next];
  if (prev?.length) return [...prev];
  if (next) return [...next];
  if (prev) return [...prev];
  return [];
}

function richTextPlainLength(value) {
  const raw = String(value ?? "");
  if (!raw.trim()) return 0;
  const plain = raw.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
  return plain.length;
}

function richTextNonempty(value) {
  return richTextPlainLength(value) > 0;
}

function pickRicherText(nextVal, prevVal) {
  const next = String(nextVal ?? "");
  const prev = String(prevVal ?? "");
  const nextLen = richTextPlainLength(next);
  const prevLen = richTextPlainLength(prev);
  if (nextLen && prevLen) return nextLen >= prevLen ? next : prev;
  if (nextLen) return next;
  if (prevLen) return prev;
  return "";
}

/** 从多个来源取最长的非空文本（目录节点 / config / 进度卡） */
function pickRicherTextMany(...values) {
  let best = "";
  let bestLen = 0;
  for (const raw of values) {
    const s = String(raw ?? "");
    const len = richTextPlainLength(s) || s.trim().length;
    if (len > bestLen) {
      bestLen = len;
      best = s;
    }
  }
  return best;
}

function chapterMetaFromSources(field, { node = null, ch = null, cfg = null } = {}) {
  const n = node || {};
  const c = ch || {};
  const g = cfg && typeof cfg === "object" ? cfg : {};
  const nc = n.config && typeof n.config === "object" ? n.config : {};
  const cc = c.config && typeof c.config === "object" ? c.config : {};
  // 占位章说明/关键词：以大纲节点为准，禁止 pick 最长把旧「写作风格」长文盖回刚保存的短说明
  const isMx = Boolean(
    n.materials_expand ?? nc.materials_expand ?? c.materials_expand ?? cc.materials_expand
  );
  if (isMx && (field === "describes" || field === "reference_text")) {
    for (const raw of [n[field], nc[field], c[field], cc[field], g[field]]) {
      const s = String(raw ?? "").trim();
      if (s) return String(raw ?? "");
    }
    return "";
  }
  return pickRicherTextMany(n[field], nc[field], c[field], cc[field], g[field]);
}

/** 串章简述（如接地残留）检测：有新要点时不得被更长旧文盖回 */
function looksLikeStaleTopicDescribe(text) {
  const t = String(text || "");
  return /接地装置|水平接地体|垂直接地极|接地电阻|接触电势|室内接地/.test(t);
}

function pickStudyDescribes(nextVal, prevVal, nextPoints) {
  const next = String(nextVal ?? "").trim();
  const prev = String(prevVal ?? "").trim();
  const hasPoints = Array.isArray(nextPoints) && nextPoints.some((p) => String(p || "").trim());
  // 本轮已有要点：简述以服务端为准（允许短文覆盖长串章）；空串则清掉旧串章
  if (hasPoints) {
    if (next) return next;
    if (looksLikeStaleTopicDescribe(prev) && !looksLikeStaleTopicDescribe(nextPoints.join("\n"))) {
      return "";
    }
    return prev || "";
  }
  return next || prev || "";
}

function mergeOutlinePreserveElementIds(
  prevList,
  nextList,
  {
    keepMissing = false,
    preferOutlineCompose = false,
    preserveChapterMeta = false,
    trustServerContent = false,
  } = {}
) {
  const prevByKey = new Map(
    (prevList || []).map((ch) => [String(ch?.key || "").trim(), ch]).filter(([k]) => k)
  );
  const writtenStatuses = new Set(["confirmed", "awaiting_confirm", "needs_human"]);
  const mergeOne = (ch) => {
    const key = String(ch?.key || "").trim();
    const prev = prevByKey.get(key);
    const bindingFlight = chapterBindingInFlight(key);
    const pending = pendingChapterElementIds.has(key)
      ? pendingChapterElementIds.get(key)
      : null;
    const pendingChapterExplicit = pendingChapterElementIds.has(key);
    const studyCleared = studyClearedElementKeys.has(key);
    const pendingPt = pendingPointItemBindings.get(key) || null;
    // 重分析已清空关联：勿用本地旧 element_ids 盖回（章级分存，不含要点行 id）
    // pending 显式存在（含 []）为完整章级列表，勿与 incoming 并集
    // 服务端**显式**带了 element_ids（含空数组）= 落库真值：取消关联必须生效，
    // 不能再与本地旧值 union（否则「取消保存后又出现」）。
    // 只有字段完全缺失（读路径漏带）时，才按旧值补回。
    const incomingDeclaresChapterIds =
      Object.prototype.hasOwnProperty.call(ch || {}, "element_ids") ||
      Object.prototype.hasOwnProperty.call(ch?.config || {}, "element_ids");
    const ids = pendingChapterExplicit
      ? mergeChapterElementIds(pending, { replace: true })
      : studyCleared
        ? mergeChapterElementIds(pending, ch?.element_ids, ch?.config?.element_ids)
        : bindingFlight
          ? mergeChapterElementIds(
            pending,
            ch?.element_ids,
            ch?.config?.element_ids
          )
          : incomingDeclaresChapterIds
            ? mergeChapterElementIds(ch?.element_ids, ch?.config?.element_ids, {
              replace: true,
            })
            : mergeChapterElementIds(
              ch?.element_ids,
              ch?.config?.element_ids,
              prev?.element_ids,
              prev?.config?.element_ids
            );
    if (studyCleared && ids.length) studyClearedElementKeys.delete(key);
    const nextStatus = String(ch?.status || "").trim();
    const prevStatus = String(prev?.status || "").trim();
    const prevWritten =
      Boolean(prev?.has_draft) ||
      Boolean(prev?.draft_text) ||
      Boolean(prev?.draft_preview) ||
      writtenStatuses.has(prevStatus);
    const nextWritten =
      Boolean(ch?.has_draft) ||
      Boolean(ch?.draft_text) ||
      Boolean(ch?.draft_preview) ||
      writtenStatuses.has(nextStatus);
    // 软刷新偶发丢写作态时，保留本地已写作标记，避免目录又变回「已分析」
    const keepWritten = prevWritten && !nextWritten;
    // 进度卡/文档预览常把要点放在 config.points，顶层可能是空数组：取最「满」的一份
    const nextPts = pickRicherList(ch?.points, ch?.config?.points);
    const prevPts = pickRicherList(prev?.points, prev?.config?.points);
    const prevEpoch = Number(prev?._studyEpoch || prev?.config?._studyEpoch || 0);
    const nextEpoch = Number(ch?._studyEpoch || ch?.config?._studyEpoch || 0);
    const editingLocalChapter =
      String(selectedKey.value || "").trim() === key &&
      (isConfigDraftDirty() || bindingFlight);
    const keepLocalStudy =
      !trustServerContent &&
      !editingLocalChapter &&
      prevEpoch > 0 &&
      prevEpoch >= nextEpoch &&
      Date.now() - prevEpoch < 180000 &&
      prevPts.length &&
      !nextPts.length;
    const useServerConfig = trustServerContent && !editingLocalChapter;
    // 刚合入的分析要点：目录刷新带回来的旧蓝本行不得盖掉
    const points = useServerConfig
      ? nextPts
      : keepLocalStudy
        ? prevPts
        : nextPts.length
          ? nextPts
          : prevPts;
    const nextKws = pickRicherList(ch?.keywords, ch?.config?.keywords);
    const prevKws = pickRicherList(prev?.keywords, prev?.config?.keywords);
    const incomingMx = ch?.materials_expand ?? ch?.config?.materials_expand;
    const prevMx = prev?.materials_expand ?? prev?.config?.materials_expand;
    const incomingMxGen = Boolean(
      ch?.materials_expand_generated ?? ch?.config?.materials_expand_generated
    );
    const prevMxGen = Boolean(
      prev?.materials_expand_generated ?? prev?.config?.materials_expand_generated
    );
    // 占位章：任一来源为 true 即保留；避免 force 刷新时服务端漏字段/false 冲掉刚保存的配置
    const nextMx = Boolean(incomingMx || prevMx);
    const nextMxGen = nextMx ? false : Boolean(incomingMxGen || prevMxGen);
    const keywords = nextMx
      ? pickRicherList(nextKws, prevKws)
      : keepLocalStudy
        ? (prevKws.length ? prevKws : nextKws)
        : nextPts.length && nextKws.length
          ? nextKws
          : pickRicherList(nextKws, prevKws);
    const describes = nextMx
      ? // 占位章：服务端/新稿优先，禁止更长旧说明盖住刚保存的短说明
      String(ch?.describes ?? ch?.config?.describes ?? "").trim() ||
      String(prev?.describes ?? prev?.config?.describes ?? "").trim()
      : useServerConfig
        ? String(ch?.describes ?? ch?.config?.describes ?? "").trim() ||
        pickRicherText(prev?.describes ?? prev?.config?.describes, "")
        : preserveChapterMeta
          ? pickRicherText(
            prev?.describes ?? prev?.config?.describes,
            ch?.describes ?? ch?.config?.describes
          )
          : keepLocalStudy
            ? pickStudyDescribes(
              prev?.describes ?? prev?.config?.describes,
              "",
              points
            )
            : pickStudyDescribes(
              ch?.describes ?? ch?.config?.describes,
              prev?.describes ?? prev?.config?.describes,
              points
            );
    const referenceText = pickRicherText(
      ch?.reference_text ?? ch?.config?.reference_text,
      prev?.reference_text ?? prev?.config?.reference_text
    );
    let point_items;
    if (writingPointItemsSinglePath()) {
      const pendingRows =
        !studyCleared && pendingPt?.size
          ? applyPendingPointItemBindings(
            pickPointItemsAuthoritative([ch?.point_items, ch?.config?.point_items]),
            pendingPt
          )
          : null;
      point_items = pointItemsForWritingSinglePath(ch, points, {
        studyCleared,
        pendingItems: pendingRows,
      });
    } else {
      const nextItems = pickPointItemsAuthoritative(
        [ch?.point_items, ch?.config?.point_items]
      );
      const prevItems = pickPointItemsAuthoritative(
        [prev?.point_items, prev?.config?.point_items]
      );
      point_items = useServerConfig
        ? pickPointItemsAuthoritative(
          [nextItems.length ? nextItems : syncPointItemsFromPoints(points, [])],
          [prevItems]
        )
        : keepLocalStudy && prevItems.length
          ? prevItems
          : nextItems.length
            ? nextItems
            : studyCleared
              ? pickPointItemsAuthoritative([ch?.point_items, ch?.config?.point_items])
              : pickPointItemsAuthoritative(
                [ch?.point_items, ch?.config?.point_items],
                prev?.point_items,
                prev?.config?.point_items
              );
      if (points.length) {
        const ptsText = points.map((p) => String(p || "").trim()).filter(Boolean).join("\n");
        const itemsText = pointsFromPointItems(point_items).join("\n");
        const inheritBase = studyCleared ? [] : point_items.length ? point_items : prevItems;
        if (ptsText && itemsText && ptsText !== itemsText) {
          const linkPreserve = point_items.map((row) => ({ ...row }));
          point_items = syncPointItemsFromPoints(points, inheritBase);
          point_items = mergePointItemElementLinks(
            point_items,
            linkPreserve,
            inheritBase,
            prevItems,
            nextItems
          );
        } else if (!point_items.length) {
          point_items = syncPointItemsFromPoints(points, inheritBase);
          point_items = mergePointItemElementLinks(point_items, inheritBase, prevItems, nextItems);
        } else if (
          studyCleared &&
          !point_items.some((row) => String(row?.element_id || "").trim())
        ) {
          // 仅当服务端未带回任何要点关联时，才按新要点重建空关联行
          point_items = syncPointItemsFromPoints(points, []);
        }
      }
      if (!useServerConfig && !studyCleared && prevItems.length && point_items.length) {
        const prevByRowId = new Map(
          prevItems
            .map((row) => [String(row?.id || "").trim(), row])
            .filter(([id]) => id)
        );
        point_items = point_items.map((row, i) => {
          if (String(row?.element_id || "").trim()) return row;
          const prevRow =
            prevByRowId.get(String(row?.id || "").trim()) ||
            prevItems[i] ||
            null;
          const eid = String(prevRow?.element_id || "").trim();
          if (!eid) return row;
          const next = { ...row, element_id: eid };
          const ename = humanLabel(prevRow?.element_name, row?.element_name, row?.slot);
          if (ename) next.element_name = ename;
          return next;
        });
      }
      if (!studyCleared && pendingPt?.size) {
        point_items = pickPointItemsAuthoritative(
          [point_items],
          [applyPendingPointItemBindings(point_items, pendingPt)]
        );
      }
    }
    // 已标仅目录不得被空/false 合并盖回；取消仅目录须两侧都是 false（用户 PATCH 后本地已先变 false）
    // 占位章强制 structure_only
    const structureOnly = nextMx
      ? true
      : Boolean(
        prev?.structure_only ||
        prev?.config?.structure_only ||
        (Object.prototype.hasOwnProperty.call(ch || {}, "structure_only")
          ? ch.structure_only
          : ch?.config?.structure_only)
      );
    const prevCfg = prev?.config && typeof prev.config === "object" ? prev.config : {};
    const nextCfg = ch?.config && typeof ch.config === "object" ? ch.config : {};
    const composeSrc =
      useServerConfig || preferOutlineCompose
        ? ch?.compose || nextCfg.compose || prev?.compose || prevCfg.compose
        : prev?.compose || prevCfg.compose || ch?.compose || nextCfg.compose;
    const composePick = normalizeCompose(composeSrc, {
      fixed_output: preferOutlineCompose
        ? ch?.fixed_output ?? nextCfg.fixed_output ?? prev?.fixed_output
        : prev?.fixed_output ?? ch?.fixed_output ?? nextCfg.fixed_output,
      presence: preferOutlineCompose
        ? ch?.presence || nextCfg.presence || prev?.presence
        : prev?.presence || ch?.presence || nextCfg.presence,
    });
    const presencePick = presenceForCompose(composePick);
    const fixedPick = isFixedCompose(composePick);
    const repeatPick = mergeRepeatFields(prev, ch, {
      preferServer: Boolean(useServerConfig || preferOutlineCompose),
    });
    return {
      ...prev,
      ...ch,
      points,
      point_items,
      keywords,
      describes,
      reference_text: referenceText,
      structure_only: structureOnly,
      materials_expand: nextMx,
      materials_expand_generated: nextMxGen,
      compose: composePick,
      presence: presencePick,
      fixed_output: fixedPick,
      ...repeatPick,
      element_ids: [...ids],
      ...(keepLocalStudy ? { _studyEpoch: prevEpoch } : {}),
      config: {
        ...prevCfg,
        ...nextCfg,
        points,
        point_items,
        keywords,
        describes,
        reference_text: referenceText,
        structure_only: structureOnly,
        materials_expand: nextMx,
        materials_expand_generated: nextMxGen,
        compose: composePick,
        presence: presencePick,
        fixed_output: fixedPick,
        ...repeatPick,
        element_ids: [...ids],
      },
      ...(keepWritten
        ? {
          status: prevStatus || "confirmed",
          status_label: "已写作",
          has_draft: true,
          draft_text: prev?.draft_text || ch?.draft_text || "",
          draft_preview: prev?.draft_preview || ch?.draft_preview || "",
        }
        : {}),
    };
  };
  const mergedNext = (nextList || []).map(mergeOne);
  if (!keepMissing) return mergedNext;
  // 短预览/当前分析子树只覆盖同 key；已加载的其余章必须保留，且维持原顺序
  const nextByKey = new Map(
    mergedNext.map((ch) => [String(ch?.key || "").trim(), ch]).filter(([k]) => k)
  );
  const seen = new Set();
  const out = [];
  for (const prev of prevList || []) {
    const key = String(prev?.key || "").trim();
    if (key && nextByKey.has(key)) {
      out.push(nextByKey.get(key));
    } else {
      out.push(prev);
    }
    if (key) seen.add(key);
  }
  for (const ch of mergedNext) {
    const key = String(ch?.key || "").trim();
    if (key && !seen.has(key)) {
      out.push(ch);
      seen.add(key);
    }
  }
  return out;
}

/** 写完某章后立刻更新目录状态（不等待刷新） */
function markChapterWrittenLocal(chapterKey, extra = {}) {
  const key = String(chapterKey || "").trim();
  const body = String(extra.draft_text || "").trim();
  if (!key || !body) return;
  const patch = (list) =>
    (list || []).map((ch) => {
      if (String(ch?.key || "") !== key) return ch;
      return {
        ...ch,
        status: "confirmed",
        status_label: "已写作",
        has_draft: true,
        draft_text: body,
        draft_preview: String(body).slice(0, 1800),
      };
    });
  outlineNodes.value = patch(outlineNodes.value);
  extraChapters.value = patch(extraChapters.value);
}

/** 要点生成进度：立刻把本章 points 合入目录（与蓝本 study_chapter_progress 同节奏） */
function applyChapterPointsLocal(chapterKey, extra = {}) {
  const key = String(chapterKey || "").trim();
  if (!key) return;
  const points = Array.isArray(extra.points) ? [...extra.points] : null;
  const keywords = Array.isArray(extra.keywords) ? [...extra.keywords] : null;
  const pointItemsIn = Array.isArray(extra.point_items) ? extra.point_items : null;
  // 本轮事件显式带了 describes（含空串）时覆盖旧简述，避免 pickRicher 留住串章长文
  const describesProvided = Object.prototype.hasOwnProperty.call(extra, "describes");
  const describes = describesProvided ? String(extra.describes || "").trim() : null;
  const composeProvided = Object.prototype.hasOwnProperty.call(extra, "compose");
  const referenceProvided = Object.prototype.hasOwnProperty.call(extra, "reference_text");
  const progressReferenceRaw = referenceProvided ? String(extra.reference_text ?? "") : null;
  const progressCompose = composeProvided
    ? normalizeCompose(extra.compose, {
      fixed_output: extra.fixed_output,
      presence: extra.presence,
    })
    : null;
  const progressPresence = progressCompose
    ? presenceForCompose(progressCompose)
    : Object.prototype.hasOwnProperty.call(extra, "presence")
      ? String(extra.presence || "").trim()
      : null;
  if (
    !points?.length &&
    !keywords?.length &&
    !describesProvided &&
    !pointItemsIn?.length &&
    !composeProvided &&
    !(referenceProvided && richTextNonempty(progressReferenceRaw))
  ) {
    return;
  }
  // 仅显式重分析/换要点时清空关联；普通分析进度回写不得仅因带了 points 就洗掉 element_id
  const clearBindings = shouldClearBindings(extra.clear_element_bindings);
  if (clearBindings) markStudyClearedElementBindings(key);
  const patchOne = (ch) => {
    const nextPoints = points?.length ? points : pickRicherList(ch.points, ch.config?.points);
    const nextKeywords = keywords?.length
      ? keywords
      : pickRicherList(ch.keywords, ch.config?.keywords);
    const nextDescribes =
      describesProvided ? describes : pickRicherText(ch.describes, ch.config?.describes);
    // 分析进度只带 points 时，必须重算 point_items，否则右侧表仍显示上一轮串章行
    let nextItems = null;
    if (pointItemsIn?.length) {
      nextItems = pointItemsIn.map((row, i) => {
        const norm = normalizePointItemRow(row, i);
        if (!norm) return null;
        // 服务端 study 已按表/文案回挂 element_id：保留；仅当行上无关联时才当「重分析清空」
        if (!clearBindings) return norm;
        if (String(norm.element_id || "").trim()) {
          const kept = { ...norm };
          return kept;
        }
        const next = { ...norm };
        delete next.element_id;
        delete next.element_name;
        const text = String(next.text || "");
        const slot = String(next.slot || "").trim() || parseSlotFromText(text);
        if (slot) next.slot = slot;
        delete next.needs_supplement;
        return next;
      }).filter(Boolean);
    } else if (points?.length) {
      // 重分析不继承旧行 element_id
      nextItems = syncPointItemsFromPoints(points, clearBindings ? [] : (ch?.point_items || ch?.config?.point_items || []));
    }
    const cfg = ch.config && typeof ch.config === "object" ? ch.config : {};
    const epoch = Date.now();
    const serverChapterIds = Array.isArray(extra.element_ids)
      ? unionElementIds(extra.element_ids)
      : null;
    const nextChapterIds = clearBindings
      ? serverChapterIds || []
      : unionElementIds(ch.element_ids, cfg.element_ids);
    // 服务端已回挂任意要点/章级关联时，解除「重分析清空」锁，允许后续大纲合并保留
    const restoredBinding =
      (nextItems || []).some((row) => String(row?.element_id || "").trim()) ||
      nextChapterIds.length > 0;
    if (clearBindings && restoredBinding) {
      studyClearedElementKeys.delete(key);
    }
    return {
      ...ch,
      key: ch.key || key,
      points: nextPoints,
      ...(nextItems ? { point_items: nextItems } : {}),
      ...(clearBindings || serverChapterIds ? { element_ids: [...nextChapterIds] } : {}),
      keywords: nextKeywords,
      describes: nextDescribes,
      ...(progressCompose ? { compose: progressCompose } : {}),
      ...(progressPresence ? { presence: progressPresence } : {}),
      ...(referenceProvided && richTextNonempty(progressReferenceRaw)
        ? { reference_text: progressReferenceRaw }
        : {}),
      // 已标仅目录：分析进度回包 false 不得盖回可写（与保存配置真源一致）
      structure_only: Boolean(ch.structure_only || cfg.structure_only)
        ? true
        : Boolean(
          Object.prototype.hasOwnProperty.call(extra, "structure_only")
            ? extra.structure_only
            : ch.structure_only
        ),
      _studyEpoch: epoch,
      config: {
        ...cfg,
        points: nextPoints,
        ...(nextItems ? { point_items: nextItems } : {}),
        ...(clearBindings || serverChapterIds ? { element_ids: [...nextChapterIds] } : {}),
        keywords: nextKeywords,
        describes: nextDescribes,
        ...(progressCompose ? { compose: progressCompose } : {}),
        ...(progressPresence ? { presence: progressPresence } : {}),
        ...(referenceProvided && richTextNonempty(progressReferenceRaw)
          ? { reference_text: progressReferenceRaw }
          : {}),
        structure_only: Boolean(ch.structure_only || cfg.structure_only)
          ? true
          : Boolean(
            Object.prototype.hasOwnProperty.call(extra, "structure_only")
              ? extra.structure_only
              : cfg.structure_only ?? ch.structure_only
          ),
        _studyEpoch: epoch,
      },
    };
  };
  const patch = (list) =>
    (list || []).map((ch) => (String(ch?.key || "") === key ? patchOne(ch) : ch));
  let nextOutline = patch(outlineNodes.value);
  if (!nextOutline.some((ch) => String(ch?.key || "") === key)) {
    const fromDoc = (activeDoc.value?.chapters || []).find((ch) => String(ch?.key || "") === key);
    nextOutline = [...nextOutline, patchOne(fromDoc || { key })];
  }
  outlineNodes.value = nextOutline;
  extraChapters.value = patch(extraChapters.value);
  if (String(selectedKey.value || "") === key) {
    const node =
      outlineNodes.value.find((ch) => String(ch?.key || "") === key) || null;
    const srvRef = chapterMetaFromSources("reference_text", { node });
    if (referenceProvided && richTextNonempty(progressReferenceRaw)) {
      configDraft.reference_text = progressReferenceRaw;
    } else if (richTextNonempty(srvRef) && !richTextNonempty(configDraft.reference_text)) {
      configDraft.reference_text = srvRef;
    }
    hydrateConfigDraft({
      force: Boolean(
        referenceProvided && richTextNonempty(progressReferenceRaw)
      ),
    });
  }
}

function applyChapterElementIdsLocal(chapterKey, ids, incomingElements, opts = {}) {
  const key = String(chapterKey || "").trim();
  if (!key) return;
  // localOnly 只表示不发 PATCH；仍占飞行锁，防止软刷新/hydrate 用服务端盖掉草稿
  beginChapterBindingFlight(key);
  const list = unionElementIds(ids, opts.selectionIds, opts.newElementIds);
  if (Array.isArray(incomingElements) && incomingElements.length) {
    elementNodes.value = mergeElementNodes(elementNodes.value, incomingElements);
  }
  // 缺要素体时仍回显标签，避免「已关联却空白」
  const known = new Set(elementNodes.value.map((el) => String(el?.id || "").trim()).filter(Boolean));
  const stubs = list
    .filter((id) => id && !known.has(id))
    .map((id) => ({ id, name: id, kind: "fixed", value: "" }));
  if (stubs.length) {
    elementNodes.value = mergeElementNodes(elementNodes.value, stubs);
  }
  // 作用域必须显式：禁止用残留 pendingPointItemLink 把章级关联误判成要点
  // （否则章级要素会写到要点行上，顶掉原要点要素，章级区再被清空）
  const scopeHint = String(opts.associateScope || "").trim();
  const isPointScope = scopeHint === "point";
  if (scopeHint === "chapter") {
    pendingPointItemLink.value = null;
  }
  const pointLink = isPointScope
    ? opts.pointItemLink || pendingPointItemLink.value || null
    : null;
  const incomingPointItems =
    Array.isArray(opts.pointItems) && opts.pointItems.length
      ? opts.pointItems.map((row) => ({ ...row }))
      : null;
  let linkedItems = null;
  if (isPointScope) {
    // 要点作用域：只回写 point_items，绝不碰章级 element_ids / pending
    // 父级已算好的 pointItems 为权威（含空 element_id = 已取消），禁止再拿旧绑二次串挂
    if (incomingPointItems?.length) {
      linkedItems = incomingPointItems.map((row) => ({ ...row }));
    } else {
      const baseItems = configDraft.point_items.map((row) => ({ ...row }));
      if (baseItems.length) {
        const src = baseItems;
        const pointElementIds = unionElementIds(
          opts.newElementIds,
          opts.selectionIds,
          src.map((row) => row?.element_id)
        );
        if (pointLink) {
          linkedItems = linkPointItemsToElements(src, elementNodes.value, {
            elementIds: pointElementIds,
            newElementIds: opts.newElementIds || [],
            pointLink,
            assignOrphans: false,
          });
        } else {
          linkedItems = src.map((row) => ({ ...row }));
        }
      }
    }
    const forceEid = unionElementIds(opts.newElementIds, opts.selectionIds).slice(-1)[0] || "";
    if (forceEid) {
      linkedItems = bindPointItemElement(
        linkedItems?.length ? linkedItems : configDraft.point_items,
        forceEid,
        pointLink,
        elementNodes.value
      );
    }
    if (String(selectedKey.value || "") === key && linkedItems?.length) {
      const prevById = new Map(
        configDraft.point_items.map((row) => [String(row?.id || ""), row])
      );
      const mergedRows = linkedItems.map((row, i) => {
        const prev =
          prevById.get(String(row?.id || "")) ||
          configDraft.point_items[i] ||
          null;
        const text =
          String(row?.text || "").trim() ||
          String(prev?.text || "").trim() ||
          "";
        return text ? { ...row, text } : { ...row };
      });
      const keepRows = mergedRows.filter((row) => String(row?.text || "").trim());
      if (keepRows.length) {
        configDraft.point_items.splice(0, configDraft.point_items.length, ...keepRows);
      }
    }
    const patchPointOnly = (ch) => {
      if (!linkedItems?.length) return ch;
      const nextItems = linkedItems.map((row) => ({ ...row }));
      const nextPoints = pointsFromPointItems(nextItems);
      const keepPoints = nextPoints.length
        ? nextPoints
        : pickRicherList(ch?.points, ch?.config?.points);
      return {
        ...ch,
        point_items: nextItems,
        points: keepPoints.length ? keepPoints : ch.points,
        config: {
          ...(ch.config && typeof ch.config === "object" ? ch.config : {}),
          point_items: nextItems,
          points: keepPoints.length ? keepPoints : ch?.config?.points,
        },
      };
    };
    outlineNodes.value = outlineNodes.value.map((item) =>
      String(item?.key || "") === key ? patchPointOnly(item) : item
    );
    extraChapters.value = extraChapters.value.map((item) =>
      String(item?.key || "") === key ? patchPointOnly(item) : item
    );
    if (linkedItems?.length) rememberPendingPointItemBindings(key, linkedItems);
    pendingPointItemLink.value = null;
    bumpBindingRevision();
    const snapshotItems = (linkedItems || []).map((row) => ({ ...row }));
    const snapshotEid = forceEid;
    const snapshotLink = pointLink ? { ...pointLink } : null;
    nextTick(() => {
      if (String(selectedKey.value || "") !== key) return;
      // 取消关联（无 forceEid）不得把旧绑绑回去
      if (!snapshotEid) return;
      const hasEid = configDraft.point_items.some((row) => String(row?.element_id || "").trim());
      if (hasEid) return;
      const restored = bindPointItemElement(
        snapshotItems.length ? snapshotItems : configDraft.point_items,
        snapshotEid,
        snapshotLink,
        elementNodes.value
      );
      if (!restored.some((row) => String(row?.element_id || "").trim())) return;
      configDraft.point_items.splice(0, configDraft.point_items.length, ...restored);
    });
    return;
  }
  // 章级作用域：面板提交的是完整列表（可与要点挂同一要素），按列表整表替换
  if (list.length) studyClearedElementKeys.delete(key);
  else studyClearedElementKeys.add(key);
  const chapterIds = unionElementIds(list);
  rememberPendingElementIds(key, chapterIds, { replace: true });
  const patchChapterIds = (item) => {
    if (String(item?.key || "") !== key) return item;
    return {
      ...item,
      element_ids: [...chapterIds],
      config: {
        ...(item.config && typeof item.config === "object" ? item.config : {}),
        element_ids: [...chapterIds],
      },
    };
  };
  outlineNodes.value = outlineNodes.value.map(patchChapterIds);
  extraChapters.value = extraChapters.value.map(patchChapterIds);
  if (
    chapterIds.length &&
    !outlineNodes.value.some((item) => String(item?.key || "") === key) &&
    !extraChapters.value.some((item) => String(item?.key || "") === key)
  ) {
    extraChapters.value = [
      ...extraChapters.value,
      {
        key,
        element_ids: [...chapterIds],
        config: { element_ids: [...chapterIds] },
      },
    ];
  }
  pendingPointItemLink.value = null;
  bumpBindingRevision();
}

const chapters = computed(() => {
  const fromDoc = Array.isArray(activeDoc.value?.chapters) ? activeDoc.value.chapters : [];
  const progressByKey = new Map(
    fromDoc.filter((ch) => ch?.key).map((ch) => [String(ch.key), ch])
  );
  // 全量 outline 作骨架，写作状态/正文以 progress 预览合并（会话进度卡隐藏后小窗依赖此合并）
  const mergeWriteState = (base) => {
    const list = Array.isArray(base) ? base : [];
    if (!progressByKey.size) return list;
    return list.map((ch) => {
      const key = String(ch?.key || "");
      const prog = progressByKey.get(key);
      if (!prog) return ch;
      const baseCfg = ch.config && typeof ch.config === "object" ? ch.config : {};
      const progCfg = prog.config && typeof prog.config === "object" ? prog.config : {};
      // 列表字段取更「满」的一侧，禁止空 points [] 盖掉进度卡里已生成的要点
      const outlinePts = pickRicherList(ch?.points, baseCfg.points);
      const progPts = pickRicherList(prog?.points, progCfg.points);
      const mergedPoints = outlinePts.length ? outlinePts : progPts;
      // 大纲 point_items 为真源（含「已取消关联」）；勿再从进度卡把旧 element_id 合并回来
      const outlineItems = pickRicherPointItems(
        ch?.point_items,
        ch?.config?.point_items,
        baseCfg.point_items
      );
      let mergedPointItems = outlineItems.length
        ? outlineItems.map((row) => ({ ...row }))
        : pickPointItemsAuthoritative(
          [],
          prog?.point_items,
          progCfg.point_items
        );
      if (!outlineItems.length) {
        mergedPointItems = mergePointItemElementLinks(
          mergedPointItems,
          prog?.point_items,
          progCfg.point_items
        );
      }
      if (mergedPoints.length) {
        const ptsText = mergedPoints.map((p) => String(p || "").trim()).filter(Boolean).join("\n");
        const itemsText = pointsFromPointItems(mergedPointItems).join("\n");
        if (ptsText && ptsText !== itemsText) {
          const keepLinks = mergedPointItems.map((row) => ({ ...row }));
          mergedPointItems = syncPointItemsFromPoints(mergedPoints, mergedPointItems);
          mergedPointItems = mergePointItemElementLinks(mergedPointItems, keepLinks);
        }
      }
      const outlineKws = pickRicherList(ch?.keywords, baseCfg.keywords);
      const mergedKeywords = mergedPoints.length && outlineKws.length
        ? outlineKws
        : pickRicherList(outlineKws, pickRicherList(prog?.keywords, progCfg.keywords));
      const isMxChapter = Boolean(
        ch?.materials_expand ??
        baseCfg.materials_expand ??
        prog?.materials_expand ??
        progCfg.materials_expand
      );
      const outlineDescribes = String(ch?.describes ?? baseCfg.describes ?? "").trim();
      const progressDescribes = String(
        prog?.describes ?? progCfg.describes ?? ""
      ).trim();
      // 大纲节点显式带了该字段（哪怕是空串）即为真源：用户清空后不得被进度卡旧文补回。
      // 只有节点完全没带该字段时，才回落到进度卡（进度卡可能更完整）。
      const outlineOwnsMeta = (field) =>
        Object.prototype.hasOwnProperty.call(ch || {}, field) ||
        Object.prototype.hasOwnProperty.call(baseCfg || {}, field);
      const mergedDescribes = isMxChapter
        ? outlineDescribes || progressDescribes
        : outlineOwnsMeta("describes")
          ? String(ch?.describes ?? baseCfg.describes ?? "")
          : pickRicherText(outlineDescribes, progressDescribes);
      // 参考正文：仅分析/重新分析写入；其余时候用户可自由修改删除，
      // 因此大纲有值（含空串）就以大纲为准，禁止进度卡旧原文盖回。
      const mergedRef = outlineOwnsMeta("reference_text")
        ? String(ch?.reference_text ?? baseCfg.reference_text ?? "")
        : pickRicherText(
          ch?.reference_text ?? baseCfg.reference_text,
          prog?.reference_text ?? progCfg.reference_text
        );
      const mergedConfig = {
        ...progCfg,
        ...baseCfg,
        points: mergedPoints,
        point_items: mergedPointItems,
        keywords: mergedKeywords,
        describes: mergedDescribes,
        reference_text: mergedRef,
      };
      if (Object.prototype.hasOwnProperty.call(ch, "fixed_output")) {
        mergedConfig.fixed_output = ch.fixed_output;
      } else if (Object.prototype.hasOwnProperty.call(baseCfg, "fixed_output")) {
        mergedConfig.fixed_output = baseCfg.fixed_output;
      }
      mergedConfig.compose = normalizeCompose(
        ch.compose || baseCfg.compose,
        { fixed_output: mergedConfig.fixed_output, presence: ch.presence || baseCfg.presence || prog?.presence }
      );
      mergedConfig.presence = presenceForCompose(mergedConfig.compose);
      if (Object.prototype.hasOwnProperty.call(ch, "structure_only")) {
        mergedConfig.structure_only = ch.structure_only;
      } else if (Object.prototype.hasOwnProperty.call(baseCfg, "structure_only")) {
        mergedConfig.structure_only = baseCfg.structure_only;
      } else if (Object.prototype.hasOwnProperty.call(prog, "structure_only")) {
        mergedConfig.structure_only = prog.structure_only;
      } else if (Object.prototype.hasOwnProperty.call(progCfg, "structure_only")) {
        mergedConfig.structure_only = progCfg.structure_only;
      }
      // 大纲优先：显式空 [] 与 pending 清空不得回落进度卡旧章级 ids
      const outlineOwnsChapterIds =
        Object.prototype.hasOwnProperty.call(ch || {}, "element_ids") ||
        Object.prototype.hasOwnProperty.call(baseCfg || {}, "element_ids");
      const outlineChapterIds = unionElementIds(ch.element_ids, baseCfg.element_ids);
      const pendingCh = pendingChapterElementIds.has(key)
        ? pendingChapterElementIds.get(key)
        : null;
      let elementIds;
      if (pendingCh !== null && pendingCh !== undefined) {
        elementIds = [...pendingCh];
      } else if (outlineOwnsChapterIds) {
        elementIds = [...outlineChapterIds];
      } else {
        elementIds = outlineChapterIds.length
          ? outlineChapterIds
          : unionElementIds(prog.element_ids, progCfg.element_ids);
      }
      // 进度卡只叠写作态；目录/要点/是否目录节点以 outline 真源为准，禁止 prog 旧值盖回
      const structureOnly = Boolean(
        Object.prototype.hasOwnProperty.call(mergedConfig, "structure_only")
          ? mergedConfig.structure_only
          : ch.structure_only
      );
      const materials_expand = Boolean(
        ch?.materials_expand ??
        baseCfg.materials_expand ??
        prog?.materials_expand ??
        progCfg.materials_expand
      );
      const materials_expand_generated = materials_expand
        ? false
        : Boolean(
          ch?.materials_expand_generated ??
          baseCfg.materials_expand_generated ??
          prog?.materials_expand_generated ??
          progCfg.materials_expand_generated
        );
      return {
        ...ch,
        ...prog,
        sequence: ch.sequence ?? prog.sequence,
        title: ch.title ?? prog.title,
        parent: ch.parent ?? prog.parent,
        parent_sequence: ch.parent_sequence ?? prog.parent_sequence,
        level: ch.level ?? prog.level,
        materials_expand,
        materials_expand_generated,
        structure_only: structureOnly || materials_expand,
        fixed_output: Boolean(
          Object.prototype.hasOwnProperty.call(ch, "fixed_output")
            ? ch.fixed_output
            : Object.prototype.hasOwnProperty.call(mergedConfig, "fixed_output")
              ? mergedConfig.fixed_output
              : prog.fixed_output
        ),
        compose: normalizeCompose(
          ch.compose || mergedConfig.compose,
          { fixed_output: ch.fixed_output || mergedConfig.fixed_output, presence: ch.presence || mergedConfig.presence }
        ),
        presence: presenceForCompose(
          normalizeCompose(
            ch.compose || mergedConfig.compose,
            { fixed_output: ch.fixed_output || mergedConfig.fixed_output, presence: ch.presence || mergedConfig.presence }
          )
        ),
        config: { ...mergedConfig, element_ids: [...elementIds], structure_only: structureOnly },
        element_ids: [...elementIds],
        points: mergedPoints,
        point_items: mergedPointItems,
        keywords: mergedKeywords,
        reference_text: mergedRef,
        describes: mergedDescribes,
        draft_text: prog.draft_text || prog.draft_preview || ch.draft_text || "",
        draft_preview: prog.draft_preview || ch.draft_preview || "",
        status: (() => {
          const ps = String(prog.status || "").trim();
          const cs = String(ch.status || "").trim();
          const written = new Set(["confirmed", "awaiting_confirm", "needs_human"]);
          // 大纲已写作时，勿被进度卡旧 pending 盖回「已分析」
          if (written.has(cs) && !written.has(ps) && !prog.is_running) return cs;
          return ps || cs;
        })(),
        status_label: (() => {
          const ps = String(prog.status || "").trim();
          const cs = String(ch.status || "").trim();
          const written = new Set(["confirmed", "awaiting_confirm", "needs_human"]);
          if (written.has(cs) && !written.has(ps) && !prog.is_running) {
            return "已写作";
          }
          return prog.status_label || ch.status_label;
        })(),
        is_running: Boolean(prog.is_running),
        is_next: Boolean(prog.is_next),
        has_draft: Boolean(
          prog.has_draft ||
          prog.draft_text ||
          prog.draft_preview ||
          ch.has_draft ||
          ch.draft_text ||
          ch.draft_preview ||
          ["confirmed", "awaiting_confirm", "needs_human"].includes(String(ch.status || "")) ||
          ["confirmed", "awaiting_confirm", "needs_human"].includes(String(prog.status || "")) ||
          Number(prog.revision_count || ch.revision_count || 0) > 0 ||
          Number(prog.check_score || ch.check_score || 0) > 0
        ),
        revision_count: Number(prog.revision_count ?? ch.revision_count ?? 0),
        max_revisions: Number(prog.max_revisions ?? ch.max_revisions ?? 5),
        check_score: Number(prog.check_score ?? ch.check_score ?? 0),
        check_below_threshold: Boolean(
          prog.check_below_threshold ?? ch.check_below_threshold
        ),
        check_action: prog.check_action || ch.check_action || "",
        check_reason: prog.check_reason || ch.check_reason || "",
        steps: prog.steps?.length ? prog.steps : ch.steps,
        checks: prog.checks?.length ? prog.checks : ch.checks,
        evidence: prog.evidence?.length ? prog.evidence : ch.evidence,
        element_results: prog.element_results?.length
          ? prog.element_results
          : ch.element_results,
      };
    });
  };
  const docKeySet = new Set(fromDoc.map((ch) => String(ch?.key || "").trim()).filter(Boolean));
  const outlineHasNew = outlineNodes.value.some((ch) => {
    const k = String(ch?.key || "").trim();
    return k && !docKeySet.has(k);
  });
  if (
    outlineNodes.value.length &&
    (fromDoc.length === 0 ||
      outlineNodes.value.length >= fromDoc.length ||
      outlineHasNew)
  ) {
    return mergeWriteState(outlineNodes.value);
  }
  if (!extraChapters.value.length) return mergeWriteState(fromDoc);
  const byKey = new Map();
  for (const ch of extraChapters.value) byKey.set(String(ch.key || ""), ch);
  for (const ch of fromDoc) byKey.set(String(ch.key || ""), { ...byKey.get(String(ch.key || "")), ...ch });
  const order = extraChapters.value.length >= fromDoc.length ? extraChapters.value : fromDoc;
  const seen = new Set();
  const out = [];
  for (const ch of order) {
    const key = String(ch.key || "");
    if (!key || seen.has(key)) continue;
    seen.add(key);
    out.push(byKey.get(key));
  }
  for (const [key, ch] of byKey) {
    if (!seen.has(key)) out.push(ch);
  }
  return mergeWriteState(out);
});

function isPersistedPlaceholderRow(ch) {
  return Boolean(ch?.materials_expand) && !Boolean(ch?.materials_expand_generated);
}

function isMaterialsPlaceholderNode(n) {
  return Boolean(n?.materials_expand) && !Boolean(n?.materials_expand_generated);
}

/** 占位章无序号：落库/建树只认 parent，禁止按序号推断后清空 parent */
function stabilizeMaterialsPlaceholderNode(n, byKey) {
  if (!isMaterialsPlaceholderNode(n)) return { ...n };
  const key = String(n?.key || "").trim();
  const parentKey = String(n?.parent || "").trim();
  const p = parentKey ? byKey?.get?.(parentKey) : null;
  const parentSeq = String(n?.parent_sequence || "").trim() || String(p?.sequence || "").trim();
  const level = parentKey && p ? Math.max(2, Number(p.level || 1) + 1) : Math.max(1, Number(n.level || 1));
  return {
    ...n,
    sequence: "",
    materials_expand: true,
    structure_only: Boolean(n?.structure_only ?? true),
    parent: parentKey,
    parent_sequence: parentSeq,
    level,
  };
}

function outlineRowsForPersist(nodes) {
  const list = (nodes || []).map((n) => ({ ...n }));
  const byKey = new Map(
    list.map((n) => [String(n?.key || "").trim(), n]).filter(([k]) => k)
  );
  const stabilized = list.map((n) => stabilizeMaterialsPlaceholderNode(n, byKey));
  // 占位章无序号：靠扁平列表里的兄弟顺序落库，勿再用「紧跟父章」重排冲掉拖拽结果
  return normalizeOutlineFlatOrder(stabilized);
}

/**
 * 占位章无序号时：以 parent + 扁平列表兄弟序建树。
 * 仅把「丢了上级」的占位章捞回父下，其余顺序以库内/拖拽结果为准。
 */
function orderOutlineRowsForTree(rows) {
  const list = Array.isArray(rows) ? [...rows] : [];
  if (!list.some((ch) => isPersistedPlaceholderRow(ch))) return list;
  const ordered = normalizeOutlineFlatOrder(list);
  const byKey = new Map(
    ordered.map((ch) => [String(ch?.key || "").trim(), ch]).filter(([k]) => k)
  );
  const orphans = ordered.filter((ch) => {
    if (!isPersistedPlaceholderRow(ch)) return false;
    const p = String(ch?.parent || "").trim();
    return !p || !byKey.has(p);
  });
  if (!orphans.length) return ordered;
  const orphanKeys = new Set(orphans.map((ch) => String(ch?.key || "").trim()).filter(Boolean));
  const out = ordered.filter((ch) => !orphanKeys.has(String(ch?.key || "").trim()));
  for (const ph of orphans) {
    const p = String(ph?.parent || "").trim();
    const ps = String(ph?.parent_sequence || "").trim();
    let insertAt = out.length;
    if (p && byKey.has(p)) {
      insertAt = out.findIndex((ch) => String(ch?.key || "").trim() === p) + 1;
      for (let i = insertAt; i < out.length; i += 1) {
        if (String(out[i]?.parent || "").trim() === p) insertAt = i + 1;
      }
    } else if (ps) {
      for (let i = 0; i < out.length; i += 1) {
        if (String(out[i]?.sequence || "").trim() === ps) insertAt = i + 1;
      }
    }
    out.splice(Math.max(0, insertAt), 0, ph);
  }
  return out;
}

/** 目录树须展示资料占位壳，便于勾选、配置与发起资料展开 */
const displayChapters = computed(() =>
  orderOutlineRowsForTree(Array.isArray(chapters.value) ? chapters.value : [])
);

const tree = computed(() => buildTree(displayChapters.value));
const flatTree = computed(() => flattenTree(tree.value));
const outlineTreeFilterText = ref("");
const outlineTreeFilterActive = computed(() =>
  Boolean(String(outlineTreeFilterText.value || "").trim())
);

function chapterMatchesOutlineFilter(ch, query) {
  const q = String(query || "").trim().toLowerCase();
  if (!q) return true;
  const bag = [
    ch?.sequence,
    ch?.title,
    ch?.key,
    chapterLabel(ch),
    chapterStateLabel(ch),
  ]
    .map((s) => String(s || "").trim().toLowerCase())
    .filter(Boolean)
    .join(" ");
  return bag.includes(q);
}

function filterOutlineTreeNodes(nodes, query) {
  const q = String(query || "").trim();
  if (!q) return nodes || [];
  const out = [];
  for (const node of nodes || []) {
    const kids = filterOutlineTreeNodes(node.children || [], q);
    if (chapterMatchesOutlineFilter(node, q) || kids.length) {
      out.push({ ...node, children: kids });
    }
  }
  return out;
}

function collectOutlineExpandableKeys(nodes, out = []) {
  for (const node of nodes || []) {
    const kids = node.children || [];
    const key = String(node?.key || "").trim();
    if (kids.length && key) out.push(key);
    collectOutlineExpandableKeys(kids, out);
  }
  return out;
}

const filteredTreeForView = computed(() =>
  filterOutlineTreeNodes(tree.value, outlineTreeFilterText.value)
);
const filteredFlatTree = computed(() => flattenTree(filteredTreeForView.value));

function clearOutlineTreeFilter() {
  outlineTreeFilterText.value = "";
  nextTick(() => chapterOutlineTreeRef.value?.expandAll?.());
}

function onOutlineTreeFilterChange() {
  const q = String(outlineTreeFilterText.value || "").trim();
  if (!q) {
    nextTick(() => chapterOutlineTreeRef.value?.expandAll?.());
    return;
  }
  nextTick(() => {
    const keys = collectOutlineExpandableKeys(filteredTreeForView.value, []);
    chapterOutlineTreeRef.value?.setExpandedKeys?.(keys);
  });
}

watch(
  () => props.activeId,
  () => {
    outlineTreeFilterText.value = "";
  }
);
/**
 * 目录树数据。预计算行文案 + 浅缓存，折叠/勾选时不反复跑 chapterStateLabel。
 */
function outlineChapterStateHint(list) {
  let hint = "";
  for (const ch of list || []) {
    const st = String(ch?.status || "").trim();
    if (st) hint += `\0${st}`;
    if (ch?.is_running) hint += "\0run";
    if (ch?.is_next) hint += "\0next";
  }
  return hint;
}
const outlineTreeRenderEpoch = computed(() =>
  [
    Boolean(blockingLoad.value),
    Boolean(outlineConfirmed.value),
    Boolean(isSampleStudyDoc.value),
    Boolean(isFreeformDoc.value),
    displayChapters.value.length,
    outlineChapterStateHint(displayChapters.value),
    String(outlineTreeFilterText.value || "").trim().toLowerCase(),
  ].join("|")
);
let _outlineTreeCache = { epoch: "", src: null, data: [] };
const outlineTreeData = computed(() => {
  const locked = Boolean(blockingLoad.value);
  const src = filteredTreeForView.value;
  const epoch = outlineTreeRenderEpoch.value;
  if (_outlineTreeCache.src === src && _outlineTreeCache.epoch === epoch) {
    return _outlineTreeCache.data;
  }
  const heavy = displayChapters.value.length > 48;
  const mark = (nodes) =>
    (nodes || []).map((n) => {
      const slotWarn = chapterSlotMisaligned(n);
      const ph = chapterIsPlaceholderOutline(n);
      const mx = !ph && chapterIsMaterialsExpandGenerated(n);
      return {
        ...n,
        checkDisabled: locked,
        _treeLabel: chapterLabel(n),
        _stateLabel: chapterStateLabel(n),
        _stateTone: chapterStateTone(n),
        _treeTitle: heavy
          ? chapterLabel(n)
          : [chapterLabel(n), chapterSlotWarnTitle(n)].filter(Boolean).join("\n"),
        _run: Boolean(n.is_running || chapterIsAnalyzing(n)),
        _slotWarn: slotWarn,
        _phTag: ph,
        _mxTag: mx,
        children: mark(n.children || []),
      };
    });
  const data = mark(src);
  _outlineTreeCache = { epoch, src, data };
  return data;
});
const selectableChapterKeys = computed(() =>
  (outlineTreeFilterActive.value ? filteredFlatTree.value : flatTree.value)
    .filter((n) => {
      if (!n?.key) return false;
      // 资料展开占位章是写作入口：全选要带上它，后端撞到后才会弹展开确认并续写
      if (chapterIsPersistedMaterialsPlaceholder(n)) return true;
      return !chapterIsStructure(n);
    })
    .map((n) => String(n.key))
);
const allSelectableChecked = computed(
  () =>
    selectableChapterKeys.value.length > 0 &&
    selectableChapterKeys.value.every((k) => checkedKeySet.value.has(k))
);
const someSelectableChecked = computed(() =>
  selectableChapterKeys.value.some((k) => checkedKeySet.value.has(k))
);

function syncCheckedKeysFromTree() {
  // 保留目录节点勾选：删除整枝需要；分析/写作再按 selectable 过滤
  const allowed = new Set(
    flatTree.value.map((n) => String(n?.key || "").trim()).filter(Boolean)
  );
  const raw = chapterOutlineTreeRef.value?.getCheckedKeys?.() || [];
  checkedKeys.value = raw.map(String).filter((k) => allowed.has(k));
}

function applyCheckedKeysToTree(keys) {
  nextTick(() => {
    chapterOutlineTreeRef.value?.setCheckedKeys?.(keys || []);
  });
}

let _expandAllTimer = 0;
function expandOutlineTreeAll() {
  const n = flatTree.value.length;
  // 大目录全展会卡死主线程；写作/保存后目录常抖动，阈值也不要反复全展
  if (n > 80) return;
  if (_expandAllTimer) clearTimeout(_expandAllTimer);
  _expandAllTimer = setTimeout(() => {
    _expandAllTimer = 0;
    if (flatTree.value.length > 80) return;
    chapterOutlineTreeRef.value?.expandAll?.();
  }, 200);
}

/** 目录节点集合变化时尝试全展；大树跳过以免卡死 */
watch(
  () => flatTree.value.map((n) => String(n?.key || "")).filter(Boolean).join("\0"),
  (sig) => {
    if (!sig) return;
    expandOutlineTreeAll();
  },
  { flush: "post" }
);

function onOutlineTreeCheck() {
  syncCheckedKeysFromTree();
}

function onOutlineTreeNodeClick(data) {
  const key = String(data?.key || "").trim();
  if (!key || blockingLoad.value) return;
  selectChapter(key);
}

function toggleSelectAll(on) {
  const checked = typeof on === "boolean" ? on : Boolean(on?.target?.checked);
  const keys = checked ? [...selectableChapterKeys.value] : [];
  checkedKeys.value = keys;
  applyCheckedKeysToTree(keys);
}

watch(selectedKey, (key) => {
  const k = String(key || "").trim();
  if (!k) return;
  nextTick(() => {
    chapterOutlineTreeRef.value?.setCurrentKey?.(k);
  });
});

watch(
  () => flatTree.value.map((n) => String(n?.key || "")).filter(Boolean).join(","),
  () => {
    // 只裁已删除的章；保留父节点/占位章勾选（不因「仅目录」被清掉）
    const allowed = new Set(
      flatTree.value.map((n) => String(n?.key || "").trim()).filter(Boolean)
    );
    const keep = checkedKeys.value.filter((k) => allowed.has(k));
    if (keep.length === checkedKeys.value.length) return;
    checkedKeys.value = keep;
    applyCheckedKeysToTree(keep);
  }
);

function orderedCheckedKeys() {
  const want = checkedKeySet.value;
  return selectableChapterKeys.value.filter((k) => want.has(k));
}

/** 勾选章（含仅目录节点），用于删除等结构调整 */
function orderedCheckedKeysAll() {
  const want = checkedKeySet.value;
  return flatTree.value
    .map((n) => String(n?.key || "").trim())
    .filter((k) => k && want.has(k));
}

/** 勾选章 + 其全部子孙，避免只删叶子留下空目录壳 */
function expandCheckedKeysWithDescendants(keys) {
  const selected = new Set((keys || []).map((k) => String(k || "").trim()).filter(Boolean));
  if (!selected.size) return [];
  const nodes = outlineNodes.value.length
    ? outlineNodes.value
    : flatTree.value;
  let grew = true;
  while (grew) {
    grew = false;
    for (const n of nodes) {
      const k = String(n?.key || "").trim();
      const p = String(n?.parent || "").trim();
      if (!k || selected.has(k) || !p || !selected.has(p)) continue;
      selected.add(k);
      grew = true;
    }
  }
  return (nodes || [])
    .map((n) => String(n?.key || "").trim())
    .filter((k) => k && selected.has(k));
}

/** 树有勾选时优先用勾选范围；否则用传入兜底（文档级操作）。 */
function scopedOrFallbackKeys(fallbackKeys = []) {
  const checked = orderedCheckedKeys();
  if (checked.length) return checked;
  return (fallbackKeys || []).map((k) => String(k || "").trim()).filter(Boolean);
}

/** 多章不传 pace，由对话侧弹出书写节奏澄清；单章默认 batch。 */
function buildWriteActionPayload(chapterKeys, chapterKey, extra = {}) {
  const keys = (chapterKeys || []).map((k) => String(k || "").trim()).filter(Boolean);
  const focus = String(chapterKey || keys[0] || "").trim();
  const focusNode =
    (focus &&
      (outlineNodes.value || []).find((n) => String(n?.key || "").trim() === focus)) ||
    null;
  const payload = {
    chapterKeys: keys,
    chapterKey: focus,
    ...extra,
  };
  if (focusNode) {
    if (!payload.sequence) payload.sequence = String(focusNode.sequence || "").trim();
    if (!payload.title) payload.title = String(focusNode.title || "").trim();
  }
  if (keys.length < 2) payload.pace = "batch";
  return payload;
}

async function runBulkStudy() {
  if (blockingLoad.value) return;
  // 占位章不参与分析：它的正文要等展开后由同级新章承载
  const keys = orderedCheckedKeys().filter((k) => {
    const ch = chapters.value.find((c) => String(c?.key || "") === k);
    return ch && !chapterIsStructure(ch);
  });
  if (!keys.length) {
    ElMessage.info("请先勾选要分析的章节");
    return;
  }
  if (isSampleStudyDoc.value && !outlineConfirmed.value) {
    ElMessage.info("请先确认目录后再分析");
    emitWizard({ step: "outline_confirm", wizard_command: "go_outline_confirm" });
    return;
  }
  if (!(await flushConfigBeforeWrite())?.ok) return;
  const focusKey = keys[0];
  selectChapter(focusKey, "config");
  const seqs = keys
    .map((k) => {
      const ch = chapters.value.find((c) => String(c?.key || "") === k);
      return String(ch?.sequence || "").trim();
    })
    .filter(Boolean);
  if (isFreeformDoc.value) {
    emitWrite("generate_freeform_points", { chapterKeys: keys, chapterKey: focusKey });
    return;
  }
  emitWizard({
    step: "study",
    wizard_command: "re_study_chapters",
    chapter_keys: keys,
    chapter_sequences: seqs,
    study_message: keys.length === 1 ? chapterLabel(chapters.value.find((c) => c.key === focusKey)) : `已选 ${keys.length} 章`,
    study_scope: "selected",
    locate_chapter_key: focusKey,
  });
}

async function runBulkWrite() {
  if (blockingLoad.value) return;
  const keys = orderedCheckedKeys();
  if (!keys.length) {
    ElMessage.info("请先勾选要写作的章节");
    return;
  }
  const writable = keys.filter((k) => {
    const ch = chapters.value.find((c) => String(c?.key || "") === k);
    if (!ch) return false;
    // 占位章是写作入口：交给后端撞到后弹「展开确认」，不能在这里当目录节点滤掉
    if (chapterIsPersistedMaterialsPlaceholder(ch)) return true;
    return !chapterIsStructure(ch) && !chapterNeedsStudy(ch);
  });
  if (!writable.length) {
    ElMessage.warning("勾选的章节还没有写作要点，请先分析后再写作");
    return;
  }
  if (writable.length < keys.length) {
    ElMessage.info(`已跳过 ${keys.length - writable.length} 章未分析内容，将写 ${writable.length} 章`);
  }
  if (!(await flushConfigBeforeWrite())?.ok) return;
  const focusKey = writable[0];
  selectChapter(focusKey, "preview", { mainView: "preview" });
  if (isSampleStudyDoc.value) {
    emitWrite("write_analyzed_only", buildWriteActionPayload(writable, focusKey));
    return;
  }
  emitWrite("start_writing", buildWriteActionPayload(writable, focusKey));
}
const selectedChapter = computed(
  () => displayChapters.value.find((ch) => ch?.key === selectedKey.value) || null
);

const selectedOutlineNode = computed(
  () => outlineNodes.value.find((ch) => String(ch?.key || "") === String(selectedKey.value || "")) || null
);

/**
 * 提交值：以**草稿**为准，绝不在草稿为空时回退大纲。
 * 回退会让「清空参考正文/说明」永远保存成旧值（清不掉的根因）。
 * 只有草稿从未被用户编辑过（未加载）才回退——用 clearedFields 区分。
 */
function effectiveChapterMetaField(field) {
  const raw = String(configDraft[field] ?? "");
  const locPlain = field === "reference_text" ? raw.replace(/<[^>]+>/g, " ").trim() : raw.trim();
  if (locPlain) return raw;
  // 用户已手动清空该字段：提交空串，禁止回退成大纲旧值
  if (chapterMetaCleared.has(field)) return "";
  return chapterMetaFromSources(field, {
    node: selectedOutlineNode.value,
    ch: selectedChapter.value,
    cfg: selectedChapter.value?.config,
  });
}

/** 用户在同一章上手动清空的 meta 字段（参考正文/说明） */
const chapterMetaCleared = new Set();
const chapterMetaClearedRev = ref(0);

function markChapterMetaCleared(field, cleared) {
  if (!field) return;
  const before = chapterMetaCleared.has(field);
  if (cleared) chapterMetaCleared.add(field);
  else chapterMetaCleared.delete(field);
  if (before !== chapterMetaCleared.has(field)) chapterMetaClearedRev.value += 1;
}

function resetChapterMetaCleared() {
  if (!chapterMetaCleared.size) return;
  chapterMetaCleared.clear();
  chapterMetaClearedRev.value += 1;
}

function patchSelectedOutlineMeta(field, value) {
  const key = String(selectedKey.value || "").trim();
  if (!key) return;
  const val = Array.isArray(value)
    ? value.map((x) => String(x ?? "").trim()).filter(Boolean)
    : String(value ?? "");
  const patch = (ch) => {
    if (String(ch?.key || "") !== key) return ch;
    const cfg = ch?.config && typeof ch.config === "object" ? ch.config : {};
    return { ...ch, [field]: val, config: { ...cfg, [field]: val } };
  };
  outlineNodes.value = outlineNodes.value.map(patch);
  extraChapters.value = extraChapters.value.map(patch);
}

/**
 * 检索词下拉选项：只列本章已用的检索词。
 * 跨章汇总会让下拉里混进别章的词，选中即串章；仍允许直接输入新词（tags 模式）。
 */
const keywordOptions = computed(() => {
  const key = String(selectedKey.value || "").trim();
  const node =
    outlineNodes.value.find((ch) => String(ch?.key || "") === key) ||
    extraChapters.value.find((ch) => String(ch?.key || "") === key) ||
    null;
  const config = node?.config && typeof node.config === "object" ? node.config : {};
  const seen = new Set();
  const options = [];
  const push = (value) => {
    const text = String(value ?? "").trim();
    if (!text || seen.has(text)) return;
    seen.add(text);
    options.push({ label: text, value: text });
  };
  for (const item of [...(node?.keywords || []), ...(config.keywords || [])]) push(item);
  return options;
});

/** 检索词：只读草稿，供顶部概况与保存时取值。 */
const configKeywordsDisplay = computed(() => keywordsToText(configDraft.keywords));

const configDescribesDisplay = computed({
  get() {
    // 纯文本输入框（仅目录节点/占位章用）：富文本在此降成纯文本展示。
    return describesPlainText(configDraft.describes);
  },
  set(v) {
    const next = String(v ?? "");
    configDraft.describes = next;
    markChapterMetaCleared("describes", !next.trim());
  },
});

/** 写作要求富文本编辑面：全章唯一真源。段落=怎么写，列表=写什么。 */
// 落盘基线：富文本的「已保存值」，用于判断是否脏
const configSpecBaseline = ref("");
const configSpecDisplay = computed({
  get() {
    return String(configDraft.describes ?? "");
  },
  set(v) {
    configDraft.describes = String(v ?? "");
    markChapterConfigDirty();
  },
});

/** 参考正文：绑定 HTML 草稿；空草稿不回退大纲（避免串章），分析落盘 / hydrate 会写入 */
const configReferenceDisplay = computed({
  get() {
    return String(configDraft.reference_text ?? "");
  },
  set(v) {
    const next = String(v ?? "");
    configDraft.reference_text = next;
    // 用户清空参考正文：记下「显式清空」，保存时提交空串而不是回退旧值
    markChapterMetaCleared("reference_text", !richTextNonempty(next));
  },
});

/** 写作进度页：检索/写作/检查步骤 */
const selectedChapterWriteProcess = computed(() => {
  const steps = selectedChapter.value?.steps;
  if (!Array.isArray(steps)) return [];
  return steps.filter((s) => {
    if (!s || !(s.step || s.step_label || s.note)) return false;
    const blob = `${s.note || ""}\n${(s.notes || []).join("\n")}\n${s.step_label || ""}`;
    if (/章节级检索词已停用/.test(blob)) return false;
    return true;
  });
});
/** 本章已关联的要素 id（章级 + 要点级） */
const selectedChapterLinkedElementIds = computed(() => {
  const chapterIds = selectedElementIds.value.map((id) => String(id || "").trim()).filter(Boolean);
  const pointIds = elementIdsFromPointItems(configDraft.point_items);
  return [...new Set([...chapterIds, ...pointIds])];
});

const selectedChapterHasLinkedElements = computed(
  () => selectedChapterLinkedElementIds.value.length > 0
);
const selectedChapterLinkedElementCount = computed(
  () => selectedChapterLinkedElementIds.value.length
);

/**
 * 写作/检索后「获取到的要素」：优先 element_results / evidence，再回落要素节点 result。
 * scope 区分章级与要点级。
 */
const selectedChapterObtainedElements = computed(() => {
  const ch = selectedChapter.value;
  const chapterIdSet = new Set(
    selectedElementIds.value.map((id) => String(id || "").trim()).filter(Boolean)
  );
  const pointIdSet = new Set(elementIdsFromPointItems(configDraft.point_items));
  const byId = new Map(
    (elementNodes.value || [])
      .map((el) => [String(el?.id || "").trim(), el])
      .filter(([id]) => id)
  );
  const rows = new Map();

  const upsert = (raw) => {
    if (!raw || typeof raw !== "object") return;
    let eid = String(raw.id || "").trim();
    if (eid.startsWith("el-el-")) eid = eid.slice(3);
    const name = humanLabel(
      raw.name,
      raw.point,
      byId.get(eid)?.name,
      eid
    ) || "要素";
    const pointKey = String(raw.point_id || raw.point_index || "").trim();
    const key = pointKey ? `${eid || name}::${pointKey}` : eid || `name:${name}`;
    const excerpt = String(raw.value || raw.excerpt || raw.result || "").trim();
    const query = String(raw.query || "").trim();
    const kind = String(raw.kind || raw.location || byId.get(eid)?.kind || "").trim();
    const slot_missing = Array.isArray(raw.slot_missing) ? raw.slot_missing : [];
    const scope =
      pointIdSet.has(eid) && !chapterIdSet.has(eid)
        ? "point"
        : chapterIdSet.has(eid)
          ? "chapter"
          : pointIdSet.has(eid)
            ? "point"
            : "chapter";
    const prev = rows.get(key);
    const ok = Boolean(raw.ok ?? excerpt);
    if (!prev) {
      rows.set(key, {
        id: eid || key,
        name,
        kind,
        query,
        excerpt: excerpt.slice(0, 800),
        ok,
        scope,
        slot_missing,
      });
      return;
    }
    rows.set(key, {
      ...prev,
      name: prev.name || name,
      kind: prev.kind || kind,
      query: prev.query || query,
      excerpt: prev.excerpt || excerpt.slice(0, 800),
      ok: prev.ok || ok,
      scope: prev.scope === "point" || scope === "point" ? prev.scope : scope,
      slot_missing: prev.slot_missing?.length ? prev.slot_missing : slot_missing,
    });
  };

  for (const row of ch?.element_results || []) upsert(row);
  for (const ev of ch?.evidence || []) {
    upsert({
      id: String(ev?.id || "").replace(/^el-/, "") || ev?.id,
      name: ev?.point || ev?.name,
      kind: ev?.location || ev?.kind,
      query: ev?.query,
      value: ev?.excerpt || ev?.value,
      ok: Boolean(String(ev?.excerpt || ev?.value || "").trim()),
    });
  }
  for (const eid of selectedChapterLinkedElementIds.value) {
    const el = byId.get(eid);
    if (!el) {
      upsert({ id: eid, name: eid, ok: false });
      continue;
    }
    upsert({
      id: eid,
      name: el.name,
      kind: el.kind,
      query: el.query,
      value: el.result,
      ok: Boolean(String(el.result || "").trim()),
    });
  }
  return [...rows.values()].sort((a, b) => {
    if (a.ok !== b.ok) return a.ok ? -1 : 1;
    if (a.scope !== b.scope) return a.scope === "chapter" ? -1 : 1;
    return String(a.name).localeCompare(String(b.name), "zh");
  });
});

const selectedChapterObtainedOkCount = computed(
  () => selectedChapterObtainedElements.value.filter((row) => row.ok).length
);

/** 上级节点选项：排除自身及子孙，避免成环 */
const configParentOptions = computed(() => {
  const selfKey = String(selectedKey.value || "").trim();
  const nodes = outlineNodes.value || [];
  if (!selfKey) {
    return nodes.filter((item) => String(item?.key || "").trim());
  }
  const children = new Map();
  for (const n of nodes) {
    const k = String(n?.key || "").trim();
    const p = String(n?.parent || "").trim();
    if (!k) continue;
    if (!children.has(p)) children.set(p, []);
    children.get(p).push(k);
  }
  const blocked = new Set([selfKey]);
  const stack = [selfKey];
  while (stack.length) {
    const cur = stack.pop();
    for (const child of children.get(cur) || []) {
      if (blocked.has(child)) continue;
      blocked.add(child);
      stack.push(child);
    }
  }
  const out = nodes.filter((item) => {
    const k = String(item?.key || "").trim();
    return k && !blocked.has(k);
  });
  const parentKey = String(
    selectedOutlineNode.value?.parent || configDraft.parent || ""
  ).trim();
  if (parentKey && !out.some((item) => String(item?.key || "").trim() === parentKey)) {
    const parentNode = nodes.find((n) => String(n?.key || "").trim() === parentKey);
    if (parentNode) {
      out.push(parentNode);
    } else {
      out.push({
        key: parentKey,
        sequence: String(selectedOutlineNode.value?.parent_sequence || "").trim(),
        title: String(selectedOutlineNode.value?.parent_sequence || parentKey),
      });
    }
  }
  return out;
});

const elementDialogVisible = ref(false);
const elementDraft = ref(null);
const elementEditorFromDoc = ref(false);
const elementExtraChapterKeys = ref([]);

const documentElementRows = computed(() =>
  (elementNodes.value || [])
    .map((el) => {
      const id = String(el?.id || "").trim();
      if (!id) return null;
      return {
        id,
        el,
        collected: Boolean(String(el?.library_item_id || "").trim()),
        name: String(el?.name || id).trim() || id,
        kindLabel: elementKindLabel(el?.kind),
        volatile: Boolean(el?.volatile),
        pending: Boolean(el?.volatile_pending),
      };
    })
    .filter(Boolean)
    // 变动要素置顶：每次写作前都要确认已更新，别埋在长列表里
    .sort((a, b) => Number(b.volatile) - Number(a.volatile))
);

async function confirmVolatileRow(row) {
  const tid = String(taskId.value || "").trim();
  const eid = String(row?.id || "").trim();
  if (!tid || !eid) return;
  const wid = String(currentWritingTaskId() || "").trim();
  const qs = wid && wid !== tid ? `?writing_task_id=${encodeURIComponent(wid)}` : "";
  try {
    await request(
      `/api/writing/tasks/${encodeURIComponent(tid)}/elements/volatile-confirm${qs}`,
      {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ element_ids: [eid] }),
      }
    );
    row.el.volatile_pending = false;
    // 与服务端一致：确认沿用会清空签名；本地不清，下次保存要素会把旧签名带回去
    row.el.volatile_sig_at_run = "";
    row.pending = false;
    ElMessage.success(`已确认沿用「${row.name}」`);
  } catch (error) {
    ElMessage.error(error?.message || "确认失败");
  }
}

/** 页签计数：要素未加载时用目录接口给的数量，加载后以实际条数为准 */
const elementCount = computed(() =>
  elementNodes.value.length || Number(elementCountHint.value || 0)
);

const documentElementExists = computed(() => {
  const id = String(elementDraft.value?.id || "").trim();
  return Boolean(id && elementNodes.value.some((el) => String(el?.id || "") === id));
});
const currentElementCollected = computed(() =>
  Boolean(String(elementDraft.value?.library_item_id || "").trim())
);
const elementDialogTitle = computed(() => {
  if (elementEditorFromDoc.value && !documentElementExists.value) return "新建本文档要素";
  const name = String(elementDraft.value?.name || "").trim();
  return name ? `要素 · ${name}` : "查看 / 修改要素";
});
const libraryPendingDialogVisible = ref(false);
const projectFolderIdsLocal = ref([]);
const projectFolderLabel = ref("");
const materialsPackIdLocal = ref("");
const materialsPack = ref(null);
// 资料池切分查看：打开时按当前绑定的包拉分片
const poolViewerOpen = ref(false);
const libraryPackOptions = ref([]);

/** 当前文档相关的待收录要素（按 task / writing / blueprint id 过滤） */
const pendingLibraryItems = computed(() => {
  const items = Array.isArray(props.elementLibraryPending) ? props.elementLibraryPending : [];
  const doc = activeDoc.value;
  const allowed = new Set(
    [doc?.taskId, doc?.writingTaskId, doc?.blueprintId]
      .map((x) => String(x || "").trim())
      .filter(Boolean)
  );
  const visible = items.filter((row) => {
    if (!row || typeof row !== "object") return false;
    if (String(row.element?.library_item_id || "").trim()) return false;
    if (!allowed.size) return true;
    return allowed.has(String(row.task_id || "").trim());
  });
  return visible;
});
/** 本文件要素节点里尚未挂 library_item_id 的（含蓝本自带未收集要素） */
const localUncollectedElements = computed(() =>
  (elementNodes.value || []).filter((el) => {
    if (!el || typeof el !== "object") return false;
    if (!String(el.id || "").trim()) return false;
    return !String(el.library_item_id || "").trim();
  })
);
/** 文档工作区文案：库蓝本是模版；有 writingTaskId 时操作落在副本 */
const docWorkspaceLabel = computed(() => {
  const doc = activeDoc.value;
  if (isFreeformSampleDoc.value) {
    return String(doc?.kindLabel || "无蓝本·依据样本").trim() || "无蓝本·依据样本";
  }
  const wid = String(doc?.writingTaskId || "").trim();
  if (isWritingCopyId(wid)) {
    // 父级 canSync 已含会话库蓝本兜底；本地再解析文档自身非 w* 源
    return props.canSyncToBlueprintLibrary || resolveLibraryBlueprintId(doc)
      ? "文档副本（源自蓝本模版）"
      : "文档副本";
  }
  return String(doc?.kindLabel || "文档").trim() || "文档";
});

/**
 * 同步 / 收录按「当前文档」判定（勿被会话 isFreeform 一刀切藏掉选用线同步）：
 * - 有写作副本 w* + 库蓝本源 → 同步到蓝本库（选用副本 / 收录后）
 * - 无蓝本·依据样本 / 尚未入库 → 收录到蓝本库
 */
const showSyncToBlueprintLibrary = computed(() => {
  // 父级已判定可同步（含收录后）→ 直接显示，勿被样本身份二次挡死
  if (props.canSyncToBlueprintLibrary) return true;
  if (isFreeformSampleDoc.value) return false;
  return hasWritingCopyWithLibrarySource(activeDoc.value);
});
const showSaveAsBlueprint = computed(
  () =>
    Boolean(props.canSaveAsBlueprint) &&
    !showSyncToBlueprintLibrary.value &&
    (!isBlueprintDoc.value || isFreeformSampleDoc.value)
);
const libraryPendingCard = computed(() => ({
  type: "element_library_pending",
  title: "收集要素到个人库",
  payload: {
    items: pendingLibraryItems.value,
    count: pendingLibraryItems.value.length,
    hint:
      "勾选要收入的要素；已入库的不会出现在列表。分类/标签/作用已带入时可直接收入。",
  },
}));

const collectElementsBusy = ref(false);
const collectingElementIds = ref(new Set());
const uncollectedDocumentElementCount = computed(() => localUncollectedElements.value.length);

function persistTidForLibrary() {
  return String(
    materialsPackTargetTid.value ||
    activeDoc.value?.writingTaskId ||
    activeDoc.value?.taskId ||
    activeDoc.value?.blueprintId ||
    ""
  ).trim();
}

function markCollectingIds(ids, on) {
  const next = new Set(collectingElementIds.value);
  for (const raw of ids || []) {
    const id = String(raw || "").trim();
    if (!id) continue;
    if (on) next.add(id);
    else next.delete(id);
  }
  collectingElementIds.value = next;
}

function applyCollectedLibraryIds(elements, items) {
  const lids = (items || []).map((it) => String(it?.id || "").trim()).filter(Boolean);
  if (!lids.length) return;
  const idSet = new Set(
    (elements || []).map((el) => String(el?.id || "").trim()).filter(Boolean)
  );
  let i = 0;
  elementNodes.value = (elementNodes.value || []).map((el) => {
    const id = String(el?.id || "").trim();
    if (!idSet.has(id)) return el;
    const lid = lids[i++];
    if (!lid) return el;
    if (String(elementDraft.value?.id || "") === id) {
      elementDraft.value = { ...elementDraft.value, library_item_id: lid };
    }
    return { ...el, library_item_id: lid };
  });
}

async function collectDocumentElements(elements) {
  const rows = (elements || []).filter((el) => {
    if (!el || typeof el !== "object") return false;
    if (!String(el.id || "").trim()) return false;
    return !String(el.library_item_id || "").trim();
  });
  if (!rows.length) {
    ElMessage.info("没有可收录的要素");
    return;
  }
  if (rows.some((el) => !String(el.name || "").trim())) {
    ElMessage.warning("要素名称不能为空，请先保存名称再收录");
    return;
  }
  const tid = persistTidForLibrary();
  if (!tid) {
    ElMessage.warning("当前文档还没有可收录的任务");
    return;
  }
  const ids = rows.map((el) => String(el.id));
  markCollectingIds(ids, true);
  collectElementsBusy.value = true;
  try {
    const data = await request("/api/writing/element-library/import-batch", {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({
        session_id: String(props.sessionId || "").trim(),
        force: false,
        entries: rows.map((el) => ({
          task_id: tid,
          element: el,
          name: String(el.name || "").trim(),
          category: String(el.category || "").trim(),
          tags: Array.isArray(el.tags) ? el.tags : [],
          purpose: String(el.purpose || "").trim(),
        })),
      }),
    });
    const n = Number(data?.imported || 0);
    if (n > 0) {
      ElMessage.success(n === 1 ? "已收录到个人要素库" : `已收录 ${n} 个要素到个人要素库`);
      applyCollectedLibraryIds(rows, data?.items);
      emit("library-pending-changed");
      void loadFullOutline({ force: true });
    }
    if ((data?.conflicts || []).length) {
      ElMessage.warning("部分要素与库中名称+分类+标签重复，请修改后再收录");
    } else if (!n) {
      ElMessage.info("没有要素被收录");
    }
  } catch (error) {
    ElMessage.error(error?.message || "收录失败");
  } finally {
    markCollectingIds(ids, false);
    collectElementsBusy.value = false;
  }
}

function collectDocumentElement(el) {
  return collectDocumentElements([el]);
}

function collectUncollectedDocumentElements() {
  return collectDocumentElements(localUncollectedElements.value);
}

function onLibraryPendingDialogClosed() {
  /* keep queue; parent refreshes via library-pending-changed */
}

function onLibraryPendingCardChanged(payload) {
  emit("library-pending-changed", payload);
  if (payload?.saved_config) {
    void loadFullOutline({ force: true });
  }
  const removed = Array.isArray(payload?.element_ids)
    ? payload.element_ids.map((x) => String(x || "").trim()).filter(Boolean)
    : [];
  if (removed.length) {
    const drop = new Set(removed);
    elementNodes.value = (elementNodes.value || []).filter(
      (el) => !drop.has(String(el?.id || ""))
    );
    void loadFullOutline({ force: true });
  }
}

function onLibraryPendingDone() {
  libraryPendingDialogVisible.value = false;
  emit("library-pending-changed");
}

const projectFoldersTargetTid = computed(() => {
  const wid = String(activeDoc.value?.writingTaskId || "").trim();
  if (wid) return wid;
  const tid = String(activeDoc.value?.taskId || "").trim();
  // 写作任务 id 通常以 w 开头；蓝本 bp 上也可预选，开写时带入会话
  if (tid && /^w/i.test(tid)) return tid;
  return tid || String(activeDoc.value?.blueprintId || "").trim();
});
/** 资料包正式绑定目标：写作文档 id（开写后） */
const materialsPackTargetTid = computed(() => sessionWritingTaskId(activeDoc.value));
/** 开写前预建的资料包：可展示/改槽位，正式绑定仍等开写 */
const pendingMaterialsPackIdLocal = computed(() =>
  String(props.pendingMaterialsPackId || "").trim()
);
const materialsPackPreviewMode = computed(
  () => !materialsPackTargetTid.value && Boolean(pendingMaterialsPackIdLocal.value)
);
const canEditProjectFolders = computed(() => Boolean(projectFoldersTargetTid.value));
/** 开写前蓝本/大纲窗也可预建（写入会话 pending）；不依赖要素是否已有 file_slot。 */
const canEditMaterialsPack = computed(() => {
  if (materialsPackTargetTid.value || pendingMaterialsPackIdLocal.value) return true;
  if (isSampleStudyDoc.value) return true;
  const kind = String(activeDoc.value?.kind || "").trim();
  return kind === "outline" || kind === "writing" || kind === "task";
});
/** 文档窗始终展示资料包条：蓝本目录态不再整块隐藏。 */
const showMaterialsPackPanel = computed(() => {
  if (canEditMaterialsPack.value) return true;
  if (isSampleStudyDoc.value) return true;
  return Boolean(materialsPackIdLocal.value || materialsPack.value);
});
/** 蓝本视图且尚无预建包：补充 file_slot 提示（面板本身已始终可显）。 */
const showMaterialsPackBlueprintHint = computed(() => {
  if (materialsPackTargetTid.value || pendingMaterialsPackIdLocal.value) return false;
  if (!isBlueprintDoc.value) return false;
  if (materialsPackIdLocal.value) return false;
  return (elementNodes.value || []).some((el) => {
    if (String(el?.kind || "").trim() !== "file_slot") return false;
    return Array.isArray(el?.file_slots) && el.file_slots.length > 0;
  });
});
const projectFolderLabelDisplay = computed(() => {
  if (projectFolderLabel.value) return projectFolderLabel.value;
  return folderLabelFromTree(projectFolderIdsLocal.value);
});

/** 无显式 label 时按已选数量兜底，避免 emitWrite 引用未定义函数 */
function folderLabelFromTree(ids = []) {
  const list = (Array.isArray(ids) ? ids : [])
    .map((x) => String(x || "").trim())
    .filter(Boolean);
  if (!list.length) return "";
  return list.length === 1 ? "已选 1 项" : `已选 ${list.length} 项`;
}
const materialsPackLabelDisplay = computed(() => {
  if (materialsPack.value?.name) return materialsPack.value.name;
  return materialsPackIdLocal.value || "";
});
/** 要素上的引用槽位（仅作补充展示；资料包 schema 才是槽位真源） */
const materialsSlotSchemaFromElements = computed(() => {
  const byNo = new Map();
  for (const el of elementNodes.value || []) {
    if (String(el?.kind || "").trim() !== "file_slot") continue;
    for (const slot of el.file_slots || []) {
      // 未编号槽位不是 1 号槽：跳过，别让要素展示成接到了别人的文件
      const no = Number(slot?.no) > 0 ? Number(slot.no) : 0;
      if (no < 1) continue;
      const prev = byNo.get(no) || { no, name: "" };
      const name = String(slot?.name || "").trim();
      if (name) prev.name = name;
      byNo.set(no, prev);
    }
  }
  return [...byNo.values()].sort((a, b) => a.no - b.no);
});
/** @deprecated 兼容旧调用名：现以资料包 schema 为主 */
const materialsSlotSchema = materialsSlotSchemaFromElements;

/** 要素配置：下拉可选的资料包槽位 */
const packSlotSelectOptions = computed(() => {
  const byNo = new Map();
  for (const s of materialsPack.value?.slot_schema || []) {
    const no = Number(s?.no) > 0 ? Number(s.no) : 0;
    if (no < 1) continue;
    byNo.set(no, { no, name: String(s?.name || "").trim() });
  }
  const ordered = [];
  const seen = new Set();
  for (const r of materialsSlotRows.value || []) {
    const no = Number(r?.no) > 0 ? Number(r.no) : 0;
    if (no < 1 || seen.has(no)) continue;
    const prev = byNo.get(no) || { no, name: "" };
    if (!prev.name && r.name) prev.name = String(r.name).trim();
    ordered.push(prev);
    seen.add(no);
  }
  for (const [no, opt] of byNo) {
    if (seen.has(no)) continue;
    ordered.push(opt);
  }
  return ordered;
});

const materialsSlotRows = computed(() => {
  const fills = new Map(
    (materialsPack.value?.slots_fill || []).map((f) => [Number(f.slot_no) || 0, f])
  );
  // 资料包 slot_schema 优先；要素引用仅补名称，不决定能否配置/上传
  const packSchema = Array.isArray(materialsPack.value?.slot_schema)
    ? materialsPack.value.slot_schema
    : [];
  const byNo = new Map();
  for (const s of packSchema) {
    const no = Number(s?.no) > 0 ? Number(s.no) : 0;
    if (no < 1) continue;
    byNo.set(no, {
      no,
      name: String(s?.name || ""),
    });
  }
  // 要素只补充编号/名称到展示
  for (const s of materialsSlotSchemaFromElements.value) {
    const no = Number(s?.no) > 0 ? Number(s.no) : 0;
    if (no < 1) continue;
    const prev = byNo.get(no) || { no, name: "" };
    if (!prev.name && s.name) prev.name = String(s.name);
    byNo.set(no, prev);
  }
  for (const no of fills.keys()) {
    if (no > 0 && !byNo.has(no)) byNo.set(no, { no, name: "", query: "" });
  }
  const orderRaw = Array.isArray(materialsPack.value?.slot_order)
    ? materialsPack.value.slot_order
    : [];
  const ordered = [];
  const seen = new Set();
  for (const item of orderRaw) {
    const no = Number(item) || 0;
    if (no < 1 || !byNo.has(no) || seen.has(no)) continue;
    ordered.push(byNo.get(no));
    seen.add(no);
  }
  for (const no of [...byNo.keys()].sort((a, b) => a - b)) {
    if (!seen.has(no)) ordered.push(byNo.get(no));
  }
  return ordered.map((def) => {
    const fill = fills.get(def.no);
    return {
      no: def.no,
      name: def.name,
      query: "",
      file_name: fill?.file_name || "",
      file_id: fill?.file_id || "",
      parse_status: String(fill?.parse_status || "").trim(),
      parse_error: String(fill?.parse_error || "").trim(),
    };
  });
});

function packSchemaPayloadFromRows(rows) {
  // 资料包 schema 不落检索词；顺序跟当前展示（slot_order），第一次保存不要改成按编号升序
  return (rows || [])
    .map((r) => ({
      no: Number(r?.no) > 0 ? Number(r.no) : 0,
      name: String(r?.name || "").trim(),
      query: "",
    }))
    .filter((r) => r.no > 0);
}

const selectedElementIds = computed(() => {
  void bindingRevision.value;
  const node = selectedOutlineNode.value;
  const ch = selectedChapter.value;
  const key = String(selectedKey.value || node?.key || ch?.key || "").trim();
  // 显式 pending（含空列表 = 取消章级关联）为完整列表，禁止与进度卡旧 ids 并集
  if (key && pendingChapterElementIds.has(key)) {
    return unionElementIds(pendingChapterElementIds.get(key));
  }
  // 回显只认章级 element_ids / pending；勿用 ForPersist 按要点行剔除，否则刚关联的章级会被「碰巧同 id 的要点」吞掉
  return unionElementIds(node?.element_ids, ch?.element_ids, ch?.config?.element_ids);
});

/** 配置完成后在基本/内容 Tab 顶部展示章节说明与要点关联概况 */
const configChapterMetaBanner = computed(() => {
  if (configDraft.materials_expand) {
    const lines = [];
    const kws = keywordsToText(configDraft.keywords) || configKeywordsDisplay.value;
    lines.push(
      kws.trim()
        ? `关键词：${kws.replace(/\n+/g, "、").slice(0, 120)}${kws.length > 120 ? "…" : ""}`
        : "关键词：尚未填写"
    );
    const elN = configChapterElements.value.length;
    lines.push(elN ? `关联要素：${elN} 个（展开资料）` : "关联要素：尚未关联");
    const d = describesPlainText(effectiveChapterMetaField("describes"));
    lines.push(
      d
        ? `辅助提示：${d.slice(0, 160)}${d.length > 160 ? "…" : ""}`
        : "辅助提示：尚未填写"
    );
    lines.push("点「开始写本章」：检索 → 提目录 → 可选分析 → 续写");
    return lines;
  }
  if (configDraft.structure_only) {
    const d = describesPlainText(effectiveChapterMetaField("describes"));
    return d ? [`目录说明：${d.slice(0, 200)}${d.length > 200 ? "…" : ""}`] : ["目录节点：可在下方填写节点说明"];
  }
  const lines = [];
  lines.push(`写作策略：${composeLabel(configDraft.compose, { presence: configDraft.presence })}`);
  const describes = describesPlainText(effectiveChapterMetaField("describes"));
  if (describes) {
    lines.push(
      `写作要求：${describes.slice(0, 160)}${describes.length > 160 ? "…" : ""}`
    );
  } else {
    lines.push("写作要求：尚未填写，可手动填写或点「分析本章」自动生成");
  }
  const chapterElCount = configChapterElements.value.length;
  lines.push(
    chapterElCount
      ? `章节要素：${chapterElCount} 个（整章引用）`
      : "章节要素：尚未关联（整章检索/写作用）"
  );
  const total = configDraft.point_items.length;
  if (total) {
    let linked = 0;
    let open = 0;
    for (const row of configDraft.point_items) {
      if (rowNeedsPointAssociate(row)) open += 1;
      else if (String(row?.element_id || "").trim()) linked += 1;
    }
    lines.push(
      `写作要点：共 ${total} 条，要点要素 ${linked} 条${open ? `，待关联 ${open} 条` : ""}`
    );
  }
  return lines;
});

/** 章级关联：来自 chapter.element_ids（与要点行上的 element_id 分开展示） */
const configChapterElements = computed(() => {
  void bindingRevision.value;
  const byId = new Map(elementNodes.value.map((el) => [String(el?.id || ""), el]));
  return selectedElementIds.value.map((id) => {
    const eid = String(id || "").trim();
    if (!eid) return null;
    return byId.get(eid) || { id: eid, name: eid, kind: "fixed", value: "" };
  }).filter(Boolean);
});

function associateChapterElements() {
  // 打开章级面板前清掉要点残留，避免后续回写串到要点
  pendingPointItemLink.value = null;
  emitWrite("associate_elements", { associateScope: "chapter" });
}

/** 引用章节正文的树：按目录层级生成 [{key,label,children}] */
const elementRefChapterTree = computed(() => {
  const rows = outlineNodes.value || [];
  if (!rows.length) return [];
  const byKey = new Map(
    rows.filter((r) => String(r?.key || "").trim()).map((r) => [String(r.key).trim(), { ...r }])
  );
  const roots = [];
  for (const row of rows) {
    const key = String(row?.key || "").trim();
    if (!key) continue;
    const node = byKey.get(key);
    const parent = String(row?.parent || "").trim();
    node.label = chapterLabel(row) || String(row?.title || key);
    node.children = [];
    if (parent && byKey.has(parent) && parent !== key) {
      byKey.get(parent).children.push(node);
    } else {
      roots.push(node);
    }
  }
  return roots;
});

const elementRefTargetOptions = computed(() => {
  if (!elementDraft.value) return [];
  const selfId = String(elementDraft.value.id || "");
  return elementNodes.value
    .filter((item) => String(item?.id || "") !== selfId)
    .map((item) => ({
      value: item.id,
      label: `${item.name || item.id}（${elementKindLabel(item.kind)}）`,
    }));
});

function isSelectedConfigChapter(ch) {
  const key = String(ch?.key || "").trim();
  return Boolean(key) && key === String(selectedKey.value || "").trim();
}

function chapterHasPoints(ch) {
  // 当前编辑草稿优先：刚取消「仅目录」或改过要点时，按钮立刻按草稿态刷新
  if (isSelectedConfigChapter(ch) && !configDraft.structure_only) {
    if (configDraft.point_items.some((row) => String(row?.text || "").trim())) return true;
  }
  const node = outlineNodes.value.find((n) => String(n?.key || "") === String(ch?.key || ""));
  // 空数组 [] 在 JS 里是 truthy，不能用 || 链，否则会挡住 config.points
  return (
    pickRicherList(node?.points, pickRicherList(ch?.points, ch?.config?.points)).length > 0
  );
}

function chapterPointItemsForState(ch) {
  if (isSelectedConfigChapter(ch) && !configDraft.structure_only) {
    return Array.isArray(configDraft.point_items) ? configDraft.point_items : [];
  }
  const node = outlineNodes.value.find((n) => String(n?.key || "") === String(ch?.key || ""));
  return pointItemsFromChapter(node, ch, ch?.config);
}

/** 仍有待补且未关联有效要素的要点行 */
function chapterHasUnlinkedSupplementPoints(ch) {
  if (!ch || chapterIsStructure(ch) || !chapterHasPoints(ch)) return false;
  for (const row of chapterPointItemsForState(ch)) {
    if (rowNeedsPointAssociate(row)) return true;
  }
  return false;
}

/** 与后端 is_chapter_analyzed 对齐：要点/检索词/简述/参考正文任一齐了即算已分析 */
function chapterIsStudied(ch) {
  if (!ch || chapterIsStructure(ch)) return true;
  if (chapterHasPoints(ch)) return true;
  const node = outlineNodes.value.find((n) => String(n?.key || "") === String(ch?.key || ""));
  if (isSelectedConfigChapter(ch) && !configDraft.structure_only) {
    if (String(configDraft.describes || "").trim()) return true;
    if (String(configDraft.reference_text || "").trim()) return true;
  }
  const keywords = pickRicherList(
    node?.keywords,
    pickRicherList(ch?.keywords, ch?.config?.keywords)
  );
  if (keywords.length) return true;
  const describes = pickRicherText(
    node?.describes,
    pickRicherText(ch?.describes, ch?.config?.describes)
  );
  if (String(describes || "").trim()) return true;
  const reference = pickRicherText(
    node?.reference_text,
    pickRicherText(ch?.reference_text, ch?.config?.reference_text)
  );
  if (String(reference || "").trim()) return true;
  const blocks = node?.content_blocks || ch?.content_blocks || ch?.config?.content_blocks;
  if (Array.isArray(blocks) && blocks.length > 0) return true;
  // 目录列表不带宽字段：本地尚未取到本章配置时，按服务端「是否已分析」判定，
  // 否则整棵树都会被当成未分析（「继续分析未完成 · N 章」）
  if (node?.config_loaded === false) return Boolean(node.studied);
  return false;
}

function chapterIsMaterialsExpand(ch) {
  if (!ch) return false;
  if (isSelectedConfigChapter(ch)) {
    return Boolean(configDraft.materials_expand);
  }
  const node = outlineNodes.value.find((n) => String(n?.key || "") === String(ch?.key || ""));
  return Boolean(
    node?.materials_expand ?? ch?.materials_expand ?? ch?.config?.materials_expand
  );
}

function chapterIsPlaceholderOutline(ch) {
  if (!ch) return false;
  // 「占」仅资料占位章；structure_only 目录章不是占位
  return chapterIsMaterialsPlaceholder(ch);
}

function chapterIsPersistedMaterialsPlaceholder(ch) {
  if (!ch) return false;
  if (chapterIsMaterialsExpandGenerated(ch)) return false;
  if (isPersistedPlaceholderRow(ch)) return true;
  const node = outlineNodes.value.find((n) => String(n?.key || "") === String(ch?.key || ""));
  const mx = Boolean(
    node?.materials_expand ?? ch?.materials_expand ?? ch?.config?.materials_expand
  );
  const gen = Boolean(
    node?.materials_expand_generated ??
    ch?.materials_expand_generated ??
    ch?.config?.materials_expand_generated
  );
  return mx && !gen;
}

/** 资料占位壳：写作由对话确认卡处理；配置中勾选占位仍可在当前章编辑 */
function chapterIsMaterialsPlaceholder(ch) {
  if (!ch) return false;
  if (chapterIsPersistedMaterialsPlaceholder(ch)) return true;
  return Boolean(isSelectedConfigChapter(ch) && configDraft.materials_expand);
}

/** 仅拓扑等聚合视图剔除占位壳；左侧章树须保留占位章节点 */
function omitDocWindowPlaceholderChapters(list) {
  const rows = Array.isArray(list) ? list : [];
  if (!rows.some((ch) => chapterIsPersistedMaterialsPlaceholder(ch))) return rows;
  const hidden = new Set(
    rows
      .filter((ch) => chapterIsPersistedMaterialsPlaceholder(ch))
      .map((ch) => String(ch?.key || "").trim())
      .filter(Boolean)
  );
  const byKey = new Map(
    rows.map((ch) => [String(ch?.key || "").trim(), ch]).filter(([k]) => k)
  );
  return rows
    .filter((ch) => !hidden.has(String(ch?.key || "").trim()))
    .map((ch) => {
      let parent = String(ch?.parent || "").trim();
      let guard = 0;
      while (parent && hidden.has(parent) && guard++ < 32) {
        parent = String(byKey.get(parent)?.parent || "").trim();
      }
      if (parent && hidden.has(parent)) parent = "";
      if (parent === String(ch?.parent || "").trim()) return ch;
      return { ...ch, parent };
    });
}

function chapterIsMaterialsExpandGenerated(ch) {
  if (!ch || chapterIsMaterialsExpand(ch)) return false;
  const node = outlineNodes.value.find((n) => String(n?.key || "") === String(ch?.key || ""));
  return Boolean(
    node?.materials_expand_generated ??
    ch?.materials_expand_generated ??
    ch?.config?.materials_expand_generated
  );
}

function placeholderOutlineTooltip() {
  return "资料占位章：不占正文序号（目录显示「占位」）；可反复从此处展开，仅「扩」标章节为扩展写入";
}

function materialsExpandGeneratedTooltip() {
  return "资料展开自动生成：可在本文档写作，不参与收录/同步到蓝本库";
}

function chapterIsStructure(ch) {
  // 占位章 / 仅目录节点：不写正文、不配写作准备
  if (chapterIsMaterialsExpand(ch)) return true;
  // 勾选「仅目录节点」以草稿为准，取消后立刻露出分析/关联要素，不必先点保存
  if (isSelectedConfigChapter(ch)) {
    return Boolean(configDraft.structure_only);
  }
  const node = outlineNodes.value.find((n) => String(n?.key || "") === String(ch?.key || ""));
  // 勿用 ||：structure_only=false 会被旧 true 盖回
  return Boolean(node?.structure_only ?? ch?.structure_only ?? ch?.config?.structure_only);
}

function chapterNeedsStudy(ch) {
  if (!ch || chapterIsStructure(ch)) return false;
  return !chapterIsStudied(ch);
}

/** 「先写已分析」的候选：已分析写作章 + 资料展开占位章（写作入口）。
    占位章不参与分析，但必须先留在写作列表里，后端撞到它才会弹展开确认并续写（P126）。 */
function chapterWritableAfterStudy(ch) {
  if (!ch) return false;
  if (chapterIsPersistedMaterialsPlaceholder(ch)) return true;
  return !chapterIsStructure(ch) && !chapterNeedsStudy(ch);
}

function chapterHasDraft(ch) {
  if (!ch) return false;
  if (chapterDraftPlain(ch)) return true;
  if (ch.has_draft && chapterDraftPlain(ch)) return true;
  const st = String(ch.status || "").trim();
  if (
    (st === "confirmed" || st === "awaiting_confirm" || st === "needs_human") &&
    chapterDraftPlain(ch)
  ) {
    return true;
  }
  if (Number(ch.revision_count || 0) > 0 && chapterDraftPlain(ch)) return true;
  // 当前选中章：编辑区已有正文也算已写作（进度卡可能已滑走）
  if (String(ch.key || "") === String(selectedKey.value || "")) {
    const html = String(props.draftText || "");
    if (html.replace(/<[^>]+>/g, "").trim()) return true;
  }
  return false;
}

/** 列表接口只带 has_draft 标志不带正文，标签判定不能像 chapterHasDraft 那样要求文本 */
function chapterWrittenByFlag(ch) {
  if (!ch) return false;
  return Boolean(
    ch.has_draft === true ||
      ch.has_draft === "true" ||
      ch.has_body === true ||
      ch.has_body === "true" ||
      ch.draft_preview ||
      chapterDraftPlain(ch)
  );
}

function chapterWriteStatusLabel(ch) {
  if (!ch) return "";
  const st = String(ch.status || "").trim();
  const written = chapterHasDraft(ch) || chapterWrittenByFlag(ch);
  if (["searching", "writing", "checking", "running"].includes(st)) {
    // 不显示「写作中」这类中间态：已经写出正文就标已写作，否则留空
    return written ? "已写作" : "";
  }
  if (st === "awaiting_confirm" || st === "confirmed") {
    return written ? "已写作" : "正文未生成";
  }
  if (st === "needs_human") {
    return written ? "已写作" : "待完善";
  }
  if (st === "skipped") return statusLabel(st) || "已跳过";
  if (written) return "已写作";
  if (ch.status_label && st && st !== "pending") {
    if (String(ch.status_label).includes("待重写")) return chapterHasDraft(ch) ? "已写作" : ch.status_label;
    return ch.status_label;
  }
  return "";
}

function chapterIsAnalyzing(ch) {
  const key = String(ch?.key || "").trim();
  if (!key || !props.opsLocked) return false;
  if (analyzingKey.value && analyzingKey.value === key) return true;
  return Boolean(ch?.is_running) && String(props.opsLockLabel || "").includes("分析");
}

/** 资料包已填充且有文件的槽位编号 */
function materialsFilledSlotNos() {
  const fills = materialsPack.value?.slots_fill || [];
  const nos = new Set();
  for (const f of fills) {
    const no = Number(f?.slot_no) || 0;
    if (no < 1) continue;
    if (String(f?.file_id || f?.source_path || f?.file_name || "").trim()) nos.add(no);
  }
  return nos;
}

/** 资料包已规划的槽位编号（schema ∪ 已有填充记录） */
function materialsSchemaSlotNos() {
  const nos = new Set();
  for (const s of materialsPack.value?.slot_schema || []) {
    const no = Number(s?.no) || 0;
    if (no > 0) nos.add(no);
  }
  for (const f of materialsPack.value?.slots_fill || []) {
    const no = Number(f?.slot_no) || 0;
    if (no > 0) nos.add(no);
  }
  return nos;
}

function chapterLinkedFileSlotElements(ch) {
  const key = String(ch?.key || "").trim();
  const node = key
    ? outlineNodes.value.find((n) => String(n?.key || "") === key)
    : null;
  const ids = unionElementIds(
    node?.element_ids,
    ch?.element_ids,
    ch?.config?.element_ids,
    key ? pendingChapterElementIds.get(key) : null
  );
  if (!ids.length) return [];
  const byId = new Map(
    (elementNodes.value || []).map((el) => [String(el?.id || ""), el])
  );
  return ids
    .map((id) => byId.get(String(id)))
    .filter((el) => el && String(el.kind || "").trim() === "file_slot");
}

/** 本章引用了资料包中不存在的槽位（仅编号不存在；未上传不报警） */
function chapterSlotGaps(ch) {
  const els = chapterLinkedFileSlotElements(ch);
  if (!els.length) return [];
  const packId = String(materialsPackIdLocal.value || materialsPack.value?.id || "").trim();
  const schema = materialsSchemaSlotNos();
  const gaps = [];
  const seen = new Set();
  for (const el of els) {
    const slots = Array.isArray(el.file_slots) ? el.file_slots : [];
    for (const slot of slots) {
      const no = Number(slot?.no) || 0;
      if (no < 1) continue;
      // 未绑包：引用的槽位视为在资料包侧不存在
      const missing = !packId || !schema.has(no);
      if (!missing) continue;
      const tag = `槽${no}·资料包无此槽位`;
      if (seen.has(tag)) continue;
      seen.add(tag);
      gaps.push(tag);
    }
  }
  return gaps;
}

function chapterSlotMisaligned(ch) {
  return chapterSlotGaps(ch).length > 0;
}

function chapterSlotWarnTitle(ch) {
  const gaps = chapterSlotGaps(ch);
  if (!gaps.length) return "";
  return `引用的槽位在资料包中不存在：${gaps.join("；")}`;
}

function chapterTreeTitle(ch) {
  const base = chapterLabel(ch);
  const warn = chapterSlotWarnTitle(ch);
  return [base, warn].filter(Boolean).join("\n");
}

function chapterStateLabel(ch) {
  if (!ch) return "";
  if (chapterIsMaterialsExpand(ch)) return "占位章";
  if (chapterIsStructure(ch)) return "目录节点";
  if (chapterIsAnalyzing(ch)) return "分析中";
  if (!outlineConfirmed.value && (isSampleStudyDoc.value || isFreeformDoc.value)) return "待确认目录";
  // 已写 / 写作中优先于「已配要点」「已分析」
  const writeLabel = chapterWriteStatusLabel(ch);
  if (writeLabel) return writeLabel;
  if (ch.is_next && !chapterHasDraft(ch)) return "待开写";
  if (isFreeformDoc.value) {
    if (chapterNeedsStudy(ch)) return "待配要点";
    if (chapterHasPoints(ch)) {
      return "已配要点";
    }
  }
  if (chapterNeedsStudy(ch) && isSampleStudyDoc.value) return "待分析";
  if (chapterHasPoints(ch) && isSampleStudyDoc.value) return "已分析";
  return "";
}

function chapterStateTone(ch) {
  if (!ch) return "";
  if (chapterIsStructure(ch)) return "muted";
  if (chapterIsAnalyzing(ch)) return "run";
  if (!outlineConfirmed.value && (isSampleStudyDoc.value || isFreeformDoc.value)) return "ready";
  const st = String(ch.status || "").trim();
  if (["searching", "writing", "checking", "running"].includes(st) || ch.is_running) {
    return statusTone(st || "writing");
  }
  if (
    st === "awaiting_confirm" ||
    st === "confirmed" ||
    st === "needs_human" ||
    chapterHasDraft(ch)
  ) {
    return "ok";
  }
  if (ch.is_next && !chapterHasDraft(ch)) return "ready";
  if (isFreeformDoc.value) {
    if (chapterNeedsStudy(ch)) return "study";
    if (chapterHasPoints(ch)) return "ok";
  }
  if (chapterNeedsStudy(ch) && isSampleStudyDoc.value) return "study";
  if (chapterHasPoints(ch) && isSampleStudyDoc.value) return "ok";
  return statusTone(st);
}

function chapterWriteScoreLine(ch) {
  if (!ch || chapterIsStructure(ch)) return "";
  const score = Number(ch.check_score || 0);
  const rev = Number(ch.revision_count || 0);
  const maxRev = Number(ch.max_revisions || 5);
  const parts = [];
  if (rev > 0) parts.push(`重试 ${rev}/${maxRev}`);
  if (score > 0) {
    // 重写依据是「有无重大缺陷」，分数只作参考，不与阈值比较
    parts.push(`评分 ${score}${ch.check_below_threshold ? " 有重大缺陷" : " 无重大缺陷"}`);
  }
  return parts.join(" · ");
}

function appendChapterWriteActions(acts, ch) {
  if (!ch || chapterIsStructure(ch)) return acts;
  const st = String(ch.status || "");
  if (["searching", "writing", "checking", "running"].includes(st)) {
    // 写作进行中不提供单章操作：暂停写作是任务级动作，不在章节配置区出现
    return acts;
  }
  // 已写作的章始终给重写入口：草稿正文在软刷新后可能丢失，只要状态仍是
  // 「待确认 / 已确认 / 待人工」就按已写作处理，不因 draft 字段缺失退回「先分析」
  const writtenStatuses = ["awaiting_confirm", "confirmed", "needs_human", "written"];
  const hasBody = ch.has_body === true || ch.has_body === "true";
  if (
    chapterHasDraft(ch) ||
    hasBody ||
    ch.has_draft ||
    Boolean(ch.draft_preview) ||
    writtenStatuses.includes(st)
  ) {
    acts.push({ id: "retry", label: "重写本章", primary: true, writeMode: "rewrite" });
    return acts;
  }
  if (chapterNeedsStudy(ch)) return acts;
  // 未写作且已分析：默认先保存章节配置，再开始写作
  acts.push({ id: "retry", label: "开始写本章", primary: true, writeMode: "start" });
  return acts;
}

const unstudiedCount = computed(
  () => outlineNodes.value.filter((ch) => chapterNeedsStudy(ch)).length
);

/** 尚无章节时不展示确认/重提目录等阶段按钮 */
const hasOutlineChapters = computed(
  () => outlineNodes.value.length > 0 || chapters.value.length > 0
);

/** 文档级：按蓝本/写作阶段显示 */
const phaseActions = computed(() => {
  const acts = [];
  if (!taskId.value) return acts;
  if (isSampleStudyDoc.value) {
    const allowSampleRollback =
      isFreeformSampleDoc.value ||
      String(activeDoc.value?.wizardMode || activeDoc.value?.mode || "").trim() !==
      "selected";
    if (!hasOutlineChapters.value) {
      if (allowSampleRollback && String(activeDoc.value?.wizardStep || "").trim()) {
        acts.push({ id: "re_upload", label: "重新上传样板" });
      }
      return acts;
    }
    if (!outlineConfirmed.value) {
      acts.push({ id: "confirm_outline", label: "确认目录", primary: true });
      if (allowSampleRollback) {
        acts.push({ id: "re_upload", label: "重新上传样板" });
        acts.push({ id: "re_extract", label: "重新提取目录" });
      }
    } else if (unstudiedCount.value > 0) {
      acts.push({
        id: "study_all",
        label: `继续分析未完成 · ${unstudiedCount.value}章`,
        primary: true,
      });
      const studied = outlineNodes.value.filter((ch) =>
        chapterWritableAfterStudy(ch)
      ).length;
      if (studied > 0) {
        acts.push({ id: "write_analyzed", label: `先写已分析 · ${studied}章` });
      }
      if (allowSampleRollback) {
        acts.push({ id: "re_upload", label: "重新上传样板" });
        acts.push({ id: "re_extract", label: "重新提取目录" });
      }
    } else {
      acts.push({ id: "write_analyzed", label: "开始写作（已分析章节）", primary: true });
      acts.push({ id: "start_writing", label: "开始写作" });
      acts.push({ id: "study_all", label: "重新分析全部", primary: false });
      if (allowSampleRollback) {
        acts.push({ id: "re_upload", label: "重新上传样板" });
        acts.push({ id: "re_extract", label: "重新提取目录" });
      }
    }
    appendOutlineChapterStructureActions(acts);
    return acts;
  }
  if (isFreeformDoc.value) {
    if (!hasOutlineChapters.value) {
      return acts;
    }
    if (!outlineConfirmed.value) {
      // 与蓝本「确认目录」对齐话术：确认后可生成要点 / 开写
      acts.push({ id: "confirm_outline", label: "确认大纲并继续", primary: true });
      acts.push({ id: "regenerate_outline", label: "重新生成章节目录" });
    } else if (unstudiedCount.value > 0) {
      acts.push({
        id: "generate_points",
        label: `生成写作要点 · ${unstudiedCount.value}章`,
        primary: true,
        scope: "bulk",
      });
      // 对齐蓝本「先写已分析」：已有要点的章可先开写
      const ready = outlineNodes.value.filter(
        (ch) => !chapterNeedsStudy(ch) && !chapterIsStructure(ch)
      ).length;
      if (ready > 0) {
        acts.push({ id: "write_points_ready", label: `先写已配要点 · ${ready}章` });
      }
      acts.push({ id: "start_writing", label: "开始写作（全部）" });
    } else {
      acts.push({
        id: "start_writing",
        label: props.writingPaused
          ? props.writingRunning
            ? "暂停中…"
            : "继续写作"
          : "开始写作",
        primary: !props.writingRunning,
      });
      acts.push({ id: "generate_points", label: "重新生成写作要点", scope: "bulk" });
    }
    // 「收录到蓝本库」只保留顶栏，避免与阶段操作条重复
    appendOutlineChapterStructureActions(acts);
    return acts;
  }
  if (isWritingDoc.value) {
    acts.push({
      id: "start_writing",
      label: props.writingPaused
        ? props.writingRunning
          ? "暂停中…"
          : "继续写作"
        : "开始写作",
      primary: !props.writingRunning,
    });
  }
  appendOutlineChapterStructureActions(acts);
  return acts;
});

function appendOutlineChapterStructureActions(acts) {
  if (!taskId.value || !hasOutlineChapters.value) return;
  acts.push({ id: "add_chapter", label: "新增章节", compact: true });
  acts.push({ id: "remove_chapters", label: "删除章节", danger: true, compact: true });
  acts.push({ id: "renumber_outline", label: "重排序号", compact: true });
}

/** 选中章：只显示当前状态需要的按钮（配置区操作统一在此，底部不再重复） */
const chapterActions = computed(() => {
  const acts = [];
  const ch = selectedChapter.value;
  if (!taskId.value) return acts;

  if (selectedKey.value && outlineNodes.value.length > 0) {
    const mv = chapterSiblingMoveState(selectedKey.value);
    if (mv.up) acts.push({ id: "move_chapter_up", label: "上移", compact: true });
    if (mv.down) acts.push({ id: "move_chapter_down", label: "下移", compact: true });
  }
  if (selectedKey.value) {
    acts.push({ id: "save_config", label: "保存配置", primary: true });
  }
  if (!ch) return acts;

  // 占位章：开始写 = 检索→提目录→可选分析→写展开章
  if (chapterIsMaterialsPlaceholder(ch) || configDraft.materials_expand) {
    acts.push({ id: "start_writing", label: "开始写本章", primary: true });
    return acts;
  }

  if (isSampleStudyDoc.value) {
    if (!outlineConfirmed.value) {
      acts.push({ id: "confirm_outline", label: "确认目录", primary: true });
    } else if (chapterNeedsStudy(ch)) {
      acts.push({ id: "study_chapter", label: "分析本章", primary: true });
      if (!chapterIsStructure(ch)) {
        acts.push({ id: "associate_elements", label: "关联章节要素" });
      }
    } else if (!chapterIsStructure(ch)) {
      appendChapterWriteActions(acts, ch);
      acts.push({ id: "study_chapter", label: "重新分析本章" });
      acts.push({ id: "associate_elements", label: "关联章节要素" });
    }
    return acts;
  }

  if (isFreeformDoc.value && !chapterIsStructure(ch)) {
    if (!outlineConfirmed.value) {
      acts.push({ id: "confirm_outline", label: "确认大纲并继续", primary: true });
      return acts;
    }
    // 与蓝本对齐：未配要点也可先关联章节要素；配要点后再开写本章
    if (chapterNeedsStudy(ch)) {
      acts.push({
        id: "study_chapter",
        label: "分析本章",
        primary: true,
      });
      acts.push({ id: "associate_elements", label: "关联章节要素" });
    } else {
      acts.push({
        id: "study_chapter",
        label: "重新分析本章",
      });
      appendChapterWriteActions(acts, ch);
      acts.push({ id: "associate_elements", label: "关联章节要素" });
    }
    return acts;
  }

  if (isWritingDoc.value && !chapterIsStructure(ch)) {
    // 写作副本的章节配置也要能重算本章写作要求：分析写到当前 w* 文档，不回写蓝本（P305）
    acts.push({
      id: "study_chapter",
      label: chapterNeedsStudy(ch) ? "分析本章" : "重新分析本章",
      primary: chapterNeedsStudy(ch),
    });
    appendChapterWriteActions(acts, ch);
    if (!chapterNeedsStudy(ch) && !ch.has_draft && !ch.status) {
      acts.push({ id: "retry_search", label: "重试要素解析" });
    }
    acts.push({ id: "associate_elements", label: "关联章节要素" });
  }
  return acts;
});

const boxStyle = computed(() => ({
  left: `${box.value.x}px`,
  top: `${box.value.y}px`,
  width: `${box.value.w}px`,
  height: `${box.value.h}px`,
}));

function chaptersFromDocPayload(data) {
  if (!data || typeof data !== "object") return [];
  if (Array.isArray(data.chapters)) return data.chapters;
  const outline = data.outline;
  if (!outline || typeof outline !== "object") return [];
  return Array.isArray(outline.chapters) ? outline.chapters : [];
}

function ensureChapterParents(list) {
  const chapters = (list || [])
    .filter((ch) => ch && typeof ch === "object")
    .map((ch) => {
      const row = { ...ch };
      const mx = Boolean(row.materials_expand) && !Boolean(row.materials_expand_generated);
      if (mx) row.sequence = "";
      return row;
    });
  const bySeq = new Map();
  const byKey = new Map();
  for (const ch of chapters) {
    const seq = String(ch.sequence || "").trim();
    const key = String(ch.key || "").trim();
    if (seq) bySeq.set(seq, ch);
    if (key) byKey.set(key, ch);
  }
  for (const ch of chapters) {
    const key = String(ch.key || "").trim();
    const mx = Boolean(ch.materials_expand) && !Boolean(ch.materials_expand_generated);
    const parentKey = String(ch.parent || "").trim();
    if (mx) {
      ch.sequence = "";
      ch.structure_only = true;
      if (parentKey && parentKey !== key && byKey.has(parentKey)) {
        const p = byKey.get(parentKey);
        ch.parent = parentKey;
        ch.parent_sequence =
          String(ch.parent_sequence || "").trim() || String(p?.sequence || "").trim();
        ch.level = Math.max(2, Number(p?.level || 1) + 1);
      }
      continue;
    }
    const seq = String(ch.sequence || "").trim();
    // 顶层序号（2、3…）不得挂在上一章 key 下；仅 2.1 这类才允许 parent
    if (seq && !seq.includes(".")) {
      ch.parent = "";
      ch.parent_sequence = "";
      continue;
    }
    // 已有有效 parent（能在本树找到）则保留；无效/自指则按序号重推
    if (parentKey && parentKey !== key && byKey.has(parentKey)) {
      const p = byKey.get(parentKey);
      ch.parent_sequence =
        String(ch.parent_sequence || "").trim() || String(p?.sequence || "").trim();
      continue;
    }
    const parentSeq = seq.split(".").slice(0, -1).join(".");
    const parent = bySeq.get(parentSeq);
    if (parent?.key && String(parent.key) !== key) {
      ch.parent = parent.key;
      ch.parent_sequence = parentSeq;
      ch.level = parentSeq.split(".").length + 1;
    } else {
      ch.parent = "";
      ch.parent_sequence = "";
    }
  }
  return chapters;
}

/** 全量目录已加载后：会话进度只同步写作状态，不合并要点/配置（避免两版配置来回切） */
function applyChapterStatusPreview(preview) {
  const byKey = new Map(
    (preview || []).filter((ch) => ch?.key).map((ch) => [String(ch.key), ch])
  );
  if (!byKey.size) return;
  const patchOne = (ch) => {
    const hit = byKey.get(String(ch?.key || ""));
    if (!hit) return ch;
    const next = { ...ch };
    if (hit.status != null) next.status = hit.status;
    if (hit.status_label != null) next.status_label = hit.status_label;
    if (Object.prototype.hasOwnProperty.call(hit, "has_draft")) {
      next.has_draft = Boolean(hit.has_draft);
    }
    if (hit.draft_text) next.draft_text = hit.draft_text;
    if (hit.draft_preview) next.draft_preview = hit.draft_preview;
    return next;
  };
  outlineNodes.value = outlineNodes.value.map(patchOne);
  extraChapters.value = extraChapters.value.map((ch) => {
    const hit = byKey.get(String(ch?.key || ""));
    if (!hit) return ch;
    return { ...ch, status: hit.status || ch.status || "" };
  });
}

function applyChapterPreview(preview, { switchTopology = false, allowShrink = false } = {}) {
  const list = ensureChapterParents(preview || []);
  if (!list.length) return;
  const prev = outlineNodes.value || [];
  if (
    outlineFullyLoaded.value &&
    prev.length > 0 &&
    outlineSourceTaskId() === loadedOutlineTaskId
  ) {
    applyChapterStatusPreview(list);
    return;
  }
  // 向导前 8 章、写作进度焦点章、当前分析子树都可能比全量目录短：
  // 只合入同 key 的要点/状态，禁止把 200 章换成 2 章。
  const keepMissing = !allowShrink && prev.length > list.length;
  outlineNodes.value = mergeOutlinePreserveElementIds(prev, list, { keepMissing });
  extraChapters.value = outlineNodes.value.map((ch) => ({
    key: ch.key,
    sequence: ch.sequence,
    title: ch.title,
    parent: ch.parent,
    parent_sequence: ch.parent_sequence,
    level: ch.level,
    structure_only: Boolean(ch.structure_only),
    points: ch.points || [],
    point_items: Array.isArray(ch.point_items) ? ch.point_items.map((row) => ({ ...row })) : [],
    element_ids: Array.isArray(ch.element_ids) ? [...ch.element_ids] : [],
    status: ch.status || "",
  }));
  if (!selectedKey.value) selectedKey.value = list[0]?.key || "";
  if (switchTopology && isSampleStudyDoc.value) {
    // 未确认目录时偏拓扑核对；已确认后默认章节详情（不 remount，避免大目录卡顿）
    mainView.value = "chapter";
  }
}

function scheduleLoadFullOutline({ force = false } = {}) {
  clearTimeout(outlineLoadTimer);
  // 已有目录的软刷新不挡操作；首次/强制才立刻遮罩
  if (force || !outlineFullyLoaded.value || !outlineNodes.value.length) {
    loadLabel.value = force ? "正在拉取目录…" : "正在刷新目录…";
    loading.value = true;
  }
  outlineLoadTimer = setTimeout(() => {
    loadFullOutline({ force }).catch(() => {
      loading.value = false;
    });
  }, force ? 80 : 280);
}

function onSyncClick() {
  if (maskVisible.value) return;
  emit("sync-request");
}

function requestClose() {
  if (closing.value) return;
  closing.value = true;
  loadLabel.value = "正在关闭文档窗口…";
  emit("close");
}

function clearLocalOutlineState() {
  outlineNodes.value = [];
  extraChapters.value = [];
  elementNodes.value = [];
  // 换文档：已拉到的要素与章节配置全部作废，下次点页签/选章重拉
  elementsLoadedKey.value = "";
  elementCountHint.value = 0;
  chapterConfigLoaded.clear();
  chapterConfigInflight.clear();
  selectedKey.value = "";
  checkedKeys.value = [];
  applyCheckedKeysToTree([]);
  outlineFullyLoaded.value = false;
  Object.assign(configDraft, emptyConfigDraft());
  loadedOutlineTaskId = "";
  pendingChapterElementIds.clear();
  pendingPointItemBindings.clear();
  studyClearedElementKeys.clear();
  resetChapterMetaCleared();
  bindingRevision.value = 0;
}

function applyPreviewPayload(tid, data) {
  previewLoadedTid.value = tid;
  const rev = String(data?.revision || "").trim();
  if (rev) previewRevisionByTask.set(tid, rev);
  const serverHtml = String(data?.html || "");
  // 服务端这次已经给出该章正文，本地暂存的 overlay 就不能再压在上面：
  // 否则一次写入中的占位/残稿会永久盖住正确内容，后面还因为 revision 相同
  // 一直拿到 unchanged，表现为「写完预览不刷新」
  dropPreviewOverlaysForHtml(tid, serverHtml);
  previewHtml.value = applyPreviewOverlays(tid, serverHtml);
  previewWrittenCount.value = Math.max(
    Number(data?.written_count || 0),
    overlayWrittenCount(tid)
  );
  previewChapterCount.value = Number(data?.chapter_count || 0);
  previewError.value = "";
  previewCacheByTask.set(tid, {
    html: previewHtml.value,
    written_count: previewWrittenCount.value,
    chapter_count: previewChapterCount.value,
  });
  scrollPreviewToFocus();
}

/**
 * 增量响应合并：按 order 重排，只替换 chapter_html 里给的章节。
 * 服务端只在「客户端 revision 正好是上一版」时才回 partial，所以本地一定已有全文；
 * 但为防缓存被清空，找不到可用底稿时返回空串，由调用方退回全量请求。
 */
function mergePartialPreview(currentHtml, data) {
  const base = String(currentHtml || "");
  if (!base || !String(data?.article_open || "").trim()) return "";
  const sections = new Map();
  const re = /<section[^>]*data-chapter-key="([^"]+)"[\s\S]*?<\/section>/gi;
  for (const match of base.matchAll(re)) {
    sections.set(match[1], match[0]);
  }
  for (const [key, html] of Object.entries(data?.chapter_html || {})) {
    if (html) sections.set(key, String(html));
  }
  for (const key of data?.removed_keys || []) {
    sections.delete(key);
  }
  const body = (data?.order || [])
    .map((key) => sections.get(String(key)))
    .filter(Boolean)
    .join("\n");
  if (!body) return "";
  return `${data.article_open}\n${data.header_html || ""}\n${body}\n</article>`;
}

const previewOverlayByChapter = new Map();
const previewArticleEl = ref(null);
let previewFocusKey = "";

function escapePreviewRe(value) {
  return String(value || "").replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function escapePreviewText(value) {
  return String(value || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function previewChapterSectionHtml(key, title, html) {
  const heading = escapePreviewText(title || key);
  return (
    `<section class="rw-preview-chapter" data-chapter-key="${escapePreviewText(key)}">` +
    `<h3>${heading}</h3>` +
    `<div class="rw-preview-body">${html}</div>` +
    `</section>`
  );
}

function previewTaskAliases(tid = "") {
  const ids = new Set();
  for (const value of [
    tid,
    previewTaskId.value,
    outlineSourceTaskId(),
    resolveWritingTaskId(),
    activeDoc.value?.writingTaskId,
    activeDoc.value?.taskId,
    activeDoc.value?.blueprintId,
  ]) {
    const id = String(value || "").trim();
    if (id) ids.add(id);
  }
  return ids;
}

/** 目录刷新后清理失效的正文 overlay：章节已删除的不再叠加进预览 */
function dropPreviewOverlaysForHtml(tid, html) {
  const text = String(html || "");
  if (!text) return;
  const present = new Set();
  for (const match of text.matchAll(/data-chapter-key="([^"]+)"/g)) present.add(match[1]);
  if (!present.size) return;
  const aliases = previewTaskAliases(tid);
  for (const mapKey of [...previewOverlayByChapter.keys()]) {
    const sep = mapKey.indexOf("::");
    if (sep < 0) continue;
    const prefix = mapKey.slice(0, sep);
    if (!aliases.has(prefix)) continue;
    if (present.has(mapKey.slice(sep + 2))) previewOverlayByChapter.delete(mapKey);
  }
}

function prunePreviewOverlaysForKeys(tid, validKeys) {
  if (!validKeys || !validKeys.size) return;
  let removed = false;
  for (const mapKey of [...previewOverlayByChapter.keys()]) {
    const sep = mapKey.indexOf("::");
    if (sep < 0) continue;
    const ck = mapKey.slice(sep + 2);
    if (!ck || validKeys.has(ck)) continue;
    previewOverlayByChapter.delete(mapKey);
    removed = true;
  }
  if (removed && previewHtml.value) {
    // 重新叠加一遍，把已删章节段落从当前预览里剔除
    const task = String(previewTaskId.value || tid || "").trim();
    const cached = task ? previewCacheByTask.get(task) : null;
    const base = String(cached?.html || previewHtml.value);
    previewHtml.value = applyPreviewOverlays(task, base);
  }
}

function overlayWrittenCount(tid) {
  const aliases = previewTaskAliases(tid);
  let n = 0;
  for (const [mapKey, row] of previewOverlayByChapter) {
    if (!row?.html) continue;
    if (![...aliases].some((id) => mapKey.startsWith(`${id}::`))) continue;
    n += 1;
  }
  return n;
}

function applyPreviewOverlays(tid, html) {
  let out = String(html || "");
  const aliases = previewTaskAliases(tid);
  const seen = new Set();
  for (const [mapKey, row] of previewOverlayByChapter) {
    if (!row?.html) continue;
    const prefix = [...aliases].find((id) => mapKey.startsWith(`${id}::`));
    if (!prefix) continue;
    const key = mapKey.slice(prefix.length + 2);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    const section = previewChapterSectionHtml(key, row.title, row.html);
    const re = new RegExp(
      `<section[^>]*data-chapter-key="${escapePreviewRe(key)}"[\\s\\S]*?</section>`,
      "i"
    );
    // 只覆盖「目录里仍然存在」的章节。
    // 以前找不到就 append 到 </article> 前，会把已删除章节（如旧 2.6 对侧部分）
    // 一直粘回全文预览，表现为「目录没有这章，预览却有正文」的脏数据。
    if (re.test(out)) out = out.replace(re, section);
  }
  return out;
}

function scrollPreviewToFocus() {
  const ck = String(previewFocusKey || "").trim();
  if (!ck) return;
  nextTick(() => {
    const root = previewArticleEl.value;
    if (!root) return;
    const node = root.querySelector(`[data-chapter-key="${ck}"]`);
    if (node && typeof node.scrollIntoView === "function") {
      node.scrollIntoView({ block: "start", behavior: "smooth" });
    }
  });
}

function upsertPreviewChapterHtml(tid, key, html, title = "") {
  const body = String(html || "").trim();
  const ck = String(key || "").trim();
  if (!ck || !body) return;
  const row = { html: body, title: title || ck, at: Date.now() };
  for (const id of previewTaskAliases(tid)) {
    previewOverlayByChapter.set(`${id}::${ck}`, row);
  }
  previewFocusKey = ck;
  const task = String(previewTaskId.value || tid || "").trim();
  if (!previewHtml.value) {
    previewHtml.value = `<article class="rw-draft-preview">${previewChapterSectionHtml(ck, title, body)}</article>`;
  } else {
    previewHtml.value = applyPreviewOverlays(task, previewHtml.value);
  }
  previewLoadedTid.value = task || previewLoadedTid.value;
  previewWrittenCount.value = Math.max(previewWrittenCount.value || 0, overlayWrittenCount(task) || 1);
  if (task) {
    previewCacheByTask.set(task, {
      html: previewHtml.value,
      written_count: previewWrittenCount.value || 1,
      chapter_count: previewChapterCount.value || 1,
    });
  }
  scrollPreviewToFocus();
}

function clearPreviewState() {
  previewHtml.value = "";
  previewWrittenCount.value = 0;
  previewChapterCount.value = 0;
  previewLoadedTid.value = "";
  previewError.value = "";
}

function beginTabSwitch(label = "正在切换视图…") {
  clearTimeout(tabSwitchTimer);
  tabSwitchLabel.value = label;
  tabSwitching.value = true;
}

function endTabSwitch(delayMs = 240) {
  clearTimeout(tabSwitchTimer);
  tabSwitchTimer = setTimeout(() => {
    tabSwitching.value = false;
  }, Math.max(80, Number(delayMs) || 240));
}

function pickMainView(view) {
  // 用户手动选视图：写作期间不再把窗口抢回全文预览；切回预览则恢复自动定位
  userViewPinned.value = String(view || "").trim() !== "preview";
  switchMainView(view);
}

function switchMainView(view) {
  let next = String(view || "").trim();
  if (next === "topology") next = "chapter";
  if (!next || next === mainView.value) {
    if (next === "preview") void loadDraftPreview({ force: true });
    return;
  }
  if (tabControlsDisabled.value) return;
  mainView.value = next;
  // 切到全文预览必须拉最新稿，禁止吃写完前的缓存
  if (next === "preview") void loadDraftPreview({ force: true });
  // 「文档要素」页签才拉要素，建窗时不预拉
  if (next === "elements") void ensureElementsLoaded();
}

function switchDetailTab(tab) {
  const next = normalizeDetailTab(tab);
  if (next === detailTab.value) return;
  if (tabControlsDisabled.value) return;
  detailTab.value = next;
  rememberDetailTab(next);
  // 写作准备要显示章级/要点级要素关联，这里才拉全量要素
  if (next === "content") void ensureElementsLoaded();
}

function openDraftPreview() {
  userViewPinned.value = false;
  switchMainView("preview");
}

function refreshCurrentDoc() {
  if (refreshDisabled.value) {
    if (props.opsLocked) {
      ElMessage.warning(docSwitchBlockReason.value || "操作进行中，请稍后再刷新");
    }
    return;
  }
  beginTabSwitch("正在刷新文档…");
  loadLabel.value = "正在刷新文档…";
  scheduleLoadFullOutline({ force: true });
  const finish = () => endTabSwitch(180);
  if (mainView.value === "preview") {
    loadDraftPreview({ force: true }).finally(finish);
  } else {
    // loading 遮罩会接棒；短暂保留切页遮罩再交给拉取态
    finish();
  }
}

let previewFetchSeq = 0;
/** 同一文档已有全量预览在拉：再触发就等它，别并发渲染整本文档 */
let previewInflightTid = "";
/** 在拉期间又来了强制刷新：等本次结束再补拉一次，避免刚写完的章被旧响应盖掉 */
let previewPendingForce = false;
/** 补拉那一次是否必须走全量（since 置空），不受旧 revision 判 unchanged 影响 */
let previewPendingFull = false;

async function loadDraftPreview({ force = false, since = null } = {}) {
  const tid = previewTaskId.value;
  if (!tid) {
    clearPreviewState();
    previewError.value = "当前文档还没有可预览的写作任务";
    return;
  }
  if (!force && previewLoadedTid.value === tid && previewHtml.value) {
    return;
  }
  if (previewInflightTid === tid) {
    if (force) {
      previewPendingForce = true;
      // 全量意图（写作后强制刷新）必须带到补发那一次：补发时若仍带旧 revision，
      // 服务端会回 unchanged，本地被 overlay 污染过的 HTML 就永远换不掉
      if (since === "") previewPendingFull = true;
    }
    return;
  }
  const rev =
    since === null ? String(previewRevisionByTask.get(tid) || "") : String(since || "");
  const seq = ++previewFetchSeq;
  previewInflightTid = tid;
  previewLoading.value = true;
  previewError.value = "";
  try {
    const data = await request(
      draftPreviewUrl(tid, { writingTaskId: sessionWritingTaskId(), since: rev })
    );
    // 切文档或后发的旧请求丢弃，避免写完后又被上一稿盖住
    if (seq !== previewFetchSeq || previewTaskId.value !== tid) return;
    const payload = data || {};
    if (payload.unchanged && rev) {
      // 服务端确认内容没变：什么都不动，也不覆盖本地 overlay
      return;
    }
    if (payload.partial) {
      const merged = mergePartialPreview(previewHtml.value, payload);
      if (merged) {
        previewRevisionByTask.set(tid, String(payload.revision || "").trim());
        applyPreviewPayload(tid, { ...payload, html: merged, partial: false });
        return;
      }
      // 合并失败（本地没有底稿）→ 退回全量，别把预览拼成残页
      previewInflightTid = "";
      previewLoading.value = false;
      return loadDraftPreview({ force: true, since: "" });
    }
    applyPreviewPayload(tid, payload);
    // 接口已返回则原样展示。不要因 written_count=0 把带标题的 HTML 清掉，
    // 也不要把刚写完、拼章暂未命中的预览打成「还没有正文」。
  } catch (error) {
    if (seq !== previewFetchSeq || previewTaskId.value !== tid) return;
    previewError.value = error?.message || "预览加载失败";
    if (!previewCacheByTask.has(tid)) clearPreviewState();
  } finally {
    if (previewInflightTid === tid) previewInflightTid = "";
    if (seq === previewFetchSeq && previewTaskId.value === tid) previewLoading.value = false;
    if (previewPendingForce) {
      previewPendingForce = false;
      const full = previewPendingFull;
      previewPendingFull = false;
      void loadDraftPreview({ force: true, since: full ? "" : null });
    }
  }
}

let lastDocIdentity = "";
watch(
  () =>
    [
      props.activeId,
      activeDoc.value?.taskId,
      activeDoc.value?.blueprintId,
      activeDoc.value?.writingTaskId,
    ].join("|"),
  (identity) => {
    if (!identity || identity === lastDocIdentity) {
      // 同一文档仅写作进度字段变化：不重拉全量目录，避免卡顿
      return;
    }
    const nextTid = outlineSourceTaskId(activeDoc.value);
    const prevTid = loadedOutlineTaskId;
    if (prevTid && prevTid !== nextTid) {
      fetchToken += 1;
      outlineInflight = null;
      outlineInflightTid = "";
    }
    lastDocIdentity = identity;
    const preview = Array.isArray(activeDoc.value?.chapters) ? activeDoc.value.chapters : [];
    clearLocalOutlineState();
    if (preview.length) {
      applyChapterPreview(preview, {
        switchTopology: true,
        allowShrink: true,
      });
      if (preview[0]?.key) selectedKey.value = preview[0].key;
    }
    saveHint.value = "";
    // 切文档：立刻摘掉上一份资料包，避免空目录/未拉完大纲时仍显示旧绑
    void resetMaterialsPackForActiveDoc();
    outlineConfirmedLocal.value = Boolean(activeDoc.value?.outlineConfirmed);
    if (nextTid) {
      scheduleLoadFullOutline({ force: true });
    } else {
      loading.value = false;
    }
    const nextPreviewTid = resolveWritingTaskId(activeDoc.value);
    if (previewLoadedTid.value && previewLoadedTid.value !== nextPreviewTid) {
      clearPreviewState();
    }
    if (mainView.value === "preview") {
      loadDraftPreview({ force: true });
    }
  },
  { immediate: true }
);

// writingTaskId 晚到时：若停在预览页则强制重载（identity 已含 writingTaskId，此处兜底同 id 字段补齐）
watch(
  () => String(activeDoc.value?.writingTaskId || "").trim(),
  (wid, prev) => {
    if (!wid || wid === prev) return;
    if (mainView.value === "preview") {
      loadDraftPreview({ force: true });
    } else if (prev) {
      previewCacheByTask.delete(prev);
    }
  }
);

// 文档项已确认：只升不降，避免向导卡短暂缺 flag 时打回「待确认目录」
watch(
  () => Boolean(activeDoc.value?.outlineConfirmed),
  (confirmed) => {
    if (confirmed) outlineConfirmedLocal.value = true;
  }
);

// 向导推进到学习/完成：立刻按步对齐确认态，并补拉一次真值
watch(
  () => String(activeDoc.value?.wizardStep || ""),
  (step, prev) => {
    if (!step || step === prev) return;
    if (step === "study" || step === "study_done" || step === "done") {
      outlineConfirmedLocal.value = true;
    }
    if (!["outline_confirm", "study", "study_done", "done"].includes(step)) return;
    scheduleLoadFullOutline({ force: true });
  }
);

// 软刷新只跟 reload token：分析进度用 locate 补本章要点，勿每章全量拉目录
function hasUnsavedChapterBindings() {
  if (anyChapterBindingInFlight()) return true;
  if (pendingChapterElementIds.size) return true;
  for (const map of pendingPointItemBindings.values()) {
    if (map?.size) return true;
  }
  return false;
}

watch(
  () => Number(props.outlineReloadToken || 0),
  (token, prev) => {
    if (!token || token === prev) return;
    if (!taskId.value && !outlineSourceTaskId()) return;
    // 任一章有未落盘关联草稿时禁止全量拉目录，避免换章后冲掉其它章
    if (isConfigDraftDirty() || hasUnsavedChapterBindings()) {
      return;
    }
    const tid = outlineSourceTaskId();
    const softOnly = !/^w/i.test(tid || "");
    scheduleLoadFullOutline({ force: !softOnly });
  }
);

watch(
  () => Number(props.clientConfigRevision || 0),
  (rev, prev) => {
    if (!rev || rev === prev) return;
    if (!taskId.value && !outlineSourceTaskId()) return;
    if (outlineInflight) return;
    scheduleLoadFullOutline({ force: true });
  }
);

// 操作完成后强制直读库，避免文档窗仍显示旧章节状态/配置
watch(
  () => Number(props.outlineForceReloadToken || 0),
  (token, prev) => {
    if (!token || token === prev) return;
    if (!taskId.value && !outlineSourceTaskId()) return;
    const tid = outlineSourceTaskId();
    const bp = String(taskId.value || "").trim();
    // 作废进行中的软刷新，确保本次 force 走 ?fresh=1
    fetchToken += 1;
    outlineInflight = null;
    outlineInflightTid = "";
    scheduleLoadFullOutline({ force: true });
    void loadDraftPreview({ force: true });
  }
);

watch(
  () => Number(props.previewReloadToken || 0),
  (token, prev) => {
    if (!token || token === prev) return;
    if (!previewTaskId.value) return;
    previewCacheByTask.delete(previewTaskId.value);
    // 写作后的强制刷新必须走全量：带上旧 revision 一旦被判 unchanged，
    // 本地那份被 overlay 污染过的 HTML 就永远没有机会被服务端内容替换
    void loadDraftPreview({ force: true, since: "" });
  }
);

// 会话预建资料包变化：无写作任务时立刻展示；切到无预建时也要清空，勿留旧包
watch(
  () => String(props.pendingMaterialsPackId || "").trim(),
  (pid, prev) => {
    if (pid === prev) return;
    // 已有写作副本：绑定真源在任务 materials_pack_id；pending 清空不等于解绑
    if (materialsPackTargetTid.value) {
      if (pid) void loadMaterialsPack(pid);
      return;
    }
    void loadMaterialsPack(pid);
  }
);

watch(
  () => String(materialsPackTargetTid.value || "").trim(),
  (tid, prev) => {
    if (!tid || tid === prev) return;
    const pending = String(props.pendingMaterialsPackId || "").trim();
    const bound = String(materialsPackIdLocal.value || "").trim();
    if (pending && pending !== bound) {
      void putTaskMaterialsPack(pending);
    }
  }
);

// 会话卡片里上传/解析完的资料包：同一份包直接用服务端结果刷新，不必整份重拉目录
watch(
  () => Number(props.materialsPackLiveToken || 0),
  (token, prev) => {
    if (!token || token === prev) return;
    const pack = props.materialsPackLive;
    const pid = String(pack?.id || "").trim();
    if (!pid || pid !== String(materialsPackIdLocal.value || "").trim()) return;
    // 本窗有未落盘的槽位改名时不覆盖，等 debounce 落盘后再由下一次同步带回
    if (packSlotUpdatePending) return;
    if (materialsPack.value === pack) return;
    materialsPack.value = pack;
  }
);

// live/卡片章节变化时同步要点与状态；目录变短时不得替换已加载的全量树
watch(
  () => {
    const ch = activeDoc.value?.chapters || [];
    return ch
      .map((c) => {
        const pts = Array.isArray(c?.points) && c.points.length
          ? c.points.length
          : Array.isArray(c?.config?.points)
            ? c.config.points.length
            : 0;
        return `${c?.key || ""}:${pts}:${c?.structure_only ? 1 : 0}`;
      })
      .join("|");
  },
  (sig, prev) => {
    if (!sig || sig === prev) return;
    const preview = activeDoc.value?.chapters || [];
    if (!preview.length) return;
    // 只同步章节预览，不强制切 tab / remount 拓扑（否则 live 更新会卡顿）
    applyChapterPreview(preview, { switchTopology: false, allowShrink: false });
  }
);

watch(
  () => Boolean(props.opsLocked),
  (locked) => {
    if (!locked) analyzingKey.value = "";
  }
);

watch(
  () => String(selectedKey.value || ""),
  async (key) => {
    // 换章：丢弃上一章「未保存」锁，强制灌入本章
    saveHint.value = "";
    // 目录列表不带写作要求/参考原文：先补本章配置再灌草稿，避免用空值覆盖
    await ensureChapterConfigLoaded(key);
    hydrateConfigDraft({ force: true });
  }
);

watch(
  () => {
    const key = String(selectedKey.value || "").trim();
    const n = selectedOutlineNode.value;
    if (!key || !n) return "";
    return [
      key,
      chapterMetaFromSources("describes", { node: n }),
    ].join("\u0001");
  },
  () => {
    // 正在编辑时禁止 preferServer 回填，否则说明/关键词会自己跳变
    if (hydratingConfig.value) return;
    if (String(saveHint.value || "").trim() === "未保存") return;
    if (isConfigDraftDirty()) {
      syncConfigDraftMetaFromOutline({ preferServer: false });
      return;
    }
    reconcileConfigDraftWithOutline({ preferServer: false });
  }
);

watch(
  () => Boolean(configDraft.structure_only),
  (on, prev) => {
    if (hydratingConfig.value || prev === on) return;
    if (on) {
      configDraft.point_items.splice(0, configDraft.point_items.length);
    } else if (!configDraft.point_items.length) {
      configDraft.point_items.push({
        id: "p0",
        text: "",
        slot: "",
      });
    }
    syncStructureOnlyToLocalOutline();
    if (!on) syncConfigPointItemsToLocalOutline();
  }
);

watch(
  () => props.documents.map((item) => item.id).join("|"),
  () => {
    // 会话清空文档列表时必须丢掉本地大纲缓存，禁止展示上一会话残留
    if (!props.documents.length) {
      clearLocalOutlineState();
      lastDocIdentity = "";
      return;
    }
    if (!props.documents.some((item) => item.id === props.activeId)) {
      const rawActive = String(props.activeId || "").trim();
      const activeNorm = /^bp:(w.+)$/i.test(rawActive)
        ? `task:${rawActive.slice(3)}`
        : rawActive;
      let remapped = props.documents.find((item) => item.id === activeNorm);
      if (!remapped && /^w/i.test(activeNorm.replace(/^task:/i, ""))) {
        const wid = activeNorm.replace(/^task:/i, "");
        remapped = props.documents.find(
          (item) => canonicalConversationWritingId(item) === wid
        );
      }
      if (remapped?.id) {
        emit("update:activeId", remapped.id);
      } else if (props.opsLocked) {
        // 写作/分析锁定中：勿硬切到列表第一项
        return;
      } else {
        const prefer =
          props.documents.find((d) => (d.chapters || []).length > 0 && d.kind === "outline") ||
          props.documents[props.documents.length - 1];
        if (prefer?.id) emit("update:activeId", prefer.id);
      }
    }
  }
);

function chapterLabel(ch) {
  const title = String(ch?.title || ch?.key || "未命名章节").trim();
  if (chapterIsPlaceholderOutline(ch)) {
    return title ? `占位 ${title}` : "占位章";
  }
  const seq = String(ch?.sequence || "").trim();
  return seq ? `${seq} ${title}` : title;
}

function onPickDocument(id) {
  const next = String(id || "").trim();
  if (!next || next === String(props.activeId || "").trim()) return;
  if (docSwitchBlocked.value) {
    ElMessage.warning(docSwitchBlockReason.value);
    return;
  }
  // 立刻通知父级改 activeId（下拉名称马上变）；勿本地再挡一层遮罩
  emit("update:activeId", next);
}

function scrollTreeToKey(key) {
  const target = String(key || "").trim();
  if (!target) return;
  nextTick(() => {
    chapterOutlineTreeRef.value?.setCurrentKey?.(target);
    const root = document.querySelector(".doc-win-tree");
    if (!root) return;
    const active =
      root.querySelector(".ant-tree-node-selected") ||
      root.querySelector(".tree-node-row.active");
    if (active && typeof active.scrollIntoView === "function") {
      active.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
  });
}

function normalizeDetailTab(tab) {
  const raw = String(tab || "").trim();
  if (raw === "content" || raw === "writing" || raw === "prep") return "content";
  // 写作进度统一在会话窗口；文档窗写作后落到写作准备 / 全文预览
  if (raw === "draft" || raw === "process" || raw === "text" || raw === "progress" || raw === "write") {
    return "content";
  }
  if (raw === "preview") return "content";
  if (raw === "config") return "config";
  return "config";
}

function resolveDetailTab(tab, { preserve = false } = {}) {
  const raw = tab == null ? "" : String(tab).trim();
  if (preserve || raw === "keep" || raw === "__keep__") {
    return normalizeDetailTab(detailTab.value || readRememberedDetailTab() || "content");
  }
  if (!raw) {
    return normalizeDetailTab(readRememberedDetailTab() || detailTab.value || "config");
  }
  return normalizeDetailTab(raw);
}

function selectChapter(key, tab = null, opts = {}) {
  const prevKey = String(selectedKey.value || "").trim();
  const nextKey = String(key || "").trim();
  if (prevKey !== nextKey) {
    // 换章：清空标记属于上一章的编辑意图，不能带到新章（否则新章字段被误判已清空）
    resetChapterMetaCleared();
  }
  selectedKey.value = key;
  // tab 缺省：沿用用户上次选择（写作准备/基本配置），避免每次点目录都打回基本配置
  const nextTab = resolveDetailTab(tab, { preserve: Boolean(opts.preserveDetailTab) });
  detailTab.value = nextTab;
  if (opts.rememberTab !== false) rememberDetailTab(nextTab);
  let mv = String(opts.mainView || "").trim();
  if (mv === "topology") mv = "chapter";
  if (mv) {
    mainView.value = mv;
  } else if (opts.skipMainView !== true) {
    mainView.value = "chapter";
  }
  const doc = activeDoc.value;
  // 正文真值在写作 clone：focus 优先 writingTaskId，避免蓝本 id 对不上草稿
  const focusTid = String(
    doc?.writingTaskId || doc?.taskId || taskId.value || ""
  ).trim();
  emit("focus-chapter", {
    documentId: doc?.id || "",
    taskId: focusTid,
    chapterKey: key,
    openConfig: nextTab === "config",
    tab: nextTab,
    mainView: mv || mainView.value,
  });
  scrollTreeToKey(key);
}

function firstStudyTargetKey() {
  const list = Array.isArray(chapters.value) ? chapters.value : [];
  const hit = list.find((ch) => chapterNeedsStudy(ch));
  return String(hit?.key || "").trim();
}

function firstWriteTargetKey() {
  const list = Array.isArray(chapters.value) ? chapters.value : [];
  const running = list.find((ch) => ch?.is_running);
  if (running?.key) return String(running.key).trim();
  const next = list.find((ch) => ch?.is_next);
  if (next?.key) return String(next.key).trim();
  const pending = list.find(
    (ch) =>
      !chapterIsStructure(ch) &&
      !chapterNeedsStudy(ch) &&
      !["confirmed", "awaiting_confirm"].includes(String(ch?.status || ""))
  );
  if (pending?.key) return String(pending.key).trim();
  return String(selectedKey.value || "").trim();
}

function applyLocate(cmd) {
  const key = String(cmd?.chapterKey || "").trim();
  const reason = String(cmd?.reason || "").trim();
  const mainViewHint = String(cmd?.mainView || "").trim();
  // 用户重新打开文档窗：恢复「跟着写作走」的自动定位
  if (reason === "open_doc_window") userViewPinned.value = false;
  const writeLocate =
    reason === "write_chapter_done" ||
    reason === "write_awaiting_confirm" ||
    reason === "write_running" ||
    reason === "write_batch_advance";
  // 关联/保存配置：章节要素在「写作准备」，禁止强切到基本配置（否则像「关联了不回显」）
  const preserveDetailTab =
    reason === "elements_associated" ||
    reason === "bindings_committed" ||
    reason === "config_saved" ||
    String(cmd?.tab || "").trim() === "keep";
  let tab = writeLocate
    ? "content"
    : reason === "analyze"
      ? "config"
      : resolveDetailTab(cmd?.tab, { preserve: preserveDetailTab });
  if (writeLocate) {
    // 用户手动切走视图后不再抢焦点：写作照常推进，只是不改他正在看的视图
    if (!userViewPinned.value || mainView.value === "preview") {
      const stayPreview =
        mainView.value === "preview" ||
        reason === "write_chapter_done" ||
        reason === "write_awaiting_confirm" ||
        mainViewHint === "preview";
      mainView.value = stayPreview ? "preview" : mainViewHint || "preview";
    }
    if (key) {
      selectChapter(key, tab, {
        mainView: mainView.value,
        skipMainView: true,
        rememberTab: false, // 定位不改用户 tab 偏好
      });
    }
    const liveHtml = String(cmd?.draftHtml || "").trim();
    if (key) previewFocusKey = key;
    if (liveHtml && key) {
      upsertPreviewChapterHtml(
        String(cmd?.taskId || previewTaskId.value || "").trim(),
        key,
        liveHtml,
        String(cmd?.draftTitle || "").trim()
      );
    }
    void loadDraftPreview({ force: true });
  } else if (reason === "analyze") {
    if (key) analyzingKey.value = key;
    // 无蓝本要点流：事件里带 points / 写作方式 / 参考正文时立刻合入
    if (
      key &&
      (Array.isArray(cmd?.points) ||
        Array.isArray(cmd?.point_items) ||
        Array.isArray(cmd?.keywords) ||
        cmd?.describes != null ||
        cmd?.compose != null ||
        cmd?.reference_text != null)
    ) {
      applyChapterPointsLocal(key, {
        points: cmd.points,
        point_items: cmd.point_items,
        element_ids: cmd.element_ids,
        keywords: cmd.keywords,
        describes: cmd.describes,
        structure_only: cmd.structure_only,
        ...(cmd.compose != null ? { compose: cmd.compose } : {}),
        ...(cmd.presence != null ? { presence: cmd.presence } : {}),
        ...(cmd.reference_text != null ? { reference_text: cmd.reference_text } : {}),
        ...(cmd.clear_element_bindings ? { clear_element_bindings: true } : {}),
      });
      outlineConfirmedLocal.value = true;
    }
  }
  // 文档窗不再展示拓扑；外部 tab=topology 统一落到章节详情
  if (tab === "topology") tab = "config";
  if (key && tab === "preview" && !writeLocate) {
    tab = "progress";
  }
  const tid = String(cmd?.taskId || "").trim();
  const elementId = String(cmd?.elementId || "").trim();
  const wantKnowledge = Boolean(cmd?.associateKnowledge) || reason === "associate_element_knowledge";
  // 关联确认后乐观合并要素库与本章 element_ids，标签立刻可见
  if (reason === "bindings_committed" && key) {
    if (cmd?.serverChapter) {
      commitChapterBindingsFromServer(key, cmd.serverChapter);
    } else {
      pendingChapterElementIds.delete(key);
      pendingPointItemBindings.delete(key);
      endChapterBindingFlight(key);
      bumpBindingRevision();
    }
  }
  if (reason === "bindings_refresh" && key && tid) {
    void refreshChapterBindingsFromServer(tid, key);
  }
  if (reason === "library_pending") {
    switchMainView("elements");
  }
  // 写作完成：立刻把该章标成已写作，避免目录仍显示「已分析」要靠点击才变
  let wroteLocalHtml = false;
  if (
    key &&
    (reason === "write_chapter_done" || reason === "write_awaiting_confirm")
  ) {
    const liveHtml = String(cmd?.draftHtml || "").trim();
    if (shouldMarkChapterWrittenLocally(liveHtml)) {
      markChapterWrittenLocal(key, { draft_text: liveHtml });
      upsertPreviewChapterHtml(
        String(cmd?.taskId || previewTaskId.value || "").trim(),
        key,
        liveHtml,
        String(cmd?.draftTitle || "").trim()
      );
      wroteLocalHtml = true;
    } else {
      const patchEmpty = (list) =>
        (list || []).map((ch) => {
          if (String(ch?.key || "") !== key) return ch;
          if (chapterDraftPlain(ch)) return ch;
          return {
            ...ch,
            status: "needs_human",
            status_label: "待完善",
            has_draft: false,
          };
        });
      outlineNodes.value = patchEmpty(outlineNodes.value);
      extraChapters.value = patchEmpty(extraChapters.value);
    }
  }
  // 写作任务 id 常挂在蓝本项的 writingTaskId 上：当前文档已匹配则不要切走
  if (tid && taskId.value && tid !== taskId.value) {
    const cur = activeDoc.value;
    const currentMatches =
      String(cur?.writingTaskId || "") === tid ||
      String(cur?.taskId || "") === tid ||
      String(cur?.blueprintId || "") === tid;
    if (!currentMatches) {
      const doc = (props.documents || []).find(
        (d) =>
          String(d.taskId || "") === tid ||
          String(d.blueprintId || "") === tid ||
          String(d.writingTaskId || "") === tid
      );
      // 定位目标不在当前会话文档列表 → 忽略，禁止串到无关蓝本
      if (!doc?.id) return;
      emit("update:activeId", doc.id);
    }
  } else if (tid && !(props.documents || []).length) {
    // 无文档登记时不因 locate 残留 taskId 拉旧大纲
    return;
  }
  if (writeLocate) {
    // 章节刚写完且本地已并入正文：正文已是真值，不必再拉一次全量渲染。
    // 全量刷新由 ChatPage 的 debounce bump（previewReloadToken）统一触发一次。
    if (mainView.value === "preview" && !wroteLocalHtml) {
      void loadDraftPreview({ force: true });
    } else if (mainViewHint === "chapter" && key) {
      selectChapter(key, tab);
    } else if (!key && (mainViewHint || tab === "preview")) {
      mainView.value = mainViewHint || "preview";
      void loadDraftPreview({ force: true });
    }
  } else if (key) {
    selectChapter(key, tab, {
      preserveDetailTab,
      rememberTab: false, // 仅用户点 tab 时写入偏好
    });
  } else if (tab === "topology") {
    mainView.value = "chapter";
  } else if (tab === "preview") {
    mainView.value = "preview";
    void loadDraftPreview({ force: true });
  } else if (tab) {
    mainView.value = "chapter";
    detailTab.value = normalizeDetailTab(tab);
  }
  if (elementId) {
    nextTick(() => {
      const hit = elementNodes.value.find((el) => String(el?.id || "") === elementId);
      if (hit) openElementEditor(hit, { preferFile: true });
    });
  } else if (wantKnowledge) {
    ElMessage.info("请把要素类型设为「文件」并上传、解析；项目资料用「资料库」资料包");
  }
  // 关联回显必须在 selectChapter/hydrate 之后，否则会被旧大纲盖掉
  if (
    reason === "elements_associated" ||
    (reason === "config_saved" && Array.isArray(cmd?.elementIds))
  ) {
    const incoming = Array.isArray(cmd?.elementNodes) ? cmd.elementNodes : [];
    if (incoming.length) {
      elementNodes.value = mergeElementNodes(elementNodes.value, incoming);
    }
    const scope = String(cmd?.associateScope || "").trim();
    const incomingItems = Array.isArray(cmd?.pointItems)
      ? cmd.pointItems
      : Array.isArray(cmd?.point_items)
        ? cmd.point_items
        : null;
    // 先乐观回显（即使 PATCH 尚未返回 / alreadyPersisted 未透传）
    if (key && (Array.isArray(cmd?.elementIds) || incomingItems?.length || scope === "point")) {
      applyChapterElementIdsLocal(key, cmd?.elementIds || [], incoming, {
        selectionIds: cmd?.selectionIds,
        newElementIds: cmd?.newElementIds,
        pointItemLink: cmd?.pointItemLink,
        associateScope: scope || (cmd?.pointItemLink ? "point" : "chapter"),
        pointItems: incomingItems,
      });
    }
    if (key && cmd.alreadyPersisted) {
      const snap = cmd.chapter && typeof cmd.chapter === "object" ? cmd.chapter : null;
      const snapIds = Array.isArray(snap?.element_ids) ? snap.element_ids : null;
      const cmdIds = Array.isArray(cmd?.elementIds) ? cmd.elementIds : [];
      // 回包空 element_ids 不得盖掉本次刚关联的章级列表（否则芯片闪一下刷新就空）
      const committedIds =
        snapIds && snapIds.length
          ? snapIds
          : cmdIds.length
            ? cmdIds
            : Array.isArray(snapIds)
              ? snapIds
              : cmdIds;
      commitChapterBindingsFromServer(key, {
        ...(snap || {}),
        key,
        point_items: snap?.point_items || incomingItems,
        element_ids: [...committedIds],
      });
      saveHint.value = "已保存";
    } else if (key && (Array.isArray(cmd?.elementIds) || incomingItems?.length || scope === "point")) {
      // 草稿关联：芯片已由 applyChapterElementIdsLocal + pending 回显；
      // 禁止 hydrate，避免把尚未点保存的关键词/说明/占位章配置冲掉
      bumpBindingRevision();
      saveHint.value = "已关联（未保存）";
    }
  }
}

watch(
  () => props.locate?.token,
  (token, prev) => {
    if (!token || token === prev) return;
    nextTick(() => applyLocate(props.locate || {}));
  }
);

function onDraftInput(event) {
  emit("update:draftText", event?.target?.value || "");
}

function onDraftHtml(html) {
  emit("update:draftText", html || "");
}

function emitWrite(action, extra = {}) {
  const tid = String(taskId.value || "").trim();
  const bid = String(activeDoc.value?.blueprintId || "").trim();
  const writingTid = String(activeDoc.value?.writingTaskId || "").trim();
  const projectIds = (projectFolderIdsLocal.value || [])
    .map((x) => String(x || "").trim())
    .filter(Boolean);
  emit("write-action", {
    action,
    // 一律当前文档 id，禁止父级用过期 selectedBlueprint 兜底串蓝本
    taskId: tid,
    blueprintId: bid || tid,
    // 刚在 flush/ensureWritingCopy 里建好的副本还没回填到 activeDoc，
    // 这里必须带上 ensured 副本 id，否则父级回落到蓝本，后端再建一份（P282）
    writingTaskId: currentWritingTaskId() || writingTid || tid,
    chapterKey: selectedKey.value,
    chapter: selectedChapter.value,
    project_folder_ids: projectIds,
    project_folder_label: projectFolderLabel.value || folderLabelFromTree(projectIds),
    ...extra,
  });
}

function emitWizard(payload) {
  // 向导身份用库蓝本 id；学习/落盘必须打文档副本 w*
  const bid = String(
    activeDoc.value?.blueprintId ||
    (String(activeDoc.value?.kind || "") === "blueprint" ? activeDoc.value?.taskId : "") ||
    ""
  ).trim();
  const wid = String(activeDoc.value?.writingTaskId || outlineSourceTaskId() || "").trim();
  const tid = wid || String(taskId.value || "").trim();
  emit("wizard-action", {
    blueprint_id: bid || tid,
    task_id: tid,
    working_task_id: wid || undefined,
    writingTaskId: wid || undefined,
    ...payload,
  });
}

function openRestudyDialog({ keys, sequences, label, key } = {}) {
  const chapterKeys = (keys || []).map((k) => String(k || "").trim()).filter(Boolean);
  if (!chapterKeys.length) {
    ElMessage.warning("请先选择章节");
    return;
  }
  restudyTarget.value = {
    keys: chapterKeys,
    sequences: (sequences || []).map((s) => String(s || "").trim()).filter(Boolean),
    label: String(label || "").trim() || "当前章节",
    key: String(key || chapterKeys[0] || "").trim(),
  };
  restudyMethod.value = boundRestudyMethod.value;
  restudyPasteHtml.value = "";
  restudyDialogVisible.value = true;
}

function onRestudyDialogClosed() {
  restudyPasteHtml.value = "";
}

async function submitRestudyDialog() {
  const target = restudyTarget.value || {};
  const keys = (target.keys || []).map((k) => String(k || "").trim()).filter(Boolean);
  const method = String(restudyMethod.value || boundRestudyMethod.value).trim();
  if (!keys.length) {
    restudyDialogVisible.value = false;
    return;
  }
  const sourcePlain = restudyPastePlain.value;
  if (method === "source" && !sourcePlain) {
    ElMessage.warning("请先粘贴本章原文");
    return;
  }
  if (!(await flushConfigBeforeWrite())?.ok) return;
  const focusKey = String(target.key || keys[0] || "").trim();
  if (focusKey) {
    selectChapter(focusKey, null, { preserveDetailTab: true, rememberTab: false });
  }
  // 勿在分析前清本地关联：失败时会把要点要素冲掉；进度事件带 clear_element_bindings
  // 时由 applyChapterPointsLocal 按服务端回挂结果更新（保留已 rematch 的 element_id）
  restudyDialogVisible.value = false;
  const compose = composeOfChapter(focusKey);
  if (method === "auto") {
    emitWrite("generate_freeform_points", {
      chapterKeys: keys,
      chapterKey: focusKey || undefined,
      compose,
    });
    return;
  }
  emitWizard({
    step: "study",
    wizard_command: "re_study_chapters",
    chapter_keys: keys,
    chapter_sequences: target.sequences || [],
    study_message: target.label || "",
    study_scope: "selected",
    study_method: method,
    study_text: method === "source" ? sourcePlain : "",
    locate_chapter_key: focusKey,
    compose,
  });
}

async function confirmOutlineFromDoc() {
  const tid = String(outlineSourceTaskId() || "").trim();
  if (!tid || saving.value) return;
  saving.value = true;
  saveHint.value = "正在确认目录…";
  try {
    // 先直连任务确认，避免向导步已到 study 时被幂等短路、任务仍未确认
    const task = await request(`/api/writing/tasks/${encodeURIComponent(tid)}/outline/confirm`, {
      method: "POST",
    });
    outlineConfirmedLocal.value = Boolean(task?.outline_confirmed ?? true);
    // 确认与学习分开：确认后进入学习步，但不自动开跑
    emitWizard({
      step: "study",
      outline_confirmed: true,
      trigger_begin_study: false,
    });
    await loadFullOutline({ force: true });
    // 防止并发软刷新用旧缓存盖掉确认态
    outlineConfirmedLocal.value = true;
    emit("document-state", {
      taskId: tid,
      writingTaskId: sessionWritingTaskId() || tid,
      blueprintId: String(activeDoc.value?.blueprintId || "").trim(),
      outlineConfirmed: true,
      wizardStep: "study",
    });
    ElMessage.success("目录已确认，可再决定全部分析或指定章节");
    saveHint.value = "";
  } catch (error) {
    saveHint.value = "";
    ElMessage.error(error?.message || "确认目录失败");
  } finally {
    saving.value = false;
  }
}

function isOutlinePhaseAction(act) {
  const id = typeof act === "string" ? act : String(act?.id || "");
  return (
    id === "confirm_outline" ||
    id === "re_extract" ||
    id === "re_upload" ||
    id === "go_outline_confirm" ||
    id === "add_chapter" ||
    id === "remove_chapter" ||
    id === "study_all" ||
    id === "add_chapter" ||
    id === "remove_chapters" ||
    id === "renumber_outline" ||
    id === "move_chapter_up" ||
    id === "move_chapter_down" ||
    id === "study_chapter" ||
    id === "write_analyzed" ||
    id === "write_points_ready" ||
    id === "generate_points" ||
    id === "regenerate_outline" ||
    id === "save_as_blueprint" ||
    id === "save_and_retry" ||
    id === "start_writing" ||
    id === "retry" ||
    id === "associate_elements"
  );
}

function isSelectedWizardDoc() {
  return String(activeDoc.value?.wizardMode || activeDoc.value?.mode || "").trim() === "selected";
}

function onWizardStepperClick(row) {
  if (!row?.done || row.current || blockingLoad.value) return;
  const id = String(row.id || "").trim();
  if (id === "meta") {
    ElMessage.info("名称可在文档窗口标题处修改");
    return;
  }
  if (isSelectedWizardDoc()) {
    if (id === "outline_confirm") {
      emitWizard({ step: "outline_confirm", wizard_command: "go_outline_confirm" });
    }
    return;
  }
  if (id === "upload") {
    outlineConfirmedLocal.value = false;
    emitWizard({
      wizard_command: "re_upload_sample",
      step: "upload",
      outline_confirmed: false,
    });
    return;
  }
  if (id === "outline") {
    outlineConfirmedLocal.value = false;
    emitWizard({
      wizard_command: "re_extract_outline",
      step: "outline",
      outline_confirmed: false,
    });
    return;
  }
  if (id === "outline_confirm") {
    emitWizard({ step: "outline_confirm", wizard_command: "go_outline_confirm" });
  }
}

async function runPhaseAction(act) {
  // 确认/改目录不跟对话 sending 绑死：提取刚结束时常还在落库，按钮必须能点
  const id = String(act?.id || "");
  // 暂停是任务级动作：写作/分析锁生效时也必须能点，且不依赖当前章配置是否已落盘
  if (id === "pause_writing") {
    emitWrite("pause_writing");
    return;
  }
  if (blockingLoad.value) return;
  const flushFirst =
    id === "write_analyzed" ||
    id === "start_writing" ||
    id === "save_and_retry" ||
    id === "retry" ||
    id === "study_all" ||
    id === "study_chapter";
  if (saving.value && !flushFirst) return;
  if (props.busy && !isOutlinePhaseAction(id)) return;
  if (id === "confirm_outline") {
    if (isFreeformDoc.value) {
      // 无蓝本：确认大纲并自动生成写作信息；树有勾选则只起草勾选章要点
      const keys = orderedCheckedKeys();
      emitWrite("confirm_freeform_outline", {
        ...(keys.length ? { chapterKeys: keys } : {}),
      });
      return;
    }
    confirmOutlineFromDoc();
    return;
  }
  if (id === "regenerate_outline") {
    if (!isFreeformDoc.value) return;
    emitWrite("regenerate_freeform_outline", {
      taskId: String(taskId.value || "").trim(),
    });
    return;
  }
  if (id === "generate_points") {
    const scope = String(act?.scope || "").trim() || "bulk";
    const missingKeys = outlineNodes.value
      .filter((ch) => chapterNeedsStudy(ch) && !chapterIsStructure(ch))
      .map((ch) => String(ch.key || "").trim())
      .filter(Boolean);
    const writableKeys = outlineNodes.value
      .filter((ch) => !chapterIsStructure(ch))
      .map((ch) => String(ch.key || "").trim())
      .filter(Boolean);
    const selected = String(selectedKey.value || "").trim();
    let chapterKeys;
    let focusKey;
    if (scope === "chapter") {
      focusKey = selected;
      if (!focusKey) {
        ElMessage.warning("请先选择章节");
        return;
      }
      chapterKeys = [focusKey];
    } else {
      // 文档级：有勾选优先勾选；否则缺要点章 / 全量可写章
      const fallback = missingKeys.length ? missingKeys : writableKeys;
      chapterKeys = scopedOrFallbackKeys(fallback);
      focusKey =
        (selected && chapterNeedsStudy(selectedChapter.value) ? selected : "") ||
        chapterKeys[0] ||
        selected;
    }
    if (focusKey) selectChapter(focusKey, "config");
    emitWrite("generate_freeform_points", {
      chapterKeys: chapterKeys.length ? chapterKeys : undefined,
      chapterKey: focusKey || undefined,
    });
    return;
  }
  if (id === "write_points_ready") {
    if (!(await flushConfigBeforeWrite())?.ok) return;
    const readyKeys = outlineNodes.value
      .filter((ch) => !chapterNeedsStudy(ch) && !chapterIsStructure(ch))
      .map((ch) => String(ch.key || "").trim())
      .filter(Boolean);
    const chapterKeys = scopedOrFallbackKeys(readyKeys).filter((k) => {
      const ch = chapters.value.find((c) => String(c?.key || "") === k);
      return ch && !chapterNeedsStudy(ch) && !chapterIsStructure(ch);
    });
    const focusKey = chapterKeys[0] || String(selectedKey.value || "").trim();
    if (!chapterKeys.length) {
      ElMessage.info("请先勾选已配要点的章节，或先生成写作要点");
      return;
    }
    if (focusKey) selectChapter(focusKey, "content");
    emitWrite("start_writing", buildWriteActionPayload(chapterKeys, focusKey));
    return;
  }
  if (id === "save_as_blueprint") {
    if (!showSaveAsBlueprint.value) {
      ElMessage.info(
        showSyncToBlueprintLibrary.value
          ? "当前已有源蓝本，请用「同步到蓝本库」回写改动"
          : "请先确认大纲后再收录到蓝本库"
      );
      return;
    }
    emitWrite("save_freeform_as_blueprint", {
      taskId: String(taskId.value || "").trim(),
    });
    return;
  }
  if (id === "sync_to_blueprint_library") {
    if (!showSyncToBlueprintLibrary.value) {
      ElMessage.info("当前没有可回写的源蓝本；尚未入库请先「收录到蓝本库」");
      return;
    }
    const syncTid = String(
      activeDoc.value?.writingTaskId ||
      activeDoc.value?.taskId ||
      taskId.value ||
      ""
    ).trim();
    emitWrite("sync_document_to_blueprint_library", { taskId: syncTid });
    return;
  }
  if (id === "re_upload") {
    if (isSelectedWizardDoc()) {
      ElMessage.info("选用已有蓝本没有上传样板步骤");
      return;
    }
    outlineConfirmedLocal.value = false;
    emitWizard({
      wizard_command: "re_upload_sample",
      outline_confirmed: false,
      step: "upload",
    });
    return;
  }
  if (id === "re_extract") {
    const wid = String(activeDoc.value?.writingTaskId || outlineSourceTaskId() || "").trim();
    if (isSelectedWizardDoc() && !wid) {
      ElMessage.info("请先在对话里选用蓝本并打开文档副本，再重新提取");
      return;
    }
    outlineConfirmedLocal.value = false;
    emitWizard({
      wizard_command: "re_extract_outline",
      working_task_id: wid || undefined,
      outline_confirmed: false,
      step: "outline",
    });
    return;
  }
  if (id === "go_outline_confirm") {
    emitWizard({
      wizard_command: "go_outline_confirm",
      step: "outline_confirm",
    });
    return;
  }
  if (id === "study_all") {
    if (!outlineConfirmed.value) {
      // 只打开确认目录，不自动确认
      ElMessage.info("请先确认目录后再分析");
      emitWizard({ step: "outline_confirm", wizard_command: "go_outline_confirm" });
      return;
    }
    if (!(await flushConfigBeforeWrite())?.ok) return;
    const focusKey = firstStudyTargetKey() || String(selectedKey.value || "").trim();
    if (focusKey) selectChapter(focusKey, "config");
    emitWizard({
      step: "study",
      wizard_command: "go_study",
      // 仅用于小窗定位，不限制实际分析范围
      ...(focusKey ? { locate_chapter_key: focusKey } : {}),
    });
    return;
  }
  if (id === "write_analyzed") {
    if (!(await flushConfigBeforeWrite())?.ok) return;
    const analyzedKeys = outlineNodes.value
      .filter((ch) => chapterWritableAfterStudy(ch))
      .map((ch) => String(ch.key || "").trim())
      .filter(Boolean);
    const chapterKeys = scopedOrFallbackKeys(analyzedKeys).filter((k) => {
      const ch =
        chapters.value.find((c) => String(c?.key || "") === k) ||
        // 占位章可能不在 chapters 运行时列表里，回落到目录节点判断
        outlineNodes.value.find((n) => String(n?.key || "") === k);
      return chapterWritableAfterStudy(ch);
    });
    const focusKey = chapterKeys[0] || firstWriteTargetKey();
    if (!chapterKeys.length) {
      ElMessage.info("请先勾选已分析章节，或先完成分析");
      return;
    }
    if (focusKey) selectChapter(focusKey, "preview", { mainView: "preview" });
    emitWrite("write_analyzed_only", buildWriteActionPayload(chapterKeys, focusKey || selectedKey.value));
    return;
  }
  if (id === "study_chapter") {
    const key = selectedKey.value;
    if (!key) return;
    if (!outlineConfirmed.value) {
      ElMessage.info("请先确认目录后再分析");
      emitWizard({ step: "outline_confirm", wizard_command: "go_outline_confirm" });
      return;
    }
    openRestudyDialog({
      keys: [key],
      sequences: [
        String(selectedChapter.value?.sequence || selectedOutlineNode.value?.sequence || "").trim(),
      ].filter(Boolean),
      label: chapterLabel(selectedChapter.value || selectedOutlineNode.value),
      key,
    });
    return;
  }
  if (id === "save_config") {
    await saveChapterConfig();
    return;
  }
  if (id === "add_chapter") {
    addChapter();
    return;
  }
  if (id === "remove_chapters") {
    await removeSelectedChapters();
    return;
  }
  if (id === "renumber_outline") {
    await renumberOutlineSequences();
    return;
  }
  if (id === "move_chapter_up" || id === "move_chapter_down") {
    await moveSelectedChapterSibling(id === "move_chapter_up" ? -1 : 1);
    return;
  }
  if (id === "start_writing") {
    const flushed = await flushConfigBeforeWrite();
    if (!flushed?.ok) return;
    // 配置没脏时 flush 会提前返回、不建副本：开写前单独确保一份，
    // 否则 payload 带的是蓝本 id，后端又建一份（P282）
    await ensureWritingCopy();
    const readyKeys = outlineNodes.value
      .filter((ch) => !chapterIsStructure(ch) && !chapterNeedsStudy(ch))
      .map((ch) => String(ch.key || "").trim())
      .filter(Boolean);
    const focusCh = selectedChapter.value || selectedOutlineNode.value;
    const focusIsPlaceholder =
      chapterIsMaterialsPlaceholder(focusCh) || configDraft.materials_expand;
    const placeholderKey = focusIsPlaceholder
      ? String(focusCh?.key || selectedKey.value || "").trim()
      : "";
    // 有勾选：只写勾选；无勾选且按钮标「全部」时写全部可写章；
    // 占位章「开始写本章」：只展开本章，确认后只写新展开的章（不带其它 54 章）
    const checked = orderedCheckedKeys();
    let chapterKeys;
    if (placeholderKey && !String(act?.label || "").includes("全部")) {
      // 若勾选了其它可写章，一并作为展开后的续写范围；否则仅本占位
      const checkedWritable = checked.filter((k) => {
        if (k === placeholderKey) return false;
        const ch = chapters.value.find((c) => String(c?.key || "") === k);
        return ch && !chapterIsStructure(ch) && !chapterNeedsStudy(ch);
      });
      chapterKeys = checkedWritable;
    } else if (checked.length) {
      chapterKeys = checked.filter((k) => {
        const ch = chapters.value.find((c) => String(c?.key || "") === k);
        return ch && !chapterIsStructure(ch) && !chapterNeedsStudy(ch);
      });
    } else if (String(act?.label || "").includes("全部")) {
      chapterKeys = readyKeys;
    } else if (String(act?.label || "").includes("继续写作")) {
      // 任务级续写：只补还没写过的章，别把已写作/待确认的章整章重写
      chapterKeys = readyKeys.filter((k) => {
        const ch = chapters.value.find((c) => String(c?.key || "") === k);
        const st = String(ch?.status || "").trim();
        return !["confirmed", "awaiting_confirm", "needs_human", "skipped"].includes(st);
      });
    } else {
      const focus = firstWriteTargetKey() || String(selectedKey.value || "").trim();
      chapterKeys = focus ? [focus] : readyKeys;
    }
    const extra = {};
    if (placeholderKey) {
      extra.materials_expand_key = placeholderKey;
      extra.materials_expand_only = !chapterKeys.length;
    }
    if (!chapterKeys.length && !placeholderKey) {
      ElMessage.info("请先勾选要写作的章节，或先为章节配置要点");
      return;
    }
    const focusKey = chapterKeys[0] || placeholderKey;
    emitWrite(
      "start_writing",
      buildWriteActionPayload(chapterKeys, focusKey, {
        already_persisted: Boolean(flushed.already_persisted),
        from_doc_window: true,
        chapterConfig: currentChapterConfigPayload(),
        ...extra,
      })
    );
    return;
  }
  if (id === "save_and_retry" || id === "retry") {
    // 开始写本章 / 重写本章：一律先保存当前章节，再按落盘配置开写
    const flushed = await flushConfigBeforeWrite({ force: true });
    if (!flushed?.ok) return;
    await ensureWritingCopy();
    const written = chapterHasDraft(selectedChapter.value);
    const writeMode =
      act?.writeMode ||
      (id === "save_and_retry" || written ? "rewrite" : "start");
    emitWrite("save_and_retry", {
      writeMode,
      already_persisted: Boolean(flushed.already_persisted),
      from_doc_window: true,
      chapterConfig: currentChapterConfigPayload(),
    });
    return;
  }
  if (id === "confirm" || id === "retry_search" || id === "associate_elements") {
    if (id === "associate_elements") {
      pendingPointItemLink.value = null;
      emitWrite("associate_elements", { associateScope: "chapter" });
      return;
    }
    emitWrite(id);
  }
}

async function persistFromTopology(chapters) {
  if (!Array.isArray(chapters)) return taskId.value ? { outline: { chapters: outlineNodes.value } } : null;
  return persistOutlineNodes(chapters, { replaceTree: true });
}

function onTopologySelect(index) {
  topologyFocus.value = index;
  const node = outlineNodes.value[index];
  if (node?.key) selectChapter(node.key);
}

function onTopologyAdd(index) {
  const list = outlineNodes.value.map((item) => ({ ...item }));
  const anchor = list[index] || { level: 1 };
  const key = `ch-new-${Date.now().toString(36)}`;
  list.splice(index + 1, 0, {
    key,
    sequence: "",
    title: "新章节",
    level: anchor.level || 1,
    parent: "",
    parent_sequence: "",
    points: [],
    keywords: [],
    describes: "",
    reference_text: "",
    fixed_output: false,
    presence: presenceForCompose(COMPOSE_HYBRID),
    compose: COMPOSE_HYBRID,
    structure_only: false,
    element_ids: [],
    material_files: [],
  });
  persistOutlineNodes(list, { selectKey: key, replaceTree: true });
}

function onTopologyRemove(index) {
  const list = outlineNodes.value.map((item) => ({ ...item }));
  if (index < 0 || index >= list.length) return;
  list.splice(index, 1);
  persistOutlineNodes(list, { selectKey: list[Math.max(0, index - 1)]?.key || "", replaceTree: true });
}

async function saveElementNodes(elements, { replace = false } = {}) {
  // 要素落盘同样要落到本文档副本（P97）
  if (!(await ensurePersistTargetReady())) {
    ElMessage.warning("请先在对话里开写或分析要点，再改要素");
    return;
  }
  const targets = configPersistTaskIds();
  if (!targets.length) return;
  saving.value = true;
  saveHint.value = "正在保存要素…";
  try {
    let latest = elements || [];
    for (const tid of targets) {
      let toWrite = elements || [];
      if (!replace) {
        // 增量保存：服务端已有的要素要保住（别的章可能刚加了槽位/文件）
        try {
          const slim = await request(
            docOutlineUrl(tid, {
              fresh: true,
              writingTaskId: String(activeDoc.value?.writingTaskId || "").trim(),
            })
          );
          const server = Array.isArray(slim?.element_nodes) ? slim.element_nodes : [];
          toWrite = mergeElementNodes(server, toWrite);
        } catch {
          toWrite = mergeElementNodes(elementNodes.value, toWrite);
        }
      }
      // replace=true（删除要素）：**整表替换**，绝不把服务端旧数据并回来，
      // 否则刚删掉的要素会被 mergeElementNodes 复活，写作时又出现在资料里。
      // 蓝本视图必须带写作副本 id：后端读要素时副本优先，写蓝本会被副本盖回
      const widQ = String(activeDoc.value?.writingTaskId || "").trim();
      const elUrl =
        `/api/writing/tasks/${encodeURIComponent(tid)}/elements` +
        (widQ ? `?writing_task_id=${encodeURIComponent(widQ)}` : "");
      const updated = await request(elUrl, {
        method: "PUT",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          elements: toWrite,
          ...(replace ? { replace_elements: true } : {}),
        }),
      });
      latest = updated?.element_nodes || toWrite || [];
      if (tid === targets[0]) {
        latest = [...latest];
      }
    }
    elementNodes.value = latest;
    saveHint.value = "";
    // 父级按 taskId 索引要素：写作 clone 与蓝本都登记，避免重试取空
    for (const tid of targets) {
      emit("elements-saved", { taskId: tid, elementNodes: elementNodes.value });
    }
    await loadFullOutline({ force: true });
  } catch (error) {
    saveHint.value = error?.message || "保存要素失败";
    throw error;
  } finally {
    saving.value = false;
  }
}

function openElementEditor(node, { preferFile = false, pointItemId = "", pointIndex = -1 } = {}) {
  if (!node?.id) return;
  if (!elementEditorFromDoc.value) elementExtraChapterKeys.value = [];
  let kind = node.kind === "rag_search" ? "file" : node.kind;
  if (preferFile && kind !== "file") {
    kind = "file";
    ElMessage.info("已切换为「文件」要素；请上传文件并手动解析后再保存");
  }
  elementDraft.value = {
    ...node,
    kind,
    material_files: [...(node.material_files || [])],
    files: Array.isArray(node.files) ? node.files.map((f) => ({ ...f })) : [],
    kv_pairs: kvPairsFromElement(node).map((p) => ({ ...p })),
    file_slots: Array.isArray(node.file_slots) && node.file_slots.length
      ? node.file_slots.map((s) => ({
        no: Number(s?.no) > 0 ? Number(s.no) : 0,
        name: String(s?.name || ""),
      }))
      : [{ no: 0, name: "" }],
    ref_key: node.ref_key || "",
    ref_kind: node.kind === "node_ref" ? "element" : node.ref_kind || "chapter",
    ref_field:
      node.kind === "node_ref"
        ? "result"
        : node.ref_field || (node.ref_kind === "element" ? "result" : "points"),
    // 引用章节正文：编辑时要带出已选章节，否则一保存就被清空
    ref_chapter_keys: refChapterKeysOf(node),
    write_pack_max_chars: Number(node.write_pack_max_chars) || 0,
    _pointItemId: String(pointItemId || "").trim(),
    _pointIndex: Number.isFinite(Number(pointIndex)) ? Number(pointIndex) : -1,
  };
  elementDialogVisible.value = true;
}

async function saveProjectFolders() {
  const tid = String(projectFoldersTargetTid.value || "").trim();
  if (!tid || saving.value) return;
  const ids = (projectFolderIdsLocal.value || []).map((x) => String(x || "").trim()).filter(Boolean);
  const label = projectFolderLabel.value || (ids.length ? `已选 ${ids.length} 项` : "");
  saving.value = true;
  saveHint.value = "正在保存项目资料…";
  try {
    // 写作任务：直接落库；蓝本预选：只回传父级写入会话，开写时带入 clone
    if (/^w/i.test(tid) || String(activeDoc.value?.writingTaskId || "") === tid) {
      await request(`/api/writing/tasks/${encodeURIComponent(tid)}/project-folders`, {
        method: "PUT",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ project_folder_ids: ids, project_folder_label: label }),
      });
    }
    projectFolderLabel.value = label;
    emit("project-folders-saved", {
      taskId: tid,
      writingTaskId: String(activeDoc.value?.writingTaskId || tid).trim(),
      project_folder_ids: ids,
      project_folder_label: label,
    });
    saveHint.value = "项目资料已保存";
    ElMessage.success(ids.length ? "项目资料根已更新" : "已清空项目资料根");
  } catch (error) {
    saveHint.value = error?.message || "保存项目资料失败";
    ElMessage.error(saveHint.value);
  } finally {
    saving.value = false;
  }
}

async function persistMaterialsPackSchema(schema, { prune = true } = {}) {
  const pid = String(materialsPackIdLocal.value || "").trim();
  if (!pid) return null;
  const bid = String(activeDoc.value?.blueprintId || activeDoc.value?.taskId || "").trim();
  try {
    const updated = await request(
      `/api/writing/materials-packs/${encodeURIComponent(pid)}/sync-schema`,
      {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          slot_schema: schema,
          blueprint_id: bid,
          prune: Boolean(prune),
        }),
      }
    );
    if (updated) materialsPack.value = updated;
    return updated;
  } catch (error) {
    ElMessage.error(error?.message || "保存资料包槽位失败");
    return null;
  }
}

/** 要素引用槽位 → 合并进资料包（不 prune，避免冲掉资料包已配槽位） */
async function syncMaterialsPackSchema(packId) {
  const pid = String(packId || materialsPackIdLocal.value || "").trim();
  if (!pid) return null;
  const fromEls = materialsSlotSchemaFromElements.value;
  if (!fromEls.length) return null;
  const packSchema = Array.isArray(materialsPack.value?.slot_schema)
    ? materialsPack.value.slot_schema
    : [];
  const byNo = new Map();
  for (const s of [...packSchema, ...fromEls]) {
    const no = Number(s?.no) > 0 ? Number(s.no) : 0;
    if (no < 1) continue;
    const prev = byNo.get(no) || { no, name: "", query: "" };
    if (s?.name) prev.name = String(s.name);
    if (s?.query) prev.query = String(s.query);
    byNo.set(no, prev);
  }
  const ordered = [];
  const seen = new Set();
  for (const row of materialsSlotRows.value || []) {
    const no = Number(row?.no) > 0 ? Number(row.no) : 0;
    if (no < 1 || !byNo.has(no) || seen.has(no)) continue;
    ordered.push(byNo.get(no));
    seen.add(no);
  }
  for (const [no, slot] of byNo) {
    if (seen.has(no)) continue;
    ordered.push(slot);
  }
  return persistMaterialsPackSchema(ordered, { prune: false });
}

async function loadMaterialsPack(packId) {
  const pid = String(packId || "").trim();
  materialsPackIdLocal.value = pid;
  if (!pid) {
    materialsPack.value = null;
    return;
  }
  try {
    let pack = await request(`/api/writing/materials-packs/${encodeURIComponent(pid)}`);
    materialsPack.value = pack;
    // 仅把要素新增的槽位号合并进包，不删资料包已有槽位
    if (materialsSlotSchemaFromElements.value.length) {
      const synced = await syncMaterialsPackSchema(pid);
      if (synced) pack = synced;
    }
    materialsPack.value = pack;
  } catch {
    materialsPack.value = { id: pid, name: pid, slots_fill: [], slot_schema: [], in_library: false };
  }
}

/** 切文档时先清掉旧包展示；有预建包则立刻挂上，正式绑定等目录拉取后再对齐 */
async function resetMaterialsPackForActiveDoc({ sameDocRefresh = false } = {}) {
  const pending = String(pendingMaterialsPackIdLocal.value || "").trim();
  const targetTid = String(materialsPackTargetTid.value || "").trim();
  // 无写作副本：只展示本档预建包（可为空）
  if (!targetTid) {
    await loadMaterialsPack(pending);
    return;
  }
  if (sameDocRefresh && materialsPackIdLocal.value) {
    return;
  }
  // 有写作副本：先清空，避免短暂串旧档；目录拉取成功后再 bind
  const prevPack = String(materialsPackIdLocal.value || "").trim();
  materialsPackIdLocal.value = "";
  materialsPack.value = null;
  if (pending) {
    await loadMaterialsPack(pending);
    return;
  }
  if (sameDocRefresh && prevPack) {
    await loadMaterialsPack(prevPack);
  }
}

async function addMaterialsSlot() {
  if (!materialsPackIdLocal.value) {
    ElMessage.warning("请先绑定资料包");
    return;
  }
  const rows = packSchemaPayloadFromRows(materialsSlotRows.value);
  const maxNo = Math.max(0, ...rows.map((r) => r.no));
  rows.push({ no: maxNo + 1, name: "", query: "" });
  await persistMaterialsPackSchema(rows, { prune: true });
}

async function removeMaterialsSlot(slotNo) {
  const no = Number(slotNo) || 0;
  if (no < 1) return;
  const rows = packSchemaPayloadFromRows(materialsSlotRows.value).filter((r) => r.no !== no);
  await persistMaterialsPackSchema(rows, { prune: true });
}

async function moveMaterialsSlot(slotNo, direction) {
  const pid = String(materialsPackIdLocal.value || "").trim();
  const no = Number(slotNo) || 0;
  const dir = Number(direction) || 0;
  if (!pid || no < 1 || !dir) return;
  const nos = (materialsSlotRows.value || [])
    .map((r) => Number(r?.no) || 0)
    .filter((n) => n >= 1);
  const idx = nos.indexOf(no);
  const j = idx + dir;
  if (idx < 0 || j < 0 || j >= nos.length) return;
  const next = [...nos];
  const tmp = next[idx];
  next[idx] = next[j];
  next[j] = tmp;
  try {
    const updated = await request(
      `/api/writing/materials-packs/${encodeURIComponent(pid)}/slots/reorder`,
      {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ order: next }),
      }
    );
    if (updated) materialsPack.value = updated;
  } catch (error) {
    ElMessage.error(error?.message || "调整槽位顺序失败");
  }
}

let packSlotUpdateTimer = 0;
let packSlotUpdatePending = false;
function flushMaterialsSlotSchemaPersist() {
  if (!packSlotUpdatePending) return;
  packSlotUpdatePending = false;
  clearTimeout(packSlotUpdateTimer);
  packSlotUpdateTimer = 0;
  if (!materialsPackIdLocal.value || !materialsPack.value) return;
  void persistMaterialsPackSchema(packSchemaPayloadFromRows(materialsSlotRows.value), {
    prune: true,
  });
}
function updateMaterialsSlot(slotNo, patch) {
  const no = Number(slotNo) || 0;
  if (no < 1 || !materialsPack.value) return;
  const schema = Array.isArray(materialsPack.value.slot_schema)
    ? materialsPack.value.slot_schema.map((s) => ({ ...s }))
    : [];
  let hit = schema.find((s) => Number(s?.no) === no);
  if (!hit) {
    hit = { no, name: "", query: "" };
    schema.push(hit);
  }
  if (Object.prototype.hasOwnProperty.call(patch || {}, "name")) {
    hit.name = String(patch.name || "");
  }
  hit.query = "";
  materialsPack.value = {
    ...materialsPack.value,
    slot_schema: schema.sort((a, b) => Number(a.no) - Number(b.no)),
  };
  packSlotUpdatePending = true;
  clearTimeout(packSlotUpdateTimer);
  packSlotUpdateTimer = setTimeout(() => {
    flushMaterialsSlotSchemaPersist();
  }, 450);
}

async function refreshLibraryPackOptions() {
  try {
    const rid = robotId.value;
    const url = rid
      ? `/api/writing/robots/${encodeURIComponent(rid)}/materials-packs?in_library=true`
      : "/api/writing/materials-packs?in_library=true";
    const data = await request(url);
    libraryPackOptions.value = Array.isArray(data?.items) ? data.items : [];
  } catch {
    libraryPackOptions.value = [];
  }
}

async function putTaskMaterialsPack(packId, { skip = false } = {}) {
  const tid = String(materialsPackTargetTid.value || "").trim();
  if (!tid) {
    // 开写前：资料包记到会话，开写时再绑写作文档
    const pid = String(packId || "").trim();
    emit("materials-pack-pending", {
      packId: skip ? "" : pid,
      skip: Boolean(skip),
      blueprintId: String(activeDoc.value?.blueprintId || activeDoc.value?.taskId || "").trim(),
    });
    if (!skip && pid) await loadMaterialsPack(pid);
    else await loadMaterialsPack("");
    ElMessage.success(skip || !pid ? "已取消预选资料包" : "资料包已预选，开写时自动绑定");
    return;
  }
  saving.value = true;
  try {
    const task = await request(`/api/writing/tasks/${encodeURIComponent(tid)}/materials-pack`, {
      method: "PUT",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(skip ? { skip: true } : { pack_id: packId || "" }),
    });
    await loadMaterialsPack(String(task?.materials_pack_id || "").trim());
    ElMessage.success(skip || !packId ? "已解绑资料包" : "资料包已绑定");
  } catch (error) {
    ElMessage.error(error?.message || "绑定资料包失败");
  } finally {
    saving.value = false;
  }
}

async function createAndBindMaterialsPack() {
  let name = "";
  try {
    const { value } = await ElMessageBox.prompt("给资料包起个名字（默认待入库）", "新建资料包", {
      confirmButtonText: "创建并绑定",
      cancelButtonText: "取消",
      inputPlaceholder: "如：某某项目资料",
    });
    name = String(value || "").trim() || "未命名资料包";
  } catch {
    return;
  }
  saving.value = true;
  try {
    const bid = String(activeDoc.value?.blueprintId || activeDoc.value?.taskId || "").trim();
    // 新建时至少带一个空槽，便于立刻上传；也可再点「添加槽位」
    const initialSchema = materialsSlotSchemaFromElements.value.length
      ? materialsSlotSchemaFromElements.value
      : [{ no: 1, name: "", query: "" }];
    const pack = await request("/api/writing/materials-packs", {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({
        name,
        in_library: false,
        slot_schema: initialSchema,
        blueprint_id: bid,
      }),
    });
    await putTaskMaterialsPack(pack?.id);
  } catch (error) {
    ElMessage.error(error?.message || "新建资料包失败");
    saving.value = false;
  }
}

async function bindExistingMaterialsPack() {
  await refreshLibraryPackOptions();
  const options = libraryPackOptions.value || [];
  if (!options.length) {
    ElMessage.warning("资料库还没有已入库的资料包，请先新建或到「资料库」确认入库");
    return;
  }
  try {
    const { value } = await ElMessageBox.prompt(
      `输入资料包 id（已入库：${options.map((p) => `${p.name}=${p.id}`).join("；")}）`,
      "换绑资料包",
      {
        confirmButtonText: "绑定",
        cancelButtonText: "取消",
        inputPlaceholder: options[0]?.id || "mp-…",
        inputValue: options[0]?.id || "",
      }
    );
    const packId = String(value || "").trim();
    if (!packId) return;
    await putTaskMaterialsPack(packId);
  } catch {
    /* cancel */
  }
}

async function unbindMaterialsPack() {
  await putTaskMaterialsPack("", { skip: true });
}

async function clearMaterialsPackFactStore() {
  // 事实库按写作副本（w*）落盘，蓝本 id 下一份都没有：这里必须用副本 id，
  // 否则清理永远返回 0，界面误报「还没有抽取过事实」（P280）。
  const tid = String(currentWritingTaskId() || "").trim();
  if (!tid) {
    ElMessage.warning("当前文档还没有写作副本，没有可清理的事实库");
    return;
  }
  try {
    await ElMessageBox.confirm(
      "清理本任务的事实库缓存？只删归因结果，不删资料与切片；下次写作会重新抽取事实。",
      "清理缓存",
      { type: "warning", confirmButtonText: "清理", cancelButtonText: "取消" }
    );
  } catch {
    return;
  }
  try {
    const res = await request(
      `/api/writing/tasks/${encodeURIComponent(tid)}/fact-store/clear`,
      { method: "POST", headers: authHeaders() }
    );
    const count = Number(res?.deleted || 0);
    if (count > 0) {
      ElMessage.success(`已清理本任务 ${count} 份事实库`);
    } else {
      ElMessage.info(`写作副本 ${tid} 还没有抽取过事实`);
    }
  } catch (error) {
    ElMessage.error(error?.message || "清理失败");
  }
}

async function confirmMaterialsPackLibrary() {
  const pid = String(materialsPackIdLocal.value || "").trim();
  if (!pid) return;
  saving.value = true;
  try {
    await request(`/api/writing/materials-packs/${encodeURIComponent(pid)}`, {
      method: "PATCH",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ in_library: true }),
    });
    await loadMaterialsPack(pid);
    ElMessage.success("已确认入库，可在资料库选用");
  } catch (error) {
    ElMessage.error(error?.message || "入库失败");
  } finally {
    saving.value = false;
  }
}

async function uploadMaterialsSlot(slotNo, event) {
  const pid = String(materialsPackIdLocal.value || "").trim();
  const file = event?.target?.files?.[0];
  if (event?.target) event.target.value = "";
  if (!pid || !file) return;
  saving.value = true;
  saveHint.value = `正在上传到槽位 ${slotNo}…`;
  try {
    const form = new FormData();
    form.append("file", file);
    materialsPack.value = await request(
      `/api/writing/materials-packs/${encodeURIComponent(pid)}/slots/${encodeURIComponent(slotNo)}/files`,
      {
        method: "POST",
        headers: authHeaders(),
        body: form,
      }
    );
    // 会话卡片与本窗共用一份槽位状态：上传完立刻回传，卡片无需手动刷新
    emit("materials-pack-updated", materialsPack.value);
    saveHint.value = "";
    ElMessage.success(`槽位 ${slotNo} 已更新`);
  } catch (error) {
    saveHint.value = error?.message || "上传失败";
    ElMessage.error(saveHint.value);
  } finally {
    saving.value = false;
  }
}

async function clearMaterialsSlot(slotNo) {
  const pid = String(materialsPackIdLocal.value || "").trim();
  if (!pid) return;
  saving.value = true;
  try {
    materialsPack.value = await request(
      `/api/writing/materials-packs/${encodeURIComponent(pid)}/slots/${encodeURIComponent(slotNo)}/files`,
      { method: "DELETE", headers: authHeaders() }
    );
    emit("materials-pack-updated", materialsPack.value);
    ElMessage.success(`已清除槽位 ${slotNo}`);
  } catch (error) {
    ElMessage.error(error?.message || "清除失败");
  } finally {
    saving.value = false;
  }
}

async function parseMaterialsSlot(slotNo) {
  const pid = String(materialsPackIdLocal.value || "").trim();
  const no = Number(slotNo) || 0;
  if (!pid || no < 1) return;
  const running = materialParseJobs.value[no];
  // 失败的任务会留在面板上供排查，允许直接重试
  if (running && !running.failed) return;
  saveHint.value = `正在解析槽位 ${no}…`;
  const patchJob = (patch) => {
    const prev = materialParseJobs.value[no] || {};
    const next = { ...prev, ...patch };
    // 过程日志与写作进度的过程条一致：每来一条新 detail 追加一行，供弹窗逐条展示。
    // detail 相同则跳过 —— 同一文案会在多次百分比刷新里重复推送。
    const line = String(patch.detail ?? "").trim();
    if (line) {
      const logs = Array.isArray(prev.logs) ? prev.logs : [];
      if (logs[logs.length - 1] !== line) next.logs = [...logs, line].slice(-60);
    }
    materialParseJobs.value = { ...materialParseJobs.value, [no]: next };
  };
  // 重试时先清掉上一次的过程日志，否则新旧两轮会混在一起
  materialParseJobs.value = { ...materialParseJobs.value, [no]: {} };
  patchJob({
    stage: "解析",
    percent: 0,
    detail: "提交解析任务",
    indeterminate: false,
  });
  let failure = "";
  let failed = false;
  try {
    // 已解析过的槽位是「重新解析」：必须带 force，否则后端命中缓存直接返回，
    // 缓存里的旧解析结果与资料池都不会更新
    const fill = (materialsPack.value?.slots_fill || []).find(
      (item) => Number(item?.slot_no) === no
    );
    const again = String(fill?.parse_status || "") === "parsed";
    const response = await fetch(
      `/api/writing/materials-packs/${encodeURIComponent(pid)}/slots/${encodeURIComponent(no)}/parse/stream`,
      {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ force: again }),
      }
    );
    await readStream(response, (event) => {
      if (event?.type === "progress") {
        patchJob({
          stage: String(event.stage || ""),
          percent: Math.max(0, Math.min(100, Number(event.percent) || 0)),
          detail: String(event.detail || ""),
          indeterminate: !!event.indeterminate,
        });
      } else if (event?.type === "done") {
        if (event.pack) {
          materialsPack.value = event.pack;
          emit("materials-pack-updated", event.pack);
        }
        patchJob({ stage: "完成", percent: 100, detail: "解析、清洗、入池完成", indeterminate: false });
      } else if (event?.type === "error") {
        failure = String(event.detail || "解析失败");
      }
    });
    if (failure) throw new Error(failure);
    saveHint.value = "";
    ElMessage.success(`槽位 ${no} 已解析`);
  } catch (error) {
    failed = true;
    saveHint.value = error?.message || "解析失败";
    // 失败不立刻清任务：弹窗里要留着过程日志与失败原因，才有排查依据
    patchJob({
      stage: "失败",
      detail: saveHint.value,
      indeterminate: false,
      failed: true,
    });
    ElMessage.error(saveHint.value);
    await loadMaterialsPack(pid);
  } finally {
    // 成功时多留一会儿，让用户看清最后几行过程再收起来
    window.setTimeout(() => {
      if (failed) return;
      const next = { ...materialParseJobs.value };
      delete next[no];
      materialParseJobs.value = next;
    }, failed ? 0 : 8000);
  }
}

function onElementDialogClosed() {
  elementDraft.value = null;
  elementEditorFromDoc.value = false;
  elementExtraChapterKeys.value = [];
}

function newDocumentElementId() {
  return `el-${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
}

function openDocumentElementEditor(node) {
  elementEditorFromDoc.value = true;
  elementExtraChapterKeys.value = [];
  openElementEditor(node);
}

function createDocumentElement() {
  const draft = {
    ...blankElementDraft("kv", { library: true }),
    id: newDocumentElementId(),
  };
  openDocumentElementEditor(draft);
}

function applyExtraChapterElementLinks(elementId, chapterKeys) {
  const eid = String(elementId || "").trim();
  const keys = (chapterKeys || []).map((k) => String(k || "").trim()).filter(Boolean);
  if (!eid || !keys.length) return;
  for (const key of keys) {
    const existing = unionElementIds(
      outlineNodes.value.find((ch) => String(ch?.key || "") === key)?.element_ids,
      extraChapters.value.find((ch) => String(ch?.key || "") === key)?.element_ids,
      pendingChapterElementIds.get(key)
    );
    const nextIds = unionElementIds(existing, [eid]);
    rememberPendingElementIds(key, nextIds, { replace: true });
    const patch = (ch) => {
      if (String(ch?.key || "") !== key) return ch;
      return {
        ...ch,
        element_ids: [...nextIds],
        config: {
          ...(ch.config && typeof ch.config === "object" ? ch.config : {}),
          element_ids: [...nextIds],
        },
      };
    };
    outlineNodes.value = outlineNodes.value.map(patch);
    extraChapters.value = extraChapters.value.map(patch);
  }
  ElMessage.success(`已挂到 ${keys.length} 章（请到对应章点「保存配置」落盘）`);
}

async function removeDocumentElement() {
  const id = String(elementDraft.value?.id || "").trim();
  if (!id || saving.value) return;
  if (!window.confirm("从本文档删除该要素？已关联的章节/要点会一并取消关联，需保存各章配置才落盘。")) {
    return;
  }
  const next = (elementNodes.value || []).filter((el) => String(el?.id || "") !== id);
  try {
    outlineNodes.value = outlineNodes.value.map((ch) =>
      clearElementLinkOnChapter(ch, id)
    );
    extraChapters.value = extraChapters.value.map((ch) =>
      clearElementLinkOnChapter(ch, id)
    );
    await saveElementNodes(next, { replace: true });
    elementDialogVisible.value = false;
    ElMessage.success("要素已从本文档删除");
  } catch (error) {
    ElMessage.error(error?.message || "删除要素失败");
  }
}

async function saveElementDraft() {
  if (!elementDraft.value) return;
  let saved = { ...elementDraft.value };
  if (saved.kind === "rag_search") saved.kind = "file";
  if (saved.kind === "kv") {
    saved = normalizeKvElementDraft(saved);
    if (!saved.kv_pairs?.some((p) => p.key?.trim())) {
      ElMessage.warning("请至少填写一行键值");
      return;
    }
  }
  if (saved.kind === "node_ref") {
    if (nodeRefDraftMissing(saved)) {
      ElMessage.warning("请选择要引用的章节或要素");
      return;
    }
    saved = normalizeNodeRefDraft(saved);
  }
  if (saved.kind === "file_slot") {
    // 深拷贝槽位，避免与表单行共享引用被后续重置冲掉
    const slots = (elementDraft.value?.file_slots || saved.file_slots || [])
      .map((s) => ({
        no: Number(s?.no) > 0 ? Number(s.no) : 0,
        name: String(s?.name || "").trim(),
      }))
      .filter((s) => s.no > 0);
    if (!slots.length) {
      ElMessage.warning("请从资料包槽位中至少选择一项引用");
      return;
    }
    const slotOrder = (materialsSlotRows.value || [])
      .map((r) => Number(r?.no) || 0)
      .filter((n) => n > 0);
    if (slotOrder.length > 1) {
      const rank = new Map(slotOrder.map((no, index) => [no, index]));
      slots.sort((a, b) => (rank.get(a.no) ?? 9999) - (rank.get(b.no) ?? 9999));
    }
    saved.file_slots = slots;
  }
  if (saved.kind === "file") {
    saved.files = Array.isArray(saved.files) ? saved.files.map((f) => ({ ...f })) : [];
    if (!saved.files.length) {
      ElMessage.warning("文件类型必须上传至少一个对应文件");
      return;
    }
    const pending = saved.files.filter((f) => String(f?.parse_status || "") !== "parsed");
    if (pending.length) {
      ElMessage.warning(
        `有 ${pending.length} 个文件尚未解析。文件需要解析后才能读取相关内容；可先保存，稍后再解析。`
      );
    }
  }
  if (!(saved.name || "").trim()) {
    if (saved.kind === "kv" && saved.kv_pairs?.some((p) => p.key?.trim())) {
      saved.name = saved.kv_pairs.find((p) => p.key?.trim())?.key || "未命名要素";
    } else {
      ElMessage.warning("请填写要素名称");
      return;
    }
  }
  const wasNew = !elementNodes.value.some((item) => item.id === saved.id);
  const elements = elementNodes.value.map((item) =>
    item.id === saved.id ? { ...saved } : { ...item }
  );
  if (!elements.some((item) => item.id === saved.id)) {
    elements.push(saved);
  }
  try {
    await saveElementNodes(elements);
    if (elementExtraChapterKeys.value.length) {
      applyExtraChapterElementLinks(saved.id, elementExtraChapterKeys.value);
      elementExtraChapterKeys.value = [];
    }
    const linked = selectedElementIds.value.includes(String(saved.id || ""));
    if (linked) markChapterConfigDirty();
    elementDialogVisible.value = false;
    ElMessage.success(
      linked
        ? "要素已保存（章节关联请点「保存配置」）"
        : elementEditorFromDoc.value
          ? wasNew && !String(saved.library_item_id || "").trim()
            ? "本文档要素已保存，可在文档要素里点「收录」"
            : "本文档要素已保存，可到各章勾选关联"
          : "要素已保存"
    );
  } catch (error) {
    ElMessage.error(error?.message || "保存要素失败");
  }
}

function clearElementLinkOnChapter(ch, elementId, { pointItemId = "", pointIndex = -1 } = {}) {
  const id = String(elementId || "").trim();
  const key = String(ch?.key || "").trim();
  if (!id || !key) return ch;
  const onlyPointId = String(pointItemId || "").trim();
  const onlyPointIndex = Number.isFinite(Number(pointIndex)) ? Number(pointIndex) : -1;
  const nextIds = (Array.isArray(ch.element_ids) ? ch.element_ids : []).filter(
    (item) => String(item || "") !== id
  );
  const prevItems = Array.isArray(ch.point_items)
    ? ch.point_items
    : Array.isArray(ch?.config?.point_items)
      ? ch.config.point_items
      : [];
  const nextItems = (prevItems || []).map((row, idx) => {
    if (!row || typeof row !== "object") return row;
    if (String(row.element_id || "").trim() !== id) return { ...row };
    if (onlyPointId && String(row.id || "").trim() !== onlyPointId) return { ...row };
    if (!onlyPointId && onlyPointIndex >= 0 && idx !== onlyPointIndex) return { ...row };
    const next = { ...row };
    delete next.element_id;
    delete next.element_name;
    // 显式标记：保存与 hydrate 时都不得从旧值回补
    next._element_unlinked = true;
    const text = String(next.text || "");
    const slot = String(next.slot || "").trim() || parseSlotFromText(text);
    if (slot) next.slot = slot;
    delete next.needs_supplement;
    return next;
  });
  return {
    ...ch,
    element_ids: nextIds,
    point_items: nextItems,
    points: pointsFromPointItems(nextItems),
    config: {
      ...(ch.config && typeof ch.config === "object" ? ch.config : {}),
      element_ids: nextIds,
      point_items: nextItems,
      points: pointsFromPointItems(nextItems),
    },
  };
}

function unlinkCurrentElement() {
  const id = String(elementDraft.value?.id || "").trim();
  const key = String(selectedKey.value || "").trim();
  if (!id || !key) return;
  beginChapterBindingFlight(key);
  const pointScope = {
    pointItemId: String(elementDraft.value?._pointItemId || "").trim(),
    pointIndex: Number(elementDraft.value?._pointIndex),
  };
  // 仅改本地草稿；点「保存配置」时一并写关联表
  outlineNodes.value = outlineNodes.value.map((ch) =>
    String(ch?.key || "") === key ? clearElementLinkOnChapter(ch, id, pointScope) : ch
  );
  extraChapters.value = extraChapters.value.map((ch) =>
    String(ch?.key || "") === key ? clearElementLinkOnChapter(ch, id, pointScope) : ch
  );
  if (String(selectedKey.value || "") === key) {
    configDraft.point_items.splice(
      0,
      configDraft.point_items.length,
      ...configDraft.point_items.map((row, idx) => {
        if (String(row?.element_id || "").trim() !== id) return row;
        if (pointScope.pointItemId && String(row?.id || "").trim() !== pointScope.pointItemId) {
          return row;
        }
        if (
          !pointScope.pointItemId &&
          Number.isFinite(pointScope.pointIndex) &&
          pointScope.pointIndex >= 0 &&
          idx !== pointScope.pointIndex
        ) {
          return row;
        }
        const next = { ...row };
        delete next.element_id;
        delete next.element_name;
        // 显式标记：保存与 hydrate 时都不得从旧值回补
        next._element_unlinked = true;
        const text = String(next.text || "");
        const slot = String(next.slot || "").trim() || parseSlotFromText(text);
        if (slot) next.slot = slot;
        delete next.needs_supplement;
        return next;
      })
    );
  }
  const nextChapterIds = chapterElementIdsForPersist(
    unionElementIds(
      outlineNodes.value.find((ch) => String(ch?.key || "") === key)?.element_ids,
      selectedElementIds.value
    ).filter((eid) => eid !== id),
    configDraft.point_items
  );
  rememberPendingElementIds(key, nextChapterIds, { replace: true });
  const ptMap = pendingPointItemBindings.get(key);
  if (ptMap?.size) {
    for (const [rid, bind] of [...ptMap]) {
      if (String(bind?.element_id || "").trim() === id) ptMap.delete(rid);
    }
    if (!ptMap.size) pendingPointItemBindings.delete(key);
  }
  elementDialogVisible.value = false;
  markChapterConfigDirty();
  ElMessage.success("已取消关联（请点「保存配置」落盘）");
}

async function persistOutlineNodes(nodes, { selectKey = "", replaceTree = false } = {}) {
  // 改目录是落盘动作：本文档还没有副本时先建，避免直接写库蓝本（P97）
  if (!(await ensurePersistTargetReady())) {
    ElMessage.warning("请先在对话里开写或分析要点，再改目录");
    return null;
  }
  const tid = outlineSourceTaskId();
  if (!tid) return null;
  const ownedBusy = !saving.value;
  if (ownedBusy) {
    saving.value = true;
    saveHint.value = "正在保存目录…";
  }
  try {
    const updated = await request(`/api/writing/tasks/${encodeURIComponent(tid)}/outline`, {
      method: "PUT",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ chapters: nodes, replace_tree: Boolean(replaceTree) }),
    });
    const nextList = (updated?.outline?.chapters || nodes).map((item) => ({ ...item }));
    // 整树替换（删章等）：以服务端回包为唯一真源，禁止把本地已删章 merge 回来
    if (replaceTree) {
      outlineNodes.value = nextList;
    } else {
      outlineNodes.value = mergeOutlinePreserveElementIds(outlineNodes.value, nextList, {
        preferOutlineCompose: true,
      });
    }
    extraChapters.value = outlineNodes.value.map((ch) => ({
      key: ch.key,
      sequence: ch.sequence,
      title: ch.title,
      parent: ch.parent,
      structure_only: Boolean(ch.structure_only),
      materials_expand: Boolean(ch.materials_expand),
      materials_expand_generated: Boolean(ch.materials_expand_generated),
      status: chapters.value.find((row) => row.key === ch.key)?.status || "",
    }));
    if (selectKey) {
      const remain = String(selectKey || "").trim();
      if (remain && outlineNodes.value.some((ch) => String(ch.key || "") === remain)) {
        selectedKey.value = remain;
      } else {
        selectedKey.value = String(outlineNodes.value[0]?.key || "").trim();
      }
    }
    if (!replaceTree) {
      await loadFullOutline({ force: true });
    }
    if (ownedBusy) saveHint.value = "";
    return updated;
  } catch (error) {
    if (ownedBusy) saveHint.value = error?.message || "保存目录失败";
    throw error;
  } finally {
    if (ownedBusy) saving.value = false;
  }
}

async function addChapter() {
  const persistTid = outlineSourceTaskId();
  if (!persistTid || saving.value) return;
  saving.value = true;
  saveHint.value = "";
  try {
    let nodes = outlineNodes.value.length
      ? outlineNodes.value.map((item) => ({ ...item }))
      : [];
    if (!nodes.length) {
      const slim = await requestDocOutline(persistTid);
      nodes = (slim?.chapters || []).map((item) => ({ ...item }));
    }
    const anchor = nodes.find((item) => item.key === selectedKey.value) || nodes[nodes.length - 1] || {};
    const underAnchor = Boolean(String(selectedKey.value || "").trim() && anchor?.key);
    const key = `ch-new-${Date.now().toString(36)}`;
    const anchorSeq = String(anchor.sequence || "").trim();
    const newNode = {
      key,
      // 挂在选中章下：序号先按「父序号.下一个」预置，保存后再统一重排兜底
      sequence: underAnchor ? nextChildSequenceFor(nodes, anchor) : "",
      title: "新章节",
      level: underAnchor ? Math.max(1, Number(anchor.level || 1) + 1) : anchor.level || 1,
      parent: underAnchor ? String(anchor.key || "") : String(anchor.parent || ""),
      parent_sequence: underAnchor ? anchorSeq : String(anchor.parent_sequence || "").trim(),
      points: [],
      keywords: [],
      describes: "",
      reference_text: "",
      fixed_output: false,
      presence: presenceForCompose(COMPOSE_HYBRID),
      compose: COMPOSE_HYBRID,
      structure_only: false,
      element_ids: [],
      material_files: [],
    };
    // 插到「选中章及其全部子孙之后」，保证树里紧跟父章，而不是沉到文件末尾
    const insertAt = underAnchor ? subtreeEndIndex(nodes, anchor.key) : nodes.length;
    nodes.splice(Math.max(0, insertAt), 0, newNode);
    await persistOutlineNodes(nodes, { selectKey: key, replaceTree: true });
    // 新章拿到正式序号（父序号.下一个），并顺延后续兄弟编号
    try {
      const task = await request(
        `/api/writing/tasks/${encodeURIComponent(persistTid)}/outline/renumber`,
        { method: "POST" }
      );
      applyRepeatOutlineTask(task, { selectKey: key });
    } catch {
      /* 重排失败不影响新增，用户可手动点「重排序号」 */
    }
    detailTab.value = "config";
    saveHint.value = underAnchor ? `已在「${anchor.title || anchor.key}」下新增子章节` : "已新增章节";
    emit("config-saved", {
      taskId: persistTid,
      chapterKey: key,
      chapter: nodes.find((item) => item.key === key),
      elementNodes: elementNodes.value,
    });
  } catch (error) {
    saveHint.value = error?.message || "新增失败";
  } finally {
    saving.value = false;
  }
}

/** 父章下下一个可用子序号：2.5 → 2.5.1 / 2.5.2 …（跳过已占用） */
function nextChildSequenceFor(nodes, parentNode) {
  const parentSeq = String(parentNode?.sequence || "").trim();
  const parentKey = String(parentNode?.key || "").trim();
  if (!parentSeq) {
    // 父章无序号（占位/新章）：返回空，交给后端重排
    return "";
  }
  const used = new Set(
    (nodes || [])
      .filter((n) => String(n?.parent || "").trim() === parentKey)
      .map((n) => String(n?.sequence || "").trim())
      .filter(Boolean)
  );
  let i = 1;
  while (used.has(`${parentSeq}.${i}`) && i < 500) i += 1;
  return `${parentSeq}.${i}`;
}

/** 返回「该章子树」在扁平数组中的结束下标（不含），用于插入新兄弟/子章 */
function subtreeEndIndex(nodes, rootKey) {
  const list = Array.isArray(nodes) ? nodes : [];
  const idx = list.findIndex((n) => String(n?.key || "").trim() === String(rootKey || "").trim());
  if (idx < 0) return list.length;
  const keys = collectSubtreeKeys(list, rootKey);
  let end = idx + 1;
  for (let i = idx + 1; i < list.length; i += 1) {
    if (keys.has(String(list[i]?.key || "").trim())) end = i + 1;
  }
  return end;
}

function applyRepeatOutlineTask(task, { selectKey = "" } = {}) {
  const chapters = Array.isArray(task?.outline?.chapters)
    ? task.outline.chapters.map((item) => ({ ...item }))
    : [];
  if (!chapters.length) return;
  outlineNodes.value = chapters;
  const key = String(selectKey || selectedKey.value || chapters[0]?.key || "").trim();
  if (key) {
    selectedKey.value = key;
    nextTick(() => hydrateConfigDraft());
  }
  expandOutlineTreeAll();
}

function outlineNodesForReorder() {
  return ensureChapterParents(
    (outlineNodes.value || []).map((n) => ({ ...n }))
  );
}

function outlineReorderFingerprint(nodes) {
  // 占位章同级换位 parent 不变，须用兄弟序指纹才能识别变化
  return normalizeOutlineFlatOrder(nodes)
    .map((n) => String(n?.key || "").trim())
    .filter(Boolean)
    .join("|");
}

function collectSubtreeKeys(nodes, rootKey) {
  const root = String(rootKey || "").trim();
  if (!root) return new Set();
  const childrenByParent = new Map();
  for (const n of nodes || []) {
    const p = String(n?.parent || "").trim();
    const k = String(n?.key || "").trim();
    if (!k) continue;
    if (!childrenByParent.has(p)) childrenByParent.set(p, []);
    childrenByParent.get(p).push(k);
  }
  const out = new Set([root]);
  const queue = [root];
  while (queue.length) {
    const cur = queue.shift();
    for (const kid of childrenByParent.get(cur) || []) {
      if (out.has(kid)) continue;
      out.add(kid);
      queue.push(kid);
    }
  }
  return out;
}

function normalizeOutlineFlatOrder(nodes) {
  const list = (nodes || []).map((n) => ({ ...n }));
  const byKey = new Map(
    list.map((n) => [String(n?.key || "").trim(), n]).filter(([k]) => k)
  );
  const children = new Map();
  const roots = [];
  for (const n of list) {
    const k = String(n?.key || "").trim();
    const p = String(n?.parent || "").trim();
    if (!k) continue;
    if (p && byKey.has(p) && p !== k) {
      if (!children.has(p)) children.set(p, []);
      children.get(p).push(n);
    } else {
      roots.push(n);
    }
  }
  const out = [];
  const walk = (arr) => {
    for (const n of arr) {
      out.push(n);
      walk(children.get(String(n?.key || "").trim()) || []);
    }
  };
  walk(roots);
  return out.length ? out : list;
}

function extractOutlineBlock(ordered, rootKey) {
  const keys = collectSubtreeKeys(ordered, rootKey);
  return ordered.filter((n) => keys.has(String(n?.key || "").trim()));
}

function listSiblingRootKeys(ordered, parent) {
  const p = String(parent || "").trim();
  const keys = [];
  const seen = new Set();
  for (const n of ordered) {
    if (String(n?.parent || "").trim() !== p) continue;
    const k = String(n?.key || "").trim();
    if (!k || seen.has(k)) continue;
    seen.add(k);
    keys.push(k);
  }
  return keys;
}

function moveSiblingSubtree(ordered, key, delta) {
  const list = normalizeOutlineFlatOrder(ordered);
  const root = String(key || "").trim();
  const self = list.find((n) => String(n?.key || "").trim() === root);
  if (!self) return list;
  const parent = String(self.parent || "").trim();
  const siblings = listSiblingRootKeys(list, parent);
  const pos = siblings.indexOf(root);
  const target = pos + delta;
  if (pos < 0 || target < 0 || target >= siblings.length) return list;
  const dragBlock = extractOutlineBlock(list, root);
  const dragKeys = new Set(dragBlock.map((n) => String(n?.key || "").trim()));
  const without = list.filter((n) => !dragKeys.has(String(n?.key || "").trim()));
  let insertAt = 0;
  if (delta < 0) {
    insertAt = without.findIndex((n) => String(n?.key || "").trim() === siblings[target]);
  } else {
    const afterBlock = extractOutlineBlock(without, siblings[target]);
    const last = afterBlock[afterBlock.length - 1];
    insertAt = without.findIndex((n) => String(n?.key || "").trim() === String(last?.key || "").trim()) + 1;
  }
  if (insertAt < 0) insertAt = 0;
  return normalizeOutlineFlatOrder([
    ...without.slice(0, insertAt),
    ...dragBlock,
    ...without.slice(insertAt),
  ]);
}

function applyOutlineDragDrop(nodes, dragKey, dropKey, dropPosition) {
  let ordered = normalizeOutlineFlatOrder(nodes);
  const byKey = new Map(
    ordered.map((n) => [String(n?.key || "").trim(), n]).filter(([k]) => k)
  );
  const dragRoot = String(dragKey || "").trim();
  const dropRoot = String(dropKey || "").trim();
  if (!dragRoot || !dropRoot || dragRoot === dropRoot) return ordered;
  const dragBlock = extractOutlineBlock(ordered, dragRoot);
  const dragKeys = new Set(dragBlock.map((n) => String(n?.key || "").trim()));
  let without = ordered.filter((n) => !dragKeys.has(String(n?.key || "").trim()));
  const dropNode = ordered.find((n) => String(n?.key || "").trim() === dropRoot);
  if (!dropNode) return ordered;

  const parentSeqForKey = (pk) => {
    const p = byKey.get(String(pk || "").trim());
    return String(p?.sequence || "").trim();
  };

  const finalizeDragRoot = (patch) => {
    const merged = { ...dragBlock[0], ...patch };
    const map = new Map(byKey);
    map.set(dragRoot, merged);
    dragBlock[0] = stabilizeMaterialsPlaceholderNode(merged, map);
  };

  if (dropPosition === 0) {
    const dropLevel = Math.max(1, Number(dropNode.level || 1));
    finalizeDragRoot({
      parent: dropRoot,
      parent_sequence: String(dropNode.sequence || "").trim(),
      level: dropLevel + 1,
    });
    const dropBlock = extractOutlineBlock(without, dropRoot);
    const last = dropBlock[dropBlock.length - 1];
    const insertAt =
      without.findIndex((n) => String(n?.key || "").trim() === String(last?.key || "").trim()) + 1;
    return normalizeOutlineFlatOrder([
      ...without.slice(0, Math.max(0, insertAt)),
      ...dragBlock,
      ...without.slice(Math.max(0, insertAt)),
    ]);
  }

  const newParent = String(dropNode.parent || "").trim();
  const parentSeq =
    String(dropNode.parent_sequence || "").trim() || parentSeqForKey(newParent);
  const dropLevel = Math.max(1, Number(dropNode.level || 1));
  finalizeDragRoot({
    parent: newParent,
    parent_sequence: parentSeq,
    level: dropLevel,
  });
  without = without.filter((n) => !dragKeys.has(String(n?.key || "").trim()));
  const dropStart = without.findIndex((n) => String(n?.key || "").trim() === dropRoot);
  if (dropStart < 0) return ordered;
  let insertAt = dropStart;
  if (dropPosition > 0) {
    const dropBlock = extractOutlineBlock(without, dropRoot);
    const last = dropBlock[dropBlock.length - 1];
    insertAt =
      without.findIndex((n) => String(n?.key || "").trim() === String(last?.key || "").trim()) + 1;
  }
  return normalizeOutlineFlatOrder([
    ...without.slice(0, insertAt),
    ...dragBlock,
    ...without.slice(insertAt),
  ]);
}

function chapterSiblingMoveState(chapterKey) {
  const key = String(chapterKey || "").trim();
  if (!key) return { up: false, down: false };
  const nodes = normalizeOutlineFlatOrder(outlineNodes.value || []);
  const self = nodes.find((n) => String(n?.key || "").trim() === key);
  if (!self) return { up: false, down: false };
  const parent = String(self.parent || "").trim();
  const siblings = listSiblingRootKeys(nodes, parent);
  const pos = siblings.indexOf(key);
  if (pos < 0) return { up: false, down: false };
  return {
    up: pos > 0,
    down: pos < siblings.length - 1,
  };
}

async function commitOutlineReorder(nextNodes, selectKey) {
  const persistTid = outlineSourceTaskId();
  if (!persistTid) return;
  const key = String(selectKey || selectedKey.value || "").trim();
  saving.value = true;
  saveHint.value = "正在保存顺序并重排序号…";
  try {
    const normalized = outlineRowsForPersist(nextNodes);
    await persistOutlineNodes(normalized, { replaceTree: true, selectKey: key });
    const task = await request(
      `/api/writing/tasks/${encodeURIComponent(persistTid)}/outline/renumber`,
      { method: "POST" }
    );
    applyRepeatOutlineTask(task, { selectKey: key });
    saveHint.value = "已调整章节顺序";
    ElMessage.success("章节顺序已更新，序号已重排");
  } catch (error) {
    ElMessage.error(error?.message || "调整顺序失败");
    saveHint.value = "";
  } finally {
    saving.value = false;
  }
}

async function moveSelectedChapterSibling(delta) {
  const key = String(selectedKey.value || "").trim();
  if (!key || saving.value || blockingLoad.value) return;
  const nodes = outlineNodesForReorder();
  if (!nodes.length) {
    ElMessage.info("请先加载章节目录");
    return;
  }
  const next = moveSiblingSubtree(nodes, key, delta);
  if (outlineReorderFingerprint(next) === outlineReorderFingerprint(nodes)) {
    ElMessage.info(delta < 0 ? "已在同级最前" : "已在同级最后");
    return;
  }
  await commitOutlineReorder(next, key);
}

function onOutlineTreeDrop(info) {
  if (blockingLoad.value || saving.value) return;
  const dragKey = String(
    info?.dragNode?.key || info?.dragNode?.dataRef?.key || info?.dragNode?.eventKey || ""
  ).trim();
  const dropKey = String(
    info?.node?.key || info?.node?.dataRef?.key || info?.node?.eventKey || ""
  ).trim();
  if (!dragKey || !dropKey) return;
  const nodes = outlineNodesForReorder();
  const sub = collectSubtreeKeys(nodes, dragKey);
  if (sub.has(dropKey)) {
    ElMessage.warning("不能拖到自身或子章节上");
    return;
  }
  let dropPosition = 0;
  if (info?.dropToGap === false) {
    dropPosition = 0;
  } else {
    const dropPosParts = String(info?.node?.pos || "0").split("-");
    dropPosition =
      Number(info?.dropPosition ?? 0) - Number(dropPosParts[dropPosParts.length - 1] || 0);
  }
  const next = applyOutlineDragDrop(nodes, dragKey, dropKey, dropPosition);
  if (outlineReorderFingerprint(next) === outlineReorderFingerprint(nodes)) {
    return;
  }
  void commitOutlineReorder(next, dragKey);
}

async function renumberOutlineSequences() {
  const persistTid = outlineSourceTaskId();
  if (!persistTid || saving.value) return;
  saving.value = true;
  try {
    const task = await request(
      `/api/writing/tasks/${encodeURIComponent(persistTid)}/outline/renumber`,
      { method: "POST" }
    );
    applyRepeatOutlineTask(task);
    saveHint.value = "已重排序号";
    ElMessage.success("章节序号已重排");
  } catch (error) {
    ElMessage.error(error?.message || "重排序号失败");
  } finally {
    saving.value = false;
  }
}

async function removeSelectedChapters() {
  syncCheckedKeysFromTree();
  const keys = expandCheckedKeysWithDescendants(orderedCheckedKeysAll());
  if (!keys.length) {
    ElMessage.info("请先勾选要删除的章节");
    return;
  }
  const persistTid = outlineSourceTaskId();
  if (!persistTid || saving.value) return;
  let nodes = outlineNodes.value.length
    ? outlineNodes.value.map((item) => ({ ...item }))
    : [];
  if (!nodes.length) {
    try {
      const slim = await requestDocOutline(persistTid);
      nodes = (slim?.chapters || []).map((item) => ({ ...item }));
    } catch {
      nodes = [];
    }
  }
  const drop = new Set(keys.map((k) => String(k || "").trim()).filter(Boolean));
  const next = nodes.filter((item) => !drop.has(String(item.key || "").trim()));
  if (next.length === nodes.length) {
    ElMessage.warning("未找到所选章节，请重新勾选后再删");
    return;
  }
  if (!next.length) {
    ElMessage.warning("不能删光全部章节，请至少保留一章");
    return;
  }
  try {
    await ElMessageBox.confirm(
      `确定从目录中删除已选的 ${drop.size} 章（含下属子章）？删除后不可恢复。`,
      "删除章节",
      {
        type: "warning",
        confirmButtonText: "删除",
        cancelButtonText: "取消",
      }
    );
  } catch {
    return;
  }
  saving.value = true;
  saveHint.value = "正在删除章节…";
  try {
    const remain =
      (selectedKey.value && !drop.has(String(selectedKey.value)) && selectedKey.value) ||
      next[0]?.key ||
      "";
    await persistOutlineNodes(next, { selectKey: remain, replaceTree: true });
    try {
      const task = await request(
        `/api/writing/tasks/${encodeURIComponent(persistTid)}/outline/renumber`,
        { method: "POST" }
      );
      applyRepeatOutlineTask(task, { selectKey: remain });
    } catch {
      /* 删除已成功；重编号失败不阻断 */
    }
    checkedKeys.value = [];
    applyCheckedKeysToTree([]);
    saveHint.value = `已删除 ${drop.size} 章`;
    ElMessage.success(saveHint.value);
    emit("config-saved", {
      taskId: persistTid,
      chapterKey: remain,
      chapter: next.find((n) => String(n?.key || "") === String(remain)) || next[0] || { key: "", points: [] },
      elementNodes: elementNodes.value,
      syncSession: false,
      alreadyPersisted: true,
      quiet: true,
    });
  } catch (error) {
    saveHint.value = error?.message || "删除失败";
    ElMessage.error(saveHint.value);
  } finally {
    saving.value = false;
  }
}

async function removeChapter() {
  const key = String(selectedKey.value || "").trim();
  const persistTid = outlineSourceTaskId();
  if (!persistTid || !key || saving.value) return;
  if (!window.confirm("确定从目录中删除本章？")) return;
  saving.value = true;
  saveHint.value = "";
  try {
    let nodes = outlineNodes.value.length
      ? outlineNodes.value.map((item) => ({ ...item }))
      : [];
    if (!nodes.length) {
      const slim = await requestDocOutline(persistTid);
      nodes = (slim?.chapters || []).map((item) => ({ ...item }));
    }
    const next = nodes.filter((item) => String(item.key || "") !== key);
    if (next.length === nodes.length) throw new Error("未找到该章节");
    await persistOutlineNodes(next, { selectKey: next[0]?.key || "", replaceTree: true });
    saveHint.value = "已删除";
    emit("config-saved", {
      taskId: persistTid,
      chapterKey: next[0]?.key || "",
      chapter: next[0] || { key: "", points: [] },
      elementNodes: elementNodes.value,
    });
  } catch (error) {
    saveHint.value = error?.message || "删除失败";
  } finally {
    saving.value = false;
  }
}

const hydratingConfig = ref(false);
let configAutosaveTimer = 0;

/** 要点/关联改动仅本地草稿；统一点「保存配置」落盘，禁止自动 PATCH */
function markChapterConfigDirty() {
  if (configAutosaveTimer) {
    clearTimeout(configAutosaveTimer);
    configAutosaveTimer = 0;
  }
  saveHint.value = "未保存";
}

/** @deprecated 保留空壳，避免旧调用误触发自动保存 */
function schedulePersistChapterConfig() {
  markChapterConfigDirty();
}

/** meta 草稿与大纲不一致才算脏；草稿被显式清空也算脏（否则清空不触发保存） */
function configMetaFieldDirty(field, node = selectedOutlineNode.value || selectedChapter.value || {}) {
  const localRaw = String(configDraft[field] ?? "");
  const local =
    field === "reference_text"
      ? (richTextNonempty(localRaw) ? localRaw : "")
      : localRaw.trim();
  const srv = chapterMetaFromSources(field, { node });
  const srvNorm =
    field === "reference_text" ? String(srv || "") : String(srv || "").trim();
  const srvHas = field === "reference_text" ? richTextNonempty(srv) : Boolean(srvNorm);
  if (!local) {
    // 用户把这章该字段清空了、而库里还有值 → 属于未保存改动
    return chapterMetaCleared.has(field) && srvHas;
  }
  return local !== srvNorm;
}

/** 唯一对齐入口：不脏则全量 hydrate，否则只补 meta */
function reconcileConfigDraftWithOutline({ preferServer = false } = {}) {
  if (!String(selectedKey.value || "").trim()) return;
  if (hydratingConfig.value) return;
  if (!isConfigDraftDirty()) {
    hydrateConfigDraft();
    return;
  }
  syncConfigDraftMetaFromOutline({ preferServer });
}

/** 目录已更新但要点草稿未落盘时：只补空字段，绝不覆盖用户正在输入的内容 */
function syncConfigDraftMetaFromOutline({ preferServer = false } = {}) {
  const key = String(selectedKey.value || "").trim();
  if (!key) return;
  const node =
    outlineNodes.value.find((n) => String(n?.key || "") === key) ||
    selectedOutlineNode.value ||
    selectedChapter.value;
  if (!node) return;
  const mergeField = (draftKey, nodeKey) => {
    // 用户已显式清空该字段且未落盘：保留空值，不拿大纲补回
    if (chapterMetaCleared.has(draftKey)) return;
    const srv = chapterMetaFromSources(nodeKey, { node });
    const locRaw = String(configDraft[draftKey] ?? "");
    const loc =
      draftKey === "reference_text" ? (richTextNonempty(locRaw) ? locRaw : "") : locRaw.trim();
    const srvOk =
      draftKey === "reference_text" ? richTextNonempty(srv) : Boolean(String(srv || "").trim());
    if (!srvOk) return;
    // 草稿已有字：除非明确 preferServer 且当前未在编辑，否则不动
    if (loc) {
      if (preferServer && String(saveHint.value || "").trim() !== "未保存") {
        configDraft[draftKey] = srv;
      }
      return;
    }
    configDraft[draftKey] = srv;
  };
  mergeField("describes", "describes");
  mergeField("reference_text", "reference_text");
  // 关键词同理：草稿有内容时不拿大纲盖回去
  const srvKw = pickRicherList(node?.keywords, node?.config?.keywords);
  if (srvKw.length && !(Array.isArray(configDraft.keywords) && configDraft.keywords.length)) {
    configDraft.keywords = [...srvKw];
  }
  const srvCompose = normalizeCompose(
    node?.compose || node?.config?.compose,
    {
      fixed_output: node?.fixed_output ?? node?.config?.fixed_output,
      presence: node?.presence || node?.config?.presence,
    }
  );
  if (
    (preferServer && String(saveHint.value || "").trim() !== "未保存") ||
    !String(configDraft.compose || "").trim()
  ) {
    configDraft.compose = srvCompose;
    configDraft.presence = presenceForCompose(srvCompose);
    configDraft.fixed_output = isFixedCompose(srvCompose);
  }
}

function hydrateConfigDraft({ force = false } = {}) {
  // 同章编辑中：禁止用大纲空字段盖掉关键词/说明（填说明时「对侧」消失的根因）
  // 换章 / 保存后 force=true 仍要灌草稿
  if (!force && String(saveHint.value || "").trim() === "未保存") {
    return;
  }
  hydratingConfig.value = true;
  const node = selectedOutlineNode.value;
  const ch = selectedChapter.value;
  const cfg = ch?.config && typeof ch.config === "object" ? ch.config : {};
  const src = node || cfg || ch || {};
  const nodeEpoch = Number(node?._studyEpoch || node?.config?._studyEpoch || 0);
  const points = nodeEpoch
    ? pickRicherList(node?.points, node?.config?.points)
    : pickRicherList(
      node?.points,
      pickRicherList(ch?.points, cfg?.points)
    );
  const nextKeywords = pickRicherList(
    node?.keywords,
    pickRicherList(ch?.keywords, cfg?.keywords)
  );
  const nextDescribes = chapterMetaFromSources("describes", { node, ch, cfg });
  // 用户已显式清空、尚未落盘的字段：hydrate 不得用大纲旧值回填（否则「清不掉」）
  const keepCleared = (field, srvValue) =>
    chapterMetaCleared.has(field) ? "" : srvValue;
  Object.assign(configDraft, {
    sequence: String(src.sequence || ch?.sequence || "").trim(),
    title: String(src.title || ch?.title || ch?.key || "").trim(),
    parent: String(src.parent || ch?.parent || cfg?.parent || "").trim(),
    keywords: nextKeywords,
    describes: keepCleared("describes", nextDescribes),
    reference_text: keepCleared(
      "reference_text",
      chapterMetaFromSources("reference_text", { node, ch, cfg })
    ),
    compose: normalizeCompose(
      src.compose || ch?.compose || cfg?.compose,
      {
        fixed_output: src.fixed_output ?? ch?.fixed_output ?? cfg?.fixed_output,
        presence: src.presence || ch?.presence || cfg?.presence,
      }
    ),
    presence: presenceForCompose(
      normalizeCompose(
        src.compose || ch?.compose || cfg?.compose,
        {
          fixed_output: src.fixed_output ?? ch?.fixed_output ?? cfg?.fixed_output,
          presence: src.presence || ch?.presence || cfg?.presence,
        }
      )
    ),
    materials_expand: Boolean(
      src.materials_expand ?? ch?.materials_expand ?? cfg?.materials_expand ?? false
    ),
    // 勿用 ||：取消「仅目录」后 false 会被章节旧 true 盖回；占位章强制仅目录
    structure_only: Boolean(
      src.materials_expand ?? ch?.materials_expand ?? cfg?.materials_expand
        ? true
        : node?.structure_only ?? ch?.structure_only ?? cfg?.structure_only ?? false
    ),
    // 同上：用 ?? 不用 ||，取消勾选后 false 不能被旧值盖回
    unnumbered: Boolean(node?.unnumbered ?? ch?.unnumbered ?? false),
    repeatable: Boolean(src.repeatable ?? ch?.repeatable ?? cfg?.repeatable ?? false),
    repeat_group: String(src.repeat_group || ch?.repeat_group || cfg?.repeat_group || "").trim(),
    title_pattern: String(src.title_pattern || ch?.title_pattern || cfg?.title_pattern || "").trim(),
    instance_hint: String(src.instance_hint || ch?.instance_hint || cfg?.instance_hint || "").trim(),
    instance_name: String(src.instance_name || ch?.instance_name || cfg?.instance_name || "").trim(),
    from_template_key: String(
      src.from_template_key || ch?.from_template_key || cfg?.from_template_key || ""
    ).trim(),
  });
  if (configDraft.materials_expand) {
    configDraft.structure_only = true;
    configDraft.sequence = "";
  }
  configDraft.fixed_output = isFixedCompose(configDraft.compose);
  const chapterKey = String(selectedKey.value || node?.key || ch?.key || "").trim();
  const loadedItems = pointItemsFromChapter(node, ch, cfg);
  const pendingPt = pendingPointItemBindings.get(chapterKey);
  // 当前草稿里「用户主动取消关联」的行 id：hydrate 合并后要把它们清回去。
  // 只认本章草稿（切章时草稿已换成本章内容）。
  const currentDraftUnlinkedIds = new Set(
    (chapterKey && chapterKey === String(selectedKey.value || "").trim()
      ? configDraft.point_items
      : []
    )
      .filter((row) => row && row._element_unlinked === true)
      .map((row) => String(row?.id || "").trim())
      .filter(Boolean)
  );
  let rows;
  if (writingPointItemsSinglePath()) {
    // 取关联更全的一份：勿因 outlineNodes 漏带 element_id 就丢掉 writing-config / chapters 上的回显
    rows = pickPointItemsAuthoritative(
      [node?.point_items, ch?.point_items, cfg?.point_items, loadedItems]
    ).map((row) => ({ ...row }));
  } else {
    const draftFallback =
      chapterKey && chapterKey === String(selectedKey.value || "").trim()
        ? configDraft.point_items.map((row) => ({ ...row }))
        : [];
    rows = pickPointItemsAuthoritative(
      [loadedItems],
      draftFallback.length ? [draftFallback] : [],
      pendingPt?.size ? [applyPendingPointItemBindings(loadedItems, pendingPt)] : []
    );
    const loadedTexts = pointsFromPointItems(rows);
    const pointsSig = (points || []).map((p) => String(p || "").trim()).filter(Boolean).join("\n");
    const itemsSig = loadedTexts.join("\n");
    if (points.length && (!rows.length || (pointsSig && pointsSig !== itemsSig))) {
      const linkPreserve = rows.map((row) => ({ ...row }));
      rows = syncPointItemsFromPoints(points, rows);
      rows = mergePointItemElementLinks(rows, linkPreserve, loadedItems, draftFallback);
      rows = pickPointItemsAuthoritative(
        [rows],
        draftFallback.length ? [draftFallback] : [],
        linkPreserve,
        loadedItems,
        pendingPt?.size ? [applyPendingPointItemBindings(rows, pendingPt)] : []
      );
    }
  }
  // 只补全已关联行的展示名；禁止按章 element_ids 自动挂回「刚取消关联」的要点
  if (rows.length && elementNodes.value.length) {
    rows = rows.map((row) => {
      const eid = String(row?.element_id || "").trim();
      if (!eid) return row;
      const el = elementNodes.value.find((item) => String(item?.id || "") === eid);
      if (!el) return row;
      const ename = humanLabel(el.name, row.element_name, row.slot);
      if (!ename || ename === String(row.element_name || "").trim()) return row;
      return { ...row, element_name: ename };
    });
  }
  // 尊重「用户主动取消关联」：上面几种 pickPointItemsAuthoritative / merge 会从
  // 大纲旧值把 element_id 挑回来（它们只看「哪份更全」）。这里用草稿里的显式标记覆盖回去，
  // 否则「取消关联 → 任意一次 hydrate → 保存」关联又出现。
  if (rows.length && currentDraftUnlinkedIds.size) {
    rows = rows.map((row) => {
      const rid = String(row?.id || "").trim();
      if (!rid || !currentDraftUnlinkedIds.has(rid)) return row;
      const next = { ...row };
      delete next.element_id;
      delete next.element_name;
      next._element_unlinked = true;
      return next;
    });
  }
  configDraft.point_items.splice(
    0,
    configDraft.point_items.length,
    ...rows.map((row) => ({ ...row }))
  );
  // 大纲里已有说明、草稿仍空时补齐（避免只更新 outlineNodes 不回显编辑区）
  const srvDescribes = chapterMetaFromSources("describes", { node, ch, cfg });
  if (srvDescribes && !String(configDraft.describes || "").trim() && !chapterMetaCleared.has("describes")) {
    configDraft.describes = srvDescribes;
  }
  const srvRef = chapterMetaFromSources("reference_text", { node, ch, cfg });
  if (
    richTextNonempty(srvRef) &&
    !richTextNonempty(configDraft.reference_text) &&
    !chapterMetaCleared.has("reference_text")
  ) {
    configDraft.reference_text = srvRef;
  }
  saveHint.value = "";
  nextTick(() => {
    hydratingConfig.value = false;
  });
}

function pointsFromText(text) {
  return String(text || "")
    .split(/\n+/)
    .map((line) => line.trim())
    .filter(Boolean);
}

function pointItemElementLabel(row) {
  if (!row || typeof row !== "object") return "";
  const eid = String(row.element_id || "").trim();
  if (!eid) return "";
  const el = elementNodes.value.find((item) => String(item?.id || "") === eid);
  const name = humanLabel(el?.name, row.element_name, row.slot);
  // 要素体尚未合入本地库时，仍用 slot / 占位名回显，避免「已关联却空白」
  if (!name) return el ? `已关联要素（${elementKindLabel(el.kind)}）` : "已关联要素";
  return el ? `${name}（${elementKindLabel(el.kind)}）` : name;
}

function onConfigPointRowEdit(row) {
  if (!row || typeof row !== "object") return;
  const text = String(row.text || "");
  const slot = String(row.slot || "").trim();
  delete row.needs_supplement;
  if (!slot && !textNeedsSupplement(text)) {
    delete row.slot;
  } else if (!slot) {
    const parsed = parseSlotFromText(text);
    if (parsed) row.slot = parsed;
  }
}

const pointItemDialogVisible = ref(false);
const pointItemEditIndex = ref(-1);
const pointItemEditDraft = reactive({
  text: "",
  slot: "",
  element_id: "",
  element_name: "",
});

const pointItemEditElementLabel = computed(() =>
  pointItemElementLabel({
    element_id: pointItemEditDraft.element_id,
    element_name: pointItemEditDraft.element_name,
    slot: pointItemEditDraft.slot,
  })
);

const pointItemEditLooksSupplement = computed(() => {
  const slot = String(pointItemEditDraft.slot || "").trim();
  const text = String(pointItemEditDraft.text || "");
  return Boolean(slot) || textNeedsSupplement(text);
});

function onPointItemDialogClosed() {
  pointItemEditIndex.value = -1;
  pointItemEditDraft.text = "";
  pointItemEditDraft.slot = "";
  pointItemEditDraft.element_id = "";
  pointItemEditDraft.element_name = "";
}

/** 去掉待补占位与 slot，改成可不关联要素的普通写作要点 */
function convertPointItemEditorToPlain() {
  pointItemEditDraft.text = stripSupplementMarkers(pointItemEditDraft.text);
  pointItemEditDraft.slot = "";
}

function applyPointItemEditorDraftToRow() {
  const index = pointItemEditIndex.value;
  const row = configDraft.point_items[index];
  if (!row) return null;
  let text = String(pointItemEditDraft.text || "").trim();
  let slot = String(pointItemEditDraft.slot || "").trim();
  // 清空待补项 = 改为普通要点：去掉正文里的「（待补充：…）」
  if (!slot) {
    text = stripSupplementMarkers(text);
    pointItemEditDraft.text = text;
  }
  row.text = text;
  if (slot) row.slot = slot;
  else delete row.slot;
  const eid = String(pointItemEditDraft.element_id || "").trim();
  if (eid) {
    row.element_id = eid;
    const ename = humanLabel(pointItemEditDraft.element_name, row.slot);
    if (ename) row.element_name = ename;
    else delete row.element_name;
    delete row._element_unlinked;
  } else {
    delete row.element_id;
    delete row.element_name;
    // 显式标记「用户主动取消关联」：
    // 保存时 draftPointItemsForSave 会从大纲旧值回补 element_id（防漏带），
    // 没有这个标记就会把刚取消的关联又补回来。
    row._element_unlinked = true;
  }
  onConfigPointRowEdit(row);
  delete row.needs_supplement;
  return row;
}

function openPointItemEditor(index) {
  const row = configDraft.point_items[index];
  if (!row) return;
  pointItemEditIndex.value = index;
  pointItemEditDraft.text = String(row.text || "");
  pointItemEditDraft.slot = String(row.slot || "");
  pointItemEditDraft.element_id = String(row.element_id || "").trim();
  pointItemEditDraft.element_name = humanLabel(row.element_name, row.slot);
  pointItemDialogVisible.value = true;
}

function savePointItemEditor() {
  const row = applyPointItemEditorDraftToRow();
  pointItemDialogVisible.value = false;
  if (!row) return;
  syncConfigPointItemsToLocalOutline();
  markChapterConfigDirty();
}

function associateFromPointItemEditor() {
  const index = pointItemEditIndex.value;
  const row = applyPointItemEditorDraftToRow();
  pointItemDialogVisible.value = false;
  if (!row) return;
  syncConfigPointItemsToLocalOutline();
  nextTick(() => associatePointItemElement(row, index));
}

function clearFromPointItemEditor() {
  pointItemEditDraft.element_id = "";
  pointItemEditDraft.element_name = "";
  // 立刻回写当前行，避免点「取消关联」后弹窗里仍显示旧名、确定前又被 hydrate 盖回
  const row = applyPointItemEditorDraftToRow();
  const key = String(selectedKey.value || "").trim();
  const rid = String(row?.id || "").trim();
  const pending = pendingPointItemBindings.get(key);
  if (pending?.size) {
    if (rid) pending.delete(rid);
    const idx = Number(pointItemEditIndex.value);
    if (Number.isFinite(idx) && idx >= 0) pending.delete(`__idx:${idx}`);
    if (!pending.size) pendingPointItemBindings.delete(key);
  }
  rememberPendingPointItemBindings(key, configDraft.point_items);
  syncConfigPointItemsToLocalOutline();
  void saveChapterConfig({ quiet: true });
}

function rowNeedsPointAssociate(row) {
  // 要点关联可选：不再用「需关联」标记提示待关联
  return false;
}


const pendingPointItemLink = ref(null);

function associatePointItemElement(row, index) {
  const text = String(row?.text || row?.label || "").trim();
  const slot =
    String(row?.slot || "").trim() ||
    (text.match(/（待补充[：:]([^）)]*)）/) || [])[1]?.trim() ||
    "";
  pendingPointItemLink.value = {
    index: Number(index),
    id: String(row?.id || "").trim(),
    slot,
  };
  if (row && String(row.slot || "").trim()) {
    saveHint.value = `请为待补项「${String(row.slot).trim()}」关联要点要素`;
  } else {
    saveHint.value = "请为本条写作要点关联要点要素";
  }
  emitWrite("associate_elements", {
    associateScope: "point",
    pointItemId: pendingPointItemLink.value.id,
    pointIndex: pendingPointItemLink.value.index,
    pointSlot: pendingPointItemLink.value.slot,
    pointItems: configDraft.point_items.map((row) => ({ ...row })),
  });
}

function openPointLinkedElement(row, index) {
  const eid = String(row?.element_id || "").trim();
  if (!eid) return;
  const hit = elementNodes.value.find((item) => String(item?.id || "") === eid);
  if (hit) {
    openElementEditor(hit, {
      pointItemId: String(row?.id || "").trim(),
      pointIndex: Number(index),
    });
  }
}

function addConfigPointRow() {
  const i = configDraft.point_items.length;
  configDraft.point_items.push({
    id: newPointItemId(),
    text: "",
    slot: "",
  });
  markChapterConfigDirty();
  nextTick(() => openPointItemEditor(i));
}

function syncStructureOnlyToLocalOutline() {
  const key = String(selectedKey.value || "").trim();
  if (!key) return;
  const flag = Boolean(configDraft.structure_only);
  const patchChapter = (ch) => {
    if (String(ch?.key || "") !== key) return ch;
    const cfg = ch?.config && typeof ch.config === "object" ? ch.config : {};
    const next = {
      ...ch,
      structure_only: flag,
      config: { ...cfg, structure_only: flag },
    };
    if (flag) {
      next.points = [];
      next.point_items = [];
      next.config = {
        ...next.config,
        points: [],
        point_items: [],
      };
    }
    return next;
  };
  outlineNodes.value = outlineNodes.value.map(patchChapter);
  extraChapters.value = extraChapters.value.map(patchChapter);
}

function syncConfigPointItemsToLocalOutline() {
  const key = String(selectedKey.value || "").trim();
  if (!key) return;
  const items = configDraft.point_items.map((row) => ({ ...row }));
  const points = pointsFromPointItems(items);
  const describes =
    configDraft.describes != null && configDraft.describes !== undefined
      ? String(configDraft.describes)
      : "";
  // 只同步要点；章级 element_ids 保持不动，与要点要素分开存
  const patchChapter = (ch) => {
    if (String(ch?.key || "") !== key) return ch;
    const cfg = ch?.config && typeof ch.config === "object" ? ch.config : {};
    return {
      ...ch,
      points: [...points],
      point_items: items.map((row) => ({ ...row })),
      describes,
      config: {
        ...cfg,
        points: [...points],
        point_items: items.map((row) => ({ ...row })),
        describes,
      },
    };
  };
  outlineNodes.value = outlineNodes.value.map(patchChapter);
  extraChapters.value = extraChapters.value.map(patchChapter);
}

const specPolishBusy = ref(false);
/** 润色前的原文：只在本次配置会话内可撤销，切章即清空 */
const specPolishUndo = ref("");

/** 整份文档同步到蓝本库：章节勾选弹窗（不勾选 = 同步全部） */
const syncBlueprintDialogVisible = ref(false);
const syncBlueprintBusy = ref(false);
const syncBlueprintPickedKeys = ref([]);

/** 可同步到蓝本的章节：占位章与普通章；资料展开生成的章只在副本里，不参与同步 */
const syncBlueprintChapterRows = computed(() =>
  (chapters.value || [])
    .filter((ch) => String(ch?.key || "").trim())
    .filter((ch) => !chapterIsMaterialsExpandGenerated(ch))
    .map((ch) => ({
      key: String(ch.key || "").trim(),
      sequence: String(ch.sequence || "").trim(),
      title: String(ch.title || "").trim(),
      parentKey: String(ch.parent || "").trim(),
      depth: Math.max(0, Number(ch.level || 1) - 1),
    }))
);

/** 勾父带子：勾选一章连带其整棵子树，取消同理，避免父子配置不一致 */
function onToggleSyncBlueprintChapter(row, checked) {
  const childrenByParent = new Map();
  for (const item of syncBlueprintChapterRows.value) {
    if (!childrenByParent.has(item.parentKey)) childrenByParent.set(item.parentKey, []);
    childrenByParent.get(item.parentKey).push(item.key);
  }
  const picked = new Set(syncBlueprintPickedKeys.value);
  const walk = (key) => {
    if (checked) picked.add(key);
    else picked.delete(key);
    for (const child of childrenByParent.get(key) || []) walk(child);
  };
  walk(row.key);
  syncBlueprintPickedKeys.value = [...picked];
}

function selectAllSyncBlueprintChapters() {
  syncBlueprintPickedKeys.value = syncBlueprintChapterRows.value.map((row) => row.key);
}

function openSyncBlueprintDialog() {
  syncBlueprintPickedKeys.value = [];
  syncBlueprintDialogVisible.value = true;
}

/** 弹窗确认：先落盘当前章未保存的配置，再按勾选逐章合并到蓝本 */
async function submitSyncBlueprint() {
  const tid = persistWritingTaskId();
  if (!tid || syncBlueprintBusy.value || blockingLoad.value) return;
  syncBlueprintBusy.value = true;
  try {
    if (String(saveHint.value || "").trim() === "未保存") {
      const saved = await saveChapterConfig({ quiet: true });
      if (!saved) {
        ElMessage.error("本章配置未保存成功，已取消同步");
        return;
      }
    }
    const resp = await fetch(`/api/writing/tasks/${encodeURIComponent(tid)}/sync-to-blueprint`, {
      method: "POST",
      headers: { ...authHeaders(), "Content-Type": "application/json" },
      body: JSON.stringify({ chapter_keys: syncBlueprintPickedKeys.value }),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.detail || "同步到蓝本库失败");
    const parts = [];
    if (data.created) parts.push(`新增 ${data.created} 章`);
    if (data.updated) parts.push(`更新 ${data.updated} 章`);
    ElMessage.success(`已同步到蓝本库：${parts.join("，") || "没有需要写入的章节"}`);
    if (Array.isArray(data.dropped_element_ids) && data.dropped_element_ids.length) {
      ElMessage.warning(
        `蓝本库中没有 ${data.dropped_element_ids.length} 个关联要素，已按库内现有要素同步`
      );
    }
    syncBlueprintDialogVisible.value = false;
    syncBlueprintPickedKeys.value = [];
  } catch (error) {
    ElMessage.error(error?.message || "同步到蓝本库失败");
  } finally {
    syncBlueprintBusy.value = false;
  }
}

/** AI 润色：把用户随手写的草稿整理成「段落=怎么写、列表=写什么」的规范要求。 */
async function polishChapterSpec() {
  if (configDraft.structure_only || isFixedCompose(configDraft.compose)) return;
  const tid = configPersistTaskIds()[0] || String(taskId.value || "").trim();
  const key = String(selectedKey.value || "").trim();
  if (!tid || !key || specPolishBusy.value || blockingLoad.value) return;
  // 富文本原样交给模型：不先降成纯文本，模型自己读段落 / 列表结构
  const source = String(configDraft.describes || "").trim();
  if (!describesPlainText(source)) {
    ElMessage.warning("请先写下你的写作要求，再让 AI 润色");
    return;
  }
  specPolishBusy.value = true;
  saveHint.value = "正在润色章节写作要求…";
  try {
    const data = await request(
      `/api/writing/tasks/${encodeURIComponent(tid)}/outline/polish-spec`,
      {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          chapter_key: key,
          title: String(configDraft.title || "").trim(),
          spec_text: source,
        }),
      }
    );
    const html = String(data?.describes || "").trim();
    if (!html) {
      ElMessage.warning("没有得到润色结果，请稍后重试");
      return;
    }
    // 保真优先：模型没改动、或结果没通过保真检查时都返回原文，不覆盖草稿
    if (data?.used_model === false) {
      ElMessage.warning("已保留原文：模型没有整理出更明确的写法，或改写会丢掉你的要求，可再试一次");
      return;
    }
    specPolishUndo.value = String(configDraft.describes || "");
    configDraft.describes = html;
    markChapterConfigDirty();
    ElMessage.success("已润色，确认后点保存");
    saveHint.value = "已润色，确认后点保存";
  } catch (error) {
    saveHint.value = error?.message || "润色失败";
    ElMessage.error(saveHint.value);
  } finally {
    specPolishBusy.value = false;
  }
}

function undoSpecPolish() {
  const prev = specPolishUndo.value;
  specPolishUndo.value = "";
  if (!prev) return;
  configDraft.describes = prev;
  markChapterConfigDirty();
  saveHint.value = "已恢复润色前的内容，点保存生效";
}

/** 富文本 → 逐行纯文本：块级元素各断一行，供提示文案与字数判断使用。 */
function specHtmlToLines(html) {
  const raw = String(html || "");
  if (!raw.trim()) return [];
  const box = document.createElement("div");
  box.innerHTML = raw
    .replace(/<br\s*\/?>/gi, "\n")
    .replace(/<li[^>]*>/gi, "")
    .replace(/<\/(?:p|div|li|h[1-6]|tr|table|blockquote)>/gi, "\n");
  return String(box.textContent || "")
    .replace(/\u00a0/g, " ")
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

/** 富文本 → 纯文本：只用于纯文本输入框与提示文案，不落库。 */
function describesPlainText(html) {
  const raw = String(html || "");
  if (!raw.trim()) return "";
  if (!/<[a-z][^>]*>/i.test(raw)) return raw.trim();
  return specHtmlToLines(raw).join("\n");
}

function removeConfigPointRow(index) {
  configDraft.point_items.splice(index, 1);
  syncConfigPointItemsToLocalOutline();
  markChapterConfigDirty();
}

function draftPointItemsForSave() {
  const key = String(selectedKey.value || "").trim();
  const node = outlineNodes.value.find((ch) => String(ch?.key || "") === key);
  const stored = [
    ...(Array.isArray(node?.point_items) ? node.point_items : []),
    ...(Array.isArray(node?.config?.point_items) ? node.config.point_items : []),
  ];
  const storedById = new Map(
    stored
      .map((row) => [String(row?.id || "").trim(), String(row?.element_id || "").trim()])
      .filter(([id, eid]) => id && eid)
  );
  const pendingPt = pendingPointItemBindings.get(key);
  return configDraft.point_items
    .map((row, index) => {
      const text = String(row?.text || "").trim();
      const prevId = String(row?.id || "").trim();
      const storedRow =
        (prevId && stored.find((r) => String(r?.id || "").trim() === prevId)) ||
        stored[index] ||
        {};
      // 已有稳定 id / 大纲 id 绝不新发，避免 p0→pt-* 把关联表键冲掉
      const id =
        prevId ||
        String(storedRow?.id || "").trim() ||
        ensurePointItemId(row, { upgradeLegacy: false });
      const out = { id, text };
      const slot = humanLabel(row?.slot);
      if (slot) out.slot = slot;
      let eid = String(row?.element_id || "").trim();
      // 用户主动取消关联：不许从大纲旧值回补（否则「取消保存后又出现」）
      const explicitlyUnlinked = row?._element_unlinked === true;
      if (!eid && !explicitlyUnlinked && pendingPt?.size) {
        eid = String(
          pendingPt.get(id)?.element_id ||
          pendingPt.get(prevId)?.element_id ||
          pendingPt.get(`__idx:${index}`)?.element_id ||
          ""
        ).trim();
      }
      if (!eid && !explicitlyUnlinked) {
        eid =
          storedById.get(id) ||
          storedById.get(prevId) ||
          String(storedRow?.element_id || "").trim() ||
          "";
      }
      if (eid) {
        out.element_id = eid;
        delete out.needs_supplement;
        const ename = humanLabel(row?.element_name, slot, pendingPt?.get(id)?.element_name);
        if (ename) out.element_name = ename;
      }
      return out;
    })
    .filter((row) => row.text);
}

/**
 * @param {{ syncSession?: boolean }} [opts]
 *   syncSession=false：学习/重写前静默落盘，不在会话再发「保存章节配置」
 * @returns {Promise<boolean|null>} true 成功 / false 失败 / null 跳过
 */
function outlineChapterFromPutResponse(updated, key) {
  const k = String(key || "").trim();
  if (!k || !updated) return null;
  const list = chaptersFromDocPayload(updated);
  const hit = list.find((c) => String(c?.key || "") === k);
  if (!hit) return null;
  return {
    ...hit,
    point_items: pickPointItemsAuthoritative([hit.point_items, hit.config?.point_items]),
    element_ids: unionElementIds(hit.element_ids, hit.config?.element_ids),
  };
}

/** 配置落盘后：侧栏 extra 行与 outline 本章对齐（静默保存也立即反映要点/要素） */
function syncExtraChapterRowFromOutline(chapterKey) {
  const key = String(chapterKey || "").trim();
  if (!key) return;
  const patched = outlineNodes.value.find((c) => String(c?.key || "") === key);
  if (!patched) return;
  const items = pointItemsFromChapter(patched).map((row) => ({ ...row }));
  const pts = Array.isArray(patched.points) && patched.points.length ? [...patched.points] : pointsFromPointItems(items);
  const element_ids = unionElementIds(patched.element_ids, patched.config?.element_ids);
  extraChapters.value = extraChapters.value.map((ch) =>
    String(ch?.key || "") !== key
      ? ch
      : {
        ...ch,
        sequence: patched.sequence,
        title: patched.title,
        parent: patched.parent,
        structure_only: Boolean(patched.structure_only),
        points: pts,
        point_items: items,
        element_ids: [...element_ids],
        status: chapters.value.find((row) => row.key === key)?.status || ch.status || "",
      }
  );
}

async function patchChapterConfigOnTask(tid, key, chapterFields) {
  let point_items = [];
  if (chapterFields.structure_only) {
    point_items = [];
  } else if (Array.isArray(chapterFields.point_items)) {
    point_items = chapterFields.point_items.map((row) => {
      const text = String(row?.text || "").trim();
      const existingId = String(row?.id || "").trim();
      const id = existingId || ensurePointItemId(row, { upgradeLegacy: true });
      const out = { id, text };
      const slot = humanLabel(row?.slot);
      if (slot) out.slot = slot;
      const eid = String(row?.element_id || "").trim();
      if (eid) {
        out.element_id = eid;
        delete out.needs_supplement;
        const ename = humanLabel(row?.element_name, slot);
        if (ename) out.element_name = ename;
      }
      return out;
    });
  }
  const compose = normalizeCompose(chapterFields.compose, {
    fixed_output: chapterFields.fixed_output,
    presence: chapterFields.presence,
  });
  const body = {
    revision: configRevision.value,
    sequence: chapterFields.sequence,
    title: chapterFields.title,
    parent: String(chapterFields.parent || "").trim(),
    point_items,
    keywords: Array.isArray(chapterFields.keywords)
      ? chapterFields.keywords.map((s) => String(s || "").trim()).filter(Boolean)
      : [],
    describes: chapterFields.describes,
    reference_text: chapterFields.reference_text,
    fixed_output: Boolean(chapterFields.fixed_output) && !chapterFields.structure_only,
    compose,
    presence: presenceForCompose(compose),
    structure_only: Boolean(chapterFields.structure_only),
    unnumbered: Boolean(chapterFields.unnumbered),
    repeatable: Boolean(chapterFields.repeatable),
    repeat_group: String(chapterFields.repeat_group || "").trim(),
    title_pattern: String(chapterFields.title_pattern || "").trim(),
    instance_hint: String(chapterFields.instance_hint || "").trim(),
    instance_name: String(chapterFields.instance_name || "").trim(),
    from_template_key: String(chapterFields.from_template_key || "").trim(),
    materials_expand: Boolean(chapterFields.materials_expand),
  };
  if (chapterFields.touch_point_bindings) {
    body.touch_point_bindings = true;
  }
  if (Object.prototype.hasOwnProperty.call(chapterFields || {}, "element_ids")) {
    const ids = Array.isArray(chapterFields.element_ids)
      ? chapterFields.element_ids.map((id) => String(id || "").trim()).filter(Boolean)
      : [];
    body.element_ids = ids;
    if (!ids.length && chapterFields.clear_chapter_element_ids) {
      body.clear_chapter_element_ids = true;
    }
  }
  if (chapterFields.force_clear_bindings) {
    body.force_clear_bindings = true;
  }
  const cfg = await request(writingChapterConfigUrl(tid, key), {
    method: "PATCH",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(body),
  });
  rememberConfigRevision(cfg?.revision);
  const snap = chapterSnapshotFromWritingConfig(cfg);
  return { cfg, chapter: snap, nodes: null };
}

async function saveChapterConfig(opts = {}) {
  const syncSession = opts.syncSession !== false;
  const quiet = Boolean(opts.quiet);
  // 保存本章配置是落盘动作：先确保本文档副本存在（P97）
  if (!(await ensurePersistTargetReady())) {
    if (!quiet) ElMessage.warning("请先在对话里开写或分析要点，再保存配置");
    return null;
  }
  const targets = configPersistTaskIds();
  const primaryTid = targets[0] || "";
  const key = String(selectedKey.value || "").trim();
  if (!primaryTid || !key) return null;
  // 本章写作要求还没取回来就保存，会把空要求写回库（目录列表已不带该项）
  if (!(await ensureChapterConfigLoaded(key))) {
    if (!quiet) ElMessage.warning("本章配置还没取回来，稍后再保存");
    return null;
  }
  if (saving.value && !quiet) return null; const savedPointSnapshot = configDraft.structure_only
    ? []
    : draftPointItemsForSave().map((row) => ({ ...row }));
  const draftItems = savedPointSnapshot;
  const local = outlineNodes.value.find((item) => String(item.key || "") === key) || {};
  // 必须在 beginFlight 之前判断，否则 flight 会把「仅改正文」也当成关联脏
  const bindingDirty = isChapterBindingDirty(key, draftItems);
  const pendingCh = pendingChapterElementIds.has(key)
    ? pendingChapterElementIds.get(key)
    : null;
  // pending=[] 才是显式清空；有 pending 非空 / 无 pending 时取展示区与大纲最满的一份
  // 占位章曾因「只读 pending 空数组 / 回包空」导致保存看起来成功、刷新后要素全丢
  const rawChapterIds =
    pendingCh !== null && pendingCh !== undefined
      ? unionElementIds(pendingCh)
      : pickElementIds(
        selectedElementIds.value,
        local.element_ids,
        local.config?.element_ids
      );
  const explicitClearChapterIds =
    pendingChapterElementIds.has(key) && !rawChapterIds.length;
  beginChapterBindingFlight(key);
  if (configAutosaveTimer) {
    clearTimeout(configAutosaveTimer);
    configAutosaveTimer = 0;
  }
  if (!quiet) {
    saving.value = true;
    saveHint.value = "";
  } else {
    saveHint.value = "保存中…";
  }
  try {
    const hasPointBinding = draftItems.some((row) => String(row?.element_id || "").trim());
    const nodeItems = pointItemsFromChapter(local, local, local?.config);
    const nodeHasPointBinding = nodeItems.some((row) => String(row?.element_id || "").trim());
    const pointBindChanged =
      draftItems
        .map((row) => `${String(row?.id || "").trim()}\t${String(row?.element_id || "").trim()}`)
        .join("\n") !==
      nodeItems
        .map((row) => `${String(row?.id || "").trim()}\t${String(row?.element_id || "").trim()}`)
        .join("\n");
    // 与界面所见一致落盘：禁止草稿空数组盖掉展示区回退出来的关键词/说明
    const keywordsForSave = keywordsFromText(configKeywordsDisplay.value);
    // 唯一的写作要求字段：非占位章提交富文本，占位章提交「展开要求」纯文本
    const describesForSave = String(configDraft.describes ?? "");
    const fields = {
      sequence: configDraft.materials_expand || configDraft.unnumbered ? "" : configDraft.sequence,
      title: configDraft.title,
      parent: String(configDraft.parent || "").trim(),
      point_items: draftItems,
      keywords: keywordsForSave,
      describes: describesForSave,
      reference_text: effectiveChapterMetaField("reference_text"),
      fixed_output: isFixedCompose(configDraft.compose),
      compose: normalizeCompose(configDraft.compose),
      preserve_chapter_meta: true,
      presence: presenceForCompose(configDraft.compose),
      structure_only: Boolean(
        configDraft.materials_expand ? true : configDraft.structure_only
      ),
      unnumbered: Boolean(configDraft.unnumbered),
      repeatable: Boolean(configDraft.repeatable),
      repeat_group: String(configDraft.repeat_group || "").trim(),
      title_pattern: String(configDraft.title_pattern || "").trim(),
      instance_hint: String(configDraft.instance_hint || "").trim(),
      instance_name: String(configDraft.instance_name || "").trim(),
      from_template_key: String(configDraft.from_template_key || "").trim(),
      materials_expand: Boolean(configDraft.materials_expand),
    };
    // 保存前先把展示值写回草稿，避免回包/hydrate 再丢
    configDraft.keywords = [...keywordsForSave];
    configDraft.describes = describesForSave;
    // 只有要点关联真的变了才 touch：禁止「章级脏」空 touch 把表里要点行冲掉
    const shouldTouchPoints =
      hasPointBinding ||
      (pointBindChanged && (hasPointBinding || nodeHasPointBinding));
    const chapterIdsDirty = pendingChapterElementIds.has(key) || bindingDirty;
    if (shouldTouchPoints) {
      fields.touch_point_bindings = true;
    }
    // 占位章必须带上章级要素，否则关联资料保存后回包/刷新会丢
    if (shouldTouchPoints || chapterIdsDirty || configDraft.materials_expand) {
      if (rawChapterIds.length) {
        fields.element_ids = [...rawChapterIds];
      } else if (explicitClearChapterIds) {
        // 仅 pending 显式空列表才清空；禁止「占位章每次保存都带 element_ids:[]」误触清绑
        fields.element_ids = [];
        fields.clear_chapter_element_ids = true;
        if (!hasPointBinding) fields.force_clear_bindings = true;
      } else if (configDraft.materials_expand) {
        // 占位章无新关联也无清空意图：不要带空 element_ids，留给服务端保留原值
      } else if (chapterIdsDirty) {
        fields.element_ids = [...rawChapterIds];
      }
    }
    for (const tid of targets) {
      await patchChapterConfigOnTask(tid, key, fields);
    }
    // 已确认落盘：清空标记归零，之后 hydrate 可以正常回读（此时库值就是空）
    resetChapterMetaCleared();
    outlineFullyLoaded.value = true;
    const syncSession = opts.syncSession !== false;
    await reloadFromServerAfterPersist([key], {
      taskId: primaryTid,
      syncSession,
      quiet,
      hydrateDraft: true,
    });
    saveHint.value = "已保存";
    const reloaded = outlineNodes.value.find((c) => String(c?.key || "") === key);
    if (
      !quiet &&
      (reloaded?.materials_expand || configDraft.materials_expand) &&
      !unionElementIds(reloaded?.element_ids, reloaded?.config?.element_ids).length
    ) {
      ElMessage.warning(
        "占位章已保存，但还没关联章级要素：请在本章「写作准备」里关联要素后再保存（与普通章相同，不需单独要素类型）"
      );
    }
    return true;
  } catch (error) {
    const conflict = parseRevisionConflict(error);
    if (conflict) {
      // 冲突说明别处已改过这一章：不自动重试覆盖，先让用户看到最新内容
      rememberConfigRevision(conflict.revision ?? conflict.config?.revision);
      endChapterBindingFlight(key);
      saveHint.value = "该章已在别处被修改，请刷新后再保存";
      if (!quiet) ElMessage.warning(saveHint.value);
      return false;
    }
    saveHint.value = error?.message || "保存失败";
    if (!quiet) ElMessage.error(saveHint.value);
    endChapterBindingFlight(key);
    return false;
  } finally {
    if (!quiet) saving.value = false;
  }
}

/** 当前章配置草稿是否相对大纲有未落盘改动（含取消「仅目录」、要素关联） */
function isConfigDraftDirty() {
  const key = String(selectedKey.value || "").trim();
  if (!key) return false;
  // 关联/取消飞行中或仍有 pending：一律视为未落盘，挡住软刷新盖草稿
  if (chapterBindingInFlight(key)) return true;
  if (pendingChapterElementIds.has(key)) return true;
  if (pendingPointItemBindings.get(key)?.size) return true;
  if (String(saveHint.value || "").trim() === "未保存") return true;
  // 冲突提示同样代表草稿未落盘：软刷新手不能盖掉用户正在改的内容
  if (String(saveHint.value || "").includes("已在别处被修改")) return true;
  const node = selectedOutlineNode.value || selectedChapter.value || {};
  const draftItems = draftPointItemsForSave();
  const draftSig = pointItemsSignature(draftItems);
  const nodeItems = pointItemsFromChapter(node, node, node?.config);
  const nodeSig = pointItemsSignature(nodeItems);
  if (Boolean(configDraft.structure_only) !== Boolean(node.structure_only)) return true;
  if (Boolean(configDraft.repeatable) !== Boolean(node.repeatable ?? node.config?.repeatable)) {
    return true;
  }
  if (
    Boolean(configDraft.materials_expand) !==
    Boolean(node.materials_expand ?? node.config?.materials_expand)
  ) {
    return true;
  }
  if (
    String(configDraft.repeat_group || "").trim() !==
    String(node.repeat_group || node.config?.repeat_group || "").trim()
  ) {
    return true;
  }
  if (
    String(configDraft.title_pattern || "").trim() !==
    String(node.title_pattern || node.config?.title_pattern || "").trim()
  ) {
    return true;
  }
  if (
    String(configDraft.instance_hint || "").trim() !==
    String(node.instance_hint || node.config?.instance_hint || "").trim()
  ) {
    return true;
  }
  {
    const draftKw = keywordsToText(configDraft.keywords);
    const nodeKw = keywordsToText(
      pickRicherList(node?.keywords, node?.config?.keywords)
    );
    if (draftKw !== nodeKw) return true;
  }
  if (
    String(configDraft.instance_name || "").trim() !==
    String(node.instance_name || node.config?.instance_name || "").trim()
  ) {
    return true;
  }
  if (
    String(configDraft.from_template_key || "").trim() !==
    String(node.from_template_key || node.config?.from_template_key || "").trim()
  ) {
    return true;
  }
  if (String(configDraft.sequence || "").trim() !== String(node.sequence || "").trim()) return true;
  if (String(configDraft.title || "").trim() !== String(node.title || "").trim()) return true;
  if (String(configDraft.parent || "").trim() !== String(node.parent || "").trim()) return true;
  if (draftSig !== nodeSig) return true;
  const draftChapterIds = chapterElementIdsForPersist(
    unionElementIds(
      selectedElementIds.value,
      pendingChapterElementIds.get(key),
      node?.element_ids,
      node?.config?.element_ids
    ),
    draftItems
  );
  const nodeChapterIds = chapterElementIdsForPersist(
    unionElementIds(node?.element_ids, node?.config?.element_ids),
    nodeItems
  );
  if (draftChapterIds.join("\0") !== nodeChapterIds.join("\0")) return true;
  if (configMetaFieldDirty("describes", node)) return true;
  if (configMetaFieldDirty("reference_text", node)) return true;
  if (Boolean(configDraft.fixed_output) !== Boolean(node.fixed_output)) return true;
  const nodeCompose = normalizeCompose(node.compose, { fixed_output: node.fixed_output, presence: node.presence });
  if (normalizeCompose(configDraft.compose) !== nodeCompose) return true;
  if (presenceForCompose(configDraft.compose) !== presenceForCompose(nodeCompose)) return true;
  return false;
}

/**
 * 开写 / 重写 / 分析前的章节配置快照（供父级带进 retry_chapter）。
 */
function currentChapterConfigPayload() {
  const draftItems = configDraft.structure_only ? [] : draftPointItemsForSave();
  const local = selectedOutlineNode.value || selectedChapter.value || {};
  const chapterIds = pickElementIds(
    selectedElementIds.value,
    local.element_ids,
    local.config?.element_ids
  );
  return {
    chapter_key: String(selectedKey.value || "").trim(),
    sequence: configDraft.unnumbered ? "" : configDraft.sequence,
    title: configDraft.title,
    point_items: draftItems,
    points: pointsFromPointItems(draftItems),
    keywords: Array.isArray(configDraft.keywords)
      ? configDraft.keywords.map((s) => String(s || "").trim()).filter(Boolean)
      : keywordsFromText(configKeywordsDisplay.value),
    describes: effectiveChapterMetaField("describes"),
    reference_text: effectiveChapterMetaField("reference_text"),
    compose: normalizeCompose(configDraft.compose),
    presence: presenceForCompose(configDraft.compose),
    structure_only: Boolean(configDraft.structure_only),
    unnumbered: Boolean(configDraft.unnumbered),
    materials_expand: Boolean(configDraft.materials_expand),
    element_ids: [...chapterIds],
  };
}

/**
 * 开写/重试前静默落盘；返回 { ok, already_persisted, chapterKey }。
 * force=true：不论是否脏都先保存（开始写本章 / 重写本章默认路径）。
 */
async function flushConfigBeforeWrite(opts = {}) {
  const force = Boolean(opts.force);
  const key = String(selectedKey.value || "").trim();
  if (!key) return { ok: true, already_persisted: false, chapterKey: "" };
  // 插槽在要素体上：开写前先落要素，再 PATCH 章节，避免章节保存读到无槽旧稿盖回库。
  const els = Array.isArray(elementNodes.value) ? elementNodes.value : [];
  if (els.some((el) => Array.isArray(el?.file_slots) && el.file_slots.some((s) => Number(s?.no) > 0))) {
    try {
      await saveElementNodes(els);
    } catch {
      ElMessage.warning("要素插槽尚未保存成功，请稍后再试写作");
      return { ok: false, already_persisted: false, chapterKey: key };
    }
  }
  // 非强制且配置相对大纲无脏：跳过 PATCH，避免无脑 touch 冲掉关联表
  if (!force && !isConfigDraftDirty() && !isChapterBindingDirty(key)) {
    return { ok: true, already_persisted: true, chapterKey: key };
  }
  const result = await saveChapterConfig({ syncSession: false, quiet: true });
  if (result === false) return { ok: false, already_persisted: false, chapterKey: key };
  if (result == null) {
    ElMessage.warning("配置尚未保存成功，请稍后再试");
    return { ok: false, already_persisted: false, chapterKey: key };
  }
  return { ok: true, already_persisted: true, chapterKey: key };
}

/** 保存正文：落库 official_text（写完自动保存后，此按钮用于改稿再存） */
async function saveChapterDraft() {
  // 正文真值在写作 clone；无 clone 时落到当前任务（蓝本会按大纲补建章节状态）
  const tid = resolveWritingTaskId(activeDoc.value) || String(taskId.value || "").trim();
  const key = String(selectedKey.value || "").trim();
  if (!tid || !key || saving.value || blockingLoad.value) return false;
  // 优先编辑器当前 HTML（与正文 tab 一致），再回落 outline 字段
  const html = String(
    props.draftText ||
    selectedChapter.value?.draft_text ||
    selectedChapter.value?.draft_preview ||
    selectedChapter.value?.source_html ||
    ""
  ).trim();
  if (!html) {
    ElMessage.warning("正文为空，请先编辑后再保存");
    return false;
  }
  saving.value = true;
  saveHint.value = "正在保存正文…";
  try {
    await request(
      `/api/writing/tasks/${encodeURIComponent(tid)}/chapters/${encodeURIComponent(key)}/confirm`,
      {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          decision: "approve",
          text: html,
          comment: "用户保存正文",
        }),
      }
    );
    // 本地同步状态，立刻显示「已写作」
    const patch = (list) =>
      (list || []).map((ch) => {
        if (String(ch?.key || "") !== key) return ch;
        return {
          ...ch,
          status: "confirmed",
          status_label: "已写作",
          has_draft: true,
          draft_text: html,
          draft_preview: html.slice(0, 1800),
        };
      });
    outlineNodes.value = patch(outlineNodes.value);
    extraChapters.value = patch(extraChapters.value);
    emit("update:draftText", html);
    saveHint.value = "正文已保存";
    ElMessage.success("正文已保存");
    emit("config-saved", {
      taskId: tid,
      chapterKey: key,
      tab: "draft",
    });
    return true;
  } catch (error) {
    const detail = error?.message || "保存正文失败";
    saveHint.value = `${detail}（任务 ${tid} / 章节 ${key}）`;
    ElMessage.error(saveHint.value);
    return false;
  } finally {
    saving.value = false;
    setTimeout(() => {
      if (String(saveHint.value || "").includes("已保存")) saveHint.value = "";
    }, 1800);
  }
}

function nudgeZoom(delta) {
  zoom.value = Math.min(1.6, Math.max(0.75, Math.round((zoom.value + delta) * 10) / 10));
}

function startDrag(event) {
  if (props.docked || event.button !== 0) return;
  drag = {
    mode: "move",
    x: event.clientX,
    y: event.clientY,
    ox: box.value.x,
    oy: box.value.y,
  };
  window.addEventListener("mousemove", onPointerMove);
  window.addEventListener("mouseup", stopPointer);
}

function startResize(event) {
  if (props.docked || event.button !== 0) return;
  drag = {
    mode: "resize",
    x: event.clientX,
    y: event.clientY,
    ow: box.value.w,
    oh: box.value.h,
  };
  window.addEventListener("mousemove", onPointerMove);
  window.addEventListener("mouseup", stopPointer);
}

function onPointerMove(event) {
  if (!drag) return;
  if (drag.mode === "move") {
    const nx = drag.ox + event.clientX - drag.x;
    const ny = drag.oy + event.clientY - drag.y;
    box.value = {
      ...box.value,
      x: clamp(nx, 8, window.innerWidth - 120),
      y: clamp(ny, 8, window.innerHeight - 48),
    };
    return;
  }
  box.value = {
    ...box.value,
    w: clamp(drag.ow + event.clientX - drag.x, 480, window.innerWidth - box.value.x - 8),
    h: clamp(drag.oh + event.clientY - drag.y, 420, window.innerHeight - box.value.y - 8),
  };
}

function stopPointer() {
  drag = null;
  window.removeEventListener("mousemove", onPointerMove);
  window.removeEventListener("mouseup", stopPointer);
}

function clamp(n, min, max) {
  return Math.min(max, Math.max(min, n));
}

function buildTree(list) {
  // 先按序号补全 parent，避免脏 parent / 仅有 parent_sequence 时整树摊平
  const nodes = ensureChapterParents(list || []).map((item) => ({ ...item, children: [] }));
  const byKey = new Map(
    nodes.filter((item) => String(item.key || "").trim()).map((item) => [String(item.key), item])
  );
  const bySeq = new Map(
    nodes
      .filter((item) => String(item.sequence || "").trim())
      .map((item) => [String(item.sequence).trim(), item])
  );
  const roots = [];
  for (const item of nodes) {
    const key = String(item.key || "").trim();
    let parent = String(item.parent || "").trim();
    if ((!parent || !byKey.has(parent)) && item.parent_sequence) {
      const viaSeq = bySeq.get(String(item.parent_sequence).trim());
      parent = viaSeq?.key ? String(viaSeq.key) : "";
      if (parent) item.parent = parent;
    }
    if (parent && byKey.has(parent) && parent !== key) {
      byKey.get(parent).children.push(item);
    } else {
      roots.push(item);
    }
  }
  return roots.length ? roots : nodes;
}

function flattenTree(nodes, depth = 0) {
  const out = [];
  for (const node of nodes || []) {
    out.push({ ...node, depth });
    if (node.children?.length) out.push(...flattenTree(node.children, depth + 1));
  }
  return out;
}

async function fetchMaterialsPackIdFromTask(taskId) {
  const target = String(taskId || "").trim();
  if (!target) return "";
  try {
    const task = await request(`/api/writing/tasks/${encodeURIComponent(target)}`);
    return String(task?.materials_pack_id || "").trim();
  } catch {
    return "";
  }
}

async function resolveMaterialsPackIdFromOutline(data, tid, writingTid) {
  let packId = "";
  if (/^w/i.test(tid) || (writingTid && writingTid === tid)) {
    packId = String(data?.materials_pack_id || "").trim();
  } else if (writingTid && writingTid !== tid) {
    try {
      const wData = await requestDocOutline(writingTid, { fresh: true });
      if (wData && Object.prototype.hasOwnProperty.call(wData, "materials_pack_id")) {
        packId = String(wData.materials_pack_id || "").trim();
      }
    } catch {
      /* 写作任务可选 */
    }
  }
  const packTid = String(writingTid || (/^w/i.test(tid) ? tid : "") || "").trim();
  if (!packId && packTid) {
    packId = await fetchMaterialsPackIdFromTask(packTid);
  }
  if (!packId) {
    packId = String(pendingMaterialsPackIdLocal.value || "").trim();
  }
  return packId;
}

/** 懒加载身份键：同一文档（副本/蓝本）内复用已拉到的要素与章节配置 */
function lazyLoadKey() {
  return `${String(props.activeId || "")}|${outlineSourceTaskId()}`;
}

/** 「文档要素」页签 / 写作准备的要素选择需要全量要素时按需拉一次 */
async function ensureElementsLoaded({ force = false } = {}) {
  const tid = outlineSourceTaskId(activeDoc.value);
  const key = lazyLoadKey();
  if (!tid) return elementNodes.value;
  if (!force && elementsLoadedKey.value === key) return elementNodes.value;
  if (elementsLoading.value) return elementNodes.value;
  elementsLoading.value = true;
  try {
    const data = await request(docElementsUrl(tid, { writingTaskId: sessionWritingTaskId() }));
    if (lazyLoadKey() !== key) return elementNodes.value;
    const incoming = Array.isArray(data?.element_nodes) ? data.element_nodes : [];
    elementNodes.value = mergeElementNodes(elementNodes.value, incoming);
    elementCountHint.value = Number(data?.element_count ?? incoming.length) || 0;
    elementsLoadedKey.value = key;
    emit("elements-saved", {
      taskId: tid,
      elementNodes: elementNodes.value,
      fromOutlineLoad: true,
    });
    return elementNodes.value;
  } catch {
    return elementNodes.value;
  } finally {
    elementsLoading.value = false;
  }
}

/** 选中某章才取该章的写作要求/参考原文（目录列表已不带这两项） */
async function ensureChapterConfigLoaded(chapterKey) {
  const key = String(chapterKey || "").trim();
  const tid = outlineSourceTaskId(activeDoc.value);
  if (!key || !tid || chapterConfigLoaded.has(key)) return true;
  const running = chapterConfigInflight.get(key);
  if (running) return running;
  const task = (async () => {
    try {
      const cfg = await request(writingChapterConfigUrl(tid, key));
      const node = outlineNodes.value.find((ch) => String(ch?.key || "") === key);
      if (node) {
        const next = applyPersistedWritingConfigToChapterNode(node, cfg || {});
        outlineNodes.value = outlineNodes.value.map((ch) =>
          String(ch?.key || "") === key ? next : ch
        );
      }
      rememberConfigRevision(cfg?.revision);
      chapterConfigLoaded.add(key);
      if (String(selectedKey.value || "") === key) hydrateConfigDraft({ force: true });
      return true;
    } catch {
      // 取不到就保持列表值；保存前会再试一次
      return false;
    } finally {
      chapterConfigInflight.delete(key);
    }
  })();
  chapterConfigInflight.set(key, task);
  return task;
}

async function loadFullOutline({ force = false } = {}) {
  // 有文档副本时以 w* 为目录真源，避免保存后从库 bp* 刷新把改动盖回
  const tid = outlineSourceTaskId(activeDoc.value);
  // 目录刷新可能带来新的写作要求（分析结果）：已取过的章配置要作废，选中时重取
  chapterConfigLoaded.clear();
  if (!tid) {
    // 尚无任务 id：按当前文档预建包对齐（可为空），勿保留上一份
    void resetMaterialsPackForActiveDoc();
    loading.value = false;
    return;
  }
  // 同蓝本并发合并，避免反复 ++token 导致永远对不上、确认态写不进去
  // 强制刷新不得复用软刷新：软请求可能落在要点写入前，会把空 points 再写回 UI
  if (outlineInflight && outlineInflightTid === tid) {
    if (!force) return outlineInflight;
    fetchToken += 1;
    outlineInflight = null;
    outlineInflightTid = "";
  }
  // 已有全量且非强制：后台刷新，不挡目录操作
  const soft = !force && outlineFullyLoaded.value && outlineNodes.value.length > 0;
  const token = ++fetchToken;
  if (!soft) {
    loadLabel.value = "正在拉取目录…";
    loading.value = true;
  }
  outlineInflightTid = tid;
  outlineInflight = (async () => {
    try {
      const wid = sessionWritingTaskId();
      // 建窗只取目录骨架：每章写作要求与全量要素改为选中章 / 点开页签时按需拉
      const data = await request(
        docOutlineUrl(tid, {
          fresh: true,
          writingTaskId: wid,
          includeConfig: false,
          includeElements: false,
        })
      );
      // 确认态：force 可对齐真值；软刷新只允许 false→true，避免旧响应把已确认打回
      if (data && Object.prototype.hasOwnProperty.call(data, "outline_confirmed")) {
        const confirmed = Boolean(data.outline_confirmed);
        if (confirmed) {
          outlineConfirmedLocal.value = true;
        } else if (force) {
          outlineConfirmedLocal.value = false;
        }
      }
      if (Array.isArray(data?.outline_extract_pending) && data.outline_extract_pending.length) {
        openOutlineMergeIfPending(data.outline_extract_pending);
      } else if (!outlineMergeVisible.value) {
        outlineExtractPending.value = [];
      }
      if (data && Object.prototype.hasOwnProperty.call(data, "sample_ready")) {
        sampleReadyLocal.value = Boolean(data.sample_ready);
        sampleNameLocal.value = String(data.sample_name || "").trim();
      } else if (isSampleStudyDoc.value) {
        sampleReadyLocal.value = true;
      } else {
        sampleReadyLocal.value = false;
        sampleNameLocal.value = "";
      }
      if (token !== fetchToken) return;
      // 切文档后丢弃过期响应（副本 id 或库蓝本 id 都算当前文档）
      const activeTid = outlineSourceTaskId(activeDoc.value);
      if (activeTid && activeTid !== tid) return;
      let list = ensureChapterParents(chaptersFromDocPayload(data));
      rememberConfigRevision(data?.revision);
      const writingTid = String(activeDoc.value?.writingTaskId || "").trim();
      // 空目录也要刷新资料包，否则会残留上一份文档的绑定
      if (!list.length) {
        const emptyPackId = await resolveMaterialsPackIdFromOutline(data, tid, writingTid);
        if (token !== fetchToken) return;
        if (outlineSourceTaskId(activeDoc.value) !== tid) return;
        await loadMaterialsPack(emptyPackId);
        outlineFullyLoaded.value = true;
        loadedOutlineTaskId = tid;
        return;
      }
      let projectIds = Array.isArray(data?.project_folder_ids) ? [...data.project_folder_ids] : [];
      let projectLabel = String(data?.project_folder_label || "").trim();
      // 资料包只跟写作文档；纯蓝本 outline 不带包
      let packId = "";
      let writingElements = [];
      if (/^w/i.test(tid) || (writingTid && writingTid === tid)) {
        // 已直接拉副本：目录/要点/结构以副本为准
        packId = String(data?.materials_pack_id || "").trim();
        if (Array.isArray(data?.element_nodes) && data.element_nodes.length) {
          writingElements = data.element_nodes;
        }
      } else if (writingTid && writingTid !== tid && !/^w/i.test(tid)) {
        // 兼容：无 writingTaskId 挂在文档上时仍可能只拿到库蓝本 id
        try {
          const wData = await requestDocOutline(writingTid, { fresh: true });
          const wByKey = new Map(
            (wData?.chapters || [])
              .filter((ch) => ch?.key)
              .map((ch) => [String(ch.key), ch])
          );
          if (wByKey.size) {
            list = list.map((ch) => {
              const w = wByKey.get(String(ch.key || ""));
              if (!w) return ch;
              // 副本上的结构/要点/关联整段覆盖库蓝本，避免改动被盖回
              const mx = Boolean(w.materials_expand ?? w.config?.materials_expand ?? ch.materials_expand);
              const mxGen = Boolean(
                w.materials_expand_generated ??
                w.config?.materials_expand_generated ??
                ch.materials_expand_generated
              );
              const next = {
                ...ch,
                ...w,
                key: ch.key,
                sequence: w.sequence ?? ch.sequence,
                title: w.title ?? ch.title,
                parent: w.parent ?? ch.parent,
                parent_sequence: w.parent_sequence ?? ch.parent_sequence,
                level: w.level ?? ch.level,
                points: Array.isArray(w.points) ? [...w.points] : ch.points,
                point_items: pickPointItemsAuthoritative([w.point_items, w.config?.point_items]),
                structure_only: Boolean(mx ? true : w.structure_only ?? ch.structure_only),
                materials_expand: mx,
                materials_expand_generated: mx ? false : mxGen,
                describes: w.describes ?? ch.describes,
                reference_text: w.reference_text ?? ch.reference_text,
                fixed_output: Boolean(w.fixed_output ?? ch.fixed_output),
                element_ids: pickElementIds(w.element_ids, w.config?.element_ids, ch.element_ids),
                keywords: pickRicherList(w.keywords, w.config?.keywords, ch.keywords, ch.config?.keywords),
              };
              const draftBody = String(
                w.draft_text || w.draft_preview || ch.draft_text || ch.draft_preview || ""
              ).trim();
              const hasBody = Boolean(w.has_draft && draftBody) || Boolean(draftBody);
              if (hasBody) {
                next.status = "confirmed";
                next.status_label = "已写作";
                next.has_draft = true;
                if (draftBody) {
                  next.draft_text = draftBody;
                  next.draft_preview = draftBody.slice(0, 1800);
                }
              } else if (w.status) {
                next.status = w.status;
                next.status_label = w.status_label || next.status_label;
                next.has_draft = Boolean(w.has_draft && draftBody);
              }
              return next;
            });
            const listKeys = new Set(
              list.map((ch) => String(ch?.key || "").trim()).filter(Boolean)
            );
            const wOnly = (wData?.chapters || [])
              .filter((w) => {
                const k = String(w?.key || "").trim();
                return k && !listKeys.has(k);
              })
              .map((w) => ({ ...w }));
            if (wOnly.length) list = [...list, ...wOnly];
          }
          if (Array.isArray(wData?.project_folder_ids)) {
            projectIds = [...wData.project_folder_ids];
            projectLabel = String(wData.project_folder_label || "").trim();
          }
          if (wData && Object.prototype.hasOwnProperty.call(wData, "materials_pack_id")) {
            packId = String(wData.materials_pack_id || "").trim();
          }
          if (Array.isArray(wData?.element_nodes) && wData.element_nodes.length) {
            writingElements = wData.element_nodes;
          }
        } catch {
          /* 写作任务目录可选 */
        }
      } else if (/^w/i.test(tid)) {
        packId = String(data?.materials_pack_id || "").trim();
      }
      const packTid = String(writingTid || (/^w/i.test(tid) ? tid : "") || "").trim();
      if (!packId && packTid) {
        packId = await fetchMaterialsPackIdFromTask(packTid);
        if (token !== fetchToken) return;
      }
      // 尚无写作 clone：展示会话预建资料包
      if (!packId) {
        packId = String(pendingMaterialsPackIdLocal.value || "").trim();
      }
      if (!packId && materialsPackIdLocal.value) {
        packId = String(materialsPackIdLocal.value || "").trim();
      }
      const prevOutline = outlineNodes.value;
      const prevElements = elementNodes.value;
      // force / fresh 拉目录时以服务端为真源；未声明 wantFresh 曾导致 ReferenceError，目录卡在向导 8 章预览
      const wantFresh = Boolean(force);
      const trustServer = wantFresh || /^w/i.test(tid);
      outlineNodes.value = mergeOutlinePreserveElementIds(prevOutline, list, {
        preferOutlineCompose: trustServer,
        preserveChapterMeta: true,
        trustServerContent: trustServer,
      });
      // 服务端要素与本地合并：写作 clone 优先（检索词/槽位真源）
      const serverElements = writingElements.length
        ? writingElements
        : Array.isArray(data?.element_nodes)
          ? data.element_nodes
          : [];
      elementNodes.value = wantFresh
        ? serverElements.length
          ? serverElements.map((e) => ({ ...e }))
          : prevElements
        : mergeElementNodes(prevElements, serverElements);
      if (Number.isFinite(Number(data?.element_count))) {
        elementCountHint.value = Number(data.element_count) || 0;
      }
      projectFolderIdsLocal.value = projectIds.map((x) => String(x || "").trim()).filter(Boolean);
      projectFolderLabel.value = projectLabel || folderLabelFromTree(projectFolderIdsLocal.value);
      await loadMaterialsPack(packId);
      // 服务端与 pending 对齐后再清暂存（章级 + 要点行）
      for (const ch of outlineNodes.value) {
        const key = String(ch?.key || "").trim();
        if (!key) continue;
        const serverRaw = list.find((row) => String(row?.key || "") === key) || ch;
        const aligned = bindingsAligned(serverRaw, {
          chapterIds: pendingChapterElementIds.get(key),
          pointBindings: pendingPointItemBindings.get(key),
        });
        if (aligned) {
          pendingChapterElementIds.delete(key);
          pendingPointItemBindings.delete(key);
          endChapterBindingFlight(key);
        }
      }
      // 要素懒加载：本次目录没带要素时不能把空数组发给会话，
      // 否则会话侧会把「未加载」当成「没有要素」，待补项与关联回显全空
      if (!data?.elements_omitted) {
        emit("elements-saved", {
          taskId: tid,
          elementNodes: elementNodes.value,
          fromOutlineLoad: true,
        });
        if (writingTid && writingTid !== tid) {
          emit("elements-saved", {
            taskId: writingTid,
            elementNodes: elementNodes.value,
            fromOutlineLoad: true,
          });
        }
      }
      extraChapters.value = outlineNodes.value.map((ch) => ({
        key: ch.key,
        sequence: ch.sequence,
        title: ch.title,
        parent: ch.parent,
        parent_sequence: ch.parent_sequence,
        level: ch.level,
        structure_only: Boolean(ch.structure_only),
        points: ch.points || [],
        point_items: Array.isArray(ch.point_items) ? ch.point_items.map((row) => ({ ...row })) : [],
        element_ids: Array.isArray(ch.element_ids) ? [...ch.element_ids] : [],
        status: chapters.value.find((row) => row.key === ch.key)?.status || "",
      }));
      outlineFullyLoaded.value = true;
      loadedOutlineTaskId = tid;
      // 目录是骨架：补当前章配置；已停在要素页签的也顺手补要素
      if (String(selectedKey.value || "").trim()) {
        void ensureChapterConfigLoaded(selectedKey.value);
      }
      if (mainView.value === "elements" || detailTab.value === "content") {
        void ensureElementsLoaded();
      }
      // 目录变化后清掉「已不在目录里」的正文 overlay，
      // 避免已删除章节（如旧 2.6 对侧部分）继续出现在全文预览。
      prunePreviewOverlaysForKeys(
        tid,
        new Set(list.map((ch) => String(ch.key || "").trim()).filter(Boolean))
      );
      // 若选中章不在本蓝本目录中（切蓝本残留），改到第一章
      if (
        !selectedKey.value ||
        !list.some((ch) => String(ch.key || "") === String(selectedKey.value || ""))
      ) {
        selectedKey.value = extraChapters.value[0]?.key || "";
      }
      if (!soft && isSampleStudyDoc.value) {
        mainView.value = "chapter";
      }
      // 草稿未落盘时不要用目录刷新把写作策略等改回旧值
      if (writingPointItemsSinglePath()) {
        const persistTid = outlineSourceTaskId();
        const sel = String(selectedKey.value || "").trim();
        if (persistTid && sel && !isConfigDraftDirty()) {
          await syncConfigDraftFromServer(persistTid, sel, { syncSession: false });
        } else if (!isConfigDraftDirty()) {
          hydrateConfigDraft();
        } else {
          // 有未保存草稿：只补空字段，禁止 fresh 把输入盖掉
          syncConfigDraftMetaFromOutline({ preferServer: false });
        }
      } else {
        reconcileConfigDraftWithOutline({
          preferServer: Boolean(wantFresh) && !isConfigDraftDirty(),
        });
      }
    } catch {
      if (token !== fetchToken) return;
      if (!soft) elementNodes.value = [];
    } finally {
      // 无论是否被更新的请求取代，只要本轮结束就清掉 inflight，避免 loading 卡死
      if (outlineInflightTid === tid) {
        outlineInflight = null;
        outlineInflightTid = "";
      }
      if (token === fetchToken) {
        loading.value = false;
      } else if (!outlineInflight) {
        // 后发请求已结束且没有更新请求：确保 loading 不会残留
        loading.value = false;
      }
    }
  })();
  return outlineInflight;
}

watch(
  () => props.robotId,
  () => {
    refreshLibraryPackOptions();
  },
);

let outlineTreeResizeObs = null;

function syncOutlineTreeViewportHeight() {
  const el = outlineTreeScrollRef.value;
  if (!el) return;
  const h = el.clientHeight;
  if (h > 80) outlineTreeViewportHeight.value = h;
}

/** 目录树横向最小宽度：缩进 + 勾选/拖拽位 + 最长标题估算，撑开后由容器横向滚动 */
const OUTLINE_INDENT_PX = 14;
const OUTLINE_GUTTER_PX = 104;
const outlineTreeMinWidth = computed(() => {
  const rows = outlineTreeFilterActive.value ? filteredFlatTree.value : flatTree.value;
  if (!rows.length) return 0;
  let maxDepth = 0;
  let maxChars = 0;
  for (const row of rows) {
    maxDepth = Math.max(maxDepth, Number(row?.depth || 0));
    const seq = String(row?.sequence || "").trim();
    const title = String(row?.title || "").trim();
    // 序号 + 标题 + 可能的状态标签（如「已写作」）
    maxChars = Math.max(maxChars, `${seq} ${title}`.trim().length + 4);
  }
  const indent = maxDepth * OUTLINE_INDENT_PX;
  // 中文字宽约 12px（font-size: 12px）
  const textWidth = Math.min(420, maxChars * 12);
  return Math.max(240, Math.round(indent + OUTLINE_GUTTER_PX + textWidth));
});

function bindOutlineTreeResize() {
  if (outlineTreeResizeObs || !outlineTreeScrollRef.value) return;
  syncOutlineTreeViewportHeight();
  if (typeof ResizeObserver !== "undefined") {
    outlineTreeResizeObs = new ResizeObserver(() => syncOutlineTreeViewportHeight());
    outlineTreeResizeObs.observe(outlineTreeScrollRef.value);
  }
  bindOutlineTreeWheelScroll(outlineTreeScrollRef.value);
}

/**
 * 目录树横向滚动增强：
 * - Shift + 滚轮 → 横向
 * - 触控板横向手势（deltaX）→ 横向
 * 虚拟列表自身吞掉了 wheel 事件，导致外层滚动条"不灵敏"，这里直接接管。
 */
function bindOutlineTreeWheelScroll(el) {
  if (!el || el.dataset.wheelBound === "1") return;
  el.dataset.wheelBound = "1";
  el.addEventListener(
    "wheel",
    (event) => {
      const dx = Number(event.deltaX || 0);
      const dy = Number(event.deltaY || 0);
      // 横向意图：明显的 deltaX，或按住 Shift
      const wantHorizontal = Math.abs(dx) > Math.abs(dy) || event.shiftKey;
      if (!wantHorizontal) return;
      const delta = Math.abs(dx) > Math.abs(dy) ? dx : dy;
      if (!delta) return;
      const before = el.scrollLeft;
      el.scrollLeft = before + delta;
      if (el.scrollLeft !== before) {
        // 阻止虚拟列表把这个手势当成纵向滚动
        event.preventDefault();
      }
    },
    { passive: false }
  );
}

watch(
  () => [outlineTreeScrollRef.value, tree.value.length, props.activeId],
  () => {
    nextTick(() => bindOutlineTreeResize());
  },
  { immediate: true }
);

onMounted(() => {
  window.addEventListener("pagehide", flushMaterialsSlotSchemaPersist);
  window.addEventListener("beforeunload", flushMaterialsSlotSchemaPersist);
  nextTick(() => bindOutlineTreeResize());
});

onUnmounted(() => {
  if (outlineTreeResizeObs) {
    outlineTreeResizeObs.disconnect();
    outlineTreeResizeObs = null;
  }
  flushMaterialsSlotSchemaPersist();
  window.removeEventListener("pagehide", flushMaterialsSlotSchemaPersist);
  window.removeEventListener("beforeunload", flushMaterialsSlotSchemaPersist);
  stopPointer();
  if (configAutosaveTimer) {
    clearTimeout(configAutosaveTimer);
    configAutosaveTimer = 0;
  }
  if (tabSwitchTimer) {
    clearTimeout(tabSwitchTimer);
    tabSwitchTimer = 0;
  }
  if (outlineLoadTimer) {
    clearTimeout(outlineLoadTimer);
    outlineLoadTimer = 0;
  }
});
</script>

<style scoped>
.doc-win {
  position: fixed;
  z-index: 1400;
  display: flex;
  flex-direction: column;
  min-width: 480px;
  min-height: 420px;
  border: 1px solid #d5deee;
  border-radius: 14px;
  background: #fff;
  box-shadow: 0 18px 48px rgba(15, 23, 42, 0.16);
  overflow: hidden;
}

.doc-win.docked {
  position: relative;
  inset: auto;
  z-index: 1;
  width: 100%;
  height: 100%;
  min-width: 0;
  min-height: 0;
  border: 0;
  border-radius: 0;
  box-shadow: none;
}

.doc-win-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 10px;
  background: #f8fafc;
  border-bottom: 1px solid #e8eef6;
  cursor: move;
  user-select: none;
  flex: 0 0 auto;
}

.doc-win.docked .doc-win-bar {
  cursor: default;
}

.doc-win-bar-main {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  flex: 1;
}

.doc-win-bar-main strong {
  font-size: 13px;
  color: #1e293b;
  white-space: nowrap;
}

.doc-win-select {
  width: min(220px, 52vw);
}

.doc-win-rename {
  height: 24px;
  padding: 0 8px;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  background: #fff;
  color: #475569;
  font-size: 12px;
  cursor: pointer;
  white-space: nowrap;
  flex: 0 0 auto;
}

.doc-win-rename:hover:not(:disabled) {
  border-color: #bfdbfe;
  color: #1d4ed8;
  background: #eff6ff;
}

.doc-win-rename:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.doc-win-ops {
  display: flex;
  align-items: center;
  gap: 4px;
}

.doc-win-sync {
  height: 24px;
  padding: 0 8px;
  border: 1px solid #bfdbfe;
  border-radius: 7px;
  background: #eff6ff;
  color: #1d4ed8;
  font-size: 12px;
  cursor: pointer;
  white-space: nowrap;
}

.doc-win-sync:hover {
  background: #dbeafe;
}

.draft-html-pane {
  min-height: 220px;
}

.draft-html-pane :deep(.chapter-composer) {
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  overflow: visible;
}

.draft-html-pane :deep(.chapter-html-editor) {
  min-height: 200px;
  max-height: min(70vh, 720px);
  overflow: auto;
  padding: 10px 12px;
}

.draft-html-pane :deep(.chapter-html-editor img),
.draft-html-pane :deep(.chapter-html-editor figure) {
  max-width: 100%;
  height: auto;
}

.doc-win-icon {
  width: 24px;
  height: 24px;
  border: 1px solid #dbe3f0;
  border-radius: 7px;
  background: #fff;
  color: #475569;
  cursor: pointer;
  line-height: 1;
}

.doc-win-icon:hover {
  background: #eef2ff;
  color: #4e6ef2;
}

.doc-win-zoom {
  min-width: 40px;
  text-align: center;
  font-size: 11px;
  color: #64748b;
}

.doc-win-body {
  position: relative;
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  padding: 10px 12px 16px;
  overflow: hidden;
}

.doc-win-mask {
  position: absolute;
  inset: 0;
  z-index: 20;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(248, 250, 252, 0.78);
  backdrop-filter: blur(1px);
  cursor: wait;
  user-select: none;
}

.doc-win-mask-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  min-width: 180px;
  padding: 18px 22px;
  border: 1px solid #dbe4f3;
  border-radius: 12px;
  background: #fff;
  box-shadow: 0 10px 28px rgba(15, 23, 42, 0.1);
  color: #334155;
  text-align: center;
}

.doc-win-mask-card strong {
  font-size: 14px;
  color: #1e293b;
}

.doc-win-mask-card p {
  margin: 0;
  font-size: 12px;
  color: #64748b;
}

.doc-win-spinner {
  width: 22px;
  height: 22px;
  border: 2px solid #dbe4f3;
  border-top-color: #4e6ef2;
  border-radius: 50%;
  animation: doc-win-spin 0.7s linear infinite;
}

@keyframes doc-win-spin {
  to {
    transform: rotate(360deg);
  }
}

.doc-win-meta {
  margin-bottom: 6px;
  color: #64748b;
  font-size: 0.92em;
}

.doc-win-meta .ops-live {
  color: #2563eb;
  font-weight: 600;
}

.doc-win-project-pack {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin: 0 0 10px;
  padding: 8px 10px;
  border-radius: 8px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
}

.project-pack-label {
  flex: 0 0 auto;
  font-size: 0.88em;
  color: #475569;
  font-weight: 600;
}

.project-pack-select {
  flex: 1 1 220px;
  min-width: 180px;
}

.materials-pack-panel {
  flex-direction: column;
  align-items: stretch;
  gap: 6px;
  flex-wrap: nowrap;
}

.materials-pack-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.materials-pack-name {
  font-size: 0.9em;
  color: #0f172a;
}

.materials-pack-name.muted,
.materials-pack-empty.muted,
.materials-slot-meta .muted {
  color: #94a3b8;
}

.materials-slot-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 6px;
}

.materials-slot-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 8px;
  border-radius: 6px;
  background: #fff;
  border: 1px solid #e2e8f0;
}

.materials-slot-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  font-size: 0.88em;
}

.materials-slot-meta .slot-file {
  color: #2563eb;
}

.materials-slot-actions {
  display: flex;
  gap: 6px;
}

.slot-upload {
  cursor: pointer;
}

.slot-upload.disabled {
  opacity: 0.5;
  pointer-events: none;
}

.doc-win-ops-banner {
  margin: 0 0 10px;
  padding: 8px 12px;
  border-radius: 8px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  color: #1d4ed8;
  font-size: 0.92em;
  line-height: 1.4;
}

.doc-win-wizard-steps {
  list-style: none;
  display: flex;
  flex-wrap: wrap;
  gap: 6px 10px;
  margin: 0 0 10px;
  padding: 8px 10px;
  border-radius: 8px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
}

.doc-win-wizard-step {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  color: #94a3b8;
}

.doc-win-wizard-step .step-index {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 10px;
  background: #e2e8f0;
  color: #64748b;
}

.doc-win-wizard-step.done {
  color: #15803d;
}

.doc-win-wizard-step.done .step-index {
  background: #bbf7d0;
  color: #166534;
}

.doc-win-wizard-step.current {
  color: #1d4ed8;
  font-weight: 600;
}

.doc-win-wizard-step.current .step-index {
  background: #dbeafe;
  color: #1d4ed8;
}

.doc-win-wizard-step.clickable {
  cursor: pointer;
  border-radius: 6px;
  padding: 2px 4px;
}

.doc-win-wizard-step.clickable:hover {
  background: #ecfdf5;
  color: #047857;
}

.phase-actions {
  display: flex;
  flex-wrap: nowrap;
  align-items: center;
  gap: 6px;
  margin-bottom: 8px;
  overflow-x: auto;
  overflow-y: hidden;
  -webkit-overflow-scrolling: touch;
  scrollbar-width: thin;
  scrollbar-color: #cbd5e1 transparent;
}

.phase-actions::-webkit-scrollbar {
  height: 6px;
}

.phase-actions::-webkit-scrollbar-thumb {
  background: #cbd5e1;
  border-radius: 999px;
}

.phase-actions .cfg-save {
  flex: 0 0 auto;
  white-space: nowrap;
  font-size: 11px;
  font-weight: 600;
  padding: 6px 12px;
  line-height: 1.25;
  min-height: 28px;
  box-sizing: border-box;
}

.view-tabs {
  display: flex;
  gap: 0;
  margin-bottom: 10px;
  border-bottom: 1px solid #e8eef6;
}

.view-tab {
  border: 0;
  border-bottom: 2px solid transparent;
  margin-bottom: -1px;
  border-radius: 0;
  background: transparent;
  color: #64748b;
  font-size: 13px;
  font-weight: 500;
  padding: 8px 14px 9px;
  cursor: pointer;
}

.view-tab:hover:not(:disabled) {
  color: #334155;
}

.view-tab.active {
  color: #4338ca;
  font-weight: 650;
  border-bottom-color: #4e6ef2;
}

.view-tab:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.view-tab-count {
  margin-left: 4px;
  font-style: normal;
  font-weight: 650;
  font-size: 11px;
  color: #64748b;
}

.view-tab.active .view-tab-count {
  color: #4338ca;
}

.doc-win-elements {
  flex: 1;
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.doc-el-toolbar {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.doc-el-toolbar-actions {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
}

.doc-el-hint {
  margin: 0;
  color: #64748b;
  font-size: 12px;
  line-height: 1.5;
}

.doc-el-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.doc-el-row {
  display: flex;
  gap: 8px;
  align-items: stretch;
}

.doc-el-card {
  flex: 1;
  min-width: 0;
  text-align: left;
  border: 1px solid #e8eef6;
  background: #fff;
  border-radius: 10px;
  padding: 8px 12px;
  cursor: pointer;
  display: grid;
  grid-template-columns: auto 1fr auto;
  align-items: center;
  column-gap: 8px;
}

.doc-el-card:hover:not(:disabled) {
  border-color: #c7d2fe;
  background: #f8fafc;
}

.doc-el-kind {
  font-size: 11px;
  color: #4338ca;
  background: #eef2ff;
  border-radius: 6px;
  padding: 2px 6px;
  height: fit-content;
}

.doc-el-name {
  font-size: 13px;
  color: #0f172a;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.doc-el-lib {
  font-size: 11px;
  font-weight: 650;
  border-radius: 999px;
  padding: 2px 8px;
  white-space: nowrap;
}

.doc-el-lib.in {
  background: #ecfdf5;
  color: #047857;
}

.doc-el-lib.out {
  background: #fff7ed;
  color: #c2410c;
}

.doc-el-volatile {
  font-size: 11px;
  font-weight: 650;
  border-radius: 999px;
  padding: 2px 8px;
  white-space: nowrap;
  background: #f5f3ff;
  color: #6d28d9;
}

.doc-el-volatile.pending {
  background: #fffbeb;
  color: #b45309;
}

.doc-el-collect {
  flex-shrink: 0;
  align-self: center;
  height: 32px;
  padding: 0 12px;
  border: 1px solid #c7d2fe;
  border-radius: 8px;
  background: #eef2ff;
  color: #3730a3;
  font-size: 12px;
  cursor: pointer;
  white-space: nowrap;
}

.doc-el-collect:hover:not(:disabled) {
  background: #e0e7ff;
}

.doc-el-collect:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.doc-win-topology {
  flex: 1;
  min-height: 0;
  overflow: auto;
  border: 1px solid #eef2f7;
  border-radius: 10px;
  background: #fbfdff;
  padding: 6px;
}

.doc-win-topology :deep(.outline-shell) {
  min-height: 420px;
}

.doc-win-topology :deep(.canvas) {
  min-height: 360px;
}

.doc-win-preview {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
  border: 1px solid #eef2f7;
  border-radius: 10px;
  background: #fbfdff;
  padding: 10px 12px;
}

.preview-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-shrink: 0;
}

.preview-meta {
  color: #5b6b7c;
  font-size: 0.92em;
}

.preview-article {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 16px 18px 28px;
  border-radius: 8px;
  background: #fff;
  border: 1px solid #e8eef6;
  line-height: 1.7;
  color: #1f2a37;
}

.preview-article :deep(h1) {
  margin: 0 0 1em;
  font-size: 1.45em;
  font-weight: 700;
}

/* 文档标题：整篇标题 h1 居中，正文里的 h1（模型输出）不受影响 */
.preview-article :deep(header h1) {
  text-align: center;
  font-size: 1.6em;
  margin: 0.2em 0 1.2em;
}

.preview-article :deep(h2),
.preview-article :deep(h3),
.preview-article :deep(h4) {
  margin: 1.2em 0 0.55em;
  font-weight: 650;
}

.preview-article :deep(.rw-preview-body) {
  margin: 0 0 0.4em;
}

.preview-article :deep(.rw-preview-body p) {
  margin: 0.45em 0;
}

.preview-article :deep(figure),
.preview-article :deep(figure.rw-figure) {
  margin: 12px 0;
  text-align: center;
  max-width: 100%;
}

.preview-article :deep(img) {
  max-width: 100%;
  height: auto;
  display: inline-block;
  vertical-align: middle;
}

.preview-article :deep(.rw-img-placeholder) {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 96px;
  margin: 12px 0;
  border: 1px dashed #c6ccd6;
  border-radius: 6px;
  background: #f6f7f9;
  color: #9099a6;
  font-size: 13px;
  letter-spacing: 1px;
}

.preview-article :deep(table) {
  width: 100%;
  border-collapse: collapse;
  margin: 0.6em 0 1em;
  font-size: 0.95em;
}

.preview-article :deep(th),
.preview-article :deep(td) {
  border: 1px solid #cbd5e1;
  padding: 6px 8px;
  vertical-align: top;
  text-align: left;
}

.preview-article :deep(th) {
  background: #f1f5f9;
  font-weight: 650;
  /* 中文在窄列里会按单字折行，表头被压成竖排（「序号」两行）。
     nowrap 让表头的 min-content 等于整词宽度，列被撑到放得下整行；
     数据列仍可换行，行高由内容撑开。表格超宽时由 .preview-article 横向滚动。 */
  white-space: nowrap;
}

.preview-article :deep(.rw-preview-empty) {
  color: #8a97a8;
  font-style: italic;
}

/* 左侧目录默认更宽：深层缩进 + 长标题不必频繁横向拖动；
   同时保留 220px 下限，窗口很窄时仍可横向滚动。 */
.doc-win-split {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(240px, 46%) 1fr;
  gap: 10px;
}

.doc-win-tree,
.doc-win-detail {
  min-height: 0;
  overflow: auto;
  border: 1px solid #eef2f7;
  border-radius: 10px;
  background: #fbfdff;
}

.doc-win-tree {
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.doc-win-tree-scroll {
  flex: 1;
  min-height: 0;
  /* 唯一的横向滚动容器：内层不再各自滚动，避免「三层嵌套滚动、手感迟钝」 */
  overflow-x: auto;
  overflow-y: hidden;
  overscroll-behavior-x: contain;
  /* 滚动条常驻并加粗，方便直接拖拽；触控板/Shift+滚轮也走这一层 */
  scrollbar-width: thin;
  scrollbar-color: #b9c6da transparent;
}

.doc-win-tree-scroll::-webkit-scrollbar {
  height: 10px;
}

.doc-win-tree-scroll::-webkit-scrollbar-track {
  background: transparent;
}

.doc-win-tree-scroll::-webkit-scrollbar-thumb {
  background: #c7d2e2;
  border-radius: 6px;
  border: 2px solid transparent;
  background-clip: content-box;
}

.doc-win-tree-scroll::-webkit-scrollbar-thumb:hover {
  background: #9fb0c8;
  background-clip: content-box;
}

/* 虚拟列表内层是 absolute(left:0;right:0)，宽度被锁死为容器宽；
   改成按内容撑开，并让节点不换行，横向溢出交给外层滚动条。 */
.doc-outline-tree :deep(.ant-tree-list-holder-inner) {
  min-width: 100%;
  width: max-content;
  right: auto !important;
}

/* 内层不再自己横向滚动（否则外层滚动条拿不到内容，手感很飘） */
.doc-outline-tree :deep(.ant-tree-list-holder)>div {
  overflow-x: hidden !important;
  overflow-y: hidden !important;
}

.doc-outline-tree :deep(.ant-tree-treenode) {
  width: max-content;
  min-width: 100%;
}

.doc-win-detail {
  padding: 10px 12px;
}

.doc-outline-tree {
  padding: 2px 4px 8px;
  background: transparent;


}

.doc-outline-tree :deep(.ant-tree-draggable-icon) {
  cursor: grab;
  opacity: 0.55;
}

.doc-outline-tree :deep(.ant-tree-node-content-wrapper) {
  border-radius: 6px;
  /* 不要写 padding-left：el-tree 用 inline paddingLeft 做父子缩进 */
  padding-right: 4px;
  /* 允许标题超出并被外层横向滚动看到，不再被裁剪 */
  overflow: visible;
  min-width: 0;
  flex: 1;
}

.doc-outline-tree :deep(.ant-tree-node-selected),
.doc-outline-tree :deep(.ant-tree-node-content-wrapper.ant-tree-node-selected) {
  background: #eef2ff !important;
}

.doc-outline-tree :deep(.ant-tree-switcher) {
  color: #94a3b8;
  font-size: 12px;
  width: 14px;
  padding: 2px;
  margin-right: 0;
}

.doc-outline-tree :deep(.ant-tree-switcher-noop) {
  width: 14px;
  padding: 2px;
}

.doc-outline-tree :deep(.ant-checkbox-wrapper) {
  height: 16px;
  margin-right: 4px;
}

.doc-outline-tree :deep(.ant-checkbox-inner) {
  width: 14px;
  height: 14px;
}

.tree-drag-hint {
  margin: 0;
  padding: 4px 8px 0;
  font-size: 11px;
  color: #64748b;
  line-height: 1.35;
}

.tree-filter {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 6px 8px 4px;
  border-bottom: 1px solid #eef2f7;
}

.tree-filter-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 11px;
  color: #64748b;
}

.tree-filter-clear {
  border: none;
  background: transparent;
  color: #4f46e5;
  cursor: pointer;
  font-size: 11px;
  padding: 0 2px;
}

.tree-filter-clear:hover {
  text-decoration: underline;
}

.tree-bulk {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
  padding: 6px 8px 8px;
  border-bottom: 1px solid #e2e8f0;
  background: #fbfdff;
  z-index: 2;
}

.tree-bulk-all {
  height: auto;
  margin-right: 0;
  font-size: 0.85em;
  color: #64748b;
  user-select: none;
}

.tree-bulk-all :deep(.ant-checkbox + span) {
  font-size: 0.85em;
  color: #64748b;
  padding-left: 6px;
}

.tree-bulk-count {
  font-size: 0.85em;
  color: #64748b;
}

.tree-bulk-actions {
  display: inline-flex;
  gap: 6px;
  margin-left: auto;
}

.tree-bulk-actions .cfg-save {
  padding: 2px 10px;
  font-size: 0.85em;
  min-height: 28px;
}

.tree-node-row {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  flex: 1;
  /* 内容可超出侧栏，由外层横向滚动，不再裁掉深层章节标题 */
  overflow: visible;
  color: #334155;
  font-size: 12px;
  line-height: 1.3;
}

.tree-node-row.run .label {
  color: #1d4ed8;
}

.tree-node-row .label {
  min-width: 0;
  flex: 1;
  /* 横向可滚后不再强行省略，否则深层缩进时标题总显示成「…」 */
  overflow: visible;
  text-overflow: clip;
  white-space: nowrap;
}

.outline-ph-tag {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 1.1em;
  height: 1.1em;
  margin-right: 4px;
  padding: 0 3px;
  font-size: 10px;
  font-style: normal;
  font-weight: 600;
  line-height: 1;
  color: #7a5b00;
  background: #fff4d6;
  border: 1px solid #e8c97a;
  border-radius: 4px;
  cursor: help;
  flex-shrink: 0;
}

.outline-mx-gen-tag {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 1.1em;
  height: 1.1em;
  margin-right: 4px;
  padding: 0 3px;
  font-size: 10px;
  font-style: normal;
  font-weight: 600;  line-height: 1;
  color: #5b3d8f;
  background: #f1e8ff;
  border: 1px solid #c4b0e8;
  border-radius: 4px;
  cursor: help;
  flex-shrink: 0;
}

.slot-warn {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 14px;
  height: 14px;
  border-radius: 50%;
  background: #fef3c7;
  color: #b45309;
  border: 1px solid #f59e0b;
  font-style: normal;
  font-size: 11px;
  font-weight: 700;
  line-height: 1;
  cursor: help;
}

.detail-head-main {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
  min-width: 0;
  flex: 1;
}

.detail-head-main strong {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}

.detail-head .slot-warn {
  margin: 0;
}

.cfg-grid.is-ops-locked {
  opacity: 0.72;
}

.tone {
  font-style: normal;
  font-size: 0.85em;
  color: #64748b;
  flex-shrink: 0;
}

.tone.ok {
  color: #047857;
}

.tone.study {
  color: #b45309;
}

.tone.confirm {
  color: #6d28d9;
}

.tone.ready {
  color: #0369a1;
}

.tone.warn {
  color: #c2410c;
}

.tone.run {
  color: #2563eb;
}

.tone.muted {
  color: #94a3b8;
}

.detail-sticky {
  position: sticky;
  top: 0;
  z-index: 6;
  margin: -10px -12px 10px;
  padding: 10px 12px 0;
  background: #fbfdff;
  border-bottom: 1px solid #e8eef6;
  box-shadow: 0 6px 12px -8px rgba(15, 23, 42, 0.18);
}

.detail-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}

.detail-head strong {
  color: #0f172a;
}

.detail-tabs {
  display: flex;
  gap: 0;
  margin: 0 0 10px;
  border-bottom: 1px solid #e8eef6;
}

.detail-tab {
  border: 0;
  border-bottom: 2px solid transparent;
  margin-bottom: -1px;
  border-radius: 0;
  background: transparent;
  color: #64748b;
  font-size: 13px;
  font-weight: 500;
  padding: 7px 14px 8px;
  cursor: pointer;
}

.detail-tab:hover {
  color: #334155;
}

.detail-tab.active {
  color: #4338ca;
  font-weight: 650;
  border-bottom-color: #4e6ef2;
  background: transparent;
}

.cfg-pane,
.process-pane {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.cfg-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px 10px;
}

/* .cfg-field：不能用 <label> 包住「生成」按钮 + 标签选择器 —— 点标签的删除叉会触发
   label 的默认行为，把点击转发给第一个可标注控件（按钮），等于一边删一边重新生成 */
.cfg-grid label,
.cfg-grid .cfg-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: #475569;
}

.cfg-grid .span-2 {
  grid-column: 1 / -1;
}

/* el-checkbox 根节点也是 label，勿继承上面的 column，否则圆点与文字会换行 */
.cfg-grid .cfg-switch.ant-checkbox-wrapper,
.cfg-grid label.cfg-switch {
  flex-direction: row;
  align-items: center;
  gap: 8px;
  height: auto;
  margin-right: 0;
  white-space: nowrap;
}

.cfg-switch :deep(.ant-checkbox) {
  flex-shrink: 0;
}

.cfg-switch :deep(.ant-checkbox + span) {
  font-size: inherit;
  color: inherit;
  line-height: 1.4;
  white-space: nowrap;
  padding-left: 8px;
}

.cfg-input {
  width: 100%;
  border: 1px solid #dbe3f0;
  border-radius: 8px;
  padding: 6px 8px;
  font: inherit;
  color: #0f172a;
  background: #fff;
  resize: vertical;
}

.cfg-hint code {
  font-size: 11px;
  padding: 0 4px;
  border-radius: 4px;
  background: #f1f5f9;
  color: #0f172a;
}

.cfg-ref-rich {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 12px;
  font-weight: 650;
  color: #475569;
}

/* 章节写作要求：与参考原文同构（一个富文本框，不再拆说明/要点两栏） */
.cfg-spec-rich {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 12px;
  font-weight: 650;
  color: #475569;
}

.cfg-spec-rich :deep(.chapter-composer) {
  font-weight: 400;
}

.cfg-spec-editor {
  width: 100%;
}

.cfg-ref-rich :deep(.chapter-composer) {
  font-weight: 400;
}

.cfg-ref-editor {
  width: 100%;
}

.cfg-parent-select {
  width: 100%;
}

.cfg-save {
  border: 0;
  border-radius: 999px;
  background: #4e6ef2;
  color: #fff;
  font-size: 12px;
  font-weight: 650;
  padding: 7px 14px;
  cursor: pointer;
}

.cfg-save:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.cfg-save.ghost {
  background: #fff;
  color: #4338ca;
  border: 1px solid #c7d2fe;
}

.cfg-save.danger {
  background: #b91c1c;
  border-color: #b91c1c;
  color: #fff;
}

.cfg-save.ghost.danger {
  background: #fff;
  color: #b91c1c;
  border-color: #fecaca;
}

.cfg-save.compact {
  font-size: 11px;
  font-weight: 600;
  padding: 4px 10px;
}

.write-score-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 12px;
  border-radius: 999px;
  background: #ecfdf5;
  color: #047857;
  border: 1px solid #a7f3d0;
  font-size: 13px;
  font-weight: 750;
  line-height: 1.3;
}

.write-score-chip.bad {
  background: #fff7ed;
  color: #c2410c;
  border-color: #fed7aa;
}

.write-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin: 0;
  padding: 0 0 10px;
}

.draft-area {
  min-height: 180px;
  font-size: 13px;
  line-height: 1.55;
}

.cfg-meta-banner {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  margin-bottom: 10px;
  border-radius: 8px;
  background: #f0f4ff;
  border: 1px solid #dbeafe;
}

.cfg-meta-line {
  font-size: 12px;
  line-height: 1.45;
  color: #334155;
}

.cfg-hint {
  font-size: 12px;
  color: #047857;
}

.cfg-point-items {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.cfg-point-items-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.cfg-point-items-head>span {
  font-size: 12px;
  font-weight: 650;
  color: #334155;
}

.cfg-point-table-wrap {
  overflow-x: auto;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  background: #fff;
}

.cfg-point-table {
  width: 100%;
  min-width: 640px;
  table-layout: fixed;
  border-collapse: collapse;
  font-size: 11px;
}

.cfg-point-table th,
.cfg-point-table td {
  padding: 4px 6px;
  border-bottom: 1px solid #eef2f7;
  vertical-align: middle;
  text-align: left;
}

.cfg-point-table th {
  background: #f8fafc;
  color: #64748b;
  font-weight: 600;
  white-space: nowrap;
}

.cfg-point-table tbody tr:last-child td {
  border-bottom: 0;
}

.cfg-point-table .col-idx {
  width: 28px;
  color: #94a3b8;
  text-align: center;
  font-size: 10px;
}

.cfg-point-table .col-text {
  width: auto;
  min-width: 96px;
}

.cfg-point-table .col-slot {
  width: 72px;
  min-width: 64px;
}

.cfg-point-table .col-el {
  width: 132px;
  min-width: 132px;
  position: sticky;
  right: 160px;
  z-index: 2;
  background: #fff;
  box-shadow: -4px 0 6px -4px rgba(15, 23, 42, 0.12);
}

.cfg-point-table th.col-el {
  background: #f8fafc;
  z-index: 3;
}

.cfg-point-table .col-op {
  width: 88px;
  min-width: 88px;
  text-align: right;
  white-space: nowrap;
  position: sticky;
  right: 0;
  z-index: 2;
  background: #fff;
}

.cfg-point-table th.col-op {
  background: #f8fafc;
  z-index: 3;
}

.cfg-point-text,
.cfg-point-slot {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  line-height: 1.35;
  color: #334155;
  word-break: break-word;
}

.cfg-point-table .col-text .cfg-point-el-btn,
.cfg-point-table .col-text .cfg-point-link-el {
  margin-top: 4px;
}

.cfg-point-slot {
  color: #64748b;
}

.cfg-point-link-el {
  border: 1px solid #c7d2fe;
  border-radius: 999px;
  background: #fff;
  color: #4338ca;
  font-size: 10px;
  font-weight: 600;
  padding: 2px 8px;
  cursor: pointer;
  white-space: nowrap;
}

.cfg-point-link-el:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.cfg-point-el-btn {
  display: inline-flex;
  align-items: center;
  max-width: 100%;
  border: 0;
  border-radius: 999px;
  background: #eef2ff;
  color: #3730a3;
  font-size: 10px;
  font-weight: 600;
  padding: 2px 8px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  cursor: pointer;
  text-align: left;
}

.cfg-point-edit {
  border: 0;
  background: transparent;
  color: #4338ca;
  font-size: 10px;
  cursor: pointer;
  padding: 0 2px;
  margin-right: 4px;
}

.cfg-point-edit:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.cfg-point-cell {
  width: 100%;
  min-height: 32px;
  padding: 6px 8px;
  font-size: 12px;
  resize: none;
}

.cfg-point-el {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: #4338ca;
}

.cfg-point-badge {
  display: inline-block;
  padding: 1px 6px;
  border-radius: 999px;
  font-size: 10px;
  font-weight: 600;
}

.cfg-point-badge.warn {
  background: #fff7ed;
  color: #c2410c;
}

.cfg-point-table .muted {
  color: #94a3b8;
}

.cfg-point-del {
  border: 0;
  background: transparent;
  color: #b91c1c;
  font-size: 10px;
  cursor: pointer;
  padding: 0 2px;
}

.cfg-point-del:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.point-item-el-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.point-item-el-name {
  max-width: 240px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: #4338ca;
  font-weight: 600;
}

.cfg-elements {
  margin-top: 2px;
  padding: 10px 12px;
  border: 1px solid #e8eef6;
  border-radius: 10px;
  background: #f8fafc;
}

.cfg-elements-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
  font-size: 12px;
  font-weight: 650;
  color: #475569;
}

.cfg-field-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
}

.cfg-el-manage {
  border: 1px solid #cbd5e1;
  background: #fff;
  color: #334155;
  border-radius: 999px;
  padding: 2px 10px;
  font-size: 12px;
  cursor: pointer;
}

/* 章节写作要求右侧的操作按钮：润色 / 撤销，靠右成组排列 */
.cfg-field-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.cfg-el-manage:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.cfg-chapter-elements {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.cfg-scope-badge {
  display: inline-flex;
  align-items: center;
  margin-left: 6px;
  padding: 0 6px;
  border-radius: 999px;
  font-style: normal;
  font-size: 11px;
  font-weight: 700;
  line-height: 1.5;
  vertical-align: middle;
}

.cfg-scope-badge.chapter {
  background: #ecfdf5;
  color: #047857;
  border: 1px solid #a7f3d0;
}

.cfg-scope-badge.point {
  background: #eef2ff;
  color: #4338ca;
  border: 1px solid #c7d2fe;
}

.cfg-element-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.cfg-el-tag {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  border: 1px solid #a7f3d0;
  background: #ecfdf5;
  color: #065f46;
  border-radius: 999px;
  padding: 4px 10px;
  font-size: 12px;
  line-height: 1.3;
  cursor: pointer;
  text-align: left;
}

.cfg-el-tag.chapter:hover:not(:disabled) {
  border-color: #34d399;
  background: #d1fae5;
}

.cfg-el-tag:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.cfg-el-tag .scope {
  flex: none;
  padding: 0 5px;
  border-radius: 999px;
  background: #047857;
  color: #fff;
  font-size: 10px;
  font-weight: 700;
}

.cfg-el-tag .kind {
  flex: none;
  padding: 0 6px;
  border-radius: 999px;
  background: #fff;
  color: #047857;
  font-size: 11px;
}

.cfg-el-tag .name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 检索词只读展示：面板最多 3 个，其余折叠 +N，点击进弹窗编辑 */
.cfg-keyword-box {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  min-height: 32px;
  padding: 4px 8px;
  border: 1px solid #d9d9d9;
  border-radius: 6px;
  background: #fff;
  cursor: pointer;
}

.cfg-keyword-box:hover:not(.is-disabled) {
  border-color: #4096ff;
}

.cfg-keyword-box.is-empty {
  color: #bfbfbf;
  font-size: 12px;
}

.cfg-keyword-box.is-disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.cfg-keyword-tag {
  max-width: 100%;
  padding: 0 8px;
  border-radius: 4px;
  background: #f1f5f9;
  color: #334155;
  font-size: 12px;
  line-height: 22px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cfg-keyword-tag.more {
  flex: none;
  background: #e2e8f0;
  color: #475569;
}

.cfg-el-empty {
  margin: 0;
  font-size: 12px;
  color: #94a3b8;
  line-height: 1.45;
}

.cfg-point-el-btn .cfg-scope-badge {
  margin-left: 0;
  margin-right: 4px;
}

.detail-note,
.detail-block {
  margin: 0 0 10px;
  font-size: 0.95em;
  color: #334155;
}

.detail-title {
  margin-bottom: 4px;
  font-weight: 650;
  color: #475569;
}

.detail-steps,
.detail-block ul {
  margin: 0;
  padding-left: 18px;
}

.detail-steps li,
.detail-block li {
  margin: 4px 0;
}

.detail-steps em {
  margin-left: 6px;
  color: #64748b;
  font-style: normal;
}

.doc-ev-excerpt {
  margin-top: 4px;
  color: #64748b;
  font-size: 12px;
  line-height: 1.45;
  white-space: pre-wrap;
  word-break: break-word;
}

.progress-pane .progress-card-panel {
  margin-top: 0;
}

.write-collect-panel {
  margin: 0 0 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.write-collect-block {
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #f8fafc;
  padding: 10px 12px;
}

.write-collect-head {
  font-size: 12px;
  font-weight: 650;
  color: #475569;
  margin-bottom: 8px;
}

.write-collect-steps {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.write-collect-steps li strong {
  font-size: 13px;
  color: #0f172a;
}

.write-collect-steps li .st {
  margin-left: 8px;
  font-size: 12px;
  color: #64748b;
}

.write-collect-steps li.running .st,
.write-collect-steps li.searching .st {
  color: #2563eb;
}

.write-collect-steps li.done .st {
  color: #059669;
}

.write-collect-notes {
  margin: 6px 0 0;
  padding-left: 18px;
  color: #334155;
  font-size: 12px;
  line-height: 1.45;
}

.write-collect-note {
  margin: 6px 0 0;
  font-size: 12px;
  color: #475569;
  line-height: 1.45;
}

.write-collect-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.write-collect-count {
  margin-left: auto;
  font-size: 11px;
  font-weight: 600;
  color: #64748b;
}

.write-collect-evidence {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.write-collect-evidence li {
  padding: 8px 10px;
  border-radius: 8px;
  border: 1px solid #e2e8f0;
  background: #fff;
}

.write-collect-evidence li.miss {
  border-color: #fed7aa;
  background: #fffbeb;
}

.write-collect-evidence .ev-title {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.write-collect-evidence .ev-name {
  font-size: 13px;
  font-weight: 600;
  color: #0f172a;
}

.write-collect-evidence .ev-kind {
  font-size: 11px;
  color: #64748b;
  background: #e2e8f0;
  border-radius: 999px;
  padding: 1px 8px;
}

.write-collect-evidence .ev-status {
  margin-left: auto;
  padding: 0 6px;
  border-radius: 999px;
  font-size: 10px;
  font-weight: 700;
}

.write-collect-evidence .ev-status.ok {
  background: #ecfdf5;
  color: #047857;
}

.write-collect-evidence .ev-status.miss {
  background: #fff7ed;
  color: #c2410c;
}

.write-collect-evidence .ev-query {
  margin: 4px 0 0;
  font-size: 12px;
  color: #475569;
}

.write-collect-evidence .ev-query.miss {
  color: #c2410c;
}

.write-collect-evidence .ev-empty {
  margin: 6px 0 0;
  font-size: 12px;
  color: #94a3b8;
}

.write-collect-evidence .ev-excerpt {
  margin: 6px 0 0;
  padding: 8px 10px;
  border-radius: 6px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  font-size: 12px;
  line-height: 1.45;
  color: #334155;
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 160px;
  overflow: auto;
  font-family: inherit;
}

.doc-win-empty {
  margin: 16px 8px;
  color: #64748b;
  line-height: 1.55;
}

.doc-win-empty.sm {
  margin: 12px;
  font-size: 0.95em;
}

.doc-win-resize {
  position: absolute;
  right: 2px;
  bottom: 2px;
  width: 16px;
  height: 16px;
  cursor: nwse-resize;
  background:
    linear-gradient(135deg, transparent 50%, #94a3b8 50%) no-repeat,
    linear-gradient(135deg, transparent 60%, #cbd5e1 60%) no-repeat;
  background-position: 4px 4px, 1px 1px;
  background-size: 10px 10px, 10px 10px;
}

.restudy-hero {
  margin-bottom: 14px;
}

.restudy-hero strong {
  display: block;
  font-size: 15px;
  color: #0f172a;
}

.restudy-hero p {
  margin: 6px 0 0;
  font-size: 13px;
  color: #64748b;
  line-height: 1.5;
}

.restudy-strategy {
  margin-top: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  background: #f1f5f9;
  color: #334155;
  font-size: 13px;
}

.restudy-strategy b {
  font-weight: 650;
  color: #1e3a8a;
}

.restudy-modes {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  margin-bottom: 12px;
}

.restudy-mode {
  display: flex;
  flex-direction: column;
  gap: 4px;
  text-align: left;
  padding: 12px 14px;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  background: #f8fafc;
  cursor: pointer;
}

.restudy-mode.active {
  border-color: #4e6ef2;
  background: #eef2ff;
  box-shadow: 0 0 0 3px rgba(78, 110, 242, 0.12);
}

.restudy-mode-title {
  font-size: 14px;
  font-weight: 650;
  color: #0f172a;
}

.restudy-mode-desc {
  font-size: 12px;
  color: #64748b;
  line-height: 1.45;
}

.restudy-rich-editor {
  width: 100%;
}

.sync-blueprint-tools {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
}

.sync-blueprint-list {
  max-height: 360px;
  overflow-y: auto;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 6px 8px;
}

.sync-blueprint-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 5px 4px;
  border-radius: 6px;
  cursor: pointer;
}

.sync-blueprint-row:hover {
  background: #f1f5ff;
}

.sync-blueprint-seq {
  min-width: 44px;
  color: #64748b;
  font-variant-numeric: tabular-nums;
}

.sync-blueprint-title {
  color: #0f172a;
}
</style>
