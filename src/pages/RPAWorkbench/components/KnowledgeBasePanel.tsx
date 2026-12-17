// src/pages/RPAWorkbench/components/KnowledgeBasePanel.tsx
import { useEffect, useState } from 'react';
import {
  Search,
  RefreshCw,
  Plus,
  Upload,
  Sparkles,
  History,
  CheckCircle2,
  Trash2,
  X,
  ArrowUpRight,
  ShieldCheck,
  AlertTriangle,
  BookOpen,
  Cpu,
  FileCode2,
} from 'lucide-react';
import { useRpaStore } from '../../../store/useRpaStore';
import { rpaApi } from '../../../utils/rpaApi';
import type {
  RpaKbAsset,
  RpaKbLayer,
  RpaKbStatus,
  RpaKbVersion,
  RpaLegacyCandidate,
  RpaParsedComponentSpec,
  RpaRefChunkHit,
} from '../../../types/rpa';

const LAYER_META: Record<RpaKbLayer, { label: string; badgeCls: string }> = {
  L1: { label: 'L1 模块', badgeCls: 'bg-blue-500/15 text-blue-400 border-blue-500/35' },
  L2: { label: 'L2 模式', badgeCls: 'bg-purple-500/15 text-purple-400 border-purple-500/35' },
  L3: { label: 'L3 元素', badgeCls: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/35' },
  L4: { label: 'L4 排错', badgeCls: 'bg-amber-500/15 text-amber-400 border-amber-500/35' },
  L5: { label: 'L5 组件', badgeCls: 'bg-cyan-500/15 text-cyan-300 border-cyan-500/35' },
};

export default function KnowledgeBasePanel() {
  const {
    detail,
    kbAssets,
    isLoadingKb,
    fetchKbAssets,
    applyKbAssetToProject,
    refDocs,
    isLoadingRefDocs,
    loadRefDocs,
    importRefDoc,
    deleteRefDoc,
    showToast,
  } = useRpaStore();

  const [activeTab, setActiveTab] = useState<'assets' | 'ref_docs'>('assets');
  const [layerFilter, setLayerFilter] = useState<RpaKbLayer | ''>('');
  const [statusFilter, setStatusFilter] = useState<RpaKbStatus | ''>('');
  const [queryText, setQueryText] = useState('');

  // 官方参考手册 & ubpa SDK 检索/上传状态 (M5)
  const [refQuery, setRefQuery] = useState('');
  const [refDocTypeFilter, setRefDocTypeFilter] = useState('');
  const [refHits, setRefHits] = useState<RpaRefChunkHit[]>([]);
  const [isSearchingRef, setIsSearchingRef] = useState(false);
  const [refVersionInput, setRefVersionInput] = useState('2026.1');
  const [refSourceKeyInput, setRefSourceKeyInput] = useState('');
  const [isUploadingRef, setIsUploadingRef] = useState(false);

  // 新建知识库资产弹窗
  const [createOpen, setCreateOpen] = useState(false);
  const [newLayer, setNewLayer] = useState<RpaKbLayer>('L4');
  const [newName, setNewName] = useState('');
  const [newSummary, setNewSummary] = useState('');
  const [newTagsText, setNewTagsText] = useState('');
  const [newPattern, setNewPattern] = useState('');
  const [newRootCause, setNewRootCause] = useState('');
  const [newFixSolution, setNewFixSolution] = useState('');
  const [newModuleFilename, setNewModuleFilename] = useState('modules/reusable_task.py');
  const [newModuleCode, setNewModuleCode] = useState('');
  const [newJsonContent, setNewJsonContent] = useState('{}');
  const [newCompName, setNewCompName] = useState('');
  const [newCompIrType, setNewCompIrType] = useState('');
  const [newCompSubtype, setNewCompSubtype] = useState('');
  const [newCompReturnSpec, setNewCompReturnSpec] = useState('');
  const [newCompBindingGuide, setNewCompBindingGuide] = useState('');
  const [newCompScenarios, setNewCompScenarios] = useState('');
  const [newCompCaveats, setNewCompCaveats] = useState('');
  const [newConfirmVerified, setNewConfirmVerified] = useState(true);
  const [isSavingNew, setIsSavingNew] = useState(false);

  // 一键学习艺赛旗组件（L5 规格卡）弹窗
  const [learnCompOpen, setLearnCompOpen] = useState(false);
  const [compFlowJson, setCompFlowJson] = useState('');
  const [isParsingComp, setIsParsingComp] = useState(false);
  const [parsedComps, setParsedComps] = useState<RpaParsedComponentSpec[]>([]);
  const [selectedCompIdx, setSelectedCompIdx] = useState(0);
  const [compCardName, setCompCardName] = useState('');
  const [compTagsText, setCompTagsText] = useState('');
  const [compReturnSpec, setCompReturnSpec] = useState('');
  const [compBindingGuide, setCompBindingGuide] = useState('');
  const [compUsageScenarios, setCompUsageScenarios] = useState('');
  const [compCaveats, setCompCaveats] = useState('');
  const [compConfirmVerified, setCompConfirmVerified] = useState(true);
  const [isSavingComp, setIsSavingComp] = useState(false);

  // 旧项目批量导入学习弹窗
  const [importOpen, setImportOpen] = useState(false);
  const [importFlowText, setImportFlowText] = useState('');
  const [importModName, setImportModName] = useState('modules/legacy_helper.py');
  const [importModCode, setImportModCode] = useState('');
  const [importTags, setImportTags] = useState('旧项目沉淀');
  const [importCandidates, setImportCandidates] = useState<RpaLegacyCandidate[] | null>(null);
  const [isImporting, setIsImporting] = useState(false);

  // 详情 / 版本链 / Diff 弹窗
  const [inspectAsset, setInspectAsset] = useState<RpaKbAsset | null>(null);
  const [inspectVersions, setInspectVersions] = useState<RpaKbVersion[]>([]);
  const [fromVer, setFromVer] = useState('');
  const [toVer, setToVer] = useState('');
  const [diffText, setDiffText] = useState('');
  const [isLoadingDetail, setIsLoadingDetail] = useState(false);

  useEffect(() => {
    void fetchKbAssets({ layer: layerFilter, status: statusFilter, q: queryText });
  }, [layerFilter, statusFilter, queryText, fetchKbAssets]);

  useEffect(() => {
    if (activeTab === 'ref_docs') {
      void loadRefDocs();
    }
  }, [activeTab, loadRefDocs]);

  const handleSearchRefDocs = async () => {
    if (!refQuery.trim()) {
      setRefHits([]);
      return;
    }
    setIsSearchingRef(true);
    try {
      const res = await rpaApi.searchRefDocs(refQuery.trim(), refDocTypeFilter, 10);
      setRefHits(res.hits || []);
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '检索官方参考库失败');
    } finally {
      setIsSearchingRef(false);
    }
  };

  const handleUploadRefFile = async (file: File | null) => {
    if (!file) return;
    setIsUploadingRef(true);
    try {
      const lower = file.name.toLowerCase();
      if (lower.endsWith('.docx')) {
        const b64 = await new Promise<string>((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => {
            const raw = String(reader.result || '');
            resolve(raw.includes(',') ? raw.split(',')[1] : raw);
          };
          reader.onerror = () => reject(new Error('读取 .docx 文件失败'));
          reader.readAsDataURL(file);
        });
        await importRefDoc({
          source_key: refSourceKeyInput.trim() || undefined,
          title: file.name.replace(/\.docx$/i, ''),
          doc_type: 'docx_manual',
          version: refVersionInput.trim() || '1.0',
          filename: file.name,
          content_base64: b64,
        });
      } else {
        const txt = await file.text();
        await importRefDoc({
          source_key: refSourceKeyInput.trim() || undefined,
          title: file.name.replace(/\.(json|md|txt)$/i, ''),
          doc_type: lower.endsWith('.json') ? 'ubpa_sdk' : 'markdown',
          version: refVersionInput.trim() || '1.0',
          filename: file.name,
          content_text: txt,
        });
      }
    } finally {
      setIsUploadingRef(false);
    }
  };

  useEffect(() => {
    return useRpaStore.subscribe((state, prevState) => {
      if (state.kbLearnModalToken > prevState.kbLearnModalToken) {
        setLearnCompOpen(true);
      }
    });
  }, []);

  const handleOpenInspect = async (asset: RpaKbAsset) => {
    setInspectAsset(asset);
    setInspectVersions([]);
    setDiffText('');
    setIsLoadingDetail(true);
    try {
      const res = await rpaApi.getKbAssetDetail(asset.id);
      setInspectAsset(res.asset);
      setInspectVersions(res.versions || []);
      if (res.versions.length >= 2) {
        setToVer(res.versions[0].version);
        setFromVer(res.versions[1].version);
      } else if (res.versions.length === 1) {
        setToVer(res.versions[0].version);
        setFromVer(res.versions[0].version);
      }
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '加载版本历史失败');
    } finally {
      setIsLoadingDetail(false);
    }
  };

  const handleRunDiff = async () => {
    if (!inspectAsset || !fromVer || !toVer) return;
    try {
      const res = await rpaApi.diffKbVersions(inspectAsset.id, fromVer, toVer);
      setDiffText(res.diff);
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '对比版本差异失败');
    }
  };

  const handleVerifyAsset = async (asset: RpaKbAsset) => {
    try {
      const nextStatus: RpaKbStatus = asset.status === 'verified' ? 'draft' : 'verified';
      const res = await rpaApi.updateKbAsset(asset.id, {
        force_status: nextStatus,
        user_confirmed: nextStatus === 'verified',
        changelog: nextStatus === 'verified' ? '人工审核通过' : '退回草稿',
      });
      setInspectAsset(res.asset);
      setInspectVersions(res.versions || []);
      await fetchKbAssets({ layer: layerFilter, status: statusFilter, q: queryText });
      showToast('ok', nextStatus === 'verified' ? '已审核通过并启用 RAG 注入' : '已设为草稿状态');
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '状态切换失败');
    }
  };

  const handleDeleteAsset = async (asset: RpaKbAsset) => {
    if (!window.confirm(`确认删除知识库资产「${asset.name}」？`)) return;
    try {
      await rpaApi.deleteKbAsset(asset.id);
      if (inspectAsset?.id === asset.id) setInspectAsset(null);
      await fetchKbAssets({ layer: layerFilter, status: statusFilter, q: queryText });
      showToast('ok', '知识库资产已删除');
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '删除失败');
    }
  };

  const handleCreateAsset = async () => {
    if (!newName.trim()) {
      showToast('err', '请输入资产名称');
      return;
    }
    let contentObj: Record<string, unknown>;
    if (newLayer === 'L4') {
      contentObj = {
        error_pattern: newPattern.trim(),
        root_cause: newRootCause.trim(),
        fix_solution: newFixSolution.trim(),
      };
    } else if (newLayer === 'L1') {
      contentObj = {
        filename: newModuleFilename.trim(),
        code: newModuleCode,
      };
    } else if (newLayer === 'L5') {
      contentObj = {
        component_name: newCompName.trim() || newName.trim(),
        ir_type: newCompIrType.trim(),
        node_subtype: newCompSubtype.trim(),
        return_spec: newCompReturnSpec.trim(),
        binding_guide: newCompBindingGuide.trim(),
        usage_scenarios: newCompScenarios.trim(),
        caveats: newCompCaveats.trim(),
      };
    } else {
      try {
        contentObj = JSON.parse(newJsonContent || '{}') as Record<string, unknown>;
      } catch {
        showToast('err', '内容 JSON 格式不合法');
        return;
      }
    }

    setIsSavingNew(true);
    try {
      const tags = newTagsText
        .split(/[,，\s]+/)
        .map((t) => t.trim())
        .filter(Boolean);
      const res = await rpaApi.createKbAsset({
        layer: newLayer,
        name: newName.trim(),
        summary: newSummary.trim(),
        tags,
        content: contentObj,
        user_confirmed: newConfirmVerified,
        changelog: '工作台手工录入',
      });
      setCreateOpen(false);
      setNewName('');
      setNewSummary('');
      setNewPattern('');
      setNewRootCause('');
      setNewFixSolution('');
      setNewModuleCode('');
      setNewCompName('');
      setNewCompIrType('');
      setNewCompSubtype('');
      setNewCompReturnSpec('');
      setNewCompBindingGuide('');
      setNewCompScenarios('');
      setNewCompCaveats('');
      await fetchKbAssets({ layer: layerFilter, status: statusFilter, q: queryText });
      if (res.asset.status === 'verified') {
        showToast(
          'ok',
          `已入库为 verified（自动泛化替换 ${res.sanitized_replacements.length} 处）`
        );
      } else {
        showToast(
          'ok',
          `已保存为草稿：${res.quality_gate.issues.join('；') || '待审核确认'}`
        );
      }
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '入库失败');
    } finally {
      setIsSavingNew(false);
    }
  };

  const handleUploadLegacyFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    const jsonBlocks: string[] = [];
    const pyParts: string[] = [];
    for (const file of Array.from(files)) {
      const text = await file.text();
      if (file.name.endsWith('.py')) {
        setImportModName(`modules/${file.name}`);
        pyParts.push(text);
      } else {
        jsonBlocks.push(text);
      }
    }
    if (jsonBlocks.length > 0) setImportFlowText(jsonBlocks[0]);
    if (pyParts.length > 0) setImportModCode(pyParts[0]);
  };

  const handlePreviewOrImportLegacy = async (dryRun: boolean) => {
    const flowCopies: Array<Record<string, unknown>> = [];
    const pythonModules: Array<{ filename: string; code: string }> = [];

    if (importFlowText.trim()) {
      try {
        const parsed = JSON.parse(importFlowText.trim()) as Record<string, unknown>;
        flowCopies.push({ name: '导入历史子流程', flow_copy: parsed });
      } catch {
        showToast('err', 'flow_copy JSON 格式解析失败');
        return;
      }
    }
    if (importModCode.trim()) {
      pythonModules.push({
        filename: importModName.trim() || 'modules/legacy_helper.py',
        code: importModCode,
      });
    }
    if (flowCopies.length === 0 && pythonModules.length === 0) {
      showToast('err', '请至少粘贴一份旧项目 flow_copy JSON 或 Python 模块源码');
      return;
    }

    setIsImporting(true);
    try {
      const tags = importTags
        .split(/[,，\s]+/)
        .map((t) => t.trim())
        .filter(Boolean);
      const res = await rpaApi.importLegacyKb({
        flow_copies: flowCopies,
        python_modules: pythonModules,
        tags,
        user_confirmed: !dryRun,
        dry_run: dryRun,
      });
      if (dryRun) {
        setImportCandidates(res.candidates || []);
      } else {
        setImportOpen(false);
        setImportCandidates(null);
        setImportFlowText('');
        setImportModCode('');
        await fetchKbAssets({ layer: layerFilter, status: statusFilter, q: queryText });
        showToast('ok', `已成功抽取并入库 ${res.saved_count || 0} 条资产`);
      }
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '提取旧项目失败');
    } finally {
      setIsImporting(false);
    }
  };

  const applyParsedComponentToForm = (spec: RpaParsedComponentSpec) => {
    setCompCardName(spec.suggested_name || spec.title);
    setCompTagsText((spec.suggested_tags || []).join(', '));
    setCompBindingGuide(spec.suggested_binding_guide || '');
    setCompReturnSpec('');
    setCompUsageScenarios(spec.note || '');
    setCompCaveats('');
  };

  const handleParseComponentJson = async () => {
    if (!compFlowJson.trim()) {
      showToast('err', '请先粘贴从艺赛旗设计器 Ctrl+C 复制的 flow_copy JSON');
      return;
    }
    let parsedObj: Record<string, unknown>;
    try {
      parsedObj = JSON.parse(compFlowJson.trim()) as Record<string, unknown>;
    } catch {
      showToast('err', 'JSON 格式不合法，请确认完整粘贴了花括号内容');
      return;
    }

    setIsParsingComp(true);
    try {
      const res = await rpaApi.parseKbComponent(parsedObj);
      const list = res.components || [];
      if (list.length === 0) {
        showToast('err', '未在 NodeList 中识别到组件节点');
        return;
      }
      setParsedComps(list);
      setSelectedCompIdx(0);
      applyParsedComponentToForm(list[0]);
      showToast('ok', `已识别 ${list.length} 个组件节点，请补充返回值与使用场景后保存`);
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '解析组件失败');
    } finally {
      setIsParsingComp(false);
    }
  };

  const handleSaveLearnedComponent = async () => {
    const activeSpec = parsedComps[selectedCompIdx];
    if (!activeSpec) {
      showToast('err', '请先点击「解析组件」识别出节点信息');
      return;
    }
    if (!compReturnSpec.trim() && !compUsageScenarios.trim() && !compBindingGuide.trim()) {
      showToast('err', '请至少填写返回值说明或使用场景，以便 AI 学习正确用法');
      return;
    }

    setIsSavingComp(true);
    try {
      const tags = compTagsText
        .split(/[,，\s]+/)
        .map((t) => t.trim())
        .filter(Boolean);
      const summaryParts = [
        compReturnSpec.trim() ? `返回：${compReturnSpec.trim()}` : '',
        compUsageScenarios.trim() ? `场景：${compUsageScenarios.trim()}` : '',
      ].filter(Boolean);

      const res = await rpaApi.createKbAsset({
        layer: 'L5',
        name: compCardName.trim() || activeSpec.suggested_name,
        summary: summaryParts.join('；').slice(0, 380) || `${activeSpec.title} 组件规范`,
        tags,
        content: {
          component_name: activeSpec.title,
          ir_type: activeSpec.ir_type,
          node_subtype: activeSpec.node_subtype,
          ret_pins: activeSpec.ret_pins,
          output_var_example: activeSpec.output_var_example,
          input_params: activeSpec.input_params,
          return_spec: compReturnSpec.trim(),
          binding_guide: compBindingGuide.trim(),
          usage_scenarios: compUsageScenarios.trim(),
          caveats: compCaveats.trim(),
          sample_flow_ir: activeSpec.sample_flow_ir,
        },
        user_confirmed: compConfirmVerified,
        changelog: '粘贴 flow_copy 一键学习组件',
      });

      setLearnCompOpen(false);
      setCompFlowJson('');
      setParsedComps([]);
      await fetchKbAssets({ layer: layerFilter, status: statusFilter, q: queryText });
      showToast(
        'ok',
        res.asset.status === 'verified'
          ? `已学会组件「${res.asset.name}」，AI 对话将自动注入该组件契约`
          : `已保存为草稿：${res.quality_gate.issues.join('；') || '待审核确认'}`
      );
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '保存组件规格卡失败');
    } finally {
      setIsSavingComp(false);
    }
  };

  return (
    <div className="flex-1 flex flex-col min-h-0 overflow-hidden">
      {/* 顶部分类切换：经验资产 L1~L5 vs 官方手册 / SDK */}
      <div
        style={{ borderColor: 'var(--border-subtle)' }}
        className="px-2.5 pt-2 pb-1.5 border-b flex items-center gap-1.5"
      >
        <button
          type="button"
          onClick={() => setActiveTab('assets')}
          className={`flex-1 py-1 rounded-lg text-[11px] font-medium transition-colors ${
            activeTab === 'assets'
              ? 'bg-blue-600 text-white'
              : 'opacity-75 hover:opacity-100 border border-gray-600/50'
          }`}
        >
          L1~L5 经验资产
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('ref_docs')}
          className={`flex-1 py-1 rounded-lg text-[11px] font-medium inline-flex items-center justify-center gap-1 transition-colors ${
            activeTab === 'ref_docs'
              ? 'bg-emerald-600 text-white'
              : 'opacity-75 hover:opacity-100 border border-gray-600/50'
          }`}
        >
          <BookOpen size={11} />
          <span>官方手册 / SDK</span>
        </button>
      </div>

      {activeTab === 'ref_docs' ? (
        <div className="flex-1 flex flex-col min-h-0 overflow-hidden">
          <div style={{ borderColor: 'var(--border-subtle)' }} className="p-2.5 border-b space-y-2">
            <div className="flex items-center gap-1.5">
              <div className="relative flex-1 min-w-0">
                <Search
                  size={12}
                  style={{ color: 'var(--text-muted)' }}
                  className="absolute left-2.5 top-1/2 -translate-y-1/2"
                />
                <input
                  value={refQuery}
                  onChange={(e) => setRefQuery(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') void handleSearchRefDocs();
                  }}
                  placeholder="检索 APAStudio 手册 / ubpa SDK 函数..."
                  style={{
                    backgroundColor: 'var(--bg-input)',
                    borderColor: 'var(--border-main)',
                    color: 'var(--text-primary)',
                  }}
                  className="w-full rounded-lg border pl-7 pr-2 py-1.5 text-[11px] focus:outline-none focus:border-emerald-500"
                />
              </div>
              <button
                type="button"
                onClick={() => void handleSearchRefDocs()}
                className="px-2.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[11px] font-medium shrink-0"
              >
                {isSearchingRef ? '...' : '检索'}
              </button>
              <button
                type="button"
                onClick={() => void loadRefDocs()}
                style={{
                  backgroundColor: 'var(--bg-input)',
                  borderColor: 'var(--border-main)',
                  color: 'var(--text-secondary)',
                }}
                className="p-1.5 rounded-lg border hover:text-emerald-400"
                title="刷新文档列表"
              >
                <RefreshCw size={13} className={isLoadingRefDocs ? 'animate-spin' : ''} />
              </button>
            </div>

            <div className="flex items-center gap-1.5 flex-wrap text-[10px]">
              <select
                value={refDocTypeFilter}
                onChange={(e) => setRefDocTypeFilter(e.target.value)}
                style={{
                  backgroundColor: 'var(--bg-input)',
                  borderColor: 'var(--border-main)',
                  color: 'var(--text-secondary)',
                }}
                className="rounded-md border px-1.5 py-1 text-[10px]"
              >
                <option value="">全部参考类型</option>
                <option value="docx_manual">官方手册 (.docx)</option>
                <option value="ubpa_sdk">ubpa SDK 函数库</option>
                <option value="markdown">补充规范 (.md)</option>
              </select>
              <input
                value={refVersionInput}
                onChange={(e) => setRefVersionInput(e.target.value)}
                placeholder="版本 e.g. 2026.1"
                style={{
                  backgroundColor: 'var(--bg-input)',
                  borderColor: 'var(--border-main)',
                  color: 'var(--text-primary)',
                }}
                className="w-20 rounded-md border px-1.5 py-1 text-[10px]"
                title="上传文档版本号"
              />
              <input
                value={refSourceKeyInput}
                onChange={(e) => setRefSourceKeyInput(e.target.value)}
                placeholder="覆盖key(可选)"
                style={{
                  backgroundColor: 'var(--bg-input)',
                  borderColor: 'var(--border-main)',
                  color: 'var(--text-primary)',
                }}
                className="flex-1 min-w-0 rounded-md border px-1.5 py-1 text-[10px]"
                title="填写已有 source_key（如 apa_studio_manual 或 ubpa_sdk_catalog）可幂等覆盖更新"
              />
              <label className="px-2 py-1 rounded-md bg-emerald-600/20 hover:bg-emerald-600/35 border border-emerald-500/40 text-emerald-300 font-medium cursor-pointer inline-flex items-center gap-1 shrink-0">
                <Upload size={11} />
                <span>{isUploadingRef ? '导入中...' : '上传/更新'}</span>
                <input
                  type="file"
                  accept=".docx,.json,.md,.txt"
                  className="hidden"
                  disabled={isUploadingRef}
                  onChange={(e) => {
                    const f = e.target.files?.[0] || null;
                    e.currentTarget.value = '';
                    void handleUploadRefFile(f);
                  }}
                />
              </label>
            </div>
          </div>

          <div className="flex-1 overflow-y-auto p-2.5 space-y-2">
            {refHits.length > 0 && (
              <div className="space-y-1.5 pb-2 border-b" style={{ borderColor: 'var(--border-subtle)' }}>
                <div className="flex items-center justify-between text-[11px] font-semibold text-emerald-300">
                  <span>检索命中切片 ({refHits.length})</span>
                  <button
                    type="button"
                    onClick={() => setRefHits([])}
                    className="text-[10px] opacity-75 hover:opacity-100"
                  >
                    清空结果
                  </button>
                </div>
                {refHits.map((h) => (
                  <div
                    key={h.id}
                    style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
                    className="rounded-lg border p-2 space-y-1"
                  >
                    <div className="flex items-center justify-between gap-1 text-[10.5px]">
                      <span className="font-semibold truncate">{h.title}</span>
                      <span className="text-[9.5px] font-mono opacity-70 shrink-0">
                        {h.doc_type} · {h._score ?? '-'}
                      </span>
                    </div>
                    <div style={{ color: 'var(--text-muted)' }} className="text-[10px] truncate">
                      {h.section_path}
                    </div>
                    <pre className="rounded bg-black/35 p-1.5 text-[10px] font-mono whitespace-pre-wrap max-h-28 overflow-y-auto">
                      {h.content}
                    </pre>
                  </div>
                ))}
              </div>
            )}

            <div style={{ color: 'var(--text-muted)' }} className="text-[10.5px] font-medium">
              已入库官方参考文档 ({refDocs.length}) · AI 规划/开发/排错阶段自动 RAG 注入
            </div>
            {refDocs.map((doc) => (
              <div
                key={doc.id}
                style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
                className="rounded-xl border p-2.5 space-y-1.5"
              >
                <div className="flex items-start justify-between gap-1.5">
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span className="px-1.5 py-0.2 rounded border border-emerald-500/35 bg-emerald-500/15 text-emerald-300 text-[9.5px] font-medium inline-flex items-center gap-0.5">
                        <FileCode2 size={10} />
                        {doc.doc_type}
                      </span>
                      <span className="font-semibold text-[11.5px] truncate">{doc.title}</span>
                    </div>
                    <div style={{ color: 'var(--text-muted)' }} className="text-[10px] mt-0.5 font-mono">
                      key={doc.source_key} · v{doc.version} · {doc.chunk_count} 切片 · {Math.round(doc.total_chars / 1000)}K 字
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => void deleteRefDoc(doc.id)}
                    className="p-1 rounded text-gray-400 hover:text-rose-400 shrink-0"
                    title="删除参考文档"
                  >
                    <Trash2 size={12} />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      ) : (
        <>
          {/* 检索与操作栏 */}
      <div
        style={{ borderColor: 'var(--border-subtle)' }}
        className="p-2.5 border-b space-y-2"
      >
        <div className="flex items-center gap-1.5">
          <div className="relative flex-1 min-w-0">
            <Search
              size={12}
              style={{ color: 'var(--text-muted)' }}
              className="absolute left-2.5 top-1/2 -translate-y-1/2"
            />
            <input
              value={queryText}
              onChange={(e) => setQueryText(e.target.value)}
              placeholder="检索模块 / 模式 / UIA / 报错关键词..."
              style={{
                backgroundColor: 'var(--bg-input)',
                borderColor: 'var(--border-main)',
                color: 'var(--text-primary)',
              }}
              className="w-full rounded-lg border pl-7 pr-2 py-1.5 text-[11px] focus:outline-none focus:border-blue-500"
            />
          </div>
          <button
            type="button"
            onClick={() => void fetchKbAssets({ layer: layerFilter, status: statusFilter, q: queryText })}
            style={{
              backgroundColor: 'var(--bg-input)',
              borderColor: 'var(--border-main)',
              color: 'var(--text-secondary)',
            }}
            className="p-1.5 rounded-lg border hover:text-blue-400"
            title="刷新知识库"
          >
            <RefreshCw size={13} className={isLoadingKb ? 'animate-spin' : ''} />
          </button>
        </div>

        <div className="flex items-center justify-between gap-1 flex-wrap">
          <div className="flex items-center gap-1 flex-wrap">
            {(['', 'L1', 'L2', 'L3', 'L4', 'L5'] as const).map((ly) => {
              const active = layerFilter === ly;
              return (
                <button
                  key={ly || 'all'}
                  type="button"
                  onClick={() => setLayerFilter(ly)}
                  style={
                    active
                      ? undefined
                      : { backgroundColor: 'var(--bg-input)', color: 'var(--text-muted)' }
                  }
                  className={`px-2 py-0.5 rounded-md text-[10px] font-medium transition-colors ${
                    active ? 'bg-blue-600 text-white' : 'hover:opacity-90'
                  }`}
                >
                  {ly ? LAYER_META[ly].label : '全部'}
                </button>
              );
            })}
          </div>

          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as RpaKbStatus | '')}
            style={{
              backgroundColor: 'var(--bg-input)',
              borderColor: 'var(--border-main)',
              color: 'var(--text-secondary)',
            }}
            className="rounded-md border px-1.5 py-0.5 text-[10px]"
          >
            <option value="">全部状态</option>
            <option value="verified">已验证</option>
            <option value="draft">草稿</option>
          </select>
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setCreateOpen(true)}
            className="px-2.5 py-1 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-[11px] font-medium inline-flex items-center justify-center gap-1"
          >
            <Plus size={12} />
            <span>录入</span>
          </button>
          <button
            type="button"
            onClick={() => {
              setParsedComps([]);
              setSelectedCompIdx(0);
              setLearnCompOpen(true);
            }}
            className="flex-1 py-1 rounded-lg bg-cyan-600/20 hover:bg-cyan-600/35 border border-cyan-500/40 text-cyan-300 text-[11px] font-medium inline-flex items-center justify-center gap-1"
            title="粘贴艺赛旗设计器 Ctrl+C 的 flow_copy JSON，教 AI 学习该组件的返回值与用法"
          >
            <Cpu size={12} />
            <span>学习组件</span>
          </button>
          <button
            type="button"
            onClick={() => {
              setImportCandidates(null);
              setImportOpen(true);
            }}
            style={{
              backgroundColor: 'var(--bg-input)',
              borderColor: 'var(--border-main)',
              color: 'var(--text-secondary)',
            }}
            className="px-2.5 py-1 rounded-lg border hover:border-blue-500 text-[11px] font-medium inline-flex items-center justify-center gap-1"
          >
            <Upload size={12} />
            <span>导入旧项目</span>
          </button>
        </div>
      </div>

      {/* 资产列表 */}
      <div className="flex-1 overflow-y-auto p-2.5 space-y-2">
        {kbAssets.length === 0 ? (
          <div
            style={{ color: 'var(--text-muted)' }}
            className="text-center py-8 px-3 text-xs space-y-1.5"
          >
            <Sparkles size={20} className="mx-auto text-blue-400 opacity-80" />
            <div className="font-medium">暂无匹配的 RPA 知识库资产</div>
            <p className="text-[11px] opacity-80 leading-relaxed">
              可点击子流程「验收通过」一键沉淀，或使用上方「导入旧项目学习」从老项目 flow_copy 与 modules/*.py 自动拆解入库。
            </p>
          </div>
        ) : (
          kbAssets.map((asset) => {
            const meta = LAYER_META[asset.layer] || LAYER_META.L1;
            return (
              <div
                key={asset.id}
                style={{
                  backgroundColor: 'var(--bg-surface)',
                  borderColor: 'var(--border-main)',
                }}
                className="rounded-xl border p-2.5 space-y-1.5"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span className={`px-1.5 py-0.5 rounded border text-[10px] font-semibold ${meta.badgeCls}`}>
                        {asset.layer}
                      </span>
                      <span className="font-mono text-[10px] text-gray-400">
                        v{asset.current_version}
                      </span>
                      <span
                        className={`px-1.5 py-0.5 rounded text-[9px] font-medium ${
                          asset.status === 'verified'
                            ? 'bg-emerald-500/15 text-emerald-400'
                            : 'bg-amber-500/15 text-amber-400'
                        }`}
                      >
                        {asset.status === 'verified' ? '已验证' : '草稿'}
                      </span>
                    </div>
                    <div
                      style={{ color: 'var(--text-primary)' }}
                      className="text-xs font-semibold truncate mt-1"
                      title={asset.name}
                    >
                      {asset.name}
                    </div>
                  </div>
                  <span style={{ color: 'var(--text-subtle)' }} className="text-[10px] shrink-0">
                    复用 {asset.use_count} 次
                  </span>
                </div>

                {asset.summary && (
                  <p style={{ color: 'var(--text-muted)' }} className="text-[11px] leading-snug line-clamp-2">
                    {asset.summary}
                  </p>
                )}

                {asset._match_reason && (
                  <div className="text-[10px] text-blue-400 font-medium">
                    命中：{asset._match_reason}
                  </div>
                )}

                <div className="flex items-center justify-between gap-1 pt-1">
                  <div className="flex items-center gap-1 flex-wrap min-w-0">
                    {asset.tags.slice(0, 3).map((t) => (
                      <span
                        key={t}
                        style={{ backgroundColor: 'var(--bg-input)', color: 'var(--text-muted)' }}
                        className="px-1.5 py-0.5 rounded text-[9px] truncate max-w-[80px]"
                      >
                        {t}
                      </span>
                    ))}
                  </div>

                  <div className="flex items-center gap-1 shrink-0">
                    {detail && asset.layer !== 'L4' && asset.layer !== 'L5' && (
                      <button
                        type="button"
                        onClick={() => void applyKbAssetToProject(asset.id)}
                        className="px-2 py-1 rounded-md bg-blue-600/20 hover:bg-blue-600/35 text-blue-400 text-[10px] font-medium inline-flex items-center gap-0.5"
                        title="将该资产一键复用到当前打开的 RPA 项目"
                      >
                        <ArrowUpRight size={11} />
                        <span>复用</span>
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => void handleOpenInspect(asset)}
                      style={{ backgroundColor: 'var(--bg-input)', color: 'var(--text-secondary)' }}
                      className="px-2 py-1 rounded-md text-[10px] hover:text-blue-400 inline-flex items-center gap-0.5"
                      title="查看详情、版本链与 Diff 对比"
                    >
                      <History size={11} />
                      <span>版本</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleDeleteAsset(asset)}
                      className="p-1 rounded text-gray-400 hover:text-rose-400"
                      title="删除资产"
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                </div>
              </div>
            );
          })
        )}
          </div>
        </>
      )}

      {/* 新建知识库资产弹窗 */}
      {createOpen && (
        <div className="fixed inset-0 bg-black/65 backdrop-blur-xs flex items-center justify-center z-50 p-4">
          <div
            style={{
              backgroundColor: 'var(--bg-surface)',
              borderColor: 'var(--border-main)',
              color: 'var(--text-primary)',
            }}
            className="w-full max-w-lg max-h-[88vh] rounded-2xl border p-5 shadow-2xl flex flex-col gap-3 overflow-hidden"
          >
            <div className="flex items-center justify-between">
              <span className="font-bold text-sm">录入 RPA 知识库资产（自动泛化脱敏）</span>
              <button type="button" onClick={() => setCreateOpen(false)} className="text-gray-400 hover:text-white">
                <X size={16} />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto space-y-2.5 text-xs pr-1">
              <div className="grid grid-cols-3 gap-2">
                <div>
                  <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                    资产层级
                  </label>
                  <select
                    value={newLayer}
                    onChange={(e) => setNewLayer(e.target.value as RpaKbLayer)}
                    style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                    className="w-full rounded-lg border px-2 py-1.5"
                  >
                    <option value="L1">L1 Python 模块</option>
                    <option value="L2">L2 子流程模式</option>
                    <option value="L3">L3 UIA 元素指纹</option>
                    <option value="L4">L4 排错经验库</option>
                    <option value="L5">L5 组件规格卡</option>
                  </select>
                </div>
                <div className="col-span-2">
                  <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                    资产名称
                  </label>
                  <input
                    value={newName}
                    onChange={(e) => setNewName(e.target.value)}
                    placeholder={newLayer === 'L4' ? '例如：Excel 97-2003 兼容性弹窗阻塞' : '例如：modules/excel_cleaner.py'}
                    style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                    className="w-full rounded-lg border px-2.5 py-1.5"
                  />
                </div>
              </div>

              <div>
                <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                  摘要说明 & 标签（逗号分隔）
                </label>
                <div className="grid grid-cols-2 gap-2">
                  <input
                    value={newSummary}
                    onChange={(e) => setNewSummary(e.target.value)}
                    placeholder="一句话描述适用场景..."
                    style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                    className="rounded-lg border px-2.5 py-1.5"
                  />
                  <input
                    value={newTagsText}
                    onChange={(e) => setNewTagsText(e.target.value)}
                    placeholder="Excel, 弹窗, 重试"
                    style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                    className="rounded-lg border px-2.5 py-1.5"
                  />
                </div>
              </div>

              {newLayer === 'L4' ? (
                <>
                  <div>
                    <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                      报错特征 / 正则（error_pattern）
                    </label>
                    <input
                      value={newPattern}
                      onChange={(e) => setNewPattern(e.target.value)}
                      placeholder="例如：Compatibility Checker|数据库已锁定|TimeoutError"
                      style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                      className="w-full rounded-lg border px-2.5 py-1.5 font-mono"
                    />
                  </div>
                  <div>
                    <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                      根因分析
                    </label>
                    <textarea
                      value={newRootCause}
                      onChange={(e) => setNewRootCause(e.target.value)}
                      rows={2}
                      style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                      className="w-full rounded-lg border px-2.5 py-1.5"
                    />
                  </div>
                  <div>
                    <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                      标准化修复方案
                    </label>
                    <textarea
                      value={newFixSolution}
                      onChange={(e) => setNewFixSolution(e.target.value)}
                      rows={3}
                      style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                      className="w-full rounded-lg border px-2.5 py-1.5"
                    />
                  </div>
                </>
              ) : newLayer === 'L1' ? (
                <>
                  <div>
                    <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                      模块路径
                    </label>
                    <input
                      value={newModuleFilename}
                      onChange={(e) => setNewModuleFilename(e.target.value)}
                      style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                      className="w-full rounded-lg border px-2.5 py-1.5 font-mono"
                    />
                  </div>
                  <div>
                    <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                      模块源码（须含 6 要素中文文档头与 start_task）
                    </label>
                    <textarea
                      value={newModuleCode}
                      onChange={(e) => setNewModuleCode(e.target.value)}
                      rows={7}
                      style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                      className="w-full rounded-lg border px-2.5 py-1.5 font-mono text-[11px]"
                    />
                  </div>
                </>
              ) : newLayer === 'L5' ? (
                <>
                  <div className="grid grid-cols-3 gap-2">
                    <input
                      value={newCompName}
                      onChange={(e) => setNewCompName(e.target.value)}
                      placeholder="组件标题（如 是否锁屏）"
                      style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                      className="rounded-lg border px-2.5 py-1.5"
                    />
                    <input
                      value={newCompIrType}
                      onChange={(e) => setNewCompIrType(e.target.value)}
                      placeholder="ir_type（如 get_screen_lock）"
                      style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                      className="rounded-lg border px-2.5 py-1.5 font-mono"
                    />
                    <input
                      value={newCompSubtype}
                      onChange={(e) => setNewCompSubtype(e.target.value)}
                      placeholder="NodeSubType（如 EnumWidget_...）"
                      style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                      className="rounded-lg border px-2.5 py-1.5 font-mono"
                    />
                  </div>
                  <div>
                    <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                      返回值类型与取值含义（return_spec）
                    </label>
                    <input
                      value={newCompReturnSpec}
                      onChange={(e) => setNewCompReturnSpec(e.target.value)}
                      placeholder="例如：int — 锁屏返回 1，未锁屏返回 0（非 True/False）"
                      style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                      className="w-full rounded-lg border px-2.5 py-1.5"
                    />
                  </div>
                  <div>
                    <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                      接收与连线方式（binding_guide）
                    </label>
                    <input
                      value={newCompBindingGuide}
                      onChange={(e) => setNewCompBindingGuide(e.target.value)}
                      placeholder="例如：通过 params.output_var='is_screen_locked' 写入 EPin_Ret1，或拉蓝色 data 线到 IF"
                      style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                      className="w-full rounded-lg border px-2.5 py-1.5"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <textarea
                      value={newCompScenarios}
                      onChange={(e) => setNewCompScenarios(e.target.value)}
                      rows={2}
                      placeholder="适用场景（usage_scenarios）"
                      style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                      className="rounded-lg border px-2.5 py-1.5"
                    />
                    <textarea
                      value={newCompCaveats}
                      onChange={(e) => setNewCompCaveats(e.target.value)}
                      rows={2}
                      placeholder="踩坑注意事项（caveats）"
                      style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                      className="rounded-lg border px-2.5 py-1.5"
                    />
                  </div>
                </>
              ) : (
                <div>
                  <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                    结构化内容 JSON（L2 含 flow_ir；L3 含 process_name / window_title / control_path）
                  </label>
                  <textarea
                    value={newJsonContent}
                    onChange={(e) => setNewJsonContent(e.target.value)}
                    rows={7}
                    style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                    className="w-full rounded-lg border px-2.5 py-1.5 font-mono text-[11px]"
                  />
                </div>
              )}

              <label className="inline-flex items-center gap-1.5 cursor-pointer select-none pt-1">
                <input
                  type="checkbox"
                  checked={newConfirmVerified}
                  onChange={(e) => setNewConfirmVerified(e.target.checked)}
                />
                <span>通过质量门禁后直接标为「已验证 (verified)」并参与全局检索</span>
              </label>
            </div>

            <div className="flex justify-end gap-2 pt-1">
              <button type="button" onClick={() => setCreateOpen(false)} className="px-3 py-1.5 rounded-lg text-xs text-gray-400">
                取消
              </button>
              <button
                type="button"
                disabled={isSavingNew}
                onClick={() => void handleCreateAsset()}
                className="px-4 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white text-xs font-medium"
              >
                {isSavingNew ? '正在清洗入库...' : '脱敏检查并入库'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 历史成熟项目导入学习弹窗 */}
      {importOpen && (
        <div className="fixed inset-0 bg-black/65 backdrop-blur-xs flex items-center justify-center z-50 p-4">
          <div
            style={{
              backgroundColor: 'var(--bg-surface)',
              borderColor: 'var(--border-main)',
              color: 'var(--text-primary)',
            }}
            className="w-full max-w-2xl max-h-[88vh] rounded-2xl border p-5 shadow-2xl flex flex-col gap-3 overflow-hidden"
          >
            <div className="flex items-center justify-between">
              <div className="font-bold text-sm flex items-center gap-2">
                <Upload size={16} className="text-blue-400" />
                <span>导入成熟旧项目反向学习（自动拆解 L1 / L2 / L3）</span>
              </div>
              <button type="button" onClick={() => setImportOpen(false)} className="text-gray-400 hover:text-white">
                <X size={16} />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto space-y-2.5 text-xs pr-1">
              <div className="flex items-center justify-between gap-2">
                <span style={{ color: 'var(--text-muted)' }}>
                  可直接选取本地 `.json` / `.py` 文件，或在下方粘贴艺赛旗 `flow_copy` 与 `modules/*.py`
                </span>
                <label className="px-2.5 py-1 rounded-lg bg-blue-600/20 text-blue-400 cursor-pointer hover:bg-blue-600/30 shrink-0">
                  选取文件
                  <input
                    type="file"
                    multiple
                    accept=".json,.py"
                    onChange={(e) => void handleUploadLegacyFiles(e.target.files)}
                    className="hidden"
                  />
                </label>
              </div>

              <div>
                <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                  旧项目 flow_copy JSON（自动反编译为 L2 模式 + 提取 L3 UIA 指纹）
                </label>
                <textarea
                  value={importFlowText}
                  onChange={(e) => setImportFlowText(e.target.value)}
                  rows={4}
                  placeholder='{"data":{"LineList":[...],"NodeList":[...]},"type":"flow_copy"}'
                  style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                  className="w-full rounded-lg border px-2.5 py-1.5 font-mono text-[11px]"
                />
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                    旧项目 Python 模块名
                  </label>
                  <input
                    value={importModName}
                    onChange={(e) => setImportModName(e.target.value)}
                    style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                    className="w-full rounded-lg border px-2.5 py-1.5 font-mono"
                  />
                </div>
                <div>
                  <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                    附加标签（逗号分隔）
                  </label>
                  <input
                    value={importTags}
                    onChange={(e) => setImportTags(e.target.value)}
                    style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                    className="w-full rounded-lg border px-2.5 py-1.5"
                  />
                </div>
              </div>

              <div>
                <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                  旧项目 modules/*.py 源码（提取为 L1 资产并校验 6 要素文档头）
                </label>
                <textarea
                  value={importModCode}
                  onChange={(e) => setImportModCode(e.target.value)}
                  rows={4}
                  style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                  className="w-full rounded-lg border px-2.5 py-1.5 font-mono text-[11px]"
                />
              </div>

              {importCandidates && (
                <div className="space-y-1.5 pt-1">
                  <div className="font-semibold text-blue-400">
                    预解析结果：共识别 {importCandidates.length} 项候选资产
                  </div>
                  {importCandidates.map((c, idx) => (
                    <div
                      key={`${c.name}_${idx}`}
                      style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                      className="rounded-lg border p-2 space-y-1"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold">
                          [{c.layer}] {c.name}
                        </span>
                        <span className="text-[10px] text-emerald-400">
                          脱敏替换 {c.sanitized_replacements.length} 处
                        </span>
                      </div>
                      {c.quality_gate.issues.length > 0 ? (
                        <div className="text-[10px] text-amber-400 flex items-center gap-1">
                          <AlertTriangle size={11} />
                          <span>门禁提示（将以草稿入库）：{c.quality_gate.issues.join('；')}</span>
                        </div>
                      ) : (
                        <div className="text-[10px] text-emerald-400 flex items-center gap-1">
                          <ShieldCheck size={11} />
                          <span>门禁校验通过，可确认入库为 verified</span>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="flex justify-end gap-2 pt-1">
              <button type="button" onClick={() => setImportOpen(false)} className="px-3 py-1.5 rounded-lg text-xs text-gray-400">
                取消
              </button>
              <button
                type="button"
                disabled={isImporting}
                onClick={() => void handlePreviewOrImportLegacy(true)}
                style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                className="px-3.5 py-1.5 rounded-lg border text-xs font-medium"
              >
                预览拆解与脱敏
              </button>
              <button
                type="button"
                disabled={isImporting}
                onClick={() => void handlePreviewOrImportLegacy(false)}
                className="px-4 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white text-xs font-medium"
              >
                确认入库知识库
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 知识库资产详情 / 版本链 / Diff 对比弹窗 */}
      {inspectAsset && (
        <div className="fixed inset-0 bg-black/65 backdrop-blur-xs flex items-center justify-center z-50 p-4">
          <div
            style={{
              backgroundColor: 'var(--bg-surface)',
              borderColor: 'var(--border-main)',
              color: 'var(--text-primary)',
            }}
            className="w-full max-w-2xl max-h-[88vh] rounded-2xl border p-5 shadow-2xl flex flex-col gap-3 overflow-hidden"
          >
            <div className="flex items-center justify-between gap-2">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className={`px-1.5 py-0.5 rounded border text-[10px] font-semibold ${LAYER_META[inspectAsset.layer].badgeCls}`}>
                    {inspectAsset.layer}
                  </span>
                  <span className="font-bold text-sm truncate">{inspectAsset.name}</span>
                  <span className="font-mono text-xs text-blue-400">v{inspectAsset.current_version}</span>
                </div>
              </div>
              <button type="button" onClick={() => setInspectAsset(null)} className="text-gray-400 hover:text-white">
                <X size={16} />
              </button>
            </div>

            {isLoadingDetail ? (
              <div className="py-8 text-center text-xs text-gray-400">正在加载版本历史...</div>
            ) : (
              <div className="flex-1 overflow-y-auto space-y-3 text-xs pr-1">
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <span style={{ color: 'var(--text-muted)' }}>
                    状态：{inspectAsset.status === 'verified' ? '已验证（参与 RAG 检索）' : '草稿（待人工确认）'}
                  </span>
                  <button
                    type="button"
                    onClick={() => void handleVerifyAsset(inspectAsset)}
                    className={`px-2.5 py-1 rounded-lg text-[11px] font-medium inline-flex items-center gap-1 ${
                      inspectAsset.status === 'verified'
                        ? 'bg-emerald-500/20 text-emerald-400'
                        : 'bg-blue-600 hover:bg-blue-500 text-white'
                    }`}
                  >
                    <CheckCircle2 size={12} />
                    <span>{inspectAsset.status === 'verified' ? '已审核通过（点击退回草稿）' : '审核通过并启用 RAG'}</span>
                  </button>
                </div>

                {inspectVersions.length > 0 && (
                  <div
                    style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                    className="rounded-xl border p-2.5 space-y-2"
                  >
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <span className="font-semibold">版本演进链（共 {inspectVersions.length} 版）</span>
                      <div className="flex items-center gap-1.5">
                        <select
                          value={fromVer}
                          onChange={(e) => setFromVer(e.target.value)}
                          style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                          className="rounded border px-1.5 py-0.5 text-[11px] font-mono"
                        >
                          {inspectVersions.map((v) => (
                            <option key={`f_${v.id}`} value={v.version}>
                              v{v.version}
                            </option>
                          ))}
                        </select>
                        <span>vs</span>
                        <select
                          value={toVer}
                          onChange={(e) => setToVer(e.target.value)}
                          style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                          className="rounded border px-1.5 py-0.5 text-[11px] font-mono"
                        >
                          {inspectVersions.map((v) => (
                            <option key={`t_${v.id}`} value={v.version}>
                              v{v.version}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          onClick={() => void handleRunDiff()}
                          className="px-2 py-0.5 rounded bg-blue-600 text-white text-[11px]"
                        >
                          对比 Diff
                        </button>
                      </div>
                    </div>

                    <div className="space-y-1 max-h-28 overflow-y-auto">
                      {inspectVersions.map((v) => (
                        <div key={v.id} className="flex items-center justify-between text-[11px]">
                          <span className="font-mono text-blue-400">v{v.version}</span>
                          <span style={{ color: 'var(--text-secondary)' }} className="truncate flex-1 mx-2">
                            {v.changelog || '版本变更'}
                          </span>
                          <span style={{ color: 'var(--text-subtle)' }} className="text-[10px]">
                            {v.created_at || ''}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {diffText && (
                  <pre
                    style={{
                      backgroundColor: 'var(--bg-code)',
                      borderColor: 'var(--border-main)',
                      color: 'var(--code-text)',
                    }}
                    className="rounded-xl border p-3 text-[11px] font-mono overflow-x-auto max-h-48 whitespace-pre"
                  >
                    {diffText}
                  </pre>
                )}

                <div>
                  {inspectAsset.layer === 'L5' && (
                    <div
                      style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                      className="mb-3 rounded-xl border p-2.5 space-y-1.5 text-[11px]"
                    >
                      <div className="font-semibold text-cyan-300">组件契约摘要</div>
                      <div>
                        <span style={{ color: 'var(--text-muted)' }}>组件标识：</span>
                        <span className="font-mono">
                          {String(inspectAsset.content.component_name || inspectAsset.name)} | ir_type=
                          {String(inspectAsset.content.ir_type || '')} | NodeSubType=
                          {String(inspectAsset.content.node_subtype || '')}
                        </span>
                      </div>
                      {Boolean(inspectAsset.content.return_spec) && (
                        <div>
                          <span style={{ color: 'var(--text-muted)' }}>返回值契约：</span>
                          <span>{String(inspectAsset.content.return_spec)}</span>
                        </div>
                      )}
                      {Boolean(inspectAsset.content.binding_guide) && (
                        <div>
                          <span style={{ color: 'var(--text-muted)' }}>接收与连线：</span>
                          <span>{String(inspectAsset.content.binding_guide)}</span>
                        </div>
                      )}
                      {Boolean(inspectAsset.content.usage_scenarios) && (
                        <div>
                          <span style={{ color: 'var(--text-muted)' }}>适用场景：</span>
                          <span>{String(inspectAsset.content.usage_scenarios)}</span>
                        </div>
                      )}
                      {Boolean(inspectAsset.content.caveats) && (
                        <div>
                          <span style={{ color: 'var(--text-muted)' }}>注意事项：</span>
                          <span>{String(inspectAsset.content.caveats)}</span>
                        </div>
                      )}
                    </div>
                  )}
                  <div style={{ color: 'var(--text-muted)' }} className="mb-1 font-semibold">
                    当前泛化内容预览
                  </div>
                  <pre
                    style={{
                      backgroundColor: 'var(--bg-code)',
                      borderColor: 'var(--border-main)',
                      color: 'var(--code-text)',
                    }}
                    className="rounded-xl border p-3 text-[11px] font-mono overflow-x-auto max-h-56 whitespace-pre-wrap"
                  >
                    {inspectAsset.layer === 'L1'
                      ? String(inspectAsset.content.code || '')
                      : JSON.stringify(inspectAsset.content, null, 2)}
                  </pre>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* 一键学习艺赛旗组件（L5 规格卡）弹窗 */}
      {learnCompOpen && (
        <div className="fixed inset-0 bg-black/65 backdrop-blur-xs flex items-center justify-center z-50 p-4">
          <div
            style={{
              backgroundColor: 'var(--bg-surface)',
              borderColor: 'var(--border-main)',
              color: 'var(--text-primary)',
            }}
            className="w-full max-w-2xl max-h-[88vh] rounded-2xl border p-5 shadow-2xl flex flex-col gap-3 overflow-hidden"
          >
            <div className="flex items-center justify-between">
              <div className="font-bold text-sm flex items-center gap-2">
                <Cpu size={16} className="text-cyan-400" />
                <span>一键学习艺赛旗组件（L5 组件规格卡）</span>
              </div>
              <button type="button" onClick={() => setLearnCompOpen(false)} className="text-gray-400 hover:text-white">
                <X size={16} />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto space-y-2.5 text-xs pr-1">
              <div>
                <div className="flex items-center justify-between gap-2 mb-1">
                  <label style={{ color: 'var(--text-muted)' }}>
                    在艺赛旗设计器配置好组件变量/连线后按 Ctrl+C，将 JSON 粘贴到下方：
                  </label>
                  <button
                    type="button"
                    disabled={isParsingComp}
                    onClick={() => void handleParseComponentJson()}
                    className="px-3 py-1 rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-50 text-white text-[11px] font-medium shrink-0"
                  >
                    {isParsingComp ? '解析中...' : '解析组件'}
                  </button>
                </div>
                <textarea
                  value={compFlowJson}
                  onChange={(e) => setCompFlowJson(e.target.value)}
                  rows={5}
                  placeholder='{"data":{"LineList":[...],"NodeList":[...]},"type":"flow_copy"}'
                  style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                  className="w-full rounded-lg border px-2.5 py-1.5 font-mono text-[11px]"
                />
              </div>

              {parsedComps.length > 0 && (
                <>
                  {parsedComps.length > 1 && (
                    <div>
                      <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                        识别到多个节点，选择要学习的目标组件：
                      </label>
                      <select
                        value={selectedCompIdx}
                        onChange={(e) => {
                          const nextIdx = Number(e.target.value) || 0;
                          setSelectedCompIdx(nextIdx);
                          if (parsedComps[nextIdx]) {
                            applyParsedComponentToForm(parsedComps[nextIdx]);
                          }
                        }}
                        style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                        className="w-full rounded-lg border px-2.5 py-1.5"
                      >
                        {parsedComps.map((c, idx) => (
                          <option key={`${c.node_subtype}_${idx}`} value={idx}>
                            #{idx + 1} {c.title} ({c.node_subtype || c.ir_type})
                          </option>
                        ))}
                      </select>
                    </div>
                  )}

                  {(() => {
                    const curSpec = parsedComps[selectedCompIdx];
                    if (!curSpec) return null;
                    return (
                      <div
                        style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                        className="rounded-xl border p-2.5 space-y-1 text-[11px]"
                      >
                        <div className="font-semibold text-cyan-300">自动识别结果</div>
                        <div className="font-mono break-all">
                          NodeSubType: {curSpec.node_subtype || '-'} | ir_type: {curSpec.ir_type || 'unknown'}
                        </div>
                        <div className="font-mono">
                          输出引脚: {curSpec.ret_pins.length > 0 ? curSpec.ret_pins.join(', ') : '无'}
                          {curSpec.output_var_example ? ` | 示例输出变量: ${curSpec.output_var_example}` : ''}
                        </div>
                      </div>
                    );
                  })()}

                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                        组件名称
                      </label>
                      <input
                        value={compCardName}
                        onChange={(e) => setCompCardName(e.target.value)}
                        style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                        className="w-full rounded-lg border px-2.5 py-1.5"
                      />
                    </div>
                    <div>
                      <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                        检索标签（逗号分隔）
                      </label>
                      <input
                        value={compTagsText}
                        onChange={(e) => setCompTagsText(e.target.value)}
                        style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                        className="w-full rounded-lg border px-2.5 py-1.5"
                      />
                    </div>
                  </div>

                  <div>
                    <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                      返回值类型与取值含义（告诉 AI 它真正返回什么）
                    </label>
                    <input
                      value={compReturnSpec}
                      onChange={(e) => setCompReturnSpec(e.target.value)}
                      placeholder="例如：整数 int，锁屏状态下返回 1，非锁屏返回 0（不是 True/False）"
                      style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                      className="w-full rounded-lg border px-2.5 py-1.5"
                    />
                  </div>

                  <div>
                    <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                      接收与连线方式（自动预填，可补充）
                    </label>
                    <textarea
                      value={compBindingGuide}
                      onChange={(e) => setCompBindingGuide(e.target.value)}
                      rows={2}
                      style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                      className="w-full rounded-lg border px-2.5 py-1.5"
                    />
                  </div>

                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                        使用场景
                      </label>
                      <textarea
                        value={compUsageScenarios}
                        onChange={(e) => setCompUsageScenarios(e.target.value)}
                        rows={2}
                        placeholder="例如：流程初始化检测是否锁屏，决定是否触发解锁屏分支"
                        style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                        className="w-full rounded-lg border px-2.5 py-1.5"
                      />
                    </div>
                    <div>
                      <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                        注意事项 / 常见误区
                      </label>
                      <textarea
                        value={compCaveats}
                        onChange={(e) => setCompCaveats(e.target.value)}
                        rows={2}
                        placeholder="例如：不可用 `is True` 判定，应判定 `== 1`"
                        style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                        className="w-full rounded-lg border px-2.5 py-1.5"
                      />
                    </div>
                  </div>

                  <label className="inline-flex items-center gap-1.5 cursor-pointer select-none pt-1">
                    <input
                      type="checkbox"
                      checked={compConfirmVerified}
                      onChange={(e) => setCompConfirmVerified(e.target.checked)}
                    />
                    <span>直接标为「已验证 (verified)」并立即生效于 AI 对话检索</span>
                  </label>
                </>
              )}
            </div>

            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setLearnCompOpen(false)}
                className="px-3 py-1.5 rounded-lg text-xs text-gray-400"
              >
                取消
              </button>
              <button
                type="button"
                disabled={isSavingComp || parsedComps.length === 0}
                onClick={() => void handleSaveLearnedComponent()}
                className="px-4 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-50 text-white text-xs font-medium"
              >
                {isSavingComp ? '保存中...' : '保存组件规格卡'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
