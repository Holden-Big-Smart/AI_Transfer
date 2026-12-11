// src/pages/RPAWorkbench/components/ModelProviderModal.tsx
import { useEffect, useState } from 'react';
import {
  CheckCircle2,
  Cpu,
  Edit3,
  Eye,
  EyeOff,
  KeyRound,
  Plus,
  RefreshCw,
  Trash2,
  X,
  Zap,
} from 'lucide-react';
import { useRpaStore } from '../../../store/useRpaStore';
import { rpaApi } from '../../../utils/rpaApi';
import type {
  RpaCustomModelProvider,
  RpaModelProtocol,
  RpaModelProviderTestResult,
  RpaModelRoleHint,
} from '../../../types/rpa';

interface ModelProviderModalProps {
  open: boolean;
  onClose: () => void;
}

interface ProviderPreset {
  label: string;
  name: string;
  protocol: RpaModelProtocol;
  base_url: string;
  model_id: string;
  role_hint: RpaModelRoleHint;
}

const PROVIDER_PRESETS: ProviderPreset[] = [
  {
    label: 'DeepSeek V3 (低耗执行)',
    name: 'DeepSeek-V3',
    protocol: 'openai',
    base_url: 'https://api.deepseek.com/v1',
    model_id: 'deepseek-chat',
    role_hint: 'worker',
  },
  {
    label: 'DeepSeek R1 (推理指挥)',
    name: 'DeepSeek-R1',
    protocol: 'openai',
    base_url: 'https://api.deepseek.com/v1',
    model_id: 'deepseek-reasoner',
    role_hint: 'planner',
  },
  {
    label: '通义千问 Qwen-Plus',
    name: 'Qwen-Plus',
    protocol: 'openai',
    base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    model_id: 'qwen-plus',
    role_hint: 'worker',
  },
  {
    label: 'Kimi (Moonshot)',
    name: 'Kimi-Moonshot',
    protocol: 'openai',
    base_url: 'https://api.moonshot.cn/v1',
    model_id: 'moonshot-v1-32k',
    role_hint: 'worker',
  },
  {
    label: '硅基流动 SiliconFlow',
    name: 'SiliconFlow-DS-V3',
    protocol: 'openai',
    base_url: 'https://api.siliconflow.cn/v1',
    model_id: 'deepseek-ai/DeepSeek-V3',
    role_hint: 'worker',
  },
  {
    label: 'OpenRouter',
    name: 'OpenRouter',
    protocol: 'openai',
    base_url: 'https://openrouter.ai/api/v1',
    model_id: 'deepseek/deepseek-chat-v3-0324',
    role_hint: 'any',
  },
  {
    label: 'Anthropic Claude',
    name: 'Claude-API',
    protocol: 'anthropic',
    base_url: 'https://api.anthropic.com',
    model_id: 'claude-sonnet-4-20250514',
    role_hint: 'planner',
  },
];

