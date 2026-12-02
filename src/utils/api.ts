// src/utils/api.ts
import type { CodePage, NoteFolder, NoteItem, NoteSnapshotItem } from '../types/note';

// 所有接口一律使用以 /api 开头的相对路径：
// - 开发环境由 vite.config.ts 的 server.proxy 转发到远程服务器
// - 生产环境由 Nginx 自动转发到后端
export const API_BASE_URL = '';

export interface UploadProgressPayload {
  percent: number;
  uploadedBytes: number;
  totalBytes: number;
  speedBytesPerSec: number;
}

const RETRYABLE_HTTP_STATUS = new Set([502, 503, 504, 408]);

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

// 幂等 GET 请求弱网容错封装：带超时控制 + 最多 2 次静默重试（解决跨境偶发打不开需反复刷新的问题）
async function fetchGetWithRetry(
  url: string,
  headers: HeadersInit,
  retries = 2,
  timeoutMs = 15000
): Promise<Response> {
  let lastError: unknown;
  for (let attempt = 0; attempt <= retries; attempt++) {
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), timeoutMs);
    try {
      const res = await fetch(url, {
        method: 'GET',
        headers,
        signal: controller.signal
      });
      window.clearTimeout(timer);
      if (RETRYABLE_HTTP_STATUS.has(res.status) && attempt < retries) {
        await sleep(800 * (attempt + 1));
        continue;
      }
      return res;
    } catch (err) {
      window.clearTimeout(timer);
      lastError = err;
      if (attempt < retries) {
        await sleep(800 * (attempt + 1));
        continue;
      }
    }
  }
  if (lastError instanceof DOMException && lastError.name === 'AbortError') {
    throw new Error('服务器响应超时，请检查网络后重试');
  }
  throw lastError instanceof Error ? lastError : new Error('网络连接异常，请稍后重试');
}

// 基于文件特征生成确定性 uploadId（同文件断点重试或刷新后重选均可命中云端已传分片）
export function buildDeterministicUploadId(
  file: File,
  parentPath: string,
  isPublic: boolean,
  relativePath?: string
): string {
  const sig = `${isPublic ? 'pub' : 'pri'}|${parentPath}|${relativePath || file.name}|${file.size}|${file.lastModified}`;
  let h1 = 0x811c9dc5;
  let h2 = 0x9e3779b9;
  for (let i = 0; i < sig.length; i++) {
    const ch = sig.charCodeAt(i);
    h1 ^= ch;
    h1 = Math.imul(h1, 0x01000193);
    h2 ^= ch + i;
    h2 = Math.imul(h2, 0x85ebca6b);
  }
  const hex1 = (h1 >>> 0).toString(16).padStart(8, '0');
  const hex2 = (h2 >>> 0).toString(16).padStart(8, '0');
  return `upl_${hex1}${hex2}_${file.size}`;
}

