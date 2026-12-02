// src/pages/FileCenter/index.tsx
import { useState, useRef, useEffect, useMemo } from 'react';
import { api, buildDeterministicUploadId } from '../../utils/api';
import { PieChart, Pie, Cell, ResponsiveContainer, Tooltip } from 'recharts';
import {
  UploadCloud, FolderPlus, Download, Trash2, Home,
  ChevronRight, X, CheckCircle2, Clock, HardDrive, FileUp, FolderUp,
  Edit2, Scissors, Copy, ClipboardPaste, Share2, ClipboardList,
  PieChart as PieChartIcon, Globe, Lock, CheckSquare, Square,
  ArrowUp, ArrowDown, ArrowUpDown, ChevronDown, ChevronUp, RefreshCw,
  GripVertical, AlertTriangle
} from 'lucide-react';
import { useFileStore } from '../../store/useFileStore';
import type { FileNode, ClipboardItemNode, UploadTask, UploadRetryItem } from '../../store/useFileStore';
import { useAuthStore, isAnyAdmin } from '../../store/useAuthStore';
import ViewStatePanel from '../../components/common/ViewStatePanel';

interface StagedItem {
  file: File;
  relativePath: string;
}

type SortField = 'name' | 'type' | 'size' | 'uploadTime';
type SortOrder = 'asc' | 'desc';

interface ColumnWidths {
  name: number;
  type: number;
  size: number;
  uploadTime: number;
}

const DEFAULT_COL_WIDTHS: ColumnWidths = {
  name: 340,
  type: 95,
  size: 105,
  uploadTime: 160
};