const ROLE_LABELS: Record<RpaModelRoleHint, { text: string; cls: string }> = {
  any: { text: '通用', cls: 'bg-slate-500/15 text-slate-300 border-slate-500/30' },
  planner: { text: '指挥推荐', cls: 'bg-violet-500/15 text-violet-300 border-violet-500/35' },
  worker: { text: '执行推荐', cls: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35' },
};

export default function ModelProviderModal({ open, onClose }: ModelProviderModalProps) {
  const { modelProviders, isLoadingProviders, fetchModelProviders, showToast } = useRpaStore();

  const [editingId, setEditingId] = useState<string | null>(null);
  const [name, setName] = useState('');
  const [protocol, setProtocol] = useState<RpaModelProtocol>('openai');
  const [baseUrl, setBaseUrl] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [showKey, setShowKey] = useState(false);
  const [modelId, setModelId] = useState('');
  const [roleHint, setRoleHint] = useState<RpaModelRoleHint>('worker');
  const [enabled, setEnabled] = useState(true);

  const [isSaving, setIsSaving] = useState(false);
  const [testingId, setTestingId] = useState<string | null>(null);
  const [draftTestRes, setDraftTestRes] = useState<RpaModelProviderTestResult | null>(null);

  useEffect(() => {
    if (open) {
      void fetchModelProviders();
    }
  }, [open, fetchModelProviders]);

  if (!open) return null;

  const resetForm = () => {
    setEditingId(null);
    setName('');
    setProtocol('openai');
    setBaseUrl('');
    setApiKey('');
    setShowKey(false);
    setModelId('');
    setRoleHint('worker');
    setEnabled(true);
    setDraftTestRes(null);
  };

  const applyPreset = (preset: ProviderPreset) => {
    setEditingId(null);
    setName(preset.name);
    setProtocol(preset.protocol);
    setBaseUrl(preset.base_url);
    setModelId(preset.model_id);
    setRoleHint(preset.role_hint);
    setEnabled(true);
    setDraftTestRes(null);
  };

  const startEdit = (item: RpaCustomModelProvider) => {
    setEditingId(item.id);
    setName(item.name);
    setProtocol(item.protocol);
    setBaseUrl(item.base_url);
    setApiKey('');
    setShowKey(false);
    setModelId(item.model_id);
    setRoleHint(item.role_hint);
    setEnabled(item.enabled);
    setDraftTestRes(null);
  };

  const handleSave = async () => {
    if (!name.trim() || !baseUrl.trim() || !modelId.trim()) {
      showToast('err', '请完整填写显示名称、Base URL 与 Model ID');
      return;
    }
    if (!editingId && !apiKey.trim()) {
      showToast('err', '首次添加外部模型时请填写 API Key（保存后云端持久化，后续无需重复填写）');
      return;
    }
    setIsSaving(true);
    try {
      if (editingId) {
        await rpaApi.updateModelProvider(editingId, {
          name: name.trim(),
          protocol,
          base_url: baseUrl.trim(),
          api_key: apiKey.trim() || undefined,
          model_id: modelId.trim(),
          role_hint: roleHint,
          enabled,
        });
        showToast('ok', `已更新模型配置「${name.trim()}」`);
      } else {
        await rpaApi.createModelProvider({
          name: name.trim(),
          protocol,
          base_url: baseUrl.trim(),
          api_key: apiKey.trim(),
          model_id: modelId.trim(),
          role_hint: roleHint,
          enabled,
        });
        showToast('ok', `已保存外部模型「${name.trim()}」，现可在直连或编排器中直接选用`);
      }
      resetForm();
      await fetchModelProviders();
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '保存模型配置失败');
    } finally {
      setIsSaving(false);
    }
  };

  const handleDelete = async (item: RpaCustomModelProvider) => {
    if (!window.confirm(`确认删除外部模型配置「${item.name}」？`)) return;
    try {
      await rpaApi.deleteModelProvider(item.id);
      if (editingId === item.id) resetForm();
      await fetchModelProviders();
      showToast('ok', `已删除「${item.name}」`);
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '删除失败');
    }
  };

  const handleTestDraft = async () => {
    if (!baseUrl.trim() || !modelId.trim()) {
      showToast('err', '请先填写 Base URL 与 Model ID');
      return;
    }
    if (!editingId && !apiKey.trim()) {
      showToast('err', '请先填写 API Key 再测试连通性');
      return;
    }
    setTestingId('__draft__');
    setDraftTestRes(null);
    try {
      const res = await rpaApi.testModelProvider({
        provider_id: editingId || undefined,
        protocol,
        base_url: baseUrl.trim(),
        api_key: apiKey.trim() || undefined,
        model_id: modelId.trim(),
      });
      setDraftTestRes(res);
      if (res.ok) {
        showToast('ok', `连通成功（${res.latency_ms}ms）：${res.reply_preview}`);
      } else {
        showToast('err', `连通测试失败：${res.error}`);
      }
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '测试请求失败');
    } finally {
      setTestingId(null);
    }
  };

  const handleTestSaved = async (item: RpaCustomModelProvider) => {
    setTestingId(item.id);
    try {
      const res = await rpaApi.testModelProvider({ provider_id: item.id });
      if (res.ok) {
        showToast('ok', `「${item.name}」连通正常（${res.latency_ms}ms）：${res.reply_preview}`);
      } else {
        showToast('err', `「${item.name}」测试失败：${res.error}`);
      }
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '测试请求失败');
    } finally {
      setTestingId(null);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/65 backdrop-blur-xs flex items-center justify-center z-50 p-4">
      <div
        style={{
          backgroundColor: 'var(--bg-surface)',
          borderColor: 'var(--border-main)',
          color: 'var(--text-primary)',
        }}
        className="w-full max-w-3xl max-h-[90vh] rounded-2xl border p-5 shadow-2xl flex flex-col gap-4 overflow-hidden"
      >
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <KeyRound size={17} className="text-blue-400" />
            <div>
              <div className="font-bold text-sm">外部模型 API 接口管理（持久化保存）</div>
              <div style={{ color: 'var(--text-muted)' }} className="text-[11px]">
                接入任意 OpenAI 兼容或 Anthropic 模型，保存后可直接用于「直接执行」或「编排器指挥 / 执行者」
              </div>
            </div>
          </div>
          <button type="button" onClick={onClose} className="text-gray-400 hover:text-white p-1">
            <X size={16} />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto grid grid-cols-1 md:grid-cols-12 gap-4 pr-1">
          {/* 左侧：新增/编辑表单 */}
          <div
            style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)' }}
            className="md:col-span-7 rounded-xl border p-3.5 space-y-2.5 text-xs"
          >
            <div className="flex items-center justify-between">
              <span className="font-semibold flex items-center gap-1.5">
                <Plus size={13} className="text-blue-400" />
                <span>{editingId ? '编辑模型 API 配置' : '接入新模型 API'}</span>
              </span>
              {editingId && (
                <button
                  type="button"
                  onClick={resetForm}
                  className="text-[11px] text-blue-400 hover:underline"
                >
                  切回新建
                </button>
              )}
            </div>

            {/* 常用服务商快捷预设 */}
            <div className="space-y-1">
              <div style={{ color: 'var(--text-muted)' }} className="text-[10px]">
                快捷填入常用服务商模板：
              </div>
              <div className="flex flex-wrap gap-1">
                {PROVIDER_PRESETS.map((p) => (
                  <button
                    key={p.label}
                    type="button"
                    onClick={() => applyPreset(p)}
                    style={{
                      backgroundColor: 'var(--bg-surface)',
                      borderColor: 'var(--border-main)',
                      color: 'var(--text-secondary)',
                    }}
                    className="px-2 py-0.5 rounded-md border text-[10px] hover:border-blue-500 hover:text-blue-400 transition-colors"
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <div>
                <label style={{ color: 'var(--text-muted)' }} className="block mb-1 text-[11px]">
                  显示名称
                </label>
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="例如：DeepSeek-V3"
                  style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                  className="w-full rounded-lg border px-2.5 py-1.5 text-xs"
                />
              </div>
              <div>
                <label style={{ color: 'var(--text-muted)' }} className="block mb-1 text-[11px]">
                  接口协议
                </label>
                <select
                  value={protocol}
                  onChange={(e) => setProtocol(e.target.value as RpaModelProtocol)}
                  style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                  className="w-full rounded-lg border px-2 py-1.5 text-xs"
                >
                  <option value="openai">OpenAI 兼容 (/chat/completions)</option>
                  <option value="anthropic">Anthropic 原生 (/v1/messages)</option>
                </select>
              </div>
            </div>

            <div>
              <label style={{ color: 'var(--text-muted)' }} className="block mb-1 text-[11px]">
                API Base URL
              </label>
              <input
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
                placeholder="https://api.deepseek.com/v1"
                style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                className="w-full rounded-lg border px-2.5 py-1.5 font-mono text-[11px]"
              />
            </div>

            <div className="grid grid-cols-2 gap-2">
              <div>
                <label style={{ color: 'var(--text-muted)' }} className="block mb-1 text-[11px]">
                  Model ID
                </label>
                <input
                  value={modelId}
                  onChange={(e) => setModelId(e.target.value)}
                  placeholder="deepseek-chat / qwen-plus"
                  style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                  className="w-full rounded-lg border px-2.5 py-1.5 font-mono text-[11px]"
                />
              </div>
              <div>
                <label style={{ color: 'var(--text-muted)' }} className="block mb-1 text-[11px]">
                  编排角色标记
                </label>
                <select
                  value={roleHint}
                  onChange={(e) => setRoleHint(e.target.value as RpaModelRoleHint)}
                  style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                  className="w-full rounded-lg border px-2 py-1.5 text-xs"
                >
                  <option value="worker">低级执行者推荐 (写代码/Flow IR)</option>
                  <option value="planner">高级指挥官推荐 (规划/拆工单)</option>
                  <option value="any">通用（指挥/执行皆可）</option>
                </select>
              </div>
            </div>

            <div>
              <label style={{ color: 'var(--text-muted)' }} className="block mb-1 text-[11px]">
                API Key {editingId ? '（留空则保留已保存的旧 Key）' : '（首次保存后持久化至云端）'}
              </label>
              <div className="relative">
                <input
                  type={showKey ? 'text' : 'password'}
                  value={apiKey}
                  onChange={(e) => setApiKey(e.target.value)}
                  placeholder={editingId ? '留空保持不变，或输入新 Key 覆盖' : 'sk-...'}
                  style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                  className="w-full rounded-lg border pl-2.5 pr-8 py-1.5 font-mono text-[11px]"
                />
                <button
                  type="button"
                  onClick={() => setShowKey((v) => !v)}
                  className="absolute right-2 top-1/2 -translate-y-1/2 text-gray-400 hover:text-blue-400"
                >
                  {showKey ? <EyeOff size={13} /> : <Eye size={13} />}
                </button>
              </div>
            </div>

            {draftTestRes && (
              <div
                className={`rounded-lg border px-2.5 py-1.5 text-[11px] ${
                  draftTestRes.ok
                    ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                    : 'border-rose-500/40 bg-rose-500/10 text-rose-300'
                }`}
              >
                {draftTestRes.ok
                  ? `✓ 连通成功 (${draftTestRes.latency_ms}ms) · 响应: ${draftTestRes.reply_preview}`
                  : `✗ 连通失败: ${draftTestRes.error}`}
              </div>
            )}

            <div className="flex items-center justify-between pt-1">
              <label className="inline-flex items-center gap-1.5 cursor-pointer select-none text-[11px]">
                <input
                  type="checkbox"
                  checked={enabled}
                  onChange={(e) => setEnabled(e.target.checked)}
                />
                <span>启用该模型配置</span>
              </label>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={testingId === '__draft__'}
                  onClick={() => void handleTestDraft()}
                  style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                  className="px-3 py-1.5 rounded-lg border text-[11px] font-medium hover:border-blue-500 hover:text-blue-400 inline-flex items-center gap-1"
                >
                  <Zap size={12} />
                  <span>{testingId === '__draft__' ? '测试中...' : '测连通'}</span>
                </button>
                <button
                  type="button"
                  disabled={isSaving}
                  onClick={() => void handleSave()}
                  className="px-4 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white text-[11px] font-semibold inline-flex items-center gap-1"
                >
                  <CheckCircle2 size={12} />
                  <span>{isSaving ? '保存中...' : editingId ? '保存修改' : '保存配置'}</span>
                </button>
              </div>
            </div>
          </div>

          {/* 右侧：已保存模型列表 */}
          <div className="md:col-span-5 flex flex-col min-h-0 gap-2">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold flex items-center gap-1.5">
                <Cpu size={13} className="text-violet-400" />
                <span>已保存的外部模型 ({modelProviders.length})</span>
              </span>
              <button
                type="button"
                onClick={() => void fetchModelProviders()}
                className="p-1 rounded hover:text-blue-400 text-gray-400"
                title="刷新列表"
              >
                <RefreshCw size={12} className={isLoadingProviders ? 'animate-spin' : ''} />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto space-y-2 pr-0.5">
              {modelProviders.length === 0 ? (
                <div
                  style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}
                  className="rounded-xl border p-4 text-center text-[11px] leading-relaxed"
                >
                  暂无已保存的外部模型 API。
                  <br />
                  在左侧选一个服务商模板并填入 API Key 保存，即可在编排器或直连模式中反复调用。
                </div>
              ) : (
                modelProviders.map((item) => {
                  const roleMeta = ROLE_LABELS[item.role_hint] || ROLE_LABELS.any;
                  return (
                    <div
                      key={item.id}
                      style={{
                        backgroundColor: 'var(--bg-input)',
                        borderColor: editingId === item.id ? '#3b82f6' : 'var(--border-main)',
                      }}
                      className="rounded-xl border p-2.5 space-y-1.5 text-[11px]"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="font-semibold truncate flex items-center gap-1.5">
                            <span>{item.name}</span>
                            {!item.enabled && (
                              <span className="text-[9px] px-1 py-0.5 rounded bg-gray-500/20 text-gray-400">
                                已停用
                              </span>
                            )}
                          </div>
                          <div style={{ color: 'var(--text-muted)' }} className="font-mono text-[10px] truncate">
                            {item.model_id}
                          </div>
                        </div>
                        <span className={`px-1.5 py-0.5 rounded border text-[9px] shrink-0 ${roleMeta.cls}`}>
                          {roleMeta.text}
                        </span>
                      </div>
                      <div style={{ color: 'var(--text-subtle)' }} className="font-mono text-[10px] truncate">
                        [{item.protocol}] {item.api_key_masked || '无 Key'} · {item.base_url}
                      </div>
                      <div className="flex items-center justify-end gap-1.5 pt-0.5">
                        <button
                          type="button"
                          disabled={testingId === item.id}
                          onClick={() => void handleTestSaved(item)}
                          style={{ borderColor: 'var(--border-main)' }}
                          className="px-2 py-0.5 rounded border text-[10px] hover:border-emerald-500 hover:text-emerald-400 inline-flex items-center gap-0.5"
                        >
                          <Zap size={10} />
                          <span>{testingId === item.id ? '测中...' : '测连通'}</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => startEdit(item)}
                          style={{ borderColor: 'var(--border-main)' }}
                          className="px-2 py-0.5 rounded border text-[10px] hover:border-blue-500 hover:text-blue-400 inline-flex items-center gap-0.5"
                        >
                          <Edit3 size={10} />
                          <span>编辑</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleDelete(item)}
                          className="p-1 rounded text-gray-400 hover:text-rose-400"
                          title="删除"
                        >
                          <Trash2 size={11} />
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