// 使用 XMLHttpRequest 上传单个分片，实时回报已发字节以计算平滑传输速率
function uploadSingleChunkXhr(
  uploadId: string,
  chunkIndex: number,
  chunkBlob: Blob,
  filename: string,
  onChunkLoaded: (loadedBytes: number) => void,
  timeoutMs = 35000
): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${API_BASE_URL}/api/files/upload-chunk`, true);
    xhr.timeout = timeoutMs;

    const token = localStorage.getItem('access_token');
    if (token) {
      xhr.setRequestHeader('Authorization', `Bearer ${token}`);
    }

    xhr.upload.onprogress = (evt) => {
      if (evt.lengthComputable) {
        onChunkLoaded(Math.min(chunkBlob.size, evt.loaded));
      }
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        onChunkLoaded(chunkBlob.size);
        resolve();
      } else {
        let detail = `分片 ${chunkIndex} 上传失败 (HTTP ${xhr.status})`;
        try {
          const parsed = JSON.parse(xhr.responseText);
          if (typeof parsed?.detail === 'string') detail = parsed.detail;
        } catch {
          // ignore
        }
        reject(new Error(detail));
      }
    };

    xhr.onerror = () => reject(new Error(`分片 ${chunkIndex} 网络中断`));
    xhr.ontimeout = () => reject(new Error(`分片 ${chunkIndex} 上传超时`));
    xhr.onabort = () => reject(new Error(`分片 ${chunkIndex} 上传已中止`));

    const formData = new FormData();
    formData.append('upload_id', uploadId);
    formData.append('chunk_index', String(chunkIndex));
    formData.append('file', chunkBlob, filename);
    xhr.send(formData);
  });
}

function getAuthHeaders(): HeadersInit {
  const token = localStorage.getItem('access_token');
  return {
    'Content-Type': 'application/json',
    ...(token ? { Authorization: `Bearer ${token}` } : {})
  };
}

function getBearerHeader(): HeadersInit {
  const token = localStorage.getItem('access_token');
  return token ? { Authorization: `Bearer ${token}` } : {};
}

// 携带 HTTP 状态码、后端 detail 文本与结构化 payload 的请求异常
export class ApiError extends Error {
  status: number;
  detail?: string;
  payload?: unknown;

  constructor(message: string, status: number, detail?: string, payload?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.payload = payload;
  }
}

async function handleResponse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    const rawDetail = errorData?.detail;
    if (typeof rawDetail === 'string') {
      throw new ApiError(rawDetail || `请求失败: HTTP ${res.status}`, res.status, rawDetail);
    }
    if (rawDetail && typeof rawDetail === 'object') {
      const msg =
        typeof rawDetail.message === 'string'
          ? rawDetail.message
          : `请求失败: HTTP ${res.status}`;
      throw new ApiError(msg, res.status, msg, rawDetail);
    }
    throw new ApiError(`请求失败: HTTP ${res.status}`, res.status);
  }
  return res.json();
}

function parseFilenameFromDisposition(disposition: string | null, fallback: string): string {
  if (!disposition) return fallback;
  const utf8Match = disposition.match(/filename\*=UTF-8''([^;\n]+)/i);
  if (utf8Match?.[1]) {
    try {
      return decodeURIComponent(utf8Match[1].trim());
    } catch {
      return utf8Match[1].trim();
    }
  }
  const plainMatch = disposition.match(/filename="?([^";\n]+)"?/i);
  if (plainMatch?.[1]) {
    return plainMatch[1].trim();
  }
  return fallback;
}

async function handleBlobDownload(
  res: Response,
  fallbackFilename: string
): Promise<{ blob: Blob; filename: string }> {
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    const detail = typeof errorData?.detail === 'string' ? errorData.detail : undefined;
    throw new ApiError(detail || `下载失败: HTTP ${res.status}`, res.status, detail);
  }
  const blob = await res.blob();
  const filename = parseFilenameFromDisposition(
    res.headers.get('content-disposition'),
    fallbackFilename
  );
  return { blob, filename };
}

export const api = {
  // === 认证接口 ===
  auth: {
    login: (username: string, password: string) =>
      fetch(`${API_BASE_URL}/api/auth/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, password })
      }).then(handleResponse<{ access_token: string; user: Record<string, unknown> }>),

    getMe: () =>
      fetchGetWithRetry(`${API_BASE_URL}/api/auth/me`, getAuthHeaders()).then(
        handleResponse<Record<string, unknown>>
      ),

    changePassword: (new_password: string) =>
      fetch(`${API_BASE_URL}/api/auth/change-password`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify({ new_password })
      }).then(handleResponse<{ message: string }>),

    updateTheme: (theme: 'dark' | 'light' | 'eyecare') =>
      fetch(`${API_BASE_URL}/api/auth/theme`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify({ theme })
      }).then(handleResponse<{ message: string; theme: 'dark' | 'light' | 'eyecare' }>),

    updateNoteAutoSave: (note_auto_save: boolean) =>
      fetch(`${API_BASE_URL}/api/auth/note-auto-save`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify({ note_auto_save })
      }).then(handleResponse<{ message: string; noteAutoSave: boolean }>),

    updateNoteToolbarCollapsed: (note_toolbar_collapsed: boolean) =>
      fetch(`${API_BASE_URL}/api/auth/note-toolbar-collapsed`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify({ note_toolbar_collapsed })
      }).then(handleResponse<{ message: string; noteToolbarCollapsed: boolean }>),

    getUsers: () =>
      fetchGetWithRetry(`${API_BASE_URL}/api/auth/users`, getAuthHeaders()).then(
        handleResponse<Array<Record<string, unknown>>>
      ),

    createUser: (
      username: string,
      name: string,
      allowed_projects: string[],
      role: 'user' | 'sub_admin' = 'user'
    ) =>
      fetch(`${API_BASE_URL}/api/auth/users`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify({ username, name, allowed_projects, role })
      }).then(handleResponse<{ user: Record<string, unknown>; initialPassword: string }>),

    updateUserRole: (userId: string, role: 'user' | 'sub_admin') =>
      fetch(`${API_BASE_URL}/api/auth/users/${encodeURIComponent(userId)}/role`, {
        method: 'PUT',
        headers: getAuthHeaders(),
        body: JSON.stringify({ role })
      }).then(handleResponse<{ ok: boolean; user_id: string; role: 'user' | 'sub_admin'; message: string }>),

    deleteUser: (userId: string) =>
      fetch(`${API_BASE_URL}/api/auth/users/${userId}`, {
        method: 'DELETE',
        headers: getAuthHeaders()
      }).then(handleResponse<{ message: string }>)
  },

  // === 文件与目录操作接口 ===
  files: {
    getStorageStats: () =>
      fetchGetWithRetry(`${API_BASE_URL}/api/files/storage-stats`, getAuthHeaders()).then(
        handleResponse<{
          filesBytes: number;
          notesBytes: number;
          usedBytes: number;
          totalQuotaBytes: number;
        }>
      ),

    list: (is_public: boolean, sub_path: string = '') => {
      const params = new URLSearchParams({ is_public: String(is_public), sub_path });
      return fetchGetWithRetry(`${API_BASE_URL}/api/files/list?${params.toString()}`, getAuthHeaders()).then(
        handleResponse<Array<Record<string, unknown>>>
      );
    },

    createFolder: (name: string, parent_path: string, is_public: boolean) =>
      fetch(`${API_BASE_URL}/api/files/folder`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify({ name, parent_path, is_public })
      }).then(handleResponse<{ message: string }>),

    rename: (virtual_path: string, new_name: string, is_public: boolean) =>
      fetch(`${API_BASE_URL}/api/files/rename`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify({ virtual_path, new_name, is_public })
      }).then(handleResponse<{ message: string }>),

    move: (req: {
      source_virtual_path?: string;
      source_virtual_paths?: string[];
      target_virtual_path: string;
      source_is_public: boolean;
      target_is_public: boolean;
    }) =>
      fetch(`${API_BASE_URL}/api/files/move`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify(req)
      }).then(handleResponse<{ message: string; moved_count?: number }>),

    copy: (req: {
      source_virtual_paths: string[];
      target_virtual_path: string;
      source_is_public: boolean;
      target_is_public: boolean;
    }) =>
      fetch(`${API_BASE_URL}/api/files/copy`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify(req)
      }).then(handleResponse<{ message: string; copied_names?: string[] }>),

    delete: (virtual_path: string, is_public: boolean) => {
      const params = new URLSearchParams({ virtual_path, is_public: String(is_public) });
      return fetch(`${API_BASE_URL}/api/files/delete?${params.toString()}`, {
        method: 'DELETE',
        headers: getAuthHeaders()
      }).then(handleResponse<{ message: string }>);
    },

    batchDelete: (virtual_paths: string[], is_public: boolean) =>
      fetch(`${API_BASE_URL}/api/files/batch-delete`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify({ virtual_paths, is_public })
      }).then(handleResponse<{ message: string; deleted_count?: number }>),

    batchDownload: async (virtual_paths: string[], is_public: boolean) => {
      const res = await fetch(`${API_BASE_URL}/api/files/batch-download`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify({ virtual_paths, is_public })
      });
      return handleBlobDownload(res, `批量下载_${virtual_paths.length}项.zip`);
    },

    getShareableUsers: () =>
      fetchGetWithRetry(`${API_BASE_URL}/api/files/shareable-users`, getAuthHeaders()).then(
        handleResponse<Array<{ id: string; username: string; name: string; role: string }>>
      ),

    setShare: (data: { virtual_path?: string; virtual_paths?: string[]; shared_user_ids: string[] }) =>
      fetch(`${API_BASE_URL}/api/files/share`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify(data)
      }).then(handleResponse<{ message: string }>),

    getDownloadUrl: (virtual_path: string, is_public: boolean) => {
      const token = localStorage.getItem('access_token') || '';
      const params = new URLSearchParams({ virtual_path, is_public: String(is_public) });
      return `${API_BASE_URL}/api/files/download?${params.toString()}&token=${token}`;
    },

    getUploadStatus: (upload_id: string) => {
      const params = new URLSearchParams({ upload_id });
      return fetchGetWithRetry(
        `${API_BASE_URL}/api/files/upload-status?${params.toString()}`,
        getAuthHeaders()
      ).then(handleResponse<{ upload_id: string; uploaded_chunks: number[] }>);
    },

    // 1MB 分片 + 断点续传校验 + 3 路并发 + 单片 3 次指数退避自动重试 + 平滑速率采样
    uploadFileWithChunks: async (
      file: File,
      parentPath: string,
      isPublic: boolean,
      onProgress: (info: UploadProgressPayload) => void,
      relativePath?: string,
      existingUploadId?: string
    ) => {
      const CHUNK_SIZE = 1 * 1024 * 1024; // 1MB 分片，跨境弱网单包成功率更稳
      const MAX_CONCURRENCY = 3;
      const MAX_CHUNK_RETRIES = 3;
      const totalSize = file.size;
      const totalChunks = Math.ceil(totalSize / CHUNK_SIZE) || 1;
      const uploadId =
        existingUploadId || buildDeterministicUploadId(file, parentPath, isPublic, relativePath);

      // 1) 查询云端已落盘分片，支持断点续传跳过已传部分
      let uploadedSet = new Set<number>();
      try {
        const statusRes = await api.files.getUploadStatus(uploadId);
        uploadedSet = new Set(statusRes.uploaded_chunks || []);
      } catch {
        // 状态探针失败时按全量继续，不阻断上传
      }

      const chunkSizes: number[] = Array.from({ length: totalChunks }, (_, idx) => {
        const start = idx * CHUNK_SIZE;
        const end = Math.min(totalSize, start + CHUNK_SIZE);
        return Math.max(0, end - start);
      });

      const chunkLoadedBytes: number[] = chunkSizes.map((sz, idx) =>
        uploadedSet.has(idx) ? sz : 0
      );
      const skippedBytes = chunkLoadedBytes.reduce((a, b) => a + b, 0);

      // 滑动时间窗（最近 1.5s 内真实新传输字节）计算平滑速率
      const speedSamples: Array<{ ts: number; bytes: number }> = [
        { ts: Date.now(), bytes: 0 }
      ];
      let lastEmitTs = 0;

      const emitProgress = (force = false) => {
        const now = Date.now();
        if (!force && now - lastEmitTs < 150) return;
        lastEmitTs = now;

        const uploadedBytes = chunkLoadedBytes.reduce((a, b) => a + b, 0);
        const newlyTransferred = Math.max(0, uploadedBytes - skippedBytes);
        speedSamples.push({ ts: now, bytes: newlyTransferred });
        while (speedSamples.length > 2 && now - speedSamples[0].ts > 1600) {
          speedSamples.shift();
        }
        const oldest = speedSamples[0];
        const dtSec = Math.max(0.2, (now - oldest.ts) / 1000);
        const deltaBytes = Math.max(0, newlyTransferred - oldest.bytes);
        const speedBytesPerSec = Math.round(deltaBytes / dtSec);

        const percent =
          totalSize > 0
            ? Math.min(99, Math.round((uploadedBytes / totalSize) * 100))
            : 99;
        onProgress({
          percent,
          uploadedBytes,
          totalBytes: totalSize,
          speedBytesPerSec
        });
      };

      emitProgress(true);

      const pendingIndices: number[] = [];
      for (let i = 0; i < totalChunks; i++) {
        if (!uploadedSet.has(i)) pendingIndices.push(i);
      }

      // 2) 受控并发上传缺失分片，单片失败自动指数退避重试 3 次
      let cursor = 0;
      let firstError: Error | null = null;

      const worker = async () => {
        while (!firstError) {
          const idx = cursor++;
          if (idx >= pendingIndices.length) return;
          const chunkIdx = pendingIndices[idx];
          const start = chunkIdx * CHUNK_SIZE;
          const end = Math.min(totalSize, start + CHUNK_SIZE);
          const chunkBlob = file.slice(start, end);

          let chunkSuccess = false;
          let lastErr: Error | null = null;

          for (let attempt = 0; attempt <= MAX_CHUNK_RETRIES; attempt++) {
            if (firstError) return;
            try {
              await uploadSingleChunkXhr(
                uploadId,
                chunkIdx,
                chunkBlob,
                file.name,
                (loaded) => {
                  chunkLoadedBytes[chunkIdx] = loaded;
                  emitProgress(false);
                }
              );
              chunkLoadedBytes[chunkIdx] = chunkSizes[chunkIdx];
              emitProgress(true);
              chunkSuccess = true;
              break;
            } catch (err) {
              chunkLoadedBytes[chunkIdx] = 0;
              lastErr = err instanceof Error ? err : new Error(String(err));
              if (attempt < MAX_CHUNK_RETRIES) {
                await sleep(1000 * Math.pow(2, attempt)); // 1s -> 2s -> 4s
              }
            }
          }

          if (!chunkSuccess) {
            firstError = lastErr || new Error(`分片 ${chunkIdx} 上传失败`);
            return;
          }
        }
      };

      if (pendingIndices.length > 0) {
        const workerCount = Math.min(MAX_CONCURRENCY, pendingIndices.length);
        await Promise.all(Array.from({ length: workerCount }, () => worker()));
      }

      if (firstError) {
        throw firstError;
      }

      // 3) 所有分片落盘后触发后端流式合并
      const mergeRes = await fetch(`${API_BASE_URL}/api/files/merge-chunks`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify({
          upload_id: uploadId,
          filename: file.name,
          relative_path: relativePath || file.name,
          parent_path: parentPath,
          is_public: isPublic,
          total_chunks: totalChunks
        })
      }).then(handleResponse<{ message: string }>);

      onProgress({
        percent: 100,
        uploadedBytes: totalSize,
        totalBytes: totalSize,
        speedBytesPerSec: 0
      });
      return mergeRes;
    }
  },

  // === 云端笔记接口 ===
  notes: {
    getVersion: () =>
      fetchGetWithRetry(`${API_BASE_URL}/api/notes/version`, getAuthHeaders()).then(
        handleResponse<{ version: string }>
      ),

    getAll: () =>
      fetchGetWithRetry(`${API_BASE_URL}/api/notes/all`, getAuthHeaders()).then(
        handleResponse<{ folders: NoteFolder[]; notes: NoteItem[]; version?: string }>
      ),

    createFolder: (name: string) =>
      fetch(`${API_BASE_URL}/api/notes/folder`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify({ name })
      }).then(handleResponse<NoteFolder>),

    deleteFolder: (folderId: string) =>
      fetch(`${API_BASE_URL}/api/notes/folder/${folderId}`, {
        method: 'DELETE',
        headers: getAuthHeaders()
      }).then(handleResponse<{ message: string }>),

    save: (data: {
      id?: string;
      folder_id: string | null;
      title: string;
      content: string;
      code_pages: CodePage[];
      is_public?: boolean;
      base_revision?: number;
      force?: boolean;
    }) =>
      fetch(`${API_BASE_URL}/api/notes/save`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify(data)
      }).then(handleResponse<NoteItem>),

    saveKeepalive: (data: {
      id?: string;
      folder_id: string | null;
      title: string;
      content: string;
      code_pages: CodePage[];
      is_public?: boolean;
      base_revision?: number;
      force?: boolean;
    }) => {
      try {
        fetch(`${API_BASE_URL}/api/notes/save`, {
          method: 'POST',
          headers: getAuthHeaders(),
          body: JSON.stringify(data),
          keepalive: true
        });
      } catch {
        // 忽略关闭页面时的中断异常
      }
    },

    moveFolder: (note_id: string, folder_id: string | null) =>
      fetch(`${API_BASE_URL}/api/notes/move-folder`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify({ note_id, folder_id })
      }).then(handleResponse<{ message: string; note: NoteItem; version?: string }>),

    movePage: (data: {
      source_note_id: string;
      target_note_id: string;
      page_id: string;
      page_payload?: CodePage;
      delete_empty_source?: boolean;
    }) =>
      fetch(`${API_BASE_URL}/api/notes/move-page`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify(data)
      }).then(
        handleResponse<{
          message: string;
          sourceDeleted: boolean;
          sourceNote: NoteItem | null;
          targetNote: NoteItem;
          movedPageId: string;
          version?: string;
        }>
      ),

    exportNoteZip: async (noteId: string, fallbackTitle = 'note') => {
      const res = await fetch(`${API_BASE_URL}/api/notes/export/${encodeURIComponent(noteId)}`, {
        method: 'GET',
        headers: getBearerHeader()
      });
      const safeFallback = `${fallbackTitle.replace(/[\\/:*?"<>|]/g, '_') || 'note'}.zip`;
      return handleBlobDownload(res, safeFallback);
    },

    listSnapshots: (noteId: string) =>
      fetchGetWithRetry(
        `${API_BASE_URL}/api/notes/${encodeURIComponent(noteId)}/snapshots`,
        getAuthHeaders()
      ).then(handleResponse<{ snapshots: NoteSnapshotItem[] }>),

    createSnapshot: (
      noteId: string,
      data: { message?: string; title?: string; code_pages?: CodePage[] }
    ) =>
      fetch(`${API_BASE_URL}/api/notes/${encodeURIComponent(noteId)}/snapshots`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify(data)
      }).then(handleResponse<{ message: string; snapshot: NoteSnapshotItem }>),

    restoreSnapshot: (noteId: string, snapshotId: string) =>
      fetch(
        `${API_BASE_URL}/api/notes/${encodeURIComponent(noteId)}/snapshots/${encodeURIComponent(snapshotId)}/restore`,
        {
          method: 'POST',
          headers: getAuthHeaders()
        }
      ).then(handleResponse<{ message: string; note: NoteItem; version?: string }>),

    deleteSnapshot: (noteId: string, snapshotId: string) =>
      fetch(
        `${API_BASE_URL}/api/notes/${encodeURIComponent(noteId)}/snapshots/${encodeURIComponent(snapshotId)}`,
        {
          method: 'DELETE',
          headers: getAuthHeaders()
        }
      ).then(handleResponse<{ message: string }>),

    togglePublic: (note_id: string, is_public: boolean) =>
      fetch(`${API_BASE_URL}/api/notes/toggle-public`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify({ note_id, is_public })
      }).then(handleResponse<{ message: string; isPublic: boolean; version?: string }>),

    updateShares: (data: {
      note_id: string;
      is_public?: boolean;
      shares: Array<{ user_id: string; permission: 'read' | 'edit' }>;
    }) =>
      fetch(`${API_BASE_URL}/api/notes/shares`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify(data)
      }).then(
        handleResponse<{
          message: string;
          isPublic: boolean;
          shares: Array<{ userId: string; username: string; name: string; permission: 'read' | 'edit' }>;
          version?: string;
        }>
      ),

    uploadImage: async (file: File | Blob, filename = 'paste.png') => {
      const formData = new FormData();
      formData.append('file', file, filename);
      const res = await fetch(`${API_BASE_URL}/api/notes/upload-image`, {
        method: 'POST',
        headers: getBearerHeader(),
        body: formData
      });
      return handleResponse<{ url: string; filename: string }>(res);
    },

    deleteNote: (noteId: string) =>
      fetch(`${API_BASE_URL}/api/notes/item/${noteId}`, {
        method: 'DELETE',
        headers: getAuthHeaders()
      }).then(handleResponse<{ message: string }>)
  },

  // === 实时屏幕共享接口 ===
  screen: {
    getIceConfig: () =>
      fetchGetWithRetry(`${API_BASE_URL}/api/screen/ice-config`, getAuthHeaders()).then(
        handleResponse<{ iceServers: RTCIceServer[] }>
      ),

    listRooms: () =>
      fetchGetWithRetry(`${API_BASE_URL}/api/screen/rooms`, getAuthHeaders()).then(
        handleResponse<
          Array<{
            roomId: string;
            hostName: string;
            hostUsername: string;
            allowMode: 'code' | 'users';
            qualityLabel: string;
            createdAt: string;
            isSelfDevice: boolean;
            viewerCount: number;
          }>
        >
      ),

    createRoom: (data: {
      allow_mode: 'code' | 'users';
      allowed_user_ids: string[];
      quality_label: string;
    }) =>
      fetch(`${API_BASE_URL}/api/screen/rooms`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify(data)
      }).then(
        handleResponse<{
          roomId: string;
          clientId: string;
          wsTicket: string;
          allowMode: 'code' | 'users';
          qualityLabel: string;
          createdAt: string;
        }>
      ),

    reconnectHost: (roomId: string) =>
      fetch(`${API_BASE_URL}/api/screen/rooms/${encodeURIComponent(roomId)}/host-reconnect`, {
        method: 'POST',
        headers: getAuthHeaders()
      }).then(
        handleResponse<{
          roomId: string;
          clientId: string;
          wsTicket: string;
        }>
      ),

    joinRoom: (roomId: string) =>
      fetch(`${API_BASE_URL}/api/screen/rooms/${encodeURIComponent(roomId)}/join`, {
        method: 'POST',
        headers: getAuthHeaders()
      }).then(
        handleResponse<{
          roomId: string;
          clientId: string;
          wsTicket: string;
          hostClientId: string;
          hostName: string;
          hostUsername: string;
          qualityLabel: string;
        }>
      ),

    closeRoom: (roomId: string) =>
      fetch(`${API_BASE_URL}/api/screen/rooms/${encodeURIComponent(roomId)}`, {
        method: 'DELETE',
        headers: getAuthHeaders()
      }).then(handleResponse<{ message: string }>),

    getWsUrl: (roomId: string, ticket: string) => {
      const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      return `${protocol}//${window.location.host}/api/screen/ws/${encodeURIComponent(roomId)}?ticket=${encodeURIComponent(ticket)}`;
    }
  },

  // === 审计接口 ===
  audit: {
    getLogs: () =>
      fetchGetWithRetry(`${API_BASE_URL}/api/audit/logs`, getAuthHeaders()).then(
        handleResponse<Array<Record<string, unknown>>>
      )
  }
};