const formatBytes = (bytes: number | null) => {
  if (bytes === null) return '-';
  if (bytes === 0) return '0 B';
  const k = 1024;
  const sizes = ['B', 'KB', 'MB', 'GB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
};

const formatSpeed = (bytesPerSec?: number) => {
  if (!bytesPerSec || bytesPerSec <= 0) return '计算中...';
  return `${formatBytes(bytesPerSec)}/s`;
};

const formatETA = (bytes: number) => {
  if (bytes === 0) return '< 1 秒';
  const speed = 5 * 1024 * 1024;
  const seconds = Math.ceil(bytes / speed);
  if (seconds < 60) return `约 ${seconds} 秒`;
  const minutes = Math.floor(seconds / 60);
  const remSec = seconds % 60;
  return `约 ${minutes} 分 ${remSec} 秒`;
};

const formatQuotaPercent = (bytes: number, totalQuota = 50 * 1024 * 1024 * 1024) => {
  if (!totalQuota) return '0%';
  const percent = (bytes / totalQuota) * 100;
  if (percent === 0) return '0%';
  if (percent < 0.01) return '< 0.01%';
  return `${percent.toFixed(2)}%`;
};

const getFileTypeLabel = (file: FileNode): string => {
  if (file.id === 'folder_public_root') return '系统目录';
  if (file.isFolder) return '文件夹';
  const parts = file.name.split('.');
  if (parts.length > 1) {
    const ext = parts[parts.length - 1].trim().toUpperCase();
    return ext ? `${ext}` : '文件';
  }
  return '文件';
};

function triggerBlobDownload(filename: string, blob: Blob) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

export default function FileCenter() {
  const { currentUser } = useAuthStore();
  const isAdmin = isAnyAdmin(currentUser);
  const isGuest = currentUser?.role === 'guest';

  const {
    files = [],
    currentPath = [],
    tasks = [],
    isLoading,
    loadError,
    clipboard, setClipboard, renameNode, moveNode, pasteClipboard,
    enterFolder, goToBreadcrumb, deleteFile, batchDeleteFiles, createFolder,
    addTask, updateTaskProgress, removeTask,
    operationLogs = [], updateFileShare,
    loadServerFiles, loadAuditLogs
  } = useFileStore();

  const [isLogOpen, setIsLogOpen] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [isBatchDownloading, setIsBatchDownloading] = useState(false);

  const [storageStats, setStorageStats] = useState({
    filesBytes: 0,
    notesBytes: 0,
    usedBytes: 0,
    totalQuotaBytes: 50 * 1024 * 1024 * 1024
  });
  const [storageLoaded, setStorageLoaded] = useState(false);
  const [storageError, setStorageError] = useState<string | null>(null);

  const loadStorageStats = async () => {
    try {
      setStorageError(null);
      const stats = await api.files.getStorageStats();
      setStorageStats(stats);
      setStorageLoaded(true);
    } catch (err) {
      console.error('获取存储空间统计失败', err);
      setStorageError(err instanceof Error ? err.message : '空间统计加载失败');
    }
  };

  useEffect(() => {
    if (!currentUser) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect
    loadStorageStats();
  }, [currentUser, files.length]);

  const [showMobileUploadPanel, setShowMobileUploadPanel] = useState(false);
  const [draggedNodeIds, setDraggedNodeIds] = useState<string[]>([]);
  const [dropTargetId, setDropTargetId] = useState<string | null>(null);

  const [shareableUsers, setShareableUsers] = useState<
    Array<{ id: string; username: string; name: string; role: string }>
  >([]);
  const [selectedFileIds, setSelectedFileIds] = useState<string[]>([]);

  const [sortField, setSortField] = useState<SortField>('name');
  const [sortOrder, setSortOrder] = useState<SortOrder>('asc');

  const [colWidths, setColWidths] = useState<ColumnWidths>(() => {
    try {
      const saved = localStorage.getItem('fc_column_widths_v1');
      if (saved) return { ...DEFAULT_COL_WIDTHS, ...JSON.parse(saved) };
    } catch {
      // ignore
    }
    return DEFAULT_COL_WIDTHS;
  });

  useEffect(() => {
    try {
      localStorage.setItem('fc_column_widths_v1', JSON.stringify(colWidths));
    } catch {
      // ignore
    }
  }, [colWidths]);

  const startResizeColumn = (colKey: keyof ColumnWidths, e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    const startX = e.clientX;
    const startWidth = colWidths[colKey];
    const minW = colKey === 'name' ? 180 : 75;

    const onMouseMove = (moveEvent: MouseEvent) => {
      const delta = moveEvent.clientX - startX;
      setColWidths((prev) => ({
        ...prev,
        [colKey]: Math.max(minW, startWidth + delta)
      }));
    };

    const onMouseUp = () => {
      document.removeEventListener('mousemove', onMouseMove);
      document.removeEventListener('mouseup', onMouseUp);
    };

    document.addEventListener('mousemove', onMouseMove);
    document.addEventListener('mouseup', onMouseUp);
  };

  const myTasks = (tasks || []).filter((t) => t.userId === currentUser?.id);

  const [shareModal, setShareModal] = useState<{
    isOpen: boolean;
    targetIds: string[];
    titleText: string;
    sharedWith: string[];
  }>({
    isOpen: false,
    targetIds: [],
    titleText: '',
    sharedWith: []
  });

  const currentFolderId = currentPath.length > 0 ? currentPath[currentPath.length - 1].id : null;
  const currentParentNode = files.find((f) => f.id === currentFolderId);
  const isInPublicSpace =
    currentFolderId === 'folder_public_root' ||
    currentPath[0]?.id === 'folder_public_root' ||
    !!currentParentNode?.isPublicFolder;

  const canSelectItems = !isGuest || isInPublicSpace;

  const sortedDisplayFiles = useMemo(() => {
    const rawList = files.filter((file) => {
      if (file.parentId !== currentFolderId) return false;
      if (!isInPublicSpace && isGuest) {
        return file.id === 'folder_public_root';
      }
      return true;
    });

    return [...rawList].sort((a, b) => {
      if (a.id === 'folder_public_root') return -1;
      if (b.id === 'folder_public_root') return 1;

      if (a.isFolder !== b.isFolder) {
        return a.isFolder ? -1 : 1;
      }

      let cmp = 0;
      if (sortField === 'name') {
        cmp = a.name.localeCompare(b.name, 'zh-CN', { numeric: true });
      } else if (sortField === 'type') {
        cmp =
          getFileTypeLabel(a).localeCompare(getFileTypeLabel(b), 'zh-CN', { numeric: true }) ||
          a.name.localeCompare(b.name, 'zh-CN', { numeric: true });
      } else if (sortField === 'size') {
        cmp = (a.size ?? 0) - (b.size ?? 0);
      } else if (sortField === 'uploadTime') {
        cmp = (a.uploadTime || '').localeCompare(b.uploadTime || '');
      }

      return sortOrder === 'asc' ? cmp : -cmp;
    });
  }, [files, currentFolderId, isInPublicSpace, isGuest, sortField, sortOrder]);

  const selectableIds = useMemo(
    () => sortedDisplayFiles.filter((f) => f.id !== 'folder_public_root').map((f) => f.id),
    [sortedDisplayFiles]
  );

  // 区分除内置公共空间入口外，当前目录是否已拿到真实条目
  const realDisplayCount = useMemo(
    () => sortedDisplayFiles.filter((f) => f.id !== 'folder_public_root').length,
    [sortedDisplayFiles]
  );

  const handleToggleSort = (field: SortField) => {
    if (sortField === field) {
      setSortOrder((prev) => (prev === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortField(field);
      setSortOrder('asc');
    }
  };

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setSelectedFileIds([]);
    if (!currentUser) return;

    if (!isGuest) {
      api.files.getShareableUsers().then(setShareableUsers).catch(() => {});
    }

    if (isGuest && !isInPublicSpace) {
      if (currentPath.length > 0 && goToBreadcrumb) goToBreadcrumb(-1);
      return;
    }

    const virtualSubPath =
      currentFolderId && currentFolderId !== 'folder_public_root'
        ? currentFolderId.replace(/^(pub_|pri_)/, '')
        : '';
    loadServerFiles(isInPublicSpace, virtualSubPath, false);
    if (isAdmin) loadAuditLogs();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentFolderId, isInPublicSpace, currentUser]);

  const handleManualRefresh = async () => {
    if (!currentUser) return;
    if (isGuest && !isInPublicSpace) return;
    setIsRefreshing(true);
    const virtualSubPath =
      currentFolderId && currentFolderId !== 'folder_public_root'
        ? currentFolderId.replace(/^(pub_|pri_)/, '')
        : '';
    try {
      await loadServerFiles(isInPublicSpace, virtualSubPath, false);
      await loadStorageStats();
      if (isAdmin) {
        await loadAuditLogs();
      }
    } finally {
      setTimeout(() => setIsRefreshing(false), 400);
    }
  };

  const handleBatchDownload = async (targetIds: string[]) => {
    const targets = files.filter(
      (f) => targetIds.includes(f.id) && f.id !== 'folder_public_root'
    );
    if (targets.length === 0) return;

    if (targets.length === 1 && !targets[0].isFolder) {
      const singlePath = targets[0].virtualPath || targets[0].name;
      window.open(api.files.getDownloadUrl(singlePath, isInPublicSpace), '_blank');
      return;
    }

    const currentPathNames = currentPath
      .filter((p) => p.id !== 'folder_public_root')
      .map((p) => p.name);
    const baseVirtualPath = currentPathNames.join('/');

    const virtualPaths = targets.map(
      (f) => f.virtualPath || (baseVirtualPath ? `${baseVirtualPath}/${f.name}` : f.name)
    );

    setIsBatchDownloading(true);
    try {
      const { blob, filename } = await api.files.batchDownload(virtualPaths, isInPublicSpace);
      triggerBlobDownload(filename, blob);
    } catch (err) {
      alert(`批量打包下载失败: ${err instanceof Error ? err.message : '未知错误'}`);
    } finally {
      setIsBatchDownloading(false);
    }
  };

  const handlePutToClipboard = (ids: string[], action: 'copy' | 'cut') => {
    const currentPathNames = currentPath
      .filter((p) => p.id !== 'folder_public_root')
      .map((p) => p.name);
    const baseVirtualPath = currentPathNames.join('/');

    const targetNodes = files.filter(
      (f) => ids.includes(f.id) && f.id !== 'folder_public_root'
    );
    if (targetNodes.length === 0) return;

    const items: ClipboardItemNode[] = targetNodes.map((n) => ({
      id: n.id,
      name: n.name,
      virtualPath: n.virtualPath || (baseVirtualPath ? `${baseVirtualPath}/${n.name}` : n.name),
      isPublicFolder: !!n.isPublicFolder,
      isFolder: n.isFolder
    }));

    setClipboard({ items, action });
  };

  const [isModalOpen, setIsModalOpen] = useState(false);
  const [newFolderName, setNewFolderName] = useState('');

  const [renameModal, setRenameModal] = useState<{ isOpen: boolean; id: string; oldName: string }>({
    isOpen: false,
    id: '',
    oldName: ''
  });
  const [renamedName, setRenamedName] = useState('');

  const [stagedItems, setStagedItems] = useState<StagedItem[]>([]);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const folderInputRef = useRef<HTMLInputElement>(null);

  const totalStagedBytes = stagedItems.reduce((acc, item) => acc + item.file.size, 0);

  const stagedSummaryGroups = (() => {
    const groups = new Map<string, { isFolder: boolean; count: number; size: number }>();
    for (const item of stagedItems) {
      const parts = item.relativePath.split('/');
      const topName = parts[0];
      const isFolder = parts.length > 1;
      const prev = groups.get(topName) || { isFolder, count: 0, size: 0 };
      groups.set(topName, {
        isFolder: prev.isFolder || isFolder,
        count: prev.count + 1,
        size: prev.size + item.file.size
      });
    }
    return Array.from(groups.entries());
  })();

  const scanEntry = async (entry: FileSystemEntry, prefix = ''): Promise<StagedItem[]> => {
    if (!entry) return [];
    if (entry.isFile) {
      return new Promise((resolve) => {
        (entry as FileSystemFileEntry).file((file: File) =>
          resolve([{ file, relativePath: `${prefix}${file.name}` }])
        );
      });
    } else if (entry.isDirectory) {
      const dirReader = (entry as FileSystemDirectoryEntry).createReader();
      const readAllEntries = async (): Promise<FileSystemEntry[]> => {
        const batch = await new Promise<FileSystemEntry[]>((res) => dirReader.readEntries(res));
        if (batch.length === 0) return [];
        const rest = await readAllEntries();
        return [...batch, ...rest];
      };
      const entries = await readAllEntries();
      const results = await Promise.all(entries.map((e) => scanEntry(e, `${prefix}${entry.name}/`)));
      return results.flat();
    }
    return [];
  };

  const handleDragOver = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
  };

  const handleDrop = async (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();

    const items = e.dataTransfer.items;
    if (items) {
      const entries: FileSystemEntry[] = [];
      for (let i = 0; i < items.length; i++) {
        const entry = items[i].webkitGetAsEntry();
        if (entry) entries.push(entry);
      }
      const scanned = await Promise.all(entries.map((ent) => scanEntry(ent, '')));
      setStagedItems((prev) => [...prev, ...scanned.flat()]);
    }
  };

  const handleNativeFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      const selected: StagedItem[] = Array.from(e.target.files).map((file) => ({
        file,
        relativePath: (file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name
      }));
      setStagedItems((prev) => [...prev, ...selected]);
    }
    e.target.value = '';
  };

  const executeUploadGroup = async (
    taskId: string,
    retryItems: UploadRetryItem[],
    virtualParent: string,
    targetIsPublic: boolean
  ) => {
    const totalGroupSize = retryItems.reduce((acc, cur) => acc + cur.file.size, 0);
    let completedBeforeCurrent = 0;

    updateTaskProgress(taskId, 0, 'uploading', {
      uploadedBytes: 0,
      speedBytesPerSec: 0,
      errorMessage: undefined
    });

    try {
      for (let i = 0; i < retryItems.length; i++) {
        const { file, relativePath, uploadId } = retryItems[i];
        await api.files.uploadFileWithChunks(
          file,
          virtualParent,
          targetIsPublic,
          (info) => {
            const overallUploaded = completedBeforeCurrent + info.uploadedBytes;
            const overallPercent =
              totalGroupSize > 0
                ? Math.min(99, Math.round((overallUploaded / totalGroupSize) * 100))
                : Math.round(((i + info.percent / 100) / retryItems.length) * 100);
            updateTaskProgress(taskId, overallPercent, 'uploading', {
              uploadedBytes: overallUploaded,
              speedBytesPerSec: info.speedBytesPerSec
            });
          },
          relativePath,
          uploadId
        );
        completedBeforeCurrent += file.size;
      }

      updateTaskProgress(taskId, 100, 'success', {
        uploadedBytes: totalGroupSize,
        speedBytesPerSec: 0,
        errorMessage: undefined
      });
      loadServerFiles(targetIsPublic, virtualParent, true);
      loadStorageStats();
      if (targetIsPublic && isAdmin) loadAuditLogs();
    } catch (err) {
      console.error('上传失败', err);
      const errMsg = err instanceof Error ? err.message : '网络中断，请点击断点重试';
      const currentTask = useFileStore.getState().tasks.find((t) => t.id === taskId);
      updateTaskProgress(taskId, currentTask?.progress ?? 0, 'error', {
        speedBytesPerSec: 0,
        errorMessage: errMsg
      });
    }
  };

  const handleStartUpload = async () => {
    if (stagedItems.length === 0 || !currentUser) return;

    const virtualParent =
      currentFolderId && currentFolderId !== 'folder_public_root'
        ? currentFolderId.replace(/^(pub_|pri_)/, '')
        : '';
    const targetIsPublic = isInPublicSpace;

    const taskGroups = new Map<string, StagedItem[]>();
    for (const item of stagedItems) {
      const topName = item.relativePath.split('/')[0];
      const list = taskGroups.get(topName) || [];
      list.push(item);
      taskGroups.set(topName, list);
    }

    setStagedItems([]);

    for (const [topName, groupItems] of taskGroups.entries()) {
      const isFolderGroup = groupItems.length > 1 || groupItems[0].relativePath.includes('/');
      const totalGroupSize = groupItems.reduce((acc, cur) => acc + cur.file.size, 0);
      const taskId = `task_${Date.now()}_${Math.random().toString(36).substring(2, 7)}`;

      const retryItems: UploadRetryItem[] = groupItems.map((it) => ({
        file: it.file,
        relativePath: it.relativePath,
        uploadId: buildDeterministicUploadId(it.file, virtualParent, targetIsPublic, it.relativePath)
      }));

      addTask({
        id: taskId,
        name: isFolderGroup ? `📁 ${topName} (共 ${groupItems.length} 个文件)` : topName,
        size: totalGroupSize,
        progress: 0,
        status: 'uploading',
        userId: currentUser.id,
        uploadedBytes: 0,
        speedBytesPerSec: 0,
        retryPayload: {
          items: retryItems,
          parentPath: virtualParent,
          isPublic: targetIsPublic
        }
      });

      await executeUploadGroup(taskId, retryItems, virtualParent, targetIsPublic);
    }
  };

  const handleRetryTask = async (task: UploadTask) => {
    if (!task.retryPayload || task.status === 'uploading') return;
    await executeUploadGroup(
      task.id,
      task.retryPayload.items,
      task.retryPayload.parentPath,
      task.retryPayload.isPublic
    );
  };

  const handleCreateFolder = () => {
    if (newFolderName.trim() && createFolder && currentUser) {
      createFolder(
        newFolderName.trim(),
        currentFolderId,
        currentUser.id,
        isInPublicSpace,
        { name: currentUser.name, username: currentUser.username }
      );
      setNewFolderName('');
      setIsModalOpen(false);
    }
  };

  const renderSortIcon = (field: SortField) => {
    if (sortField !== field) return <ArrowUpDown size={12} className="text-gray-600" />;
    return sortOrder === 'asc' ? (
      <ArrowUp size={12} className="text-blue-400" />
    ) : (
      <ArrowDown size={12} className="text-blue-400" />
    );
  };

  const gridTemplateStyle = {
    gridTemplateColumns: `${colWidths.name}px ${colWidths.type}px ${colWidths.size}px ${colWidths.uploadTime}px minmax(155px, 1fr)`
  };

  // 双层空间环形图：底层静态空轨道立即呈现；上层按真实占比从 0° 平滑绘制已用部分，彻底消除满条回缩跳变
  const freeBytes = Math.max(0, storageStats.totalQuotaBytes - storageStats.usedBytes);
  const trackData = [
    {
      name: '剩余空间',
      value: storageLoaded ? Math.max(1, freeBytes) : storageStats.totalQuotaBytes
    }
  ];
  const usageSlices = [
    ...(storageStats.filesBytes > 0
      ? [{ name: '文件占用', value: storageStats.filesBytes, color: '#3b82f6' }]
      : []),
    ...(storageStats.notesBytes > 0
      ? [{ name: '笔记占用', value: storageStats.notesBytes, color: '#10b981' }]
      : [])
  ];
  const rawUsedRatio = storageStats.totalQuotaBytes > 0
    ? Math.min(1, storageStats.usedBytes / storageStats.totalQuotaBytes)
    : 0;
  const minVisibleSweep =
    (storageStats.filesBytes > 0 ? 5 : 0) + (storageStats.notesBytes > 0 ? 5 : 0);
  const usedSweepDeg =
    usageSlices.length > 0 ? Math.min(360, Math.max(minVisibleSweep, rawUsedRatio * 360)) : 0;

  return (
    <div className="h-full w-full bg-[#1e2128] text-gray-200 p-3 md:p-6 pb-16 md:pb-6 flex flex-col relative select-none overflow-hidden">
      <input
        type="file"
        ref={fileInputRef}
        multiple
        className="hidden"
        onChange={handleNativeFileSelect}
      />
      <input
        type="file"
        ref={folderInputRef}
        multiple
        className="hidden"
        onChange={handleNativeFileSelect}
        {...({ webkitdirectory: '', directory: '' } as Record<string, string>)}
      />

      <header className="flex justify-between items-center mb-3 md:mb-5 shrink-0">
        <h1 className="text-lg md:text-2xl font-bold text-blue-400">文件管理中心</h1>
        <button
          onClick={() => setShowMobileUploadPanel(!showMobileUploadPanel)}
          className="lg:hidden flex items-center gap-1.5 text-xs bg-[#2a2d35] border border-gray-700 px-3 py-1.5 rounded-lg text-gray-200"
        >
          <UploadCloud size={14} className="text-blue-400" />
          <span>{showMobileUploadPanel ? '收起上传/配额面板' : '展开上传/配额面板'}</span>
          {showMobileUploadPanel ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
        </button>
      </header>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 md:gap-6 flex-1 min-h-0 overflow-hidden">
        {/* 左侧控制区（单一外层滚动条，包含存储仪表盘 + 上传面板 + 传输队列） */}
        <div
          className={`
            ${
              showMobileUploadPanel ? 'flex max-h-[55vh] lg:max-h-none' : 'hidden lg:flex'
            } flex-col gap-4 md:gap-5 overflow-y-auto pr-1 min-h-0`}
        >
          {/* 存储空间仪表盘（双层结构：首屏即有空轨道，数据到达后从 0° 直接绘制真实用量） */}
          <div className="bg-[#2a2d35] p-4 md:p-5 rounded-lg shadow-lg shrink-0">
            <div
              style={{ borderColor: 'var(--border-main)' }}
              className="flex items-center justify-between mb-3 border-b pb-2"
            >
              <h2
                style={{ color: 'var(--text-primary)' }}
                className="text-sm md:text-base font-semibold"
              >
                存储空间使用情况
              </h2>
              {storageError && (
                <button
                  type="button"
                  onClick={() => void loadStorageStats()}
                  className="inline-flex items-center gap-1 text-[11px] text-rose-400 hover:text-rose-300"
                  title={storageError}
                >
                  <RefreshCw size={11} />
                  <span>重试统计</span>
                </button>
              )}
            </div>

            <div className="h-36 md:h-40 relative">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  {/* 底层完整 360° 静态空轨道，首屏渲染即就绪 */}
                  <Pie
                    data={trackData}
                    dataKey="value"
                    innerRadius="68%"
                    outerRadius="90%"
                    startAngle={90}
                    endAngle={-270}
                    stroke="none"
                    isAnimationActive={false}
                  >
                    <Cell fill="var(--chart-free, #374151)" />
                  </Pie>

                  {/* 上层真实用量扇区：数据到达后再从 0° 平滑绘制至真实占比 */}
                  {storageLoaded && usageSlices.length > 0 && (
                    <Pie
                      data={usageSlices}
                      dataKey="value"
                      innerRadius="68%"
                      outerRadius="90%"
                      startAngle={90}
                      endAngle={90 - usedSweepDeg}
                      stroke="none"
                      minAngle={4}
                      paddingAngle={usageSlices.length > 1 ? 1 : 0}
                      isAnimationActive={true}
                      animationBegin={0}
                      animationDuration={550}
                      animationEasing="ease-out"
                    >
                      {usageSlices.map((entry, index) => (
                        <Cell key={`usage-${index}`} fill={entry.color} />
                      ))}
                    </Pie>
                  )}

                  <Tooltip
                    formatter={(value: unknown, name: unknown) => {
                      const label = String(name ?? '');
                      if (label === '剩余空间') {
                        return [
                          `${formatBytes(freeBytes)} (${formatQuotaPercent(freeBytes, storageStats.totalQuotaBytes)})`,
                          label
                        ];
                      }
                      const num = Number(value) || 0;
                      return [
                        `${formatBytes(num)} (${formatQuotaPercent(num, storageStats.totalQuotaBytes)})`,
                        label
                      ];
                    }}
                    contentStyle={{
                      backgroundColor: 'var(--bg-surface-alt)',
                      borderColor: 'var(--border-main)',
                      borderRadius: '10px',
                      fontSize: '12px',
                      color: 'var(--text-primary)'
                    }}
                    itemStyle={{ color: 'var(--text-secondary)' }}
                  />
                </PieChart>
              </ResponsiveContainer>
              <div className="absolute inset-0 flex flex-col items-center justify-center pointer-events-none">
                <span
                  style={{ color: 'var(--text-primary)' }}
                  className="text-base md:text-lg font-bold"
                >
                  {storageLoaded ? formatBytes(storageStats.usedBytes) : '加载中...'}
                </span>
                <span style={{ color: 'var(--text-secondary)' }} className="text-[11px]">
                  {storageLoaded
                    ? `/ ${formatBytes(storageStats.totalQuotaBytes)} (${formatQuotaPercent(
                        storageStats.usedBytes,
                        storageStats.totalQuotaBytes
                      )})`
                    : storageError
                      ? '统计获取失败'
                      : `/ ${formatBytes(storageStats.totalQuotaBytes)}`}
                </span>
              </div>
            </div>

            <div
              style={{ borderColor: 'var(--border-subtle)' }}
              className="grid grid-cols-2 gap-2 mt-3 pt-2.5 border-t text-[11px]"
            >
              <div
                style={{ backgroundColor: 'var(--bg-base)' }}
                className="flex items-center justify-between px-2.5 py-1.5 rounded-lg"
              >
                <span style={{ color: 'var(--text-secondary)' }} className="flex items-center gap-1.5">
                  <span className="w-2.5 h-2.5 rounded-full bg-blue-500 shrink-0" />
                  <span>文件</span>
                </span>
                <span style={{ color: 'var(--text-primary)' }} className="font-semibold truncate ml-1">
                  {storageLoaded ? formatBytes(storageStats.filesBytes) : '--'}
                </span>
              </div>
              <div
                style={{ backgroundColor: 'var(--bg-base)' }}
                className="flex items-center justify-between px-2.5 py-1.5 rounded-lg"
              >
                <span style={{ color: 'var(--text-secondary)' }} className="flex items-center gap-1.5">
                  <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 shrink-0" />
                  <span>笔记</span>
                </span>
                <span style={{ color: 'var(--text-primary)' }} className="font-semibold truncate ml-1">
                  {storageLoaded ? formatBytes(storageStats.notesBytes) : '--'}
                </span>
              </div>
            </div>
          </div>

          {/* 上传面板 */}
          <div className="bg-[#2a2d35] p-4 md:p-5 rounded-lg shadow-lg shrink-0">
            <h2 className="text-sm md:text-base font-semibold mb-3 border-b border-gray-600 pb-2">
              上传文件 / 文件夹
            </h2>

            <div
              onDragOver={handleDragOver}
              onDrop={handleDrop}
              className="border-2 border-dashed border-gray-500 rounded-lg p-4 md:p-5 flex flex-col items-center justify-center text-gray-400 hover:bg-[#323640] hover:border-blue-400 transition-all cursor-pointer mb-3"
            >
              <UploadCloud size={26} className="mb-2 text-blue-400" />
              <p className="text-xs md:text-sm font-medium text-center">将文件或整个文件夹拖拽至此</p>
              <p className="text-[11px] text-gray-500 mt-1">支持多级子目录自动遍历</p>
            </div>

            <div className="grid grid-cols-2 gap-2 mb-3">
              <button
                onClick={() => fileInputRef.current?.click()}
                className="flex items-center justify-center gap-1.5 bg-[#374151] hover:bg-[#4b5563] text-gray-200 text-xs py-2 px-3 rounded transition-colors"
              >
                <FileUp size={14} /> 选择文件
              </button>
              <button
                onClick={() => folderInputRef.current?.click()}
                className="flex items-center justify-center gap-1.5 bg-[#374151] hover:bg-[#4b5563] text-gray-200 text-xs py-2 px-3 rounded transition-colors"
              >
                <FolderUp size={14} /> 选择文件夹
              </button>
            </div>

            {stagedItems.length > 0 && (
              <div className="bg-[#1e2128] border border-blue-500/30 rounded-lg p-3 mb-2">
                <div className="flex justify-between items-center mb-2">
                  <span className="text-xs font-semibold text-blue-400">
                    待上传 ({stagedSummaryGroups.length} 项 / 共 {stagedItems.length} 个文件)
                  </span>
                  <button
                    onClick={() => setStagedItems([])}
                    className="text-xs text-gray-400 hover:text-red-400"
                  >
                    清空
                  </button>
                </div>

                <div className="max-h-24 overflow-y-auto mb-2 space-y-1 pr-1">
                  {stagedSummaryGroups.map(([name, info]) => (
                    <div
                      key={name}
                      className="flex items-center justify-between text-[11px] text-gray-300 bg-[#252830] px-2 py-1 rounded"
                    >
                      <span className="truncate">
                        {info.isFolder ? `📁 ${name} (${info.count}个文件)` : `📄 ${name}`}
                      </span>
                      <span className="text-gray-500 shrink-0 ml-2">{formatBytes(info.size)}</span>
                    </div>
                  ))}
                </div>

                <div className="grid grid-cols-3 gap-2 text-[11px] text-gray-400 border-t border-gray-700/60 pt-2 mb-3">
                  <div>
                    <div className="flex items-center gap-1 text-gray-500 mb-0.5">
                      <HardDrive size={11} /> 总大小
                    </div>
                    <div className="font-semibold text-gray-200">{formatBytes(totalStagedBytes)}</div>
                  </div>
                  <div>
                    <div className="flex items-center gap-1 text-gray-500 mb-0.5">
                      <PieChartIcon size={11} /> 占分配空间
                    </div>
                    <div className="font-semibold text-yellow-400">{formatQuotaPercent(totalStagedBytes)}</div>
                  </div>
                  <div>
                    <div className="flex items-center gap-1 text-gray-500 mb-0.5">
                      <Clock size={11} /> 预估耗时
                    </div>
                    <div className="font-semibold text-green-400">{formatETA(totalStagedBytes)}</div>
                  </div>
                </div>

                <button
                  onClick={handleStartUpload}
                  disabled={isGuest}
                  className="w-full bg-blue-600 hover:bg-blue-700 disabled:bg-gray-700 disabled:cursor-not-allowed text-white font-medium py-2 rounded text-xs transition-colors shadow-md"
                >
                  {!isGuest
                    ? `确认开始传送 (${stagedSummaryGroups.length} 项)`
                    : '只读访客无上传权限'}
                </button>
              </div>
            )}
          </div>

          {/* 实时传输队列看板（取消内部独立滚动条，自然撑开并与左侧父容器共用同一滚动条） */}
          {myTasks.length > 0 && (
            <div className="bg-[#2a2d35] p-4 md:p-5 rounded-lg shadow-lg shrink-0">
              <div className="flex justify-between items-center mb-3 border-b border-gray-600 pb-2">
                <h2 className="text-sm md:text-base font-semibold">传输队列</h2>
                <span className="text-xs text-blue-400">
                  {myTasks.filter((t) => t.status === 'uploading').length} 个进行中
                </span>
              </div>
              <div className="flex flex-col gap-3">
                {myTasks.map((task) => (
                  <div
                    key={task.id}
                    className={`bg-[#1e2128] p-3 rounded-lg border ${
                      task.status === 'error' ? 'border-rose-500/50' : 'border-gray-700'
                    }`}
                  >
                    <div className="flex justify-between items-center gap-2 mb-1.5">
                      <span className="text-xs truncate text-gray-300" title={task.name}>
                        {task.name}
                      </span>
                      <div className="flex items-center gap-1.5 shrink-0">
                        {task.status === 'success' && (
                          <CheckCircle2 size={14} className="text-green-500 shrink-0" />
                        )}
                        {task.status === 'error' && (
                          <AlertTriangle size={14} className="text-rose-400 shrink-0" />
                        )}
                        {removeTask && (
                          <button
                            type="button"
                            onClick={() => removeTask(task.id)}
                            className="text-gray-500 hover:text-red-400"
                            title="移除此记录"
                          >
                            <X size={12} />
                          </button>
                        )}
                      </div>
                    </div>

                    <div className="w-full bg-gray-700 rounded-full h-1.5 mb-1.5 overflow-hidden">
                      <div
                        className={`h-1.5 rounded-full transition-all duration-300 ${
                          task.status === 'success'
                            ? 'bg-green-500'
                            : task.status === 'error'
                              ? 'bg-rose-500'
                              : 'bg-blue-500'
                        }`}
                        style={{ width: `${task.progress}%` }}
                      />
                    </div>

                    <div className="flex items-center justify-between gap-2 text-[11px] text-gray-500">
                      <span className="truncate">
                        {task.status === 'uploading' && task.uploadedBytes !== undefined
                          ? `${formatBytes(task.uploadedBytes)} / ${formatBytes(task.size)}`
                          : formatBytes(task.size)}
                      </span>
                      <div className="flex items-center gap-2 shrink-0">
                        {task.status === 'uploading' && (
                          <span className="text-blue-400 font-mono">
                            {formatSpeed(task.speedBytesPerSec)}
                          </span>
                        )}
                        {task.status === 'success' && (
                          <span className="text-emerald-400">已完成</span>
                        )}
                        {task.status === 'error' && (
                          <span className="text-rose-400">传输中断</span>
                        )}
                        <span className="font-mono">{task.progress}%</span>
                      </div>
                    </div>

                    {task.status === 'error' && (
                      <div className="mt-2 pt-2 border-t border-gray-800 flex items-center justify-between gap-2">
                        <span
                          className="text-[11px] text-rose-300/90 truncate"
                          title={task.errorMessage || '网络中断'}
                        >
                          {task.errorMessage || '网络中断，已保留云端分片'}
                        </span>
                        {task.retryPayload && (
                          <button
                            type="button"
                            onClick={() => void handleRetryTask(task)}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-blue-600 hover:bg-blue-500 text-white text-[11px] font-medium shrink-0 transition-colors"
                            title="跳过已上传分片，从断点处继续传输"
                          >
                            <RefreshCw size={11} />
                            <span>断点重试</span>
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* 右侧文件列表主区 */}
        <div className="lg:col-span-2 bg-[#2a2d35] p-3 md:p-5 rounded-lg shadow-lg flex flex-col min-h-0 overflow-hidden">
          <div className="flex flex-wrap justify-between items-center gap-2 mb-3 border-b border-gray-600 pb-2.5 shrink-0">
            {/* 面包屑路径导航 */}
            <div className="flex items-center flex-wrap text-xs md:text-sm font-semibold text-gray-300">
              <button
                onClick={() => goToBreadcrumb && goToBreadcrumb(-1)}
                onDragOver={(e) => {
                  if (draggedNodeIds.length > 0 && currentPath.length > 0) {
                    e.preventDefault();
                    e.dataTransfer.dropEffect = 'move';
                  }
                }}
                onDrop={(e) => {
                  if (draggedNodeIds.length > 0 && currentPath.length > 0) {
                    e.preventDefault();
                    moveNode(draggedNodeIds, null);
                    setDraggedNodeIds([]);
                    setSelectedFileIds([]);
                  }
                }}
                className={`flex items-center gap-1 hover:text-blue-400 p-1 rounded transition-colors ${
                  currentPath.length === 0 ? 'text-blue-400' : ''
                }`}
                title="可将文件（含公共文件夹内的文件）拖拽至此移回个人根目录"
              >
                <Home size={15} /> 根目录
              </button>

              {(currentPath || []).map((node, index) => (
                <div key={node.id} className="flex items-center">
                  <ChevronRight size={15} className="mx-0.5 text-gray-500" />
                  <button
                    onClick={() => goToBreadcrumb && goToBreadcrumb(index)}
                    onDragOver={(e) => {
                      if (
                        draggedNodeIds.length > 0 &&
                        !draggedNodeIds.includes(node.id) &&
                        index !== currentPath.length - 1
                      ) {
                        e.preventDefault();
                        e.dataTransfer.dropEffect = 'move';
                      }
                    }}
                    onDrop={(e) => {
                      if (
                        draggedNodeIds.length > 0 &&
                        !draggedNodeIds.includes(node.id) &&
                        index !== currentPath.length - 1
                      ) {
                        e.preventDefault();
                        moveNode(draggedNodeIds, node.id);
                        setDraggedNodeIds([]);
                        setSelectedFileIds([]);
                      }
                    }}
                    className={`hover:text-blue-400 p-1 rounded transition-colors ${
                      index === currentPath.length - 1 ? 'text-blue-400 font-semibold' : ''
                    }`}
                  >
                    {node.name}
                  </button>
                </div>
              ))}
            </div>

            {/* 右侧功能与批量操作按钮组 */}
            <div className="flex items-center flex-wrap gap-1.5">
              {selectedFileIds.length > 0 && canSelectItems && (
                <div className="flex items-center flex-wrap gap-1.5 bg-[#1e2128] border border-blue-500/40 px-2 py-1 rounded-lg">
                  <span className="text-[11px] text-blue-400 font-medium px-1">
                    已选 {selectedFileIds.length} 项
                  </span>
                  <button
                    type="button"
                    disabled={isBatchDownloading}
                    onClick={() => void handleBatchDownload(selectedFileIds)}
                    className="text-emerald-300 hover:text-white flex items-center gap-1 text-xs bg-emerald-600/25 border border-emerald-500/40 px-2 py-1 rounded transition-colors disabled:opacity-50"
                    title="将选中的文件与文件夹打包为一个 .zip 文件下载"
                  >
                    <Download size={12} />
                    <span>{isBatchDownloading ? '打包中...' : '批量下载'}</span>
                  </button>
                  {!isGuest && (
                    <>
                      <button
                        onClick={() => handlePutToClipboard(selectedFileIds, 'copy')}
                        className="text-gray-200 hover:text-blue-400 flex items-center gap-1 text-xs bg-[#2a2d35] px-2 py-1 rounded transition-colors"
                        title="批量复制选中项"
                      >
                        <Copy size={12} />
                        <span>复制</span>
                      </button>
                      <button
                        onClick={() => handlePutToClipboard(selectedFileIds, 'cut')}
                        className="text-gray-200 hover:text-yellow-400 flex items-center gap-1 text-xs bg-[#2a2d35] px-2 py-1 rounded transition-colors"
                        title="批量剪切选中项"
                      >
                        <Scissors size={12} />
                        <span>剪切</span>
                      </button>
                      {isInPublicSpace && (
                        <button
                          onClick={() =>
                            setShareModal({
                              isOpen: true,
                              targetIds: selectedFileIds,
                              titleText: `已选中的 ${selectedFileIds.length} 个项目`,
                              sharedWith: []
                            })
                          }
                          className="text-blue-300 hover:text-white flex items-center gap-1 text-xs bg-blue-600/30 border border-blue-500/40 px-2 py-1 rounded transition-colors"
                        >
                          <Share2 size={12} />
                          <span>共享</span>
                        </button>
                      )}
                      <button
                        onClick={async () => {
                          if (confirm(`确认将选中的 ${selectedFileIds.length} 个项目移入回收站吗？`)) {
                            await batchDeleteFiles(selectedFileIds);
                            setSelectedFileIds([]);
                          }
                        }}
                        className="text-red-400 hover:text-red-300 flex items-center gap-1 text-xs bg-red-950/30 border border-red-800/40 px-2 py-1 rounded transition-colors"
                      >
                        <Trash2 size={12} />
                        <span>删除</span>
                      </button>
                    </>
                  )}
                </div>
              )}

              {clipboard && clipboard.items.length > 0 && !isGuest && (
                <div className="flex items-center gap-1 bg-yellow-950/40 border border-yellow-600/50 px-2.5 py-1 rounded-lg">
                  <button
                    onClick={async () => {
                      await pasteClipboard(currentFolderId);
                      setSelectedFileIds([]);
                    }}
                    className="text-yellow-300 hover:text-yellow-200 flex items-center gap-1 text-xs font-medium"
                    title="将剪贴板中的项目粘贴到当前目录（若同名自动添加 (1) 后缀）"
                  >
                    <ClipboardPaste size={13} />
                    <span>
                      粘贴到此处 ({clipboard.action === 'copy' ? '复制' : '剪切'} {clipboard.items.length} 项)
                    </span>
                  </button>
                  <button
                    onClick={() => setClipboard(null)}
                    className="text-gray-400 hover:text-white ml-1"
                    title="清空剪贴板"
                  >
                    <X size={13} />
                  </button>
                </div>
              )}

              {!(isGuest && !isInPublicSpace) && (
                <button
                  onClick={handleManualRefresh}
                  className="text-gray-300 hover:text-white flex items-center gap-1 text-xs bg-[#323640] hover:bg-[#3d424e] px-2.5 py-1.5 rounded transition-colors"
                  title="刷新当前文件夹内容"
                >
                  <RefreshCw size={13} className={isRefreshing || isLoading ? 'animate-spin text-blue-400' : 'text-blue-400'} />
                  <span>刷新</span>
                </button>
              )}

              {isAdmin && (
                <button
                  onClick={() => setIsLogOpen(true)}
                  className="text-gray-300 hover:text-white flex items-center gap-1 text-xs bg-[#323640] px-2.5 py-1.5 rounded transition-colors"
                  title="查看公共空间操作日志"
                >
                  <ClipboardList size={14} className="text-blue-400" />
                  <span>审计日志 ({operationLogs.length})</span>
                </button>
              )}

              {!isGuest && (
                <button
                  onClick={() => setIsModalOpen(true)}
                  className="text-blue-400 hover:text-blue-300 flex items-center gap-1 text-xs bg-[#323640] px-3 py-1.5 rounded transition-colors"
                >
                  <FolderPlus size={14} /> 新建文件夹
                </button>
              )}
            </div>
          </div>

          {/* 已有缓存列表但手动刷新失败时的顶部轻提示 */}
          {loadError && realDisplayCount > 0 && (
            <div className="mb-2 px-3 py-2 rounded-lg bg-rose-950/40 border border-rose-500/40 flex items-center justify-between gap-2 text-xs text-rose-300 shrink-0">
              <span className="flex items-center gap-1.5 truncate">
                <AlertTriangle size={14} className="shrink-0" />
                <span className="truncate">刷新失败：{loadError}</span>
              </span>
              <button
                type="button"
                onClick={handleManualRefresh}
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-rose-500/20 hover:bg-rose-500/30 text-rose-200 shrink-0"
              >
                <RefreshCw size={11} />
                <span>重试</span>
              </button>
            </div>
          )}

          {/* 表格横向滚动与可拖拽列宽容器 */}
          <div className="flex-1 overflow-auto min-h-0">
            <div className="min-w-max">
              <div
                style={gridTemplateStyle}
                className="grid items-center text-xs text-gray-400 font-semibold border-b border-gray-700 pb-2 mb-1 sticky top-0 bg-[#2a2d35] z-10"
              >
                <div className="relative flex items-center gap-2 pr-3 overflow-hidden">
                  {/* 拖拽手柄列占位，保证表头勾选框与列表行勾选框严格垂直对齐 */}
                  {!isGuest && <span className="w-4 shrink-0" />}

                  {canSelectItems && selectableIds.length > 0 && (
                    <button
                      onClick={() =>
                        setSelectedFileIds(
                          selectedFileIds.length === selectableIds.length ? [] : selectableIds
                        )
                      }
                      className="text-gray-400 hover:text-white shrink-0"
                      title="全选 / 取消全选"
                    >
                      {selectedFileIds.length > 0 && selectedFileIds.length === selectableIds.length ? (
                        <CheckSquare size={14} className="text-blue-400" />
                      ) : (
                        <Square size={14} />
                      )}
                    </button>
                  )}
                  <button
                    onClick={() => handleToggleSort('name')}
                    className="flex items-center gap-1 hover:text-gray-200 truncate"
                  >
                    <span>文件名</span>
                    {renderSortIcon('name')}
                  </button>
                  <div
                    onMouseDown={(e) => startResizeColumn('name', e)}
                    className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-blue-500/60 transition-colors"
                    title="按住左右拖动调整【文件名】列宽"
                  />
                </div>

                <div className="relative flex items-center px-2 overflow-hidden">
                  <button
                    onClick={() => handleToggleSort('type')}
                    className="flex items-center gap-1 hover:text-gray-200 truncate"
                  >
                    <span>类型</span>
                    {renderSortIcon('type')}
                  </button>
                  <div
                    onMouseDown={(e) => startResizeColumn('type', e)}
                    className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-blue-500/60 transition-colors"
                    title="按住左右拖动调整【类型】列宽"
                  />
                </div>

                <div className="relative flex items-center px-2 overflow-hidden">
                  <button
                    onClick={() => handleToggleSort('size')}
                    className="flex items-center gap-1 hover:text-gray-200 truncate"
                  >
                    <span>大小</span>
                    {renderSortIcon('size')}
                  </button>
                  <div
                    onMouseDown={(e) => startResizeColumn('size', e)}
                    className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-blue-500/60 transition-colors"
                    title="按住左右拖动调整【大小】列宽"
                  />
                </div>

                <div className="relative flex items-center px-2 overflow-hidden">
                  <button
                    onClick={() => handleToggleSort('uploadTime')}
                    className="flex items-center gap-1 hover:text-gray-200 truncate"
                  >
                    <span>上传时间</span>
                    {renderSortIcon('uploadTime')}
                  </button>
                  <div
                    onMouseDown={(e) => startResizeColumn('uploadTime', e)}
                    className="absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize hover:bg-blue-500/60 transition-colors"
                    title="按住左右拖动调整【上传时间】列宽"
                  />
                </div>

                <div className="text-right pr-2">操作</div>
              </div>

              {/* 加载中 / 加载失败 / 文件行列表 */}
              {isLoading && realDisplayCount === 0 ? (
                <ViewStatePanel
                  status="loading"
                  title="正在加载文件列表..."
                  message="正在从云端同步当前目录内容，请稍候"
                />
              ) : loadError && realDisplayCount === 0 ? (
                <ViewStatePanel
                  status="error"
                  title="文件列表加载失败"
                  message={loadError}
                  onRetry={handleManualRefresh}
                />
              ) : sortedDisplayFiles.length === 0 ? (
                <div className="text-center text-gray-500 py-12 text-sm">当前文件夹为空</div>
              ) : (
                sortedDisplayFiles.map((file) => {
                  const isItemDraggable = !isGuest && file.id !== 'folder_public_root';
                  const isDropTarget =
                    file.isFolder && dropTargetId === file.id && !draggedNodeIds.includes(file.id);
                  const isBeingDragged = draggedNodeIds.includes(file.id);
                  const isSelected = selectedFileIds.includes(file.id);
                  const isInClipboard = clipboard?.items.some((i) => i.id === file.id);
                  const isRowClickable =
                    file.isFolder || (canSelectItems && file.id !== 'folder_public_root');

                  return (
                    <div
                      key={file.id}
                      data-file-row="true"
                      style={gridTemplateStyle}
                      onClick={() => {
                        if (file.isFolder) {
                          enterFolder?.(file.id, file.name);
                        } else if (canSelectItems && file.id !== 'folder_public_root') {
                          setSelectedFileIds((prev) =>
                            prev.includes(file.id)
                              ? prev.filter((id) => id !== file.id)
                              : [...prev, file.id]
                          );
                        }
                      }}
                      onDragOver={(e) => {
                        if (
                          file.isFolder &&
                          draggedNodeIds.length > 0 &&
                          !draggedNodeIds.includes(file.id)
                        ) {
                          e.preventDefault();
                          e.stopPropagation();
                          e.dataTransfer.dropEffect = 'move';
                          if (dropTargetId !== file.id) {
                            setDropTargetId(file.id);
                          }
                        }
                      }}
                      onDragLeave={(e) => {
                        if (file.isFolder && dropTargetId === file.id) {
                          if (!e.currentTarget.contains(e.relatedTarget as Node)) {
                            setDropTargetId(null);
                          }
                        }
                      }}
                      onDrop={(e) => {
                        if (
                          file.isFolder &&
                          draggedNodeIds.length > 0 &&
                          !draggedNodeIds.includes(file.id)
                        ) {
                          e.preventDefault();
                          e.stopPropagation();
                          moveNode(draggedNodeIds, file.id);
                          setDraggedNodeIds([]);
                          setDropTargetId(null);
                          setSelectedFileIds([]);
                        }
                      }}
                      className={`grid items-center text-xs py-2.5 border-b transition-all group select-none ${
                        isDropTarget
                          ? 'bg-blue-900/40 border-blue-400 shadow-md pl-2'
                          : isSelected
                          ? 'bg-blue-950/30 border-gray-700/60 hover:bg-[#323640]'
                          : 'border-gray-700/60 hover:bg-[#323640]'
                      } ${isBeingDragged ? 'opacity-35 border-dashed border-gray-500' : ''} ${
                        isRowClickable ? 'cursor-pointer' : 'cursor-default'
                      }`}
                    >
                      <div className="flex items-center gap-2 text-gray-300 truncate pr-3">
                        {/* 专属 6 点拖拽手柄（放在复选框左侧，仅悬停手柄显示拖拽手势） */}
                        {!isGuest &&
                          (isItemDraggable ? (
                            <div
                              draggable
                              onClick={(e) => e.stopPropagation()}
                              onDragStart={(e) => {
                                e.stopPropagation();
                                const batchIds = isSelected ? selectedFileIds : [file.id];
                                e.dataTransfer.setData('text/plain', JSON.stringify(batchIds));
                                e.dataTransfer.effectAllowed = 'move';
                                const rowEl = e.currentTarget.closest(
                                  '[data-file-row="true"]'
                                ) as HTMLElement | null;
                                if (rowEl && e.dataTransfer.setDragImage) {
                                  e.dataTransfer.setDragImage(rowEl, 24, 18);
                                }
                                setDraggedNodeIds(batchIds);
                              }}
                              onDragEnd={() => {
                                setDraggedNodeIds([]);
                                setDropTargetId(null);
                              }}
                              className="w-4 h-5 flex items-center justify-center text-gray-500 hover:text-gray-200 cursor-grab active:cursor-grabbing shrink-0 rounded hover:bg-gray-700/40 transition-colors"
                              title="按住拖动以移动文件或文件夹"
                            >
                              <GripVertical size={13} />
                            </div>
                          ) : (
                            <span className="w-4 shrink-0" />
                          ))}

                        {canSelectItems &&
                          (file.id !== 'folder_public_root' ? (
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                setSelectedFileIds((prev) =>
                                  prev.includes(file.id)
                                    ? prev.filter((id) => id !== file.id)
                                    : [...prev, file.id]
                                );
                              }}
                              className="text-gray-400 hover:text-blue-400 shrink-0"
                            >
                              {isSelected ? (
                                <CheckSquare size={14} className="text-blue-400" />
                              ) : (
                                <Square size={14} />
                              )}
                            </button>
                          ) : (
                            <span className="w-3.5 shrink-0" />
                          ))}

                        {file.isFolder ? (
                          <span className="text-yellow-500 text-sm shrink-0">📁</span>
                        ) : (
                          <span className="text-blue-400 text-sm shrink-0">📄</span>
                        )}
                        <span
                          className={`truncate ${
                            file.isFolder
                              ? 'group-hover:text-blue-400 font-medium transition-colors'
                              : ''
                          }`}
                          title={file.name}
                        >
                          {file.name}
                        </span>

                        {isInPublicSpace && file.id !== 'folder_public_root' && (
                          file.sharedWith?.includes('ALL') ? (
                            <span className="text-[10px] bg-green-950/60 text-green-400 border border-green-700/50 px-1.5 py-0.5 rounded shrink-0 flex items-center gap-0.5">
                              <Globe size={10} /> 所有人可见
                            </span>
                          ) : file.sharedWith && file.sharedWith.length > 0 ? (
                            <span className="text-[10px] bg-blue-950/60 text-blue-400 border border-blue-700/50 px-1.5 py-0.5 rounded shrink-0">
                              指定 {file.sharedWith.length} 人
                            </span>
                          ) : (
                            <span className="text-[10px] bg-gray-800 text-gray-400 border border-gray-700 px-1.5 py-0.5 rounded shrink-0 flex items-center gap-0.5">
                              <Lock size={10} /> 仅自己可见
                            </span>
                          )
                        )}
                      </div>

                      <div className="px-2 text-gray-400 truncate">{getFileTypeLabel(file)}</div>
                      <div className="px-2 text-gray-400 truncate">{formatBytes(file.size)}</div>
                      <div className="px-2 text-gray-500 truncate">{file.uploadTime}</div>

                      <div
                        onClick={(e) => e.stopPropagation()}
                        className="pr-2 text-right opacity-100 lg:opacity-0 lg:group-hover:opacity-100 transition-opacity flex items-center justify-end gap-2"
                      >
                        {file.id !== 'folder_public_root' && (
                          <button
                            type="button"
                            disabled={isBatchDownloading}
                            onClick={() => {
                              if (file.isFolder) {
                                void handleBatchDownload([file.id]);
                              } else {
                                const virtualPath = file.virtualPath || file.name;
                                window.open(
                                  api.files.getDownloadUrl(virtualPath, isInPublicSpace),
                                  '_blank'
                                );
                              }
                            }}
                            className="text-blue-400 hover:text-blue-300 disabled:opacity-40"
                            title={file.isFolder ? '打包下载此文件夹 (.zip)' : '下载文件'}
                          >
                            <Download size={14} />
                          </button>
                        )}

                        {isInPublicSpace &&
                          file.id !== 'folder_public_root' &&
                          (file.ownerId === currentUser?.id || isAdmin) && (
                            <button
                              onClick={() =>
                                setShareModal({
                                  isOpen: true,
                                  targetIds: [file.id],
                                  titleText: file.name,
                                  sharedWith: file.sharedWith || []
                                })
                              }
                              className={`hover:text-blue-400 ${
                                file.sharedWith && file.sharedWith.length > 0
                                  ? 'text-blue-400'
                                  : 'text-gray-400'
                              }`}
                              title="设置共享权限"
                            >
                              <Share2 size={13} />
                            </button>
                          )}

                        {!isGuest && file.id !== 'folder_public_root' && (
                          <>
                            <button
                              onClick={() => {
                                setRenamedName(file.name);
                                setRenameModal({ isOpen: true, id: file.id, oldName: file.name });
                              }}
                              className="text-gray-400 hover:text-yellow-400"
                              title="重命名"
                            >
                              <Edit2 size={13} />
                            </button>

                            <button
                              onClick={() => handlePutToClipboard([file.id], 'copy')}
                              className={`hover:text-blue-400 ${
                                isInClipboard && clipboard?.action === 'copy'
                                  ? 'text-blue-400 animate-pulse'
                                  : 'text-gray-400'
                              }`}
                              title="复制"
                            >
                              <Copy size={13} />
                            </button>

                            <button
                              onClick={() => handlePutToClipboard([file.id], 'cut')}
                              className={`hover:text-yellow-400 ${
                                isInClipboard && clipboard?.action === 'cut'
                                  ? 'text-yellow-400 animate-pulse'
                                  : 'text-gray-400'
                              }`}
                              title="剪切"
                            >
                              <Scissors size={13} />
                            </button>

                            <button
                              onClick={() =>
                                deleteFile &&
                                deleteFile(file.id, {
                                  name: currentUser!.name,
                                  username: currentUser!.username
                                })
                              }
                              className="text-red-400 hover:text-red-300"
                              title="删除"
                            >
                              <Trash2 size={14} />
                            </button>
                          </>
                        )}
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>
      </div>

      {/* 新建文件夹模态弹窗 */}
      {isModalOpen && (
        <div className="absolute inset-0 bg-black/60 flex items-center justify-center z-50 p-4">
          <div className="bg-[#2a2d35] rounded-lg p-5 w-88 shadow-2xl border border-gray-700">
            <div className="flex justify-between items-center mb-3">
              <h3 className="text-base font-bold text-gray-200">新建文件夹</h3>
              <button onClick={() => setIsModalOpen(false)} className="text-gray-400 hover:text-white">
                <X size={18} />
              </button>
            </div>
            <input
              type="text"
              autoFocus
              value={newFolderName}
              onChange={(e) => setNewFolderName(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && handleCreateFolder()}
              placeholder="请输入文件夹名称"
              className="w-full bg-[#1e2128] border border-gray-600 rounded px-3 py-2 mb-4 text-xs text-gray-200 focus:outline-none focus:border-blue-400"
            />
            <div className="flex justify-end gap-2">
              <button
                onClick={() => setIsModalOpen(false)}
                className="px-3 py-1.5 rounded text-xs text-gray-400 hover:bg-[#323640] transition-colors"
              >
                取消
              </button>
              <button
                onClick={handleCreateFolder}
                disabled={!newFolderName.trim()}
                className="px-3 py-1.5 bg-blue-600 hover:bg-blue-700 disabled:bg-gray-600 text-white rounded text-xs transition-colors"
              >
                确认创建
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 重命名弹窗 */}
      {renameModal.isOpen && (
        <div className="absolute inset-0 bg-black/60 flex items-center justify-center z-50 p-4">
          <div className="bg-[#2a2d35] rounded-lg p-5 w-88 shadow-2xl border border-gray-700">
            <div className="flex justify-between items-center mb-3">
              <h3 className="text-base font-bold text-gray-200">重命名项目</h3>
              <button
                onClick={() => setRenameModal({ isOpen: false, id: '', oldName: '' })}
                className="text-gray-400 hover:text-white"
              >
                <X size={18} />
              </button>
            </div>
            <input
              type="text"
              autoFocus
              value={renamedName}
              onChange={(e) => setRenamedName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && renamedName.trim()) {
                  renameNode(renameModal.id, renamedName.trim(), {
                    name: currentUser!.name,
                    username: currentUser!.username
                  });
                  setRenameModal({ isOpen: false, id: '', oldName: '' });
                }
              }}
              className="w-full bg-[#1e2128] border border-gray-600 rounded px-3 py-2 mb-4 text-xs text-gray-200 focus:outline-none focus:border-blue-400"
            />
            <div className="flex justify-end gap-2">
              <button
                onClick={() => setRenameModal({ isOpen: false, id: '', oldName: '' })}
                className="px-3 py-1.5 rounded text-xs text-gray-400 hover:bg-[#323640] transition-colors"
              >
                取消
              </button>
              <button
                onClick={() => {
                  if (renamedName.trim()) {
                    renameNode(renameModal.id, renamedName.trim(), {
                      name: currentUser!.name,
                      username: currentUser!.username
                    });
                    setRenameModal({ isOpen: false, id: '', oldName: '' });
                  }
                }}
                disabled={!renamedName.trim()}
                className="px-3 py-1.5 bg-blue-600 hover:bg-blue-700 disabled:bg-gray-600 text-white rounded text-xs transition-colors"
              >
                确认修改
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 定向共享 / 批量共享权限设置弹窗 */}
      {shareModal.isOpen && (
        <div className="absolute inset-0 bg-black/70 flex items-center justify-center z-50 p-4">
          <div className="bg-[#252830] border border-gray-700 rounded-2xl p-6 w-full max-w-sm shadow-2xl">
            <div className="flex justify-between items-center mb-3">
              <h3 className="text-sm font-bold text-gray-100 flex items-center gap-1.5">
                <Share2 size={16} className="text-blue-400" />
                设置公共空间访问权限
              </h3>
              <button
                onClick={() => setShareModal((prev) => ({ ...prev, isOpen: false }))}
                className="text-gray-400 hover:text-white"
              >
                <X size={16} />
              </button>
            </div>
            <p className="text-xs text-gray-400 mb-3 truncate">
              目标: <span className="text-gray-200 font-medium">{shareModal.titleText}</span>
            </p>

            <div
              onClick={() => {
                const isAll = shareModal.sharedWith.includes('ALL');
                setShareModal((prev) => ({
                  ...prev,
                  sharedWith: isAll ? [] : ['ALL']
                }));
              }}
              className={`flex items-center justify-between p-3 rounded-xl border cursor-pointer mb-3 transition-colors ${
                shareModal.sharedWith.includes('ALL')
                  ? 'bg-green-950/30 border-green-500/50 text-green-300'
                  : 'bg-[#1e2128] border-gray-700 text-gray-300 hover:border-gray-600'
              }`}
            >
              <div className="flex items-center gap-2.5">
                <Globe
                  size={16}
                  className={shareModal.sharedWith.includes('ALL') ? 'text-green-400' : 'text-gray-500'}
                />
                <div>
                  <div className="text-xs font-semibold">所有人可见 (含公共访客)</div>
                  <div className="text-[10px] text-gray-400">开启后访客及全体成员均可查看与下载</div>
                </div>
              </div>
              <span className="text-xs font-bold">
                {shareModal.sharedWith.includes('ALL') ? '✓ 已开启' : '未开启'}
              </span>
            </div>

            <div className="flex items-center justify-between text-[11px] text-gray-400 mb-1.5">
              <span>或指定特定成员可见 (全不选则仅自己可见):</span>
              {shareModal.sharedWith.length > 0 && (
                <button
                  onClick={() => setShareModal((prev) => ({ ...prev, sharedWith: [] }))}
                  className="text-red-400 hover:underline"
                >
                  设为仅自己可见
                </button>
              )}
            </div>

            <div className="space-y-2 max-h-44 overflow-y-auto mb-4 p-2 bg-[#1e2128] rounded-xl border border-gray-700/80">
              {shareableUsers
                .filter((u) => u.id !== currentUser?.id)
                .map((u) => {
                  const isAll = shareModal.sharedWith.includes('ALL');
                  const isSelected = isAll || shareModal.sharedWith.includes(u.id);
                  return (
                    <div
                      key={u.id}
                      onClick={() => {
                        setShareModal((prev) => {
                          const withoutAll = prev.sharedWith.filter((id) => id !== 'ALL');
                          const next = withoutAll.includes(u.id)
                            ? withoutAll.filter((id) => id !== u.id)
                            : [...withoutAll, u.id];
                          return { ...prev, sharedWith: next };
                        });
                      }}
                      className="flex items-center justify-between p-2 rounded-lg hover:bg-[#2b2f3a] cursor-pointer text-xs"
                    >
                      <div>
                        <div className="font-medium text-gray-200">{u.name}</div>
                        <div className="text-[10px] text-gray-500">@{u.username}</div>
                      </div>
                      <span className={`text-xs ${isSelected ? 'text-blue-400 font-bold' : 'text-gray-600'}`}>
                        {isSelected ? '✓ 可见' : '+ 授权'}
                      </span>
                    </div>
                  );
                })}
            </div>

            <div className="flex justify-end gap-2">
              <button
                onClick={() => setShareModal((prev) => ({ ...prev, isOpen: false }))}
                className="px-3 py-1.5 rounded-lg text-xs text-gray-400 hover:bg-[#1e2128]"
              >
                取消
              </button>
              <button
                onClick={async () => {
                  await updateFileShare(shareModal.targetIds, shareModal.sharedWith);
                  setSelectedFileIds([]);
                  setShareModal((prev) => ({ ...prev, isOpen: false }));
                }}
                className="px-3.5 py-1.5 bg-blue-600 hover:bg-blue-700 text-white rounded-lg text-xs font-medium"
              >
                确认保存权限
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 管理员操作审计日志抽屉 */}
      {isLogOpen && (
        <div className="absolute inset-y-0 right-0 w-full max-w-sm bg-[#1a1c23] border-l border-gray-800 shadow-2xl z-50 flex flex-col">
          <div className="p-4 border-b border-gray-800 flex items-center justify-between">
            <h3 className="text-sm font-bold text-gray-100 flex items-center gap-2">
              <ClipboardList size={16} className="text-blue-400" />
              公共空间操作审计日志
            </h3>
            <button onClick={() => setIsLogOpen(false)} className="text-gray-500 hover:text-white">
              <X size={16} />
            </button>
          </div>

          <div className="flex-1 overflow-y-auto p-4 space-y-3">
            {operationLogs.length === 0 ? (
              <div className="text-center text-gray-500 text-xs py-16">暂无任何公共空间操作记录</div>
            ) : (
              operationLogs.map((log) => (
                <div key={log.id} className="p-3 bg-[#21242c] border border-gray-800 rounded-xl text-xs space-y-1">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-gray-200">
                      {log.operatorName} (@{log.operatorUsername})
                    </span>
                    <span className="text-[10px] text-gray-500">{log.time}</span>
                  </div>
                  <div className="text-gray-300 flex items-center gap-1.5">
                    <span className="text-blue-400 font-medium">[{log.action}]</span>
                    <span className="truncate">{log.targetName}</span>
                  </div>
                  {log.details && <div className="text-[11px] text-gray-500">{log.details}</div>}
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
}
